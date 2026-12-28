/*
 * vecdsl-driver-pinecone for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.pinecone;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.net.ConnectException;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.http.HttpTimeoutException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import com.sun.net.httpserver.HttpServer;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.ExecutionResult;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.Registry;
import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.core.Json;
import org.ftn.vecdsl.vdbc.driver.pinecone.runtime.PineconeRuntime;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

/**
 * The unit tests of the Java Pinecone driver, a main-class runner (no test framework: the build is javac alone), in
 * the style of the other Java drivers' tests. One line per case and a summary; exit status 1 when a case failed. The
 * connection cases run against a small control plane in the test JVM (com.sun.net.httpserver: GET /indexes with the
 * key, the API version header, a refusal and a stall). The program case runs pinecone_demo through the core against the
 * Python driver's stateful stub of API 2026-07 (vdbc-python/drivers/pinecone/tests/pinecone_stub.py, started with
 * VECDSL_TCK_PYTHON, else python3, else python; skipped without a Python). The project case reads the control plane
 * from VECDSL_TEST_PINECONE_URL (https://api.pinecone.io; the key in VECDSL_PINECONE_API_KEY) and is skipped without
 * it: it lists the project's indexes only (no index is created, no unit is spent).
 */
public final class PineconeDriverTests {

	private int passed;
	private int failed;
	private int skipped;
	private final Path root = Path.of("").toAbsolutePath();
	private final Registry registry = Registry.get();
	private final PineconeDriver driver = new PineconeDriver();
	private final String project = System.getenv("VECDSL_TEST_PINECONE_URL");

	interface Body {
		void run() throws Exception;
	}

	private void check(String name, Body body) {
		try {
			body.run();
			passed++;
			System.out.println("ok   " + name);
		} catch (Throwable e) {
			failed++;
			System.out.println("FAIL " + name + ": " + e);
			e.printStackTrace(System.out);
		}
	}

	private void skip(String name, String why) {
		skipped++;
		System.out.println("skip " + name + ": " + why);
	}

	static void require(boolean condition, String message) {
		if (!condition) {
			throw new AssertionError(message);
		}
	}

	static VdbcException raises(String code, Body body) throws Exception {
		try {
			body.run();
		} catch (VdbcException e) {
			require(code.equals(e.getCode()), "raised " + e.getCode() + " (" + e.getMessage() + "), expected " + code);
			return e;
		}
		throw new AssertionError("nothing raised, expected " + code);
	}

	static Map<String, String> key(String value) {
		return Map.of(PineconeDriver.DEFAULT_API_KEY_ENV, value);
	}

	/** A control plane in the test JVM: GET /indexes answers 200 for the key "good", 401 otherwise; /slow stalls. */
	static final class ControlPlane implements AutoCloseable {
		final HttpServer server;
		final List<String> seen = new CopyOnWriteArrayList<>();
		volatile long stallMs;

		ControlPlane() throws IOException {
			server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
			server.createContext("/", exchange -> {
				String keyHeader = exchange.getRequestHeaders().getFirst("Api-Key");
				String version = exchange.getRequestHeaders().getFirst("X-Pinecone-Api-Version");
				seen.add(exchange.getRequestMethod() + " " + exchange.getRequestURI().getPath() + " " + version);
				try {
					if (stallMs > 0) {
						Thread.sleep(stallMs);
					}
				} catch (InterruptedException e) {
					Thread.currentThread().interrupt();
				}
				byte[] body;
				int status;
				if (!"good".equals(keyHeader)) {
					status = 401;
					body = "{\"error\":{\"code\":\"UNAUTHENTICATED\",\"message\":\"Invalid API Key\"},\"status\":401}"
							.getBytes(StandardCharsets.UTF_8);
				} else {
					status = 200;
					body = "{\"indexes\":[]}".getBytes(StandardCharsets.UTF_8);
				}
				exchange.getResponseHeaders().add("Content-Type", "application/json");
				try {
					exchange.sendResponseHeaders(status, body.length);
					exchange.getResponseBody().write(body);
				} catch (IOException e) {
					// the client gave up (the stall case)
				}
				exchange.close();
			});
			server.setExecutor(java.util.concurrent.Executors.newCachedThreadPool(r -> {
				Thread t = new Thread(r, "fake-pinecone");
				t.setDaemon(true);
				return t;
			}));
			server.start();
		}

