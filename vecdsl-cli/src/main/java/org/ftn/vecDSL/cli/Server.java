package org.ftn.vecDSL.cli;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.io.PrintStream;
import java.io.UncheckedIOException;
import java.net.URISyntaxException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.CodeSource;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Stream;

import org.ftn.vecDSL.coverage.CoverageIndex;
import org.ftn.vecDSL.generator.VecDSLOutputConfigurationProvider;
import org.ftn.vecDSL.ir.IrWriter;
import org.ftn.vecDSL.ir.Json;

/**
 * The JSON-RPC 2.0 server of {@code vecdsl serve}: one request per line on the input, one response per line on the
 * output in request order, UTF-8, LF or CRLF line ends. A request without an id is a notification and gets no response;
 * a blank line is skipped. Requests are served one at a time, each under one lock, so that two requests never overlap,
 * and generation runs under the lock of {@link org.ftn.vecDSL.editor.StatementCode} as in the language server. The
 * server never ends on a bad request; it ends at the end of the input or after answering {@code shutdown}. Every
 * request is logged, with its start and end, to the log stream (standard error).
 */
public final class Server {

	/** Standard JSON-RPC error codes, and the server error code that carries a VDBC code in data.code. */
	static final int PARSE_ERROR = -32700;
	static final int INVALID_REQUEST = -32600;
	static final int METHOD_NOT_FOUND = -32601;
	static final int INVALID_PARAMS = -32602;
	static final int SERVER_ERROR = -32000;

	/** The VDBC code of a toolchain failure. */
	static final String TOOLCHAIN_FAILURE = "VI000";

	/** The version of this protocol, in the initialize result. */
	static final String PROTOCOL = "1";

	private static final Object LOCK = new Object();

	/** The build identity, computed once per process (see {@link #build()}). */
	private static String build;

	private final Toolchain toolchain;
	private final Preparation preparation;
	private final PrintStream log;
	private long sequence;
	private boolean stopped;

	public Server(Toolchain toolchain, PrintStream log) {
		this.toolchain = toolchain;
		this.preparation = new Preparation(toolchain);
		this.log = log;
	}