		String url() {
			return "vecdsl:pinecone:http://127.0.0.1:" + server.getAddress().getPort();
		}

		@Override
		public void close() {
			server.stop(0);
		}
	}

	/** pinecone_stub.py on a free port, run by the first Python found; null when no Python starts it. */
	static Process stub(int port) {
		String stub = Path.of("vdbc-python/drivers/pinecone/tests/pinecone_stub.py").toAbsolutePath().toString();
		List<String> pythons = new ArrayList<>();
		String configured = System.getenv("VECDSL_TCK_PYTHON");
		if (configured != null && !configured.isBlank()) {
			pythons.add(configured.strip());
		}
		pythons.addAll(List.of("python3", "python"));
		for (String python : pythons) {
			try {
				ProcessBuilder builder = new ProcessBuilder(python, stub, String.valueOf(port));
				builder.environment().put("STUB_FILTER_LAG", "0");
				builder.redirectErrorStream(true);
				Process process = builder.start();
				long deadline = System.currentTimeMillis() + 15000;
				while (System.currentTimeMillis() < deadline) {
					try (java.net.Socket s = new java.net.Socket("127.0.0.1", port)) {
						require(s.isConnected(), "connected");
						return process;
					} catch (IOException e) {
						if (!process.isAlive()) {
							break;
						}
						Thread.sleep(100);
					}
				}
				process.destroy();
			} catch (IOException e) {
				// the next interpreter
			} catch (InterruptedException e) {
				Thread.currentThread().interrupt();
				return null;
			}
		}
		return null;
	}

	static int freePort() throws IOException {
		try (ServerSocket socket = new ServerSocket(0)) {
			return socket.getLocalPort();
		}
	}

	static RuntimeException pineconeException(int status, String body) throws Exception {
		var make = PineconeRuntime.PineconeException.class.getDeclaredConstructor(int.class, String.class);
		make.setAccessible(true);
		return make.newInstance(status, "POST https://idx.svc.pinecone.io/vectors/upsert returned " + status + ": " + body);
	}