	/** Serves the requests of the input until its end or a shutdown request. */
	public void serve(InputStream in, OutputStream out) throws IOException {
		BufferedReader reader = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8));
		log("ready, vecdsl-cli " + VersionCommand.tool() + ", process " + ProcessHandle.current().pid());
		String line;
		while (!stopped && (line = reader.readLine()) != null) {
			String response = handle(line);
			if (response != null) {
				out.write((response + "\n").getBytes(StandardCharsets.UTF_8));
				out.flush();
			}
		}
		log(stopped ? "shutdown" : "end of input");
	}

	/** Whether a shutdown request was answered. */
	public boolean stopped() {
		return stopped;
	}

	/** The response line to one input line, or null for a notification or a blank line. */
	public String handle(String line) {
		if (line.isBlank()) {
			return null;
		}
		synchronized (LOCK) {
			long number = ++sequence;
			long start = System.nanoTime();
			Object request;
			try {
				request = Json.parse(line);
			} catch (RuntimeException e) {
				log("#" + number + " parse error: " + e.getMessage());
				return error(null, PARSE_ERROR, "Parse error: " + e.getMessage(), null);
			}
			if (!(request instanceof Map<?, ?> message)) {
				log("#" + number + " invalid request: not an object");
				return error(null, INVALID_REQUEST, "Invalid Request: a request is a JSON object (batches are not "
						+ "supported)", null);
			}
			boolean notification = !message.containsKey("id");
			Object id = message.get("id");
			if (!notification && id != null && !(id instanceof String) && !(id instanceof Number)) {
				log("#" + number + " invalid request: bad id");
				return error(null, INVALID_REQUEST, "Invalid Request: id must be a string, a number or null", null);
			}
			if (!"2.0".equals(message.get("jsonrpc")) || !(message.get("method") instanceof String method)) {
				log("#" + number + " invalid request: jsonrpc or method");
				return notification ? null
						: error(id, INVALID_REQUEST, "Invalid Request: jsonrpc must be \"2.0\" and method a string",
								null);
			}
			String label = "#" + number + " " + method + (notification ? " (notification)" : " id=" + Canonical.line(id));
			log(label + " begin");
			String response;
			String outcome;
			try {
				Object params = message.get("params");
				if (params != null && !(params instanceof Map)) {
					throw new Preparation.InvalidParams("params must be an object");
				}
				Map<?, ?> named = params == null ? Map.of() : (Map<?, ?>) params;
				Object result = switch (method) {
				case "initialize" -> initialize();
				case "prepare" -> preparation.prepare(named);
				case "coverage" -> coverage(named);
				case "shutdown" -> {
					stopped = true;
					yield null;
				}
				default -> throw new UnknownMethod(method);
				};
				response = result(id, result);
				outcome = "ok";
			} catch (UnknownMethod e) {
				response = error(id, METHOD_NOT_FOUND, "Method not found: " + method, null);
				outcome = "unknown method";
			} catch (Preparation.InvalidParams e) {
				response = error(id, INVALID_PARAMS, "Invalid params: " + e.getMessage(), null);
				outcome = "invalid params: " + e.getMessage();
			} catch (RuntimeException | LinkageError | StackOverflowError e) {
				Map<String, Object> data = new LinkedHashMap<>();
				data.put("code", TOOLCHAIN_FAILURE);
				data.put("exception", e.getClass().getName());
				String text = e instanceof Preparation.Failure ? e.getMessage() : method + " failed: " + e;
				response = error(id, SERVER_ERROR, "Toolchain failure: " + text, data);
				outcome = "toolchain failure: " + text;
			}
			log(label + " end " + (System.nanoTime() - start) / 1_000_000 + " ms " + outcome);
			return notification ? null : response;
		}
	}

	private static final class UnknownMethod extends Exception {

		private static final long serialVersionUID = 1L;

		UnknownMethod(String method) {
			super(method);
		}
	}

	/** The initialize result: versions, hosts, and the 14 targets with the SHA-256 of their coverage index. */
	Map<String, Object> initialize() {
		toolchain.injector();
		toolchain.coverage();
		Map<String, Object> result = new LinkedHashMap<>();
		result.put("protocol", PROTOCOL);
		result.put("toolchain", VersionCommand.tool());
		result.put("build", build());
		result.put("language", Manifest.LANGUAGE);
		Map<String, Object> ir = new LinkedHashMap<>();
		ir.put("writes", List.of(IrWriter.VERSION));
		ir.put("reads", IrWriter.READS);
		result.put("ir", ir);
		result.put("hosts", Preparation.HOSTS);
		List<Object> targets = new ArrayList<>();
		for (String vendor : VecDSLOutputConfigurationProvider.VENDORS) {
			Map<String, Object> target = new LinkedHashMap<>();
			target.put("id", vendor);
			target.put("coverageSha256", coverageSha256(vendor));
			targets.add(target);
		}
		result.put("targets", targets);
		result.put("methods", List.of("initialize", "prepare", "coverage", "shutdown"));
		return result;
	}

	/**
	 * The build identity of this toolchain: {@code sha256:} and the SHA-256 (lower-case hex) of the jar the process runs
	 * from. Two builds of the same version (a generator or runtime template changed, the version not) have different
	 * identities, so a module cache keyed on it never serves a module of another build. When the classes come from
	 * folders (an IDE, a test run), the hash is taken over every file of the CLI's and the runtime bundle's class
	 * locations, in path order, each as its relative path with {@code /}, a NUL, its length and its bytes.
	 */
	static synchronized String build() {
		if (build == null) {
			Set<Path> locations = new LinkedHashSet<>();
			for (Class<?> type : List.of(Server.class, CoverageIndex.class)) {
				CodeSource source = type.getProtectionDomain().getCodeSource();
				if (source == null || source.getLocation() == null) {
					throw new IllegalStateException("no code source for " + type.getName());
				}
				try {
					locations.add(Path.of(source.getLocation().toURI()));
				} catch (URISyntaxException e) {
					throw new IllegalStateException("code source of " + type.getName() + ": " + source.getLocation(), e);
				}
			}
			try {
				MessageDigest digest = MessageDigest.getInstance("SHA-256");
				if (locations.size() == 1 && Files.isRegularFile(locations.iterator().next())) {
					try (InputStream in = Files.newInputStream(locations.iterator().next())) {
						byte[] buffer = new byte[1 << 16];
						for (int n; (n = in.read(buffer)) > 0;) {
							digest.update(buffer, 0, n);
						}
					}
				} else {
					for (Path location : locations) {
						hashLocation(digest, location);
					}
				}
				build = "sha256:" + HexFormat.of().formatHex(digest.digest());
			} catch (IOException e) {
				throw new UncheckedIOException("cannot read the toolchain's classes to compute its build identity", e);
			} catch (NoSuchAlgorithmException e) {
				throw new IllegalStateException(e);
			}
		}
		return build;
	}

	private static void hashLocation(MessageDigest digest, Path location) throws IOException {
		if (Files.isRegularFile(location)) {
			update(digest, location.getFileName().toString(), Files.readAllBytes(location));
			return;
		}
		List<Path> files;
		try (Stream<Path> walk = Files.walk(location)) {
			files = walk.filter(Files::isRegularFile).sorted().toList();
		}
		for (Path file : files) {
			update(digest, location.relativize(file).toString().replace('\\', '/'), Files.readAllBytes(file));
		}
	}

	private static void update(MessageDigest digest, String name, byte[] bytes) {
		digest.update(name.getBytes(StandardCharsets.UTF_8));
		digest.update((byte) 0);
		digest.update(Long.toString(bytes.length).getBytes(StandardCharsets.UTF_8));
		digest.update((byte) 0);
		digest.update(bytes);
	}

	/** The SHA-256 of a vendor's coverage index file as the runtime bundle carries it. */
	static String coverageSha256(String vendor) {
		try (InputStream in = CoverageIndex.resource(vendor)) { // the overlay included
			if (in == null) {
				throw new IllegalStateException("no coverage index for " + vendor + " on the class path");
			}
			return Canonical.sha256(in.readAllBytes());
		} catch (IOException e) {
			throw new IllegalStateException("cannot read the coverage index of " + vendor, e);
		}
	}

	private Map<String, Object> coverage(Map<?, ?> params) throws Preparation.InvalidParams {
		if (!(params.get("target") instanceof String target)) {
			throw new Preparation.InvalidParams("target (a string) is required");
		}
		if (!VecDSLOutputConfigurationProvider.VENDORS.contains(target)) {
			throw new Preparation.InvalidParams("unknown target '" + target + "'; targets: "
					+ String.join(", ", VecDSLOutputConfigurationProvider.VENDORS));
		}
		Map<String, Object> result = new LinkedHashMap<>();
		result.put("target", target);
		result.put("coverageSha256", coverageSha256(target));
		result.put("rows", CoverageCommand.rows(toolchain.coverage(), target));
		return result;
	}

	private static String result(Object id, Object result) {
		Map<String, Object> response = new LinkedHashMap<>();
		response.put("jsonrpc", "2.0");
		response.put("id", id);
		response.put("result", result);
		return Canonical.line(response);
	}

	private static String error(Object id, int code, String message, Map<String, Object> data) {
		Map<String, Object> error = new LinkedHashMap<>();
		error.put("code", code);
		error.put("message", message);
		if (data != null) {
			error.put("data", data);
		}
		Map<String, Object> response = new LinkedHashMap<>();
		response.put("jsonrpc", "2.0");
		response.put("id", id);
		response.put("error", error);
		return Canonical.line(response);
	}

	private void log(String text) {
		log.println("vecdsl serve: " + Instant.now() + " " + text);
		log.flush();
	}
}