	@SuppressWarnings("unchecked")
	void run() throws Exception {
		check("descriptor and features: VDBC 0.1, no vendor SDK (java.net.http), no cancel, a core timeout", () -> {
			var d = driver.descriptor();
			require(d.vendor().equals("pinecone") && d.driverVersion().equals("0.1.0") && d.vdbcVersion().equals("0.1")
					&& d.vecdslRange().equals(">=1.0,<2.0") && d.conformance() == Driver.Conformance.EXECUTE, "descriptor " + d);
			require(d.sdk().packageName().equals("java.net.http") && d.sdk().installed() != null, "sdk " + d.sdk());
			Capabilities.DriverFeatures f = driver.features();
			require(!f.cancel() && f.timeout() == Capabilities.TimeoutEnforcement.CORE && !f.nativeScore() && !f.streaming()
					&& f.transactions() == Capabilities.Transactions.NONE && f.async() == Capabilities.AsyncStyle.NONE
					&& !f.windowedTotals() && f.sessionSettings().isEmpty(), "features " + f);
			require(registry.drivers().stream().anyMatch(x -> x.vendor().equals("pinecone")), "ServiceLoader finds the driver");
		});
		check("the shipped runtime is the generator's (package line aside); the generated pom.xml pins Gson only", () -> {
			String template = Files.readString(root.resolve(
					"org.ftn.vecDSL/src/org/ftn/vecDSL/generator/pinecone/java/PineconeRuntime.java.template"),
					StandardCharsets.UTF_8);
			String properties = Files.readString(root.resolve(
					"org.ftn.vecDSL/src/org/ftn/vecDSL/generator/pinecone/pinecone.properties"), StandardCharsets.UTF_8);
			Map<String, String> values = new java.util.HashMap<>();
			Matcher line = Pattern.compile("(?m)^([\\w.]+)\\s*=\\s*(.*?)\\s*$").matcher(properties);
			while (line.find()) {
				values.put(line.group(1), line.group(2));
			}
			values.put("java.package", "org.ftn.vecdsl.vdbc.driver.pinecone.runtime");
			String rendered = Pattern.compile("\\{\\{([\\w.]+)\\}\\}").matcher(template)
					.replaceAll(m -> Matcher.quoteReplacement(values.get(m.group(1))));
			String shipped;
			try (var in = PineconeDriver.class.getClassLoader().getResourceAsStream("META-INF/vecdsl/runtime/PineconeRuntime.java")) {
				require(in != null, "the jar carries META-INF/vecdsl/runtime/PineconeRuntime.java");
				shipped = new String(in.readAllBytes(), StandardCharsets.UTF_8);
			}
			require(shipped.equals(rendered), "the shipped runtime differs from the rendered template");
			String pom = Files.readString(root.resolve("org.ftn.vecDSL/src/org/ftn/vecDSL/generator/pinecone/java/pom.xml"),
					StandardCharsets.UTF_8);
			Matcher artifact = Pattern.compile("<artifactId>([^<]+)</artifactId>").matcher(
					pom.substring(pom.indexOf("<dependencies>"), pom.indexOf("</dependencies>")));
			List<String> found = new ArrayList<>();
			while (artifact.find()) {
				found.add(artifact.group(1));
			}
			require(found.equals(List.of("gson")) && "2.13.2".equals(values.get("gson.version")), "dependencies " + found);
			require("API 2026-07".equals(driver.serverVersion(null)), "server version " + driver.serverVersion(null));
		});
		check("URLs: https, and http to the loopback only; VN000 for user information, a path, a query, plain http to "
				+ "another host, an unknown option, no key; VN002 for a secret option", () -> {
			require(driver.accepts("vecdsl:pinecone:https://api.pinecone.io") && driver.accepts("vecdsl:pinecone:http://127.0.0.1:5080")
					&& !driver.accepts("vecdsl:pinecone:api.pinecone.io") && !driver.accepts("vecdsl:pinecone:https://")
					&& !driver.accepts("vecdsl:vespa:http://localhost:8080"), "accepts");
			raises("VN000", () -> registry.connect("vecdsl:pinecone:https://user@api.pinecone.io", Map.of(), key("good")::get));
			raises("VN000", () -> registry.connect("vecdsl:pinecone:https://api.pinecone.io/v1", Map.of(), key("good")::get));
			raises("VN000", () -> registry.connect("vecdsl:pinecone:https://api.pinecone.io?x=1", Map.of(), key("good")::get));
			raises("VN000", () -> registry.connect("vecdsl:pinecone:http://api.pinecone.io", Map.of(), key("good")::get));
			raises("VN000", () -> registry.connect("vecdsl:pinecone:https://api.pinecone.io", Map.of("indexHost",
					"http://idx.example.com"), key("good")::get));
			raises("VN000", () -> registry.connect("vecdsl:pinecone:https://api.pinecone.io", Map.of("unknownOption", 1),
					key("good")::get));
			raises("VN000", () -> registry.connect("vecdsl:pinecone:https://api.pinecone.io", Map.of("timeoutSeconds", -1),
					key("good")::get));
			raises("VN002", () -> registry.connect("vecdsl:pinecone:https://api.pinecone.io", Map.of("apiKey", "secret"),
					key("good")::get));
			VdbcException none = raises("VN000", () -> registry.connect("vecdsl:pinecone:https://api.pinecone.io", Map.of(),
					name -> null));
			require(none.getMessage().contains("VECDSL_PINECONE_API_KEY"), "names the variable: " + none.getMessage());
			require(PineconeDriver.loopback("127.0.0.1") && PineconeDriver.loopback("localhost") && PineconeDriver.loopback("[::1]")
					&& !PineconeDriver.loopback("10.0.0.1") && !PineconeDriver.loopback("api.pinecone.io"), "loopback");
		});
		check("connect lists the project's indexes once (the key in Api-Key, API 2026-07): a wrong key is VN000 (HTTP 401 "
				+ "UNAUTHENTICATED), a closed port VN000, a stall past timeoutSeconds VT001 (after the runtime's retries); isValid; close",
				() -> {
			try (ControlPlane plane = new ControlPlane()) {
				Connection c = registry.connect(plane.url(), Map.of("apiKeyEnv", "OTHER_KEY"), Map.of("OTHER_KEY", "good")::get);
				require(plane.seen.equals(List.of("GET /indexes 2026-07")), "one listing at connect: " + plane.seen);
				require(c.isValid(2000), "valid");
				c.close();
				require(!c.isValid(2000), "not valid after close");
				VdbcException wrong = raises("VN000", () -> registry.connect(plane.url(), Map.of(), key("bad")::get));
				require(wrong.isTransient() && wrong.getMessage().contains("HTTP 401 UNAUTHENTICATED"), "wrong key: "
						+ wrong.getMessage());
				plane.stallMs = 3000;
				long started = System.nanoTime();
				VdbcException stalled = raises("VT001", () -> registry.connect(plane.url(), Map.of("timeoutSeconds", 0.5),
						key("good")::get));
				long elapsed = (System.nanoTime() - started) / 1_000_000;
				// four attempts of 0.5 s with the runtime's backoff of 0.5, 1 and 2 s between them
				require(stalled.isTransient() && elapsed < 9000, "a connect timeout after " + elapsed + " ms");
			}
			int closed = freePort();
			raises("VN000", () -> registry.connect("vecdsl:pinecone:http://127.0.0.1:" + closed, Map.of(), key("good")::get));
		});
		check("translate keeps the status, the error body's code and the message: VN000, VE003, VE002, VT000, VE001, VE000; "
				+ "transport failures; the runtime's waits are VT000 vecdsl.visibility", () -> {
			Map<Integer, String> expected = new java.util.LinkedHashMap<>();
			expected.put(401, "VN000");
			expected.put(403, "VN000");
			expected.put(404, "VE003");
			expected.put(409, "VE002");
			expected.put(408, "VT000");
			expected.put(429, "VE001");
			expected.put(500, "VE001");
			expected.put(503, "VE001");
			expected.put(400, "VE000");
			for (Map.Entry<Integer, String> e : expected.entrySet()) {
				RuntimeException error = pineconeException(e.getKey(), "{\"error\":{\"code\":\"SOME_CODE\",\"message\":\"m\"}}");
				VendorFailure f = driver.translate(new IllegalStateException("wrapped", error));
				require(f.code().equals(e.getValue()) && f.vendorCode().equals("HTTP " + e.getKey() + " SOME_CODE")
						&& f.vendorMessage().equals("wrapped"), e.getKey() + ": " + f);
			}
			require(driver.translate(new UncheckedIOException(new HttpTimeoutException("request timed out"))).code()
					.equals("VT000"), "HttpTimeoutException");
			require(driver.translate(new UncheckedIOException(new ConnectException("Connection refused"))).code()
					.equals("VN000"), "ConnectException");
			for (String wait : List.of("index products is not ready after 300.0 s", "index products still exists after 300.0 s",
					"products did not reach log position 42", "filtered reads of products do not see the last write yet")) {
				VendorFailure f = driver.translate(new IllegalStateException(wait));
				require(f.code().equals("VT000") && f.transientFailure() && f.vendorCode().equals("vecdsl.visibility"),
						wait + ": " + f);
			}
			require(driver.translate(new IllegalArgumentException("2 records already exist in products")).code()
					.equals("VE002"), "already exist");
			require(driver.translate(new IllegalArgumentException("index products does not exist")).code().equals("VE003"),
					"does not exist");
			require(driver.translate(new IllegalArgumentException("the statement selects no records")).code()
					.equals("VE000"), "other");
		});
		check("hits: id and score out of each search hit, the key field out of scroll and get rows; groups, counts", () -> {
			StatementPlan.CollectionInfo items = new StatementPlan.CollectionInfo("items", "sku", "int",
					Map.of("v", Map.of("metric", "cosine")));
			Map<String, Object> search = Map.of("$type", "VectorSearch", "collection", "items", "$norm", Map.of("score", true),
					"withVectors", true);
			RawResult.Hits hits = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, search, Map.of("items", items),
					List.of(Map.of("id", "7", "score", 0.5, "title", "a", "sku", 7, "v", List.of(1.0, 0.0))), false);
			require(hits.hits().get(0).key().equals("7") && hits.hits().get(0).score() == 0.5
					&& hits.hits().get(0).fields().equals(Map.of("title", "a", "sku", 7))
					&& hits.hits().get(0).vectors().containsKey("v"), "search hits " + hits);
			Map<String, Object> scroll = Map.of("$type", "Scroll", "collection", "items");
			RawResult.Hits rows = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, scroll, Map.of("items", items),
					List.of(Map.of("sku", 3, "title", "b")), false);
			require(rows.hits().get(0).key().equals(3) && rows.hits().get(0).fields().equals(Map.of("title", "b")),
					"scroll rows " + rows);
			RawResult.Hits rated = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, scroll, Map.of("items", items),
					List.of(Map.of("sku", 3, "score", 4, "id", "x")), false);
			require(rated.hits().get(0).key().equals(3) && rated.hits().get(0).score() == null
					&& rated.hits().get(0).fields().equals(Map.of("score", 4, "id", "x")), "a record may have fields of these names " + rated);
			RawResult g = Raw.adapt(StatementResult.Kind.ROWS, search, Map.of("items", items),
					List.of(Map.of("group", "books", "hits", List.of(Map.of("id", "1", "score", 1.0)))), false);
			require(g instanceof RawResult.Groups, "groups " + g);
			RawResult c = Raw.adapt(StatementResult.Kind.COUNT, Map.of("$type", "Insert"), Map.of(),
					Map.of("insert_count", 4L), false);
			require(c instanceof RawResult.Counts counts && counts.counts().get("insert_count") == 4L, "counts " + c);
		});
		check("wrap: the runtime's own Client (unwrap is it, close() leaves it usable); VN004 for another client; VN000 for "
				+ "options", () -> {
			try (ControlPlane plane = new ControlPlane()) {
				PineconeRuntime.Client client = PineconeRuntime.connect(Map.of("uri", plane.url().substring(
						"vecdsl:pinecone:".length()), "api_key", "good", "timeout", 5.0));
				try (Connection w = registry.wrap(client, "pinecone", Map.of(), System::getenv)) {
					require(w.unwrap(Object.class) == client && w.isValid(2000), "unwrap and valid");
				}
				try (Connection again = registry.wrap(client, "pinecone", Map.of(), System::getenv)) {
					require(again.isValid(2000), "the application's client is still usable after close()");
				}
				raises("VN004", () -> registry.wrap(new Object(), "pinecone", Map.of(), System::getenv));
				raises("VN000", () -> registry.wrap(client, "pinecone", Map.of("timeoutSeconds", 1), System::getenv));
			}
		});
		int port = freePort();
		Process stub = stub(port);
		if (stub == null) {
			skip("pinecone_demo through the core against the stateful stub of API 2026-07", "needs a Python for "
					+ "vdbc-python/drivers/pinecone/tests/pinecone_stub.py (VECDSL_TCK_PYTHON, python3, python)");
		} else {
			try {
				check("pinecone_demo through the core against the stateful stub of API 2026-07 (pinecone_stub.py): every "
						+ "statement runs with the recorded kind, the writes wait until reads see them (D26), counts agree",
						() -> {
					Map<String, Object> recorded = Json.parseObject(Files.readString(root.resolve(
							"vdbc-tck/expected/pinecone_demo/pinecone/results.json"), StandardCharsets.UTF_8));
					try (Connection c = registry.connect("vecdsl:pinecone:http://127.0.0.1:" + port, Map.of(),
							key("stub-key")::get)) {
						PreparedStatement p = c.prepare(Files.readString(root.resolve(
								"spec/conformance/pinecone_demo/program.vecDSL"), StandardCharsets.UTF_8));
						for (Diagnostic d : p.diagnostics()) {
							require(!"VI000".equals(d.code()), "prepare: " + d.message());
						}
						ExecutionResult r = p.execute();
						for (Object s : (List<Object>) recorded.get("statements")) {
							Map<String, Object> st = (Map<String, Object>) s;
							String label = String.valueOf(st.get("label"));
							StatementResult got = r.get(label);
							require(got.kind().name().equals(st.get("kind")), label + ": kind " + got.kind());
							if ("VALUE".equals(st.get("kind")) || "COUNT".equals(st.get("kind"))) {
								String want = String.valueOf("VALUE".equals(st.get("kind")) ? st.get("value") : st.get("counts"));
								String have = String.valueOf("VALUE".equals(st.get("kind")) ? got.value() : got.counts());
								require(want.equals(have), label + ": " + have + " vs recorded " + want);
							}
						}
						p.execute("dropOld");
					}
				});
			} finally {
				stub.destroy();
				stub.waitFor();
			}
		}
		String mock = System.getenv("VECDSL_TEST_PINECONE_MOCK");
		if (mock == null || mock.isEmpty() || !"0".equals(System.getenv("VECDSL_PINECONE_WAIT_SECONDS"))
				|| !"0".equals(System.getenv("VECDSL_PINECONE_INDEX_TIMEOUT"))) {
			skip("request shapes of pinecone_demo against the API mock of 2026-07", "needs the Prism API mock started with "
					+ "--errors (VECDSL_TEST_PINECONE_MOCK=<control URL>,<data URL>) and the waits off "
					+ "(VECDSL_PINECONE_WAIT_SECONDS=0, VECDSL_PINECONE_INDEX_TIMEOUT=0)");
		} else {
			check("request shapes of pinecone_demo against the API mock of 2026-07 (Prism validates each request against "
					+ "the OpenAPI specification and answers an invalid one with 422): none is rejected", () -> {
				String[] planes = mock.split(",");
				List<String> rejected = new ArrayList<>();
				List<String> ran = new ArrayList<>();
				try (Connection c = registry.connect("vecdsl:pinecone:" + planes[0], Map.of("indexHost", planes[1]),
						key("mock-key")::get)) {
					// the index as the generated createProducts creates it (the mock's describe answers its example index,
					// so the program's own statement would find it and skip the request)
					PineconeRuntime.Client client = (PineconeRuntime.Client) c.unwrap(Object.class);
					try {
						PineconeRuntime.createCollection(client, Map.of("name", "products", "fields", Map.of("embedding",
								Map.of("type", "dense_vector", "dimension", 4, "metric", "cosine"), "title", Map.of("type",
										"string", "full_text_search", Map.of("language", "en"))), "deployment", Map.of(
												"cloud", "aws", "region", "us-east-1")));
						ran.add("createProducts");
					} catch (RuntimeException e) {
						if (driver.translate(e).vendorCode().startsWith("HTTP 422")) {
							rejected.add("createProducts: " + e.getMessage());
						} else {
							ran.add("createProducts (after the request: " + driver.translate(e).code() + ")");
						}
					}
					PreparedStatement p = c.prepare(Files.readString(root.resolve(
							"spec/conformance/pinecone_demo/program.vecDSL"), StandardCharsets.UTF_8));
					for (var statement : p.statements()) {
						if (statement.label().equals("connectCloud") || statement.label().equals("createProducts")) {
							continue;
						}
						try {
							p.execute(statement.index());
							ran.add(statement.label());
						} catch (VdbcException e) {
							VendorFailure f = driver.translate(e.getCause() != null ? e.getCause() : e);
							if (f.vendorCode().startsWith("HTTP 422")) {
								rejected.add(statement.label() + ": " + e.getMessage());
							} else {
								ran.add(statement.label() + " (after the request: " + e.getCode() + ")");
							}
						}
					}
				}
				System.out.println("     mock: ran " + ran);
				require(rejected.isEmpty(), "rejected by the mock: " + rejected);
				require(ran.size() >= 10, "statements that reached the mock: " + ran);
			});
		}
		if (project == null || project.isEmpty()) {
			skip("the project's control plane: connect, isValid, the listing", "needs a Pinecone project "
					+ "(VECDSL_TEST_PINECONE_URL, the key in VECDSL_PINECONE_API_KEY)");
		} else {
			check("the project's control plane: connect, isValid, the listing (no index created, no unit spent)", () -> {
				try (Connection c = registry.connect("vecdsl:pinecone:" + project)) {
					require(c.isValid(10000), "valid");
				}
			});
		}
		check("The field limit helper counts max_size in UTF-8 bytes and max-length in characters, with a multi-byte value at the "
				+ "boundary; the messages of the Qdrant runtime", () -> {
			java.util.function.BiFunction<Map<String, Object>, String, String> outcome = (limits, value) -> {
				try {
					PineconeRuntime.checkLimits(null, Map.of("limits", limits, "record", Map.of("body", value)));
					return null;
				} catch (IllegalArgumentException e) {
					return e.getMessage();
				}
			};
			Map<String, Map<String, Object>> limits = Map.of("size", Map.of("body", Map.of("max_size", 4L)),
					"length", Map.of("body", Map.of("max_length", 3L)));
			// "\u00e9\u00e9" is 2 characters in 4 bytes: within max_size 4; "\u00e9\u00e9\u00e9" is 3 characters in 6 bytes: refused
			String[][] cases = {
					{"size", "\u00e9\u00e9", null},
					{"size", "\u00e9\u00e9\u00e9", "body is larger than 4 bytes"},
					{"size", "abc\u00e9", "body is larger than 4 bytes"},
					{"size", "abcd", null},
					{"length", "\u00e9\u00e9\u00e9", null},
					{"length", "\u00e9\u00e9\u00e9\u00e9", "body is longer than 3 characters"},
			};
			for (String[] probe : cases) {
				String message = outcome.apply(limits.get(probe[0]), probe[1]);
				if (!java.util.Objects.equals(probe[2], message)) {
					throw new AssertionError(probe[0] + " " + probe[1] + ": expected " + probe[2] + ", got " + message);
				}
			}
		});
		check("a whole number that Pinecone would round is refused", () -> {
			java.lang.reflect.Method exact = org.ftn.vecdsl.vdbc.driver.pinecone.runtime.PineconeRuntime.class.getDeclaredMethod("exact", Object.class);
			exact.setAccessible(true);
			Map<String, Object> body = Map.of("documents", List.of(Map.of("n", 9007199254740991L, "m", 1L << 60)));
			require(exact.invoke(null, body) == body, "2^53 - 1");
			try {
				exact.invoke(null, Map.of("filter", Map.of("$and", List.of(Map.of("n", -9007199254740993L)))));
			} catch (java.lang.reflect.InvocationTargetException e) {
				require(e.getCause().getMessage().startsWith("the whole number -9007199254740993: "), String.valueOf(e.getCause()));
				return;
			}
			throw new AssertionError("accepted");
		});
		System.out.println("unit tests (java driver pinecone): " + passed + " passed, " + failed + " failed, " + skipped
				+ " skipped");
	}

	public static void main(String[] args) throws Exception {
		PineconeDriverTests tests = new PineconeDriverTests();
		tests.run();
		System.exit(tests.failed == 0 ? 0 : 1);
	}
}
