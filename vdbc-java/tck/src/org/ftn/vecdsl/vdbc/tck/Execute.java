/*
 * The Java host adapter of the VDBC TCK, its Execute half. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.tck;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.nio.file.DirectoryStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.ExecutionResult;
import org.ftn.vecdsl.vdbc.Hit;
import org.ftn.vecdsl.vdbc.Listener;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.ResultSet;
import org.ftn.vecdsl.vdbc.StatementInfo;
import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.core.CoreRegistry;
import org.ftn.vecdsl.vdbc.core.Errors;
import org.ftn.vecdsl.vdbc.core.Json;
import org.ftn.vecdsl.vdbc.spi.Descriptor;
import org.ftn.vecdsl.vdbc.spi.ExecutionContext;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.Session;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorDriver;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

/**
 * The Execute half of the Java adapter (vdbc-tck/ADAPTER.md), the counterpart of the Execute part of
 * vdbc-tck/tools/python_adapter.py for the Java drivers of vdbc-java/drivers (DuckDB, LanceDB, and the server
 * targets). The runner is unchanged.
 *
 * <ul>
 * <li>Results cases (T-RS-1, T-EXEC-1) and Execute cases with kit data are performed with the steps of
 * {@link Adapter#perform}, which now expands {@code {tmp}} and {@code {connection}}.</li>
 * <li>A JVM cannot change its working directory, and the generated runtimes resolve relative file paths
 * ({@code file://../books.jsonl}) against it. A case with a {@code fixture} step, and the self checks whose program
 * reads {@code ../big.jsonl}, therefore run in a child JVM started in the case's folder, with this JVM's flags and
 * class path; the child answers with the same JSON.</li>
 * <li>The kit's programs (tcklib/execute.py: PROGRAMS, TRICKY, LITERAL and the per-target choices) are read once
 * from the runner's own module with Python, so they have one source.</li>
 * <li>Self checks without kit data are judged here, as the Python adapter judges them.</li>
 * <li>Server targets: a connection URL that names a server (Servers.isServer) is used as it is by every
 * connection of a check, with the kit's server options (Servers.options), and the server is reset between cases
 * through tcklib/servers.py (Adapter.answer).</li>
 * </ul>
 */
final class Execute {

	private Execute() {
	}

	static final List<String> RESULT_CHECKS = List.of("T-RS-1", "T-EXEC-1");
	static final List<String> EXECUTE_SELF = List.of("T-LVL-1", "T-VER-2", "T-VER-3", "T-REG-2", "T-REG-3", "T-CONN-1",
			"T-CONN-2", "T-CONN-3", "T-CONN-4", "T-CONN-5", "T-BIND-6", "T-EXEC-2", "T-EXEC-3", "T-EXEC-4", "T-EXEC-5",
			"T-EXEC-6", "T-RS-3", "T-RS-4", "T-RS-5", "T-CAP-4", "T-ERR-1", "T-SEC-2", "T-SEC-3", "T-SPI-1", "T-SPI-2",
			"T-SPI-3", "T-EXEC-8", "T-CONN-6", // Deadlines.java
			"T-EXEC-7", "T-INS-5", // (T-EXEC-7 by the kit's steps, T-INS-5 checkIns5)
			"T-SEM-1"); // The steps of tck_null_rule, judged by tcklib
	static final List<String> REFUSALS = List.of("VC001", "VC002", "VC003", "VC006");
	/** Checks no adapter implements yet (none merged T-EXEC-7 and T-INS-5). */
	static final Map<String, String> NOT_YET = Map.of();
	/** The old SDK of T-VER-2 per vendor: Maven coordinates, looked up in VECDSL_TCK_OLD_SDK (a folder) or ~/.m2. */
	static final Map<String, String> OLD_SDK = Map.of("duckdb", "org.duckdb:duckdb_jdbc:1.4.1.0", "lancedb",
			"org.lance:lance-core:13.0.0", "qdrant", "io.qdrant:client:1.19.0", "pgvector", "org.postgresql:postgresql:42.7.13");
	/** The file name prefix of each vendor's pinned SDK jar, replaced by the old one in T-VER-2's child JVM. */
	static final Map<String, String> PINNED_JAR = Map.of("duckdb", "duckdb_jdbc-", "lancedb", "lance-core-", "qdrant",
			"client-", "pgvector", "postgresql-");
	/** Self checks whose program reads ../big.jsonl, run in a child JVM in the case's folder. */
	static final List<String> IN_FOLDER = List.of("T-EXEC-4", "T-EXEC-6", "T-CAP-4", "T-EXEC-8");

	static volatile boolean child;

	static String vendorOf(String url) {
		if (url.startsWith("vecdsl:") && url.chars().filter(c -> c == ':').count() >= 2) {
			return url.split(":", 3)[1];
		}
		return "";
	}

	static boolean hasDriver(String vendor) {
		for (Driver d : Adapter.Reg.R.drivers()) {
			if (d.vendor().equals(vendor)) {
				return true;
			}
		}
		return false;
	}

	static Driver driver(String vendor) {
		return Adapter.Reg.R.driver(vendor);
	}

	// ------------------------------------------------------------------------------------------------ the kit data

	/** tcklib/execute.py, read once through Python (one source for the kit's programs). */
	static final class Kit {
		static Map<String, Object> data;

		static synchronized Map<String, Object> data() {
			if (data != null) {
				return data;
			}
			String script = "import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom tcklib import execute as e\n"
					+ "targets = ['duckdb', 'lancedb', 'qdrant', 'pgvector']\n"
					+ "targets.append('vespa')\n"
					+ "targets.append('mongodb')\n"
					+ "targets += ['pinecone', 'oracledb']\n"
					+ "targets.append('redis')\n"
					+ "targets.append('opensearch')\n"
					+ "targets += ['chroma', 'weaviate']\n"
					+ "targets.append('elasticsearch')\n"
					+ "targets.append('milvus')\n"
					+ "print(json.dumps({'programs': e.PROGRAMS, 'tricky': e.TRICKY, 'literal': e.LITERAL,"
					+ " 'exec': {t: e.exec_program(t) for t in targets}, 'readonly': {t: e.readonly_program(t) for t in targets},"
					+ " 'order': {t: e.order_program(t) for t in targets}}))\n";
			List<String> tried = new ArrayList<>();
			for (String python : pythons()) {
				try {
					Process p = new ProcessBuilder(python, "-I", "-c", script, Adapter.ROOT.resolve("vdbc-tck").toString())
							.redirectError(ProcessBuilder.Redirect.DISCARD).start();
					String out = new String(p.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
					if (p.waitFor() == 0) {
						List<String> lines = out.lines().filter(l -> l.startsWith("{")).toList();
						data = Json.parseObject(lines.get(lines.size() - 1));
						return data;
					}
					tried.add(python + " (status " + p.exitValue() + ")");
				} catch (IOException | RuntimeException e) {
					tried.add(python + " (" + e.getMessage() + ")");
				} catch (InterruptedException e) {
					Thread.currentThread().interrupt();
					break;
				}
			}
			throw new IllegalStateException("tcklib/execute.py cannot be read: no Python interpreter answered " + tried
					+ " (set VECDSL_TCK_PYTHON)");
		}

		static List<String> pythons() {
			List<String> out = new ArrayList<>();
			String env = System.getenv("VECDSL_TCK_PYTHON");
			if (env != null && !env.isEmpty()) {
				out.add(env);
			}
			out.add("python3");
			out.add("python");
			return out;
		}

		@SuppressWarnings("unchecked")
		static String program(String name) {
			return String.valueOf(((Map<String, Object>) data().get("programs")).get(name));
		}

		@SuppressWarnings("unchecked")
		static String choice(String which, String target) {
			return String.valueOf(((Map<String, Object>) data().get(which)).get(target));
		}

		static String tricky() {
			return String.valueOf(data().get("tricky"));
		}

		static String literal() {
			return String.valueOf(data().get("literal"));
		}
	}

	static String sampleText(String name, String target) throws IOException {
		String text = Adapter.text(name);
		return Adapter.withTargets(text, target.equals("duckdb") ? null : target);
	}

	/** A demo sample with no refused statement on the target (the results cases use the same). */
	static String runnableSample(String target) {
		return target.equals("lancedb") ? "vespa_demo" : target + "_demo";
	}

	// ------------------------------------------------------------------------------------------------ fresh instances

	/**
	 * A fresh instance of the kind the URL names: {@code :memory:} stays; a file or folder moves to a fresh temporary
	 * folder under the same base name. The folder is removed at close.
	 */
	static final class Fresh implements AutoCloseable {
		final String url;
		final Path folder;

		Fresh(String url) throws IOException {
			this.url = url;
			this.folder = Files.createTempDirectory("vdbc-tck-exec-");
		}

		String instance() {
			return instance("db");
		}

		String instance(String name) {
			String vendor = vendorOf(url);
			String part = url.split(":", 3)[2];
			String base = folder.toString().replace('\\', '/');
			if (part.equals(":memory:") || Servers.isServer(url)) {
				return url; // a fresh in-memory instance per connection, or the run's server (reset after the case)
			}
			if (part.contains("{tmp}")) {
				try {
					Files.createDirectories(folder.resolve(name));
				} catch (IOException e) {
					throw new java.io.UncheckedIOException(e);
				}
				return "vecdsl:" + vendor + ":" + part.replace("{tmp}", base + "/" + name);
			}
			String leaf = Path.of(part).getFileName() == null ? "db" : Path.of(part).getFileName().toString();
			return "vecdsl:" + vendor + ":" + base + "/" + name + "-" + leaf;
		}

		Connection connect() {
			return connect("db", null);
		}

		Connection connect(String name, Function<String, String> env) {
			return Adapter.Reg.R.connect(instance(name), Servers.options(url), env != null ? env : System::getenv);
		}

		@Override
		public void close() {
			Adapter.deleteTree(folder);
		}
	}

	/** A driver that counts the plans it receives, registered ahead of the installed one for one check. */
	static class Counting implements VendorDriver, AutoCloseable {
		final VendorDriver inner;
		final List<StatementPlan> plans = new CopyOnWriteArrayList<>();

		Counting(String vendor) {
			VendorDriver found = null;
			for (VendorDriver d : java.util.ServiceLoader.load(VendorDriver.class, CoreRegistry.class.getClassLoader())) {
				if (d.descriptor().vendor().equals(vendor)) {
					found = d;
				}
			}
			if (found == null) {
				throw new IllegalStateException("no installed driver for " + vendor);
			}
			inner = found;
			CoreRegistry.register(this);
		}

		@Override
		public void close() {
			CoreRegistry.unregister(this);
		}

		@Override
		public Descriptor descriptor() {
			return inner.descriptor();
		}

		@Override
		public Capabilities.DriverFeatures features() {
			return inner.features();
		}

		@Override
		public boolean accepts(String url) {
			return inner.accepts(url);
		}

		@Override
		public Session open(String url, Map<String, Object> options, Function<String, String> env) {
			return inner.open(url, options, env);
		}

		@Override
		public Session wrap(Object client, Map<String, Object> options) {
			return inner.wrap(client, options);
		}

		@Override
		public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
				ExecutionContext context) {
			plans.add(plan);
			return inner.execute(session, plan, bindings, context);
		}

		@Override
		public VendorFailure translate(Throwable error) {
			return inner.translate(error);
		}

		@Override
		public boolean isValid(Session session, Integer timeoutMs) {
			return inner.isValid(session, timeoutMs);
		}

		@Override
		public String serverVersion(Session session) {
			return inner.serverVersion(session);
		}

		@Override
		public void close(Session session) {
			inner.close(session);
		}
	}

	/** The events of a connection. */
	static class Collector implements Listener {
		final List<Event> events = new CopyOnWriteArrayList<>();

		@Override
		public boolean includeProgramText() {
			return false;
		}

		@Override
		public void onEvent(Event event) {
			events.add(event);
		}

		List<String> names() {
			List<String> out = new ArrayList<>();
			for (Event e : events) {
				out.add(e.name());
			}
			return out;
		}
	}

	interface Action {
		void run() throws Exception;
	}

	/** {ok, code}: whether the action raised the code; every VDBC error is recorded for T-ERR-2. */
	static Object[] expectError(String code, Action action) {
		try {
			action.run();
		} catch (VdbcException error) {
			record(error);
			return new Object[] {code.equals(error.getCode()), error.getCode()};
		} catch (Exception e) {
			return new Object[] {false, e.getClass().getSimpleName() + ": " + e.getMessage()};
		}
		return new Object[] {false, "nothing raised"};
	}

	static void record(VdbcException raised) {
		VdbcException error = raised instanceof VdbcException.Execution && raised.getCause() instanceof VdbcException c ? c
				: raised;
		Adapter.RAISED.add(new Object[] {error.getCode(), Errors.apiClass(error), error.isTransient(),
				Adapter.lower(error.getCategory())});
	}

	static ExecutionResult runSteps(Connection connection, String text, Map<String, Object> binds) {
		PreparedStatement prepared = connection.prepare(text);
		if (binds != null) {
			binds.forEach(prepared::bind);
		}
		return prepared.execute();
	}

	static List<Hit> hits(StatementResult result) {
		List<Hit> out = new ArrayList<>();
		for (Hit h : result.rows()) {
			out.add(h);
		}
		return out;
	}

	static String slowRows(int count) {
		Random random = new Random(7);
		StringBuilder out = new StringBuilder();
		for (int i = 1; i <= count; i++) {
			out.append("{\"id\": ").append(i).append(", \"title\": \"t").append(i).append("\", \"embedding\": [")
					.append(random.nextDouble()).append(", ").append(random.nextDouble()).append(", ")
					.append(random.nextDouble()).append(", ").append(random.nextDouble()).append("]}\n");
		}
		return out.toString();
	}

	static Capabilities.DriverFeatures features(String target) {
		return driver(target).features();
	}

	// ------------------------------------------------------------------------------------------------ the answer

	/** The answer to a case whose connection is a URL with an installed Java driver (Adapter.answer). */
	@SuppressWarnings("unchecked")
	static Map<String, Object> answer(Map<String, Object> message, Map<String, Object> reply) {
		String check = String.valueOf(message.get("check"));
		Map<String, Object> inputs = (Map<String, Object>) message.get("inputs");
		String url = String.valueOf(inputs.get("connection"));
		if (NOT_YET.containsKey(check)) {
			reply.put("status", "skip");
			reply.put("reason", NOT_YET.get(check));
			return reply;
		}
		List<Object> steps = inputs.get("steps") instanceof List<?> l ? (List<Object>) l : List.of();
		if (RESULT_CHECKS.contains(check) || (EXECUTE_SELF.contains(check) && !steps.isEmpty())) {
			Map<String, Object> observed = performCase(message);
			Map<String, Object> refused = null;
			for (Object s : (List<Object>) observed.get("steps")) {
				Map<String, Object> step = (Map<String, Object>) s;
				if (step.get("raised") instanceof Map<?, ?> raised && REFUSALS.contains(String.valueOf(raised.get("code")))) {
					refused = (Map<String, Object>) raised;
					break;
				}
			}
			if (refused != null && RESULT_CHECKS.contains(check)) {
				String reason = "VDBC refuses the program in the pre-flight check, so the recorded standalone run cannot be "
						+ "reproduced: " + refused.get("code") + " " + refused.get("message");
				reply.put("status", "skip");
				reply.put("reason", reason.length() > 400 ? reason.substring(0, 400) : reason);
				reply.put("observed", observed);
				return reply;
			}
			String limit = ChromaWeaviate.serverLimit(observed, url);
			if (limit != null) {
				reply.put("status", "skip");
				reply.put("reason", limit.length() > 400 ? limit.substring(0, 400) : limit);
				reply.put("observed", observed);
				return reply;
			}
			reply.put("status", "pass");
			reply.put("observed", observed);
			keep(check, String.valueOf(message.get("case")), observed);
			return reply;
		}
		if (EXECUTE_SELF.contains(check)) {
			String[] verdict;
			try {
				verdict = IN_FOLDER.contains(check) && !child ? inFolderCheck(check, url, String.valueOf(message.get("case")))
						: selfCheck(check, url, String.valueOf(message.get("case")));
			} catch (Exception | LinkageError | AssertionError e) {
				verdict = new String[] {"fail", e.getClass().getSimpleName() + ": " + e.getMessage()};
				e.printStackTrace(Adapter.LOG);
			}
			Adapter.log(check + ": " + verdict[0] + ": " + verdict[1]);
			reply.put("status", verdict[0]);
			reply.put("reason", verdict[1]);
			reply.put("observed", Map.of("steps", List.of()));
			return reply;
		}
		reply.put("status", "skip");
		reply.put("reason", "not implemented by the Java adapter");
		return reply;
	}

	/**
	 * With VECDSL_TCK_OBSERVED naming a file, every results and kit-data case appends one JSON line {check, case,
	 * observed} to it, so that runs can be compared statement by statement (the kit's
	 * compare_runs.py); the runner's report keeps differences from the expected values only.
	 */
	static void keep(String check, String kase, Map<String, Object> observed) {
		String file = System.getenv("VECDSL_TCK_OBSERVED");
		if (file == null || file.isEmpty()) {
			return;
		}
		Map<String, Object> line = new LinkedHashMap<>();
		line.put("check", check);
		line.put("case", kase);
		line.put("observed", observed);
		try {
			Files.writeString(Path.of(file), Json.write(line) + "\n", StandardCharsets.UTF_8,
					java.nio.file.StandardOpenOption.CREATE, java.nio.file.StandardOpenOption.APPEND);
		} catch (IOException e) {
			Adapter.log("VECDSL_TCK_OBSERVED: " + e);
		}
	}

	/** Adapter.perform, in a child JVM in the fixture's folder when the case has a fixture step. */
	@SuppressWarnings("unchecked")
	static Map<String, Object> performCase(Map<String, Object> message) {
		Map<String, Object> inputs = (Map<String, Object>) message.get("inputs");
		List<Object> steps = inputs.get("steps") instanceof List<?> l ? (List<Object>) l : List.of();
		Map<String, Object> fixture = null;
		for (Object s : steps) {
			if (s instanceof Map<?, ?> m && "fixture".equals(m.get("op"))) {
				fixture = (Map<String, Object>) m;
			}
		}
		if (fixture == null || child) {
			return Adapter.perform(message);
		}
		try {
			Path tmp = Files.createTempDirectory("vdbc-tck-case-");
			try {
				Path folder = tmp.resolve("fixture");
				String cwd = String.valueOf(fixture.getOrDefault("cwd", "."));
				Files.createDirectories(folder.resolve(cwd));
				for (Object file : (List<Object>) fixture.getOrDefault("files", List.of())) {
					Path source = Adapter.ROOT.resolve(String.valueOf(file));
					Files.copy(source, folder.resolve(source.getFileName().toString()));
				}
				Map<String, Object> payload = new LinkedHashMap<>();
				payload.put("mode", "perform");
				payload.put("message", message);
				payload.put("tmp", tmp.toString());
				Map<String, Object> answer = childJvm(folder.resolve(cwd).normalize(), payload);
				return (Map<String, Object>) answer.get("observed");
			} finally {
				Adapter.deleteTree(tmp);
			}
		} catch (IOException e) {
			Map<String, Object> observed = new LinkedHashMap<>();
			Map<String, Object> entry = new LinkedHashMap<>();
			entry.put("op", "fixture");
			entry.put("ok", false);
			entry.put("raised", Adapter.raisedView(e));
			observed.put("steps", List.of(entry));
			return observed;
		}
	}

	/** A self check in a child JVM whose working directory holds ../big.jsonl. */
	static String[] inFolderCheck(String check, String url, String kase) throws IOException {
		Path tmp = Files.createTempDirectory("vdbc-tck-folder-");
		try {
			Path fixture = tmp.resolve("fixture");
			Files.createDirectories(fixture.resolve("java"));
			Files.writeString(fixture.resolve("big.jsonl"), slowRows(100000), StandardCharsets.UTF_8);
			Map<String, Object> payload = new LinkedHashMap<>();
			payload.put("mode", "check");
			payload.put("check", check);
			payload.put("url", url);
			payload.put("case", kase);
			Map<String, Object> answer = childJvm(fixture.resolve("java"), payload);
			return new String[] {String.valueOf(answer.get("status")), String.valueOf(answer.get("reason"))};
		} finally {
			Adapter.deleteTree(tmp);
		}
	}

	/** The JVM flags of this JVM (the add-opens of Arrow included), its class path, the payload on standard input. */
	@SuppressWarnings("unchecked")
	static Map<String, Object> childJvm(Path cwd, Map<String, Object> payload) throws IOException {
		List<String> command = new ArrayList<>();
		command.add(Path.of(System.getProperty("java.home"), "bin", "java").toString());
		for (String argument : java.lang.management.ManagementFactory.getRuntimeMXBean().getInputArguments()) {
			if (!argument.startsWith("-agentlib") && !argument.startsWith("-javaagent")) {
				command.add(argument);
			}
		}
		command.add("-Dvecdsl.tck.root=" + Adapter.ROOT);
		command.add("-cp");
		command.add(Adapter.coreClassPath);
		command.add(Adapter.class.getName());
		command.add("--in-folder");
		payload.put("cacheDir", Adapter.cacheDir == null ? null : Adapter.cacheDir.toString());
		ProcessBuilder builder = new ProcessBuilder(command).directory(cwd.toFile());
		builder.redirectError(ProcessBuilder.Redirect.appendTo(Adapter.childLog().toFile()));
		Process process = builder.start();
		try (OutputStream in = process.getOutputStream()) {
			in.write((Json.write(payload) + "\n").getBytes(StandardCharsets.UTF_8));
		}
		String out;
		try (InputStream stdout = process.getInputStream()) {
			out = new String(stdout.readAllBytes(), StandardCharsets.UTF_8);
		}
		int status;
		try {
			status = process.waitFor();
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			throw new IOException("interrupted while the child JVM ran");
		}
		List<String> lines = out.lines().filter(l -> l.startsWith("{")).toList();
		if (lines.isEmpty()) {
			throw new IOException("the child JVM in " + cwd + " printed no answer (status " + status + ")");
		}
		Map<String, Object> answer = Json.parseObject(lines.get(lines.size() - 1));
		if (answer.get("raised") instanceof List<?> raised) {
			for (Object item : raised) {
				Adapter.RAISED.add(((List<Object>) item).toArray());
			}
		}
		return answer;
	}

	/** The child side of childJvm: one payload on standard input, one JSON line on the protocol stream. */
	@SuppressWarnings("unchecked")
	static Map<String, Object> inFolder(Map<String, Object> payload) {
		child = true;
		Map<String, Object> answer = new LinkedHashMap<>();
		if ("perform".equals(payload.get("mode"))) {
			Map<String, Object> message = (Map<String, Object>) payload.get("message");
			Adapter.forcedTmp = payload.get("tmp") == null ? null : Path.of(String.valueOf(payload.get("tmp")));
			answer.put("observed", Adapter.perform(message));
		} else {
			String[] verdict;
			try {
				verdict = selfCheck(String.valueOf(payload.get("check")), String.valueOf(payload.get("url")),
						String.valueOf(payload.get("case")));
			} catch (Exception | LinkageError | AssertionError e) {
				verdict = new String[] {"fail", e.getClass().getSimpleName() + ": " + e.getMessage()};
				e.printStackTrace(Adapter.LOG);
			}
			answer.put("status", verdict[0]);
			answer.put("reason", verdict[1]);
		}
		List<Object> raised = new ArrayList<>();
		for (Object[] item : Adapter.RAISED) {
			raised.add(List.of(item));
		}
		answer.put("raised", raised);
		return answer;
	}

	// ------------------------------------------------------------------------------------------------ self checks

	static String[] selfCheck(String check, String url, String kase) throws Exception {
		return switch (check) {
		case "T-LVL-1" -> checkLvl1(url);
		case "T-VER-2" -> checkVer2(url);
		case "T-VER-3" -> checkVer3(url);
		case "T-REG-2" -> checkReg2(url);
		case "T-REG-3" -> checkReg3(url);
		case "T-CONN-1" -> checkConn1(url);
		case "T-CONN-2" -> checkConn2(url);
		case "T-CONN-3" -> checkConn3(url);
		case "T-CONN-4" -> checkConn4(url);
		case "T-CONN-5" -> checkConn5(url);
		case "T-BIND-6" -> checkBind6(url);
		case "T-EXEC-2" -> checkExec2(url);
		case "T-EXEC-3" -> checkExec3(url);
		case "T-EXEC-4" -> checkExec4(url);
		case "T-EXEC-5" -> checkExec5(url);
		case "T-EXEC-6" -> checkExec6(url, kase);
		case "T-RS-3" -> checkRs3(url);
		case "T-RS-4" -> checkRs4(url);
		case "T-RS-5" -> checkRs5(url);
		case "T-CAP-4" -> checkCap4(url);
		case "T-ERR-1" -> checkErr1(url);
		case "T-SEC-2" -> checkSec2(url);
		case "T-SEC-3" -> checkSec3(url);
		case "T-SPI-1" -> checkSpi1(url);
		case "T-SPI-2" -> checkSpi2(url);
		case "T-SPI-3" -> checkSpi3(url);
		case "T-INS-5" -> checkIns5(url);
		case "T-EXEC-8" -> Deadlines.checkExec8(url, kase);
		case "T-CONN-6" -> Deadlines.checkConn6(url, kase);
		default -> new String[] {"skip", "not implemented by the Java adapter"};
		};
	}

	static String[] verdict(boolean ok, String reason) {
		return new String[] {ok ? "pass" : "fail", reason};
	}

	static String[] checkLvl1(String url) {
		String target = vendorOf(url);
		Driver.Conformance level = driver(target).conformance();
		String record = System.getenv("VECDSL_TCK_CI_RECORD");
		if (level == Driver.Conformance.CONFORMANT && (record == null || record.isEmpty())) {
			return new String[] {"fail", "the " + target + " driver reports CONFORMANT without a recorded CI run of the TCK"};
		}
		return new String[] {"pass", "the " + target + " driver reports " + level + "; CONFORMANT needs a recorded CI run "
				+ "for the reported versions, and none is recorded (checkable part only: no CI record exists for any driver yet)"};
	}

	/** The old SDK's jar in VECDSL_TCK_OLD_SDK (a folder of jars) or in ~/.m2, or null. */
	static Path oldSdk(String coordinates) {
		String[] gav = coordinates.split(":");
		String file = gav[1] + "-" + gav[2] + ".jar";
		String folder = System.getenv("VECDSL_TCK_OLD_SDK");
		if (folder != null && !folder.isEmpty() && Files.isRegularFile(Path.of(folder, file))) {
			return Path.of(folder, file);
		}
		Path m2 = Path.of(System.getProperty("user.home"), ".m2", "repository").resolve(gav[0].replace('.', '/'))
				.resolve(gav[1]).resolve(gav[2]).resolve(file);
		return Files.isRegularFile(m2) ? m2 : null;
	}

	/**
	 * An SDK outside the driver's range raises VN003 at connect: a child JVM with the old SDK's jar in place of the
	 * pinned one (the Java counterpart of the Python adapter's pip --target, OLD_SDK).
	 */
	static String[] checkVer2(String url) throws Exception {
		String target = vendorOf(url);
		String coordinates = OLD_SDK.get(target);
		if (coordinates == null && target.equals("mongodb")) {
			coordinates = MongodbVespa.OLD_SDK.get(target);
		}
		if (coordinates == null && target.equals("oracledb")) {
			coordinates = PineconeOracledb.OLD_SDK.get(target);
		}
		if (PineconeOracledb.noSdk(target)) { // no vendor SDK
			return PineconeOracledb.ver2NotApplicable(target);
		}
		if (MongodbVespa.noSdk(target)) { // no vendor SDK
			return MongodbVespa.ver2NotApplicable(target);
		}
		if (coordinates == null && target.equals("redis")) {
			coordinates = OpenSearchRedis.OLD_SDK.get(target);
		}
		if (coordinates == null && target.equals("opensearch")) {
			coordinates = OpenSearchRedis.OLD_SDK.get(target);
		}
		if (coordinates == null && target.equals("elasticsearch")) {
			coordinates = MilvusElasticsearch.OLD_SDK.get(target);
		}
		if (coordinates == null && target.equals("milvus")) {
			coordinates = MilvusElasticsearch.OLD_SDK.get(target);
		}
		if (coordinates == null && ChromaWeaviate.handles(target)) {
			coordinates = ChromaWeaviate.OLD_SDK.get(target);
		}
		Path old = oldSdk(coordinates);
		String pinned = PINNED_JAR.get(target);
		if (pinned == null && target.equals("mongodb")) {
			pinned = MongodbVespa.PINNED_JAR.get(target);
		}
		if (pinned == null && target.equals("oracledb")) {
			pinned = PineconeOracledb.PINNED_JAR.get(target);
		}
		if (pinned == null && target.equals("redis")) {
			pinned = OpenSearchRedis.PINNED_JAR.get(target);
		}
		if (pinned == null && target.equals("opensearch")) {
			pinned = OpenSearchRedis.PINNED_JAR.get(target);
		}
		if (pinned == null && target.equals("elasticsearch")) {
			pinned = MilvusElasticsearch.PINNED_JAR.get(target);
		}
		if (pinned == null && target.equals("milvus")) {
			pinned = MilvusElasticsearch.PINNED_JAR.get(target);
		}
		if (pinned == null && ChromaWeaviate.handles(target)) {
			pinned = ChromaWeaviate.PINNED_JAR.get(target);
		}
		if (old == null) {
			return new String[] {"skip", coordinates + " is not on this machine (VECDSL_TCK_OLD_SDK or ~/.m2): needs "
					+ "Maven Central once, for example mvn dependency:get -Dartifact=" + coordinates};
		}
		List<String> kept = new ArrayList<>();
		for (String entry : Adapter.coreClassPath.split(java.io.File.pathSeparator)) {
			if (!Path.of(entry).getFileName().toString().startsWith(pinned)) {
				kept.add(entry);
			}
		}
		kept.add(old.toString());
		try (Fresh fresh = new Fresh(url)) {
			Map<String, Object> result = Adapter.child(String.join(java.io.File.pathSeparator, kept), List.of(),
					List.of("--probe", "connect", fresh.instance()), Map.of(), fresh.folder);
			boolean ok = "VN003".equals(result.get("code")) && "Connection".equals(result.get("class"));
			return verdict(ok, coordinates + " in place of the pinned jar in a child JVM: connect raised " + result.get("code")
					+ " (" + result.get("class") + "): " + String.valueOf(result.get("message")));
		}
	}

	/** T-VER-3: the driver's range against the version the generated module's own pom.xml pins (as Python reads the
	 * module's requirements.txt): the module of a runnable sample, generated by prepare and read from the cache. */
	static String[] checkVer3(String url) throws Exception {
		String target = vendorOf(url);
		if (PineconeOracledb.noSdk(target)) { // the pom.xml pins no vendor SDK
			return PineconeOracledb.ver3NoSdk(target);
		}
		if (MongodbVespa.noSdk(target)) { // the pom.xml pins no vendor SDK
			return MongodbVespa.ver3NoSdk(target);
		}
		Driver.SdkInfo sdk = driver(target).sdk();
		String irHash;
		try (Connection connection = Adapter.Reg.R.coreConnection(target, null)) {
			PreparedStatement prepared = connection.prepare(sampleText(runnableSample(target), target));
			irHash = ((org.ftn.vecdsl.vdbc.core.PreparedImpl) prepared).irHash();
		}
		String pom = moduleFile(irHash, target, "pom.xml");
		if (pom == null) {
			return new String[] {"fail", "the generated module of " + runnableSample(target) + " has no pom.xml in the module "
					+ "cache " + Adapter.cacheDir};
		}
		String artifact = sdk.packageName().split(":")[1];
		Matcher dependency = Pattern.compile("<artifactId>" + Pattern.quote(artifact) + "</artifactId>\\s*<version>([^<]+)"
				+ "</version>").matcher(pom);
		if (!dependency.find()) {
			return new String[] {"fail", "the generated pom.xml has no dependency " + artifact};
		}
		String pinned = dependency.group(1).strip();
		boolean ok = sdk.supported().equals("[" + pinned + "]");
		return verdict(ok, "driver range " + sdk.supported() + "; the generated pom.xml of " + runnableSample(target)
				+ " pins " + sdk.packageName() + " " + pinned);
	}

	static String[] checkReg2(String url) throws Exception {
		String target = vendorOf(url);
		String plain = url.replace("{tmp}", System.getProperty("java.io.tmpdir").replace('\\', '/'));
		Map<String, Action> cases = new LinkedHashMap<>();
		cases.put("userinfo", () -> Adapter.Reg.R.connect("vecdsl:" + target + ":s3://user:secret@bucket/data"));
		cases.put("password option", () -> Adapter.Reg.R.connect(plain, Map.of("password", "secret"), System::getenv));
		cases.put("apiKey option", () -> Adapter.Reg.R.connect(plain, Map.of("apiKey", "s"), System::getenv));
		List<String> parts = new ArrayList<>();
		boolean ok = true;
		for (Map.Entry<String, Action> c : cases.entrySet()) {
			Object[] outcome = expectError("VN002", c.getValue());
			ok &= (Boolean) outcome[0];
			parts.add(c.getKey() + ": " + outcome[1]);
		}
		Map<String, Object> naming = new LinkedHashMap<>(switch (target) {
		case "duckdb" -> Map.of("extensionDirectoryEnv", "VDBC_TCK_NONE");
		case "qdrant" -> Map.of("apiKeyEnv", Servers.QDRANT_KEY);
		case "pgvector" -> Map.of("passwordEnv", Servers.PG_PASSWORD);
		case "chroma", "weaviate" -> ChromaWeaviate.naming(target);
		case "milvus" -> MilvusElasticsearch.naming(target);
		case "elasticsearch" -> MilvusElasticsearch.naming(target);
		case "opensearch" -> OpenSearchRedis.naming(target);
		case "redis" -> OpenSearchRedis.naming(target);
		case "mongodb" -> MongodbVespa.naming(target);
		case "vespa" -> MongodbVespa.naming(target);
		case "pinecone", "oracledb" -> PineconeOracledb.naming(target);
		default -> Map.of("readConsistencySeconds", 0);
		});
		naming.putAll(Servers.options(url));
		try (Fresh fresh = new Fresh(url); Connection named = Adapter.Reg.R.connect(fresh.instance(), naming, System::getenv)) {
			parts.add("an option that names an environment variable is accepted (" + named.target() + ")");
		}
		return verdict(ok, String.join("; ", parts));
	}

	static String[] checkReg3(String url) throws Exception {
		String target = vendorOf(url);
		List<String> services = new ArrayList<>();
		for (VendorDriver d : java.util.ServiceLoader.load(VendorDriver.class, CoreRegistry.class.getClassLoader())) {
			services.add(d.descriptor().vendor() + "=" + d.getClass().getName());
		}
		List<String> found = new ArrayList<>();
		for (Driver d : Adapter.Reg.R.drivers()) {
			found.add(d.vendor());
		}
		String level;
		try (Fresh fresh = new Fresh(url); Connection connection = fresh.connect()) {
			level = connection.toString();
		}
		boolean ok = services.stream().anyMatch(s -> s.startsWith(target + "=")) && found.contains(target)
				&& level.contains("EXECUTE");
		return verdict(ok, "ServiceLoader<VendorDriver> " + services + "; drivers() " + found + "; connect gives " + level);
	}

	/**
	 * An application's own client of the target (for wrap): a DuckDB JDBC connection, a Lance DirectoryNamespace, a
	 * QdrantClient over gRPC (built by reflection, the adapter compiles against the core only) or a pgjdbc
	 * connection, with the credentials the drivers read by default.
	 */
	static final class AppClient implements AutoCloseable {
		final Object client;
		final AutoCloseable allocator;

		AppClient(String target, Fresh fresh) throws Exception {
			if (PineconeOracledb.handlesTarget(target)) {
				client = PineconeOracledb.client(target, fresh.url);
				allocator = null;
				return;
			}
			if (target.equals("vespa")) {
				client = MongodbVespa.client(target, fresh.url);
				allocator = null;
				return;
			}
			if (target.equals("mongodb")) {
				client = MongodbVespa.client(target, fresh.url);
				allocator = null;
				return;
			}
			if (ChromaWeaviate.handles(target)) {
				client = ChromaWeaviate.client(target, fresh.url);
				allocator = null;
				return;
			}
			if (target.equals("qdrant")) {
				client = qdrantClient(fresh.url);
				allocator = null;
				return;
			}
			if (target.equals("milvus")) {
				client = MilvusElasticsearch.client(target, fresh.url);
				allocator = null;
				return;
			}
			if (target.equals("elasticsearch")) {
				client = MilvusElasticsearch.client(target, fresh.url);
				allocator = null;
				return;
			}
			if (target.equals("opensearch")) {
				client = OpenSearchRedis.client(target, fresh.url);
				allocator = null;
				return;
			}
			if (target.equals("redis")) {
				client = OpenSearchRedis.client(target, fresh.url);
				allocator = null;
				return;
			}
			if (target.equals("pgvector")) {
				client = pgConnection(fresh.url, null);
				allocator = null;
				return;
			}
			if (target.equals("duckdb")) {
				java.sql.Connection c = java.sql.DriverManager.getConnection("jdbc:duckdb:");
				String directory = System.getenv("VECDSL_DUCKDB_EXTENSIONS");
				if (directory != null && !directory.isEmpty()) {
					try (java.sql.Statement s = c.createStatement()) {
						s.execute("SET extension_directory = '" + directory.replace("'", "''") + "'");
					}
				}
				client = c;
				allocator = null;
			} else {
				Class<?> rootAllocator = Class.forName("org.apache.arrow.memory.RootAllocator");
				Class<?> bufferAllocator = Class.forName("org.apache.arrow.memory.BufferAllocator");
				allocator = (AutoCloseable) rootAllocator.getConstructor().newInstance();
				Class<?> namespace = Class.forName("org.lance.namespace.DirectoryNamespace");
				Object ns = namespace.getConstructor().newInstance();
				Files.createDirectories(fresh.folder.resolve("wrapped"));
				namespace.getMethod("initialize", Map.class, bufferAllocator).invoke(ns,
						Map.of("root", fresh.folder.resolve("wrapped").toString().replace('\\', '/')), allocator);
				client = ns;
			}
		}

		/** A use of the client: a query (DuckDB, PostgreSQL), a table listing (Lance) or a collection listing (Qdrant). */
		boolean probe() {
			if (PineconeOracledb.handles(client)) {
				return PineconeOracledb.probe(client);
			}
			if (MongodbVespa.handles(client)) {
				return MongodbVespa.probe(client);
			}
			if (OpenSearchRedis.handles(client)) {
				return OpenSearchRedis.probe(client);
			}
			if (ChromaWeaviate.handlesClient(client)) {
				return ChromaWeaviate.probe(client);
			}
			if (MilvusElasticsearch.handles(client)) {
				return MilvusElasticsearch.probe(client);
			}
			try {
				if (client.getClass().getName().equals("io.qdrant.client.QdrantClient")) {
					return qdrantProbe(client);
				}
				if (client instanceof java.sql.Connection c) {
					try (java.sql.Statement s = c.createStatement(); java.sql.ResultSet r = s.executeQuery("SELECT 42")) {
						return r.next() && r.getInt(1) == 42;
					}
				}
				Class<?> request = Class.forName("org.lance.namespace.model.ListTablesRequest");
				Object response = client.getClass().getMethod("listTables", request).invoke(client,
						request.getConstructor().newInstance());
				return response.getClass().getMethod("getTables").invoke(response) != null;
			} catch (Exception e) {
				return false;
			}
		}

		void closeClient() throws Exception {
			if (OpenSearchRedis.handles(client)) { // an OpenSearchClient is not
				OpenSearchRedis.close(client); // AutoCloseable (its transport is)
				return;
			}
			if (ChromaWeaviate.handlesClient(client)) {
				ChromaWeaviate.close(client);
				return;
			}
			if (MilvusElasticsearch.handles(client)) { // MilvusClientV2 is not
				MilvusElasticsearch.close(client); // AutoCloseable
				return;
			}
			((AutoCloseable) client).close();
		}

		@Override
		public void close() throws IOException {
			try {
				closeClient();
			} catch (Exception e) {
				// closed already
			}
			if (allocator != null) {
				try {
					allocator.close();
				} catch (Exception e) {
					throw new IOException(e);
				}
			}
		}
	}

	static boolean probeClient(Object client) {
		if (PineconeOracledb.handles(client)) {
			return PineconeOracledb.probe(client);
		}
		if (MongodbVespa.handles(client)) {
			return MongodbVespa.probe(client);
		}
		if (OpenSearchRedis.handles(client)) {
			return OpenSearchRedis.probe(client);
		}
		if (ChromaWeaviate.handlesClient(client)) {
			return ChromaWeaviate.probe(client);
		}
		if (MilvusElasticsearch.handles(client)) {
			return MilvusElasticsearch.probe(client);
		}
		try {
			if (client.getClass().getName().equals("io.qdrant.client.QdrantClient")) {
				return qdrantProbe(client);
			}
			if (client instanceof java.sql.Connection c) {
				try (java.sql.Statement s = c.createStatement(); java.sql.ResultSet r = s.executeQuery("SELECT 42")) {
					return r.next();
				}
			}
			Class<?> request = Class.forName("org.lance.namespace.model.ListTablesRequest");
			client.getClass().getMethod("listTables", request).invoke(client, request.getConstructor().newInstance());
			return true;
		} catch (Exception e) {
			return false;
		}
	}

	/** A QdrantClient of the server the URL names: gRPC on the URL's host and the run's gRPC port, the default key. */
	static Object qdrantClient(String url) throws Exception {
		java.net.URI endpoint = java.net.URI.create(url.split(":", 3)[2]);
		Object port = Servers.options(url).getOrDefault("grpcPort", 6334);
		Class<?> grpc = Class.forName("io.qdrant.client.QdrantGrpcClient");
		Object builder = grpc.getMethod("newBuilder", String.class, int.class, boolean.class).invoke(null, endpoint.getHost(),
				((Number) port).intValue(), "https".equals(endpoint.getScheme()));
		String key = System.getenv(Servers.QDRANT_KEY);
		if (key != null && !key.isEmpty()) {
			builder = builder.getClass().getMethod("withApiKey", String.class).invoke(builder, key);
		}
		Object built = builder.getClass().getMethod("build").invoke(builder);
		return Class.forName("io.qdrant.client.QdrantClient").getConstructor(grpc).newInstance(built);
	}

	/** True when the QdrantClient lists the server's collections within five seconds. */
	static boolean qdrantProbe(Object client) {
		try {
			Object future = client.getClass().getMethod("listCollectionsAsync").invoke(client);
			((java.util.concurrent.Future<?>) future).get(5, java.util.concurrent.TimeUnit.SECONDS);
			return true;
		} catch (Exception e) {
			return false;
		}
	}

	/** A pgjdbc connection of the URL's server (its database, or the one named), with the default password variable. */
	static java.sql.Connection pgConnection(String url, String database) throws java.sql.SQLException {
		java.net.URI endpoint = java.net.URI.create(url.split(":", 3)[2]);
		java.util.Properties properties = new java.util.Properties();
		properties.setProperty("user", endpoint.getUserInfo() == null ? "postgres" : endpoint.getUserInfo());
		String password = System.getenv(Servers.PG_PASSWORD);
		if (password != null) {
			properties.setProperty("password", password);
		}
		String path = database != null ? "/" + database : endpoint.getRawPath() == null ? "" : endpoint.getRawPath();
		return java.sql.DriverManager.getConnection("jdbc:postgresql://" + endpoint.getHost() + ":"
				+ (endpoint.getPort() < 0 ? 5432 : endpoint.getPort()) + path, properties);
	}

	/** The options the kit gives wrap: Qdrant's REST endpoint is the run's URL (the gRPC client does not name it). */
	static Map<String, Object> wrapOptions(String target, String url) {
		return target.equals("qdrant") ? Map.of("restUrl", url.split(":", 3)[2]) : Map.of();
	}

	static String[] checkConn1(String url) throws Exception {
		String target = vendorOf(url);
		try (Fresh fresh = new Fresh(url); AppClient app = new AppClient(target, fresh)) {
			boolean same;
			try (Connection wrapped = Adapter.Reg.R.wrap(app.client, target, wrapOptions(target, url), System::getenv)) {
				same = wrapped.unwrap(Object.class) == app.client;
				wrapped.prepare(Kit.program("tck_exec")).execute("dropItems");
			}
			boolean usable = app.probe();
			Object ownedClient;
			try (Connection owned = fresh.connect()) {
				ownedClient = owned.unwrap(Object.class);
			}
			boolean closed = !probeClient(ownedClient);
			return verdict(same && usable && closed, "wrap: unwrap() is the application's client " + same
					+ ", usable after close() " + usable + "; owned: the client is closed by close() " + closed + " ("
					+ ownedClient.getClass().getName() + ")");
		}
	}

	static String[] checkConn2(String url) throws Exception {
		String target = vendorOf(url);
		List<String> declared = features(target).sessionSettings();
		if (target.equals("duckdb")) {
			try (Fresh fresh = new Fresh(url); AppClient app = new AppClient(target, fresh)) {
				java.sql.Connection client = (java.sql.Connection) app.client;
				Map<String, String> before = settings(client);
				Set<String> loadedBefore = loaded(client);
				List<String> reported;
				try (Connection wrapped = Adapter.Reg.R.wrap(client, target, wrapOptions(target, url), System::getenv)) {
					reported = sessionSettings(wrapped);
				}
				Map<String, String> after = settings(client);
				Set<String> loadedNow = new TreeSet<>(loaded(client));
				loadedNow.removeAll(loadedBefore);
				// a reference connection with the same extensions loaded: what loading alone changes
				java.sql.Connection reference = java.sql.DriverManager.getConnection("jdbc:duckdb:");
				String directory = System.getenv("VECDSL_DUCKDB_EXTENSIONS");
				try (java.sql.Statement s = reference.createStatement()) {
					if (directory != null && !directory.isEmpty()) {
						s.execute("SET extension_directory = '" + directory.replace("'", "''") + "'");
					}
					for (String name : loadedNow) {
						s.execute("LOAD " + name);
					}
				}
				Map<String, String> defaults = settings(reference);
				reference.close();
				List<String> differing = new ArrayList<>();
				for (Map.Entry<String, String> e : after.entrySet()) {
					String base = defaults.containsKey(e.getKey()) ? defaults.get(e.getKey()) : before.get(e.getKey());
					if (!e.getValue().equals(base)) {
						differing.add(e.getKey());
					}
				}
				List<String> setByDriver = new ArrayList<>();
				for (String s : declared) {
					if (!s.startsWith("extension ")) {
						setByDriver.add(s);
					}
				}
				Map<String, String> values = new LinkedHashMap<>();
				for (String s : setByDriver) {
					values.put(s, after.get(s));
				}
				List<String> observedExtensions = new ArrayList<>();
				for (String name : loadedNow) {
					observedExtensions.add("extension " + name + " loaded");
				}
				List<String> declaredExtensions = new ArrayList<>();
				for (String s : declared) {
					if (s.startsWith("extension ")) {
						declaredExtensions.add(s);
					}
				}
				observedExtensions.sort(null);
				declaredExtensions.sort(null);
				List<String> reportedSorted = new ArrayList<>(reported);
				reportedSorted.sort(null);
				List<String> declaredSorted = new ArrayList<>(declared);
				declaredSorted.sort(null);
				boolean ok = setByDriver.containsAll(differing)
						&& values.values().stream().allMatch(v -> "true".equalsIgnoreCase(String.valueOf(v)))
						&& observedExtensions.equals(declaredExtensions) && reportedSorted.equals(declaredSorted);
				return verdict(ok, "features().sessionSettings " + declared + "; on a fresh wrapped connection the driver "
						+ "loaded " + loadedNow + ", and the settings that differ from a connection with the same extensions are "
						+ differing + "; the declared settings hold " + values + "; the session reports " + reported);
			}
		}
		if (target.equals("oracledb")) { // wrap switches auto-commit off
			return PineconeOracledb.conn2Oracle(url, declared);
		}
		if (target.equals("pgvector")) {
			return checkConn2Pgvector(url, declared);
		}
		try (Fresh fresh = new Fresh(url); AppClient app = new AppClient(target, fresh)) {
			List<String> reported;
			try (Connection wrapped = Adapter.Reg.R.wrap(app.client, target, wrapOptions(target, url), System::getenv)) {
				reported = sessionSettings(wrapped);
			}
			String kind = target.equals("qdrant") ? "Qdrant clients" : "a Lance DirectoryNamespace";
			if (target.equals("pinecone")) {
				kind = PineconeOracledb.conn2Kind(target);
			}
			if (target.equals("vespa")) {
				kind = "Vespa runtime clients";
			}
			if (target.equals("mongodb")) {
				kind = "MongoDB clients";
			}
			if (target.equals("redis")) {
				kind = "Redis connections";
			}
			if (target.equals("opensearch")) {
				kind = "OpenSearch clients";
			}
			if (target.equals("elasticsearch")) {
				kind = "Elasticsearch clients";
			}
			if (target.equals("milvus")) {
				kind = "Milvus clients";
			}
			if (ChromaWeaviate.handles(target)) {
				kind = ChromaWeaviate.conn2Kind(target);
			}
			return verdict(declared.isEmpty() && reported.isEmpty(), "features().sessionSettings " + declared
					+ "; the wrapped session changed " + reported + " (" + kind + " have no session settings)");
		}
	}

	/**
	 * T-CONN-2 on PostgreSQL, as the Python adapter: a fresh connection out of autocommit mode (psycopg's default; pgjdbc
	 * starts in autocommit, so the kit switches it off first), wrapped; the server settings that differ afterwards, the
	 * settings an extension wrap created adds, and what the session reports against features().sessionSettings.
	 */
	static String[] checkConn2Pgvector(String url, List<String> declared) throws Exception {
		String query = "SELECT name, setting FROM pg_settings";
		try (java.sql.Connection client = pgConnection(url, null)) {
			client.setAutoCommit(false);
			Map<String, String> before = pgSettings(client, query);
			client.rollback();
			boolean autocommitBefore = client.getAutoCommit();
			List<String> reported;
			try (Connection wrapped = Adapter.Reg.R.wrap(client, "pgvector", Map.of(), System::getenv)) {
				reported = new ArrayList<>(sessionSettings(wrapped));
			}
			Map<String, String> after = pgSettings(client, query);
			boolean autocommitAfter = client.getAutoCommit();
			List<String> differing = new ArrayList<>();
			List<String> added = new ArrayList<>();
			for (Map.Entry<String, String> e : after.entrySet()) {
				if (!before.containsKey(e.getKey())) {
					added.add(e.getKey());
				} else if (!java.util.Objects.equals(before.get(e.getKey()), e.getValue())) {
					differing.add(e.getKey());
				}
			}
			List<String> unexplained = reported.contains("extension vector") ? List.of() : added;
			boolean ok = differing.isEmpty() && unexplained.isEmpty() && declared.containsAll(reported) && autocommitAfter
					&& reported.contains("autocommit") == !autocommitBefore;
			reported.sort(null);
			return verdict(ok, "features().sessionSettings " + declared + "; on a fresh pgjdbc connection (autocommit "
					+ autocommitBefore + ") wrap reported " + reported + "; autocommit is now " + autocommitAfter
					+ "; server settings that differ after wrap: " + (differing.isEmpty() ? "none" : differing)
					+ (added.isEmpty() ? "" : "; settings the created extension added: " + added));
		}
	}

	static Map<String, String> pgSettings(java.sql.Connection c, String query) throws java.sql.SQLException {
		Map<String, String> out = new LinkedHashMap<>();
		try (java.sql.Statement s = c.createStatement(); java.sql.ResultSet r = s.executeQuery(query)) {
			while (r.next()) {
				out.put(r.getString(1), r.getString(2));
			}
		}
		return out;
	}

	/** The settings the wrapped session reports (Session.settings() of the connection's SPI session). */
	@SuppressWarnings("unchecked")
	static List<String> sessionSettings(Connection connection) throws Exception {
		java.lang.reflect.Field field = connection.getClass().getDeclaredField("session");
		field.setAccessible(true);
		Session session = (Session) field.get(connection);
		return (List<String>) (List<?>) session.settings();
	}

	static Map<String, String> settings(java.sql.Connection c) throws java.sql.SQLException {
		Map<String, String> out = new LinkedHashMap<>();
		try (java.sql.Statement s = c.createStatement();
				java.sql.ResultSet r = s.executeQuery("SELECT name, value FROM duckdb_settings()")) {
			while (r.next()) {
				out.put(r.getString(1), String.valueOf(r.getString(2)));
			}
		}
		return out;
	}

	static Set<String> loaded(java.sql.Connection c) throws java.sql.SQLException {
		Set<String> out = new LinkedHashSet<>();
		try (java.sql.Statement s = c.createStatement();
				java.sql.ResultSet r = s.executeQuery("SELECT extension_name FROM duckdb_extensions() WHERE loaded")) {
			while (r.next()) {
				out.add(r.getString(1));
			}
		}
		return out;
	}

	static String[] checkConn3(String url) throws Exception {
		String target = vendorOf(url);
		try (Fresh fresh = new Fresh(url); AppClient app = new AppClient(target, fresh)) {
			boolean before;
			boolean after;
			try (Connection wrapped = Adapter.Reg.R.wrap(app.client, target, wrapOptions(target, url), System::getenv)) {
				before = wrapped.isValid(1000);
				app.closeClient();
				after = wrapped.isValid(1000);
			}
			Connection owned = fresh.connect();
			boolean ownedValid = owned.isValid(1000);
			owned.close();
			boolean ownedClosed = owned.isValid(1000);
			if (target.equals("pinecone")) { // no closed state, as for Vespa
				return PineconeOracledb.conn3Pinecone(before, after, ownedValid, ownedClosed);
			}
			if (target.equals("chroma")) { // as for chromadb's ChromaClient
				return verdict(before && ownedValid && !ownedClosed, "wrapped: isValid " + before + " (the generated "
						+ "runtime's ChromaRuntime.Client.close() does nothing, so an application cannot close the client it "
						+ "wraps; isValid after its close is " + after + "); owned: " + ownedValid + " open, " + ownedClosed
						+ " closed (server target: the kit does not stop the server)");
			}
			return verdict(before && !after && ownedValid && !ownedClosed, "wrapped: isValid " + before + " before and "
					+ after + " after the application closed the client; owned: " + ownedValid + " open, " + ownedClosed
					+ " closed (" + (Servers.isServer(url) ? "server target: the kit does not stop the server"
							: "embedded target: no server to stop") + ")");
		}
	}

	static String[] checkConn4(String url) throws Exception {
		try (Fresh fresh = new Fresh(url)) {
			Connection connection = fresh.connect();
			PreparedStatement prepared = connection.prepare(Kit.program("tck_exec"));
			Map<String, Object> ir = prepared.ir();
			connection.close();
			Map<String, Action> operations = new LinkedHashMap<>();
			operations.put("target", connection::target);
			operations.put("capabilities", connection::capabilities);
			operations.put("prepare", () -> connection.prepare(Kit.program("tck_exec")));
			operations.put("prepareIr", () -> connection.prepareIr(ir, Connection.PrepareOptions.DEFAULT));
			operations.put("execute", () -> connection.execute(Kit.program("tck_exec"), Map.of()));
			operations.put("commit", connection::commit);
			operations.put("rollback", connection::rollback);
			operations.put("unwrap", () -> connection.unwrap(Object.class));
			operations.put("statement.execute", () -> prepared.execute("total"));
			operations.put("statement.bind", () -> prepared.bind("title", "x"));
			Map<String, Object> bad = new LinkedHashMap<>();
			for (Map.Entry<String, Action> o : operations.entrySet()) {
				Object[] outcome = expectError("VS000", o.getValue());
				if (!(Boolean) outcome[0]) {
					bad.put(o.getKey(), outcome[1]);
				}
			}
			connection.close();
			boolean valid = connection.isValid(1000);
			if (!bad.isEmpty() || valid) {
				return new String[] {"fail", "not VS000: " + bad + (valid ? "; isValid() is true" : "")};
			}
			return new String[] {"pass", operations.size() + " operations on a closed connection raised VS000; close() again "
					+ "does nothing; isValid() is false"};
		}
	}

	static String[] checkConn5(String url) throws Exception {
		String target = vendorOf(url);
		try (Fresh fresh = new Fresh(url); Connection connection = fresh.connect()) {
			connection.commit();
			Object[] rollback = expectError("VC007", connection::rollback);
			Capabilities.Transactions transactions = connection.capabilities().features().orElseThrow().transactions();
			return verdict((Boolean) rollback[0] && transactions == Capabilities.Transactions.NONE, target
					+ ": features().transactions " + transactions + "; commit() did nothing; rollback() raised " + rollback[1]);
		}
	}

	/**
	 * env("V") through the connection's resolver: the generated Java runtime reads System.getenv itself, which no
	 * driver can redirect, so the stored value is the process environment's (generator proposal).
	 * The check reports what it observes and is skipped until the generator change lands; the half that the
	 * core answers (VB004 through the resolver, before any call) is checked and must pass.
	 */
	static String[] checkBind6(String url) throws Exception {
		String processValue = System.getenv("VDBC_TCK_NOTE");
		try (Fresh fresh = new Fresh(url)) {
			Object note;
			try (Connection connection = fresh.connect("db",
					name -> name.equals("VDBC_TCK_NOTE") ? "from-resolver" : System.getenv(name))) {
				ExecutionResult executed;
				try {
					executed = runSteps(connection, Kit.program("tck_env"), null);
					note = hits(executed.get("readBack")).get(0).fields().get("note");
				} catch (VdbcException e) {
					record(e);
					note = "raised " + e.getCode() + ": " + e.getMessage();
				}
			}
			Object[] missing;
			try (Connection other = fresh.connect("other", name -> name.equals("VDBC_TCK_NOTE") ? null : System.getenv(name))) {
				missing = expectError("VB004", () -> other.prepare(Kit.program("tck_env")).execute());
			}
			String observed = "env(\"VDBC_TCK_NOTE\") stored " + Json.write(note) + " (the process has "
					+ (processValue == null ? "no such variable" : Json.write(processValue)) + ", the resolver 'from-resolver'); a "
					+ "resolver without the variable: " + missing[1];
			if (!(Boolean) missing[0]) {
				return new String[] {"fail", observed};
			}
			if ("from-resolver".equals(note)) {
				return new String[] {"pass", observed};
			}
			return new String[] {"skip", "not yet in Java: the generated Java runtime's env(name) reads System.getenv, "
					+ "which a driver cannot redirect to the connection's resolver. "
					+ "Observed: " + observed};
		}
	}

	static String[] checkExec2(String url) throws Exception {
		String target = vendorOf(url);
		try (Fresh fresh = new Fresh(url); Connection connection = fresh.connect()) {
			Collector collector = new Collector();
			connection.addListener(collector);
			PreparedStatement prepared = connection.prepare(sampleText(runnableSample(target), target),
					new Connection.PrepareOptions(Connection.ConcealedPolicy.DENY, false));
			List<String> refused = new ArrayList<>();
			for (StatementInfo s : prepared.statements()) {
				if (s.findings().stream().anyMatch(d -> "VC006".equals(d.code()))) {
					refused.add(s.label());
				}
			}
			Object[] raised;
			int plans;
			try (Counting counting = new Counting(target)) {
				raised = expectError("VC006", prepared::execute);
				plans = counting.plans.size();
			}
			long ends = collector.names().stream().filter("statement.end"::equals).count();
			boolean ok = !refused.isEmpty() && (Boolean) raised[0] && plans == 0 && ends == 0;
			return verdict(ok, runnableSample(target) + " under concealed=deny: statements " + refused + " refused (VC006); "
					+ "execute raised " + raised[1] + "; plans the driver received " + plans + "; statement.end events " + ends);
		}
	}

	static String[] checkExec3(String url) throws Exception {
		String target = vendorOf(url);
		try (Fresh fresh = new Fresh(url); Connection connection = fresh.connect()) {
			PreparedStatement prepared = connection.prepare(Kit.program(Kit.choice("order", target)));
			try {
				prepared.execute();
				return new String[] {"fail", "the program did not fail"};
			} catch (VdbcException.Execution error) {
				Throwable cause = error.getCause();
				if (cause instanceof VdbcException c) {
					record(c);
				}
				List<String> completed = new ArrayList<>();
				for (StatementResult r : error.getCompleted()) {
					completed.add(r.label());
				}
				boolean ok = error.getFailedIndex() == 1 && "countMissing".equals(error.getFailedLabel())
						&& completed.equals(List.of("dropItems")) && cause instanceof VdbcException c
						&& c.getCode().equals(error.getCode());
				String reason = "statement 1 (countMissing) failed: Execution " + error.getCode() + ", failed index "
						+ error.getFailedIndex() + ", completed " + completed + ", cause " + (cause == null ? null
								: cause.getClass().getSimpleName() + " " + cause.getMessage());
				return verdict(ok, reason.length() > 400 ? reason.substring(0, 400) : reason);
			}
		}
	}

	/** The lines of a recorder's file as objects (empty when it was not written). */
	static List<Map<String, Object>> recordedLines(Path path) throws IOException {
		List<Map<String, Object>> lines = new ArrayList<>();
		if (Files.isRegularFile(path)) {
			for (String line : Files.readAllLines(path, StandardCharsets.UTF_8)) {
				if (!line.isBlank()) {
					lines.add(Json.parseObject(line));
				}
			}
		}
		return lines;
	}

	static List<Map<String, Object>> statementEnds(List<Map<String, Object>> lines, int from) {
		List<Map<String, Object>> ends = new ArrayList<>();
		for (Map<String, Object> line : lines.subList(Math.min(from, lines.size()), lines.size())) {
			if ("statement.end".equals(line.get("name"))) {
				ends.add(line);
			}
		}
		return ends;
	}

	/**
	 * T-INS-5 (SPEC 13, item 5; check_ins5 of the Python adapter): one statement.end per statement
	 * run with label, construct, kind, outcome and duration; a failing statement with outcome failed, its VDBC code and
	 * the vendor's error type, never its message; a refused program (onError continue on a writing program, VC007)
	 * writes no statement.end.
	 */
	static String[] checkIns5(String url) throws Exception {
		String target = vendorOf(url);
		Path folder = Files.createTempDirectory("vdbc-tck-ins5-");
		Path path = folder.resolve("events.jsonl");
		List<String> problems = new ArrayList<>();
		List<String> labels = new ArrayList<>();
		try (Fresh fresh = new Fresh(url); Connection connection = fresh.connect()) {
			connection.addListener(new org.ftn.vecdsl.vdbc.core.Events.JsonLinesRecorder(path));
			PreparedStatement prepared = connection.prepare(Kit.program(Kit.choice("exec", target)));
			for (StatementInfo info : prepared.statements()) {
				labels.add(info.label());
			}
			prepared.execute();
			List<Map<String, Object>> ends = statementEnds(recordedLines(path), 0);
			List<Object> endLabels = new ArrayList<>();
			for (Map<String, Object> line : ends) {
				endLabels.add(line.get("label"));
			}
			if (!endLabels.equals(new ArrayList<Object>(labels))) {
				problems.add("statement.end labels " + endLabels + ", ran " + labels);
			}
			for (Map<String, Object> line : ends) {
				if (!List.of("ok", "skipped").contains(String.valueOf(line.get("outcome"))) || line.get("duration_ms") == null
						|| line.get("construct") == null || line.get("kind") == null) {
					problems.add("statement.end " + line.get("label") + ": " + Json.write(line));
					break;
				}
			}
			int before = recordedLines(path).size();
			String message = "";
			try {
				connection.prepare(Kit.program(Kit.choice("order", target))).execute();
				problems.add("the order program did not fail");
			} catch (VdbcException.Execution error) {
				Throwable cause = error.getCause();
				if (cause instanceof VdbcException c) {
					for (Diagnostic d : c.getDiagnostics()) {
						if (d.vendor() != null) {
							message = String.valueOf(d.vendor().message());
							break;
						}
					}
				}
			}
			List<Map<String, Object>> failed = new ArrayList<>();
			for (Map<String, Object> line : statementEnds(recordedLines(path), before)) {
				if ("countMissing".equals(line.get("label"))) {
					failed.add(line);
				}
			}
			List<?> codes = failed.size() == 1 && failed.get(0).get("codes") instanceof List<?> l ? l : List.of();
			if (failed.size() != 1 || !"failed".equals(failed.get(0).get("outcome")) || codes.size() < 2
					|| !String.valueOf(codes.get(1)).startsWith("VE") || failed.get(0).get("vendor_error_type") == null) {
				problems.add("the failing statement's line: " + Json.write(failed));
			}
			if (message.length() > 8 && Files.readString(path, StandardCharsets.UTF_8).contains(message)) {
				problems.add("the vendor's error message is in the file");
			}
			before = recordedLines(path).size();
			Object[] refused = expectError("VC007", () -> connection.prepare(Kit.program(Kit.choice("exec", target)))
					.execute(new PreparedStatement.ExecuteOptions(PreparedStatement.OnError.CONTINUE)));
			if (!(Boolean) refused[0]) {
				problems.add("the writing program under onError continue: " + refused[1]);
			}
			int written = statementEnds(recordedLines(path), before).size();
			if (written > 0) {
				problems.add("a refused program wrote " + written + " statement.end lines");
			}
		} finally {
			Adapter.deleteTree(folder);
		}
		String reason = problems.isEmpty() ? labels.size() + " statement.end lines with label, construct, kind, outcome and "
				+ "duration; the failing statement failed with its VE code and the vendor's error type, not its message; "
				+ "the refused program wrote none" : String.join("; ", problems.subList(0, Math.min(4, problems.size())));
		return verdict(problems.isEmpty(), reason.length() > 400 ? reason.substring(0, 400) : reason);
	}

	static String[] checkExec4(String url) throws Exception {
		String target = vendorOf(url);
		try (Fresh fresh = new Fresh(url); Connection connection = fresh.connect()) {
			PreparedStatement prepared = connection.prepare(Kit.program("tck_slow"));
			prepared.execute("dropItems");
			prepared.execute("createItems");
			prepared.setTimeout(100);
			long started = System.nanoTime();
			VdbcException error;
			try {
				prepared.execute("bulkLoad");
				return new String[] {"fail", "the import finished within 100 ms; the check needs a slower statement"};
			} catch (VdbcException e) {
				record(e);
				error = e;
			}
			long elapsed = (System.nanoTime() - started) / 1_000_000;
			prepared.setTimeout(0);
			Object after = prepared.execute("total").value();
			Capabilities.TimeoutEnforcement mode = connection.capabilities().features().orElseThrow().timeout();
			boolean ok = error.getCode().equals("VT000") && error.isTransient()
					&& Errors.apiClass(error).equals("Timeout");
			return verdict(ok, target + " (timeout enforced by the " + mode.name().toLowerCase(Locale.ROOT) + "): a bulk "
					+ "import of 100000 rows with a 100 ms timeout raised " + error.getCode() + " (" + Errors.apiClass(error)
					+ ", transient " + error.isTransient() + ") after " + elapsed + " ms; the connection then counted " + after
					+ " rows");
		}
	}

	static String[] checkExec6(String url, String kase) throws Exception {
		String target = vendorOf(url);
		Capabilities.DriverFeatures features = features(target);
		boolean running = kase.startsWith("running");
		if (running) {
		try (Fresh fresh = new Fresh(url); Connection connection = fresh.connect()) {
			PreparedStatement prepared = connection.prepare(Kit.program("tck_slow"));
			List<String> refusals = new CopyOnWriteArrayList<>();
			Runnable cancel = () -> {
				try {
					prepared.cancel();
					refusals.add("none");
				} catch (VdbcException refused) {
					record(refused);
					refusals.add(refused.getCode());
				}
			};
			{
				prepared.execute("dropItems");
				prepared.execute("createItems");
				Thread timer = new Thread(() -> {
					try {
						Thread.sleep(200);
					} catch (InterruptedException e) {
						return;
					}
					cancel.run();
				});
				timer.start();
				long started = System.nanoTime();
				VdbcException failure = null;
				try {
					prepared.execute("bulkLoad");
				} catch (VdbcException e) {
					record(e);
					failure = e;
				}
				long elapsed = (System.nanoTime() - started) / 1_000_000;
				timer.join();
				Object after = prepared.execute("total").value();
				if (!features.cancel()) {
					boolean ok = refusals.equals(List.of("VC007")) && failure == null && Long.valueOf(100000).equals(after);
					return verdict(ok, target + ": features().cancel false; cancel() during a running import raised "
							+ refusals + " and the import ran to its end (" + after + " rows, "
							+ (failure == null ? "no error" : failure.getCode()) + ")");
				}
				if (failure == null) {
					return new String[] {"fail", "the import finished in " + elapsed + " ms before cancel() stopped it"};
				}
				Throwable cause = failure.getCause();
				String detail = failure.getDiagnostics().isEmpty() ? null : failure.getDiagnostics().get(0).detail();
				boolean vendorCause = cause != null && !(cause instanceof VdbcException);
				boolean ok = failure.getCode().equals("VT002") && failure.isTransient()
						&& Errors.apiClass(failure).equals("Timeout") && vendorCause && "vecdsl.cancelled".equals(detail);
				return verdict(ok, target + ": cancel() 200 ms into a bulk import of 100000 rows: " + failure.getCode() + " ("
						+ Errors.apiClass(failure) + ", transient " + failure.isTransient() + ", detail " + detail + ") after "
						+ elapsed + " ms; cause " + (cause == null ? null : cause.getClass().getName() + ": "
								+ String.valueOf(cause.getMessage()).lines().findFirst().orElse(""))
						+ "; the connection then counted " + after + " rows");
			}
		}
		}
		// not-started: one execution of the whole program on a connection through the counting driver; a listener calls
		// cancel() when createItems (statement 1) has ended, before bulkLoad starts
		try (Fresh fresh = new Fresh(url); Counting counting = new Counting(target);
				Connection counted = Adapter.Reg.R.connect(fresh.instance(), Map.of(), System::getenv)) {
			PreparedStatement p = counted.prepare(Kit.program("tck_slow"));
			List<String> labels = new ArrayList<>();
			for (StatementInfo s : p.statements()) {
				labels.add(s.label());
			}
			List<String> refusals = new CopyOnWriteArrayList<>();
			counted.addListener(new Collector() {
				@Override
				public void onEvent(Event event) {
					if ("statement.end".equals(event.name()) && Integer.valueOf(1).equals(event.statementIndex())) {
						try {
							p.cancel();
							refusals.add("none");
						} catch (VdbcException refused) {
							record(refused);
							refusals.add(refused.getCode());
						}
					}
				}
			});
			VdbcException.Execution stopped = null;
			try {
				p.execute();
			} catch (VdbcException.Execution error) {
				if (error.getCause() instanceof VdbcException inner) {
					record(inner);
				}
				stopped = error;
			}
			List<String> received = new ArrayList<>();
			for (StatementPlan plan : counting.plans) {
				received.add(plan.label());
			}
			Object after = p.execute("total").value();
			if (!features.cancel()) {
				boolean ok = refusals.equals(List.of("VC007")) && stopped == null && received.equals(labels);
				return verdict(ok, target + ": features().cancel false; cancel() between two statements raised " + refusals
						+ " and the execution ran " + received + " (" + after + " rows)");
			}
			if (stopped == null) {
				return new String[] {"fail", "the execution was not stopped; the driver received " + received};
			}
			Throwable inner = stopped.getCause();
			List<String> completed = new ArrayList<>();
			for (StatementResult r : stopped.getCompleted()) {
				completed.add(r.label());
			}
			boolean ok = stopped.getCode().equals("VT002") && stopped.isTransient()
					&& "bulkLoad".equals(stopped.getFailedLabel()) && completed.equals(List.of("dropItems", "createItems"))
					&& inner instanceof VdbcException i && i.getCode().equals("VT002") && i.getCause() == null
					&& received.equals(List.of("dropItems", "createItems")) && Long.valueOf(0).equals(after);
			return verdict(ok, target + ": cancel() after createItems ended, in one execution of " + labels + ": Execution "
					+ stopped.getCode() + " (transient " + stopped.isTransient() + ") at " + stopped.getFailedLabel()
					+ ", completed " + completed + "; the statement's error "
					+ (inner instanceof VdbcException i ? i.getCode() : String.valueOf(inner)) + " has no vendor cause "
					+ (inner != null && inner.getCause() == null) + "; plans the driver received " + received + "; then "
					+ after + " rows");
		}
	}

	static String[] checkExec5(String url) throws Exception {
		String target = vendorOf(url);
		try (Fresh fresh = new Fresh(url); Connection connection = fresh.connect()) {
			Object[] refused = expectError("VC007", () -> connection.prepare(Kit.program("tck_exec"))
					.execute(new PreparedStatement.ExecuteOptions(PreparedStatement.OnError.CONTINUE)));
			String readonly = Kit.choice("readonly", target);
			ExecutionResult executed = connection.prepare(Kit.program(readonly))
					.execute(new PreparedStatement.ExecuteOptions(PreparedStatement.OnError.CONTINUE));
			List<ExecutionResult.Entry> entries = executed.entries();
			List<String> kinds = new ArrayList<>();
			for (ExecutionResult.Entry e : entries) {
				if (e.result() != null) {
					kinds.add(e.result().kind().name());
				}
			}
			boolean ok = (Boolean) refused[0] && entries.size() == 3 && entries.stream().allMatch(e -> e.result() != null);
			return verdict(ok, "onError continue on tck_exec (writes, schema changes): " + refused[1] + "; on " + readonly
					+ " (three list statements): " + entries.size() + " positions, kinds " + kinds);
		}
	}

	static String[] checkRs3(String url) {
		String target = vendorOf(url);
		String source = switch (target) {
		case "duckdb", "pgvector" -> "SQL";
		case "qdrant" -> "Qdrant's point groups and the runtime";
		case "vespa" -> "Vespa's grouping and the runtime";
		case "oracledb" -> "SQL";
		case "pinecone" -> "the runtime; Pinecone has no grouping or aggregation";
		case "mongodb" -> "the pipelines' $group and $facet stages; boost, mmr and a hybrid search's result-shape "
				+ "clauses run in the shared module";
		case "milvus" -> "Milvus's grouping search and the runtime";
		case "elasticsearch" -> "Elasticsearch's collapse and aggregations";
		case "opensearch" -> "OpenSearch's collapse and aggregations; only a hybrid search's result-shape clauses run in Shapes";
		case "redis" -> "the Query Engine's FT.AGGREGATE and the runtime";
		default -> "the runtime's own grouping";
		};
		return new String[] {"skip", target + " is not wired to the shared result-shape module (SHAPES): its groups, "
				+ "totals and aggregations come from the generated code (" + source + "), so the module's fixture does not "
				+ "apply; T-RS-1 compares the grouped and totalled statements of the full samples instead"};
	}

	static String[] checkRs4(String url) throws Exception {
		String target = vendorOf(url);
		try (Fresh fresh = new Fresh(url); Connection connection = fresh.connect()) {
			boolean declared = connection.capabilities().features().orElseThrow().nativeScore();
			Object[] request = expectError("VC007", () -> connection.prepare(sampleText(runnableSample(target), target),
					new Connection.PrepareOptions(Connection.ConcealedPolicy.ALLOW, true)));
			ExecutionResult executed = runSteps(connection, sampleText(runnableSample(target), target), null);
			List<Double> natives = new ArrayList<>();
			for (StatementResult r : executed.results()) {
				if (r.kind() == StatementResult.Kind.ROWS) {
					for (Hit h : r.rows()) {
						natives.add(h.nativeScore());
					}
				}
			}
			boolean ok = !declared && (Boolean) request[0] && natives.stream().allMatch(n -> n == null);
			return verdict(ok, "features().nativeScore " + declared + "; prepare(nativeScore true) raised " + request[1] + "; "
					+ natives.size() + " hits without a native score");
		}
	}

	static String[] checkRs5(String url) throws Exception {
		String target = vendorOf(url);
		try (Fresh fresh = new Fresh(url); Connection connection = fresh.connect()) {
			PreparedStatement prepared = connection.prepare(sampleText(runnableSample(target), target));
			ExecutionResult executed = prepared.execute();
			List<String> problems = new ArrayList<>();
			int compared = 0;
			for (StatementResult result : executed.results()) {
				if (result.kind() != StatementResult.Kind.ROWS) {
					continue;
				}
				List<ResultSet.ColumnInfo> declared = prepared.columns(result.label());
				List<ResultSet.ColumnInfo> got = result.rows().columns();
				Set<String> names = new LinkedHashSet<>();
				for (ResultSet.ColumnInfo c : declared) {
					names.add(c.name());
				}
				Set<String> fields = new TreeSet<>();
				for (Hit h : result.rows()) {
					fields.addAll(h.fields().keySet());
				}
				compared++;
				if (!declared.equals(got) || !names.containsAll(fields)) {
					problems.add(result.label() + ": prepared " + declared + ", result " + got + ", fields " + fields);
				}
			}
			if (!problems.isEmpty() || compared == 0) {
				return new String[] {"fail", String.join("; ", problems.subList(0, Math.min(3, problems.size())))};
			}
			return new String[] {"pass", compared + " ROWS statements of " + runnableSample(target) + ": columns() before "
					+ "execution equal the result's columns, and every hit's fields are among them"};
		}
	}

	static String[] checkCap4(String url) throws Exception {
		String target = vendorOf(url);
		Capabilities.DriverFeatures features = features(target);
		List<String> notes = new ArrayList<>();
		List<String> problems = new ArrayList<>();
		if (features.transactions() != Capabilities.Transactions.NONE) {
			problems.add("transactions " + features.transactions());
		}
		if (features.streaming()) {
			problems.add("streaming is not false");
		}
		if (features.async() != Capabilities.AsyncStyle.NONE) {
			problems.add("async " + features.async() + " (Java is synchronous, SPEC 11)");
		}
		try (Fresh fresh = new Fresh(url); Connection connection = fresh.connect()) {
			PreparedStatement prepared = connection.prepare(Kit.program("tck_slow"));
			prepared.execute("dropItems");
			prepared.execute("createItems");
			if (features.cancel()) {
				Thread timer = new Thread(() -> {
					try {
						Thread.sleep(200);
						prepared.cancel();
					} catch (InterruptedException e) {
						Thread.currentThread().interrupt();
					}
				});
				timer.start();
				try {
					prepared.execute("bulkLoad");
					problems.add("cancel() did not stop the import");
				} catch (VdbcException error) {
					record(error);
					notes.add("cancel() stopped a running import (" + error.getCode() + ": "
							+ String.valueOf(error.getMessage()).lines().findFirst().orElse("") + ")");
				}
				timer.join();
			} else {
				Object[] outcome = expectError("VC007", prepared::cancel);
				notes.add("cancel() raised " + outcome[1]);
				if (!(Boolean) outcome[0]) {
					problems.add("cancel() did not raise VC007");
				}
			}
			Object[] outcome = expectError("VC007", () -> connection.prepare(Kit.program("tck_exec"),
					new Connection.PrepareOptions(Connection.ConcealedPolicy.ALLOW, true)));
			if (!features.nativeScore() && !(Boolean) outcome[0]) {
				problems.add("native score requested without the feature did not raise VC007");
			}
			notes.add("nativeScore " + features.nativeScore() + " (prepare with it: " + outcome[1] + ")");
		}
		notes.add("timeout " + features.timeout() + " (T-EXEC-4 exercises it), streaming false, transactions none, async "
				+ "none (the Java API is synchronous), windowedTotals " + features.windowedTotals());
		return problems.isEmpty() ? new String[] {"pass", String.join("; ", notes)}
				: new String[] {"fail", String.join("; ", problems)};
	}

	static String[] checkErr1(String url) throws Exception {
		String target = vendorOf(url);
		try (Fresh fresh = new Fresh(url); Connection connection = fresh.connect()) {
			PreparedStatement prepared = connection.prepare(Kit.program(Kit.choice("order", target)));
			try {
				prepared.execute("countMissing");
				return new String[] {"fail", "counting a missing table did not fail"};
			} catch (VdbcException error) {
				record(error);
				Throwable cause = error.getCause();
				Diagnostic first = error.getDiagnostics().isEmpty() ? null : error.getDiagnostics().get(0);
				Diagnostic.VendorDetail vendor = first == null ? null : first.vendor();
				boolean ok = cause != null && vendor != null && String.valueOf(cause.getMessage()).equals(vendor.message())
						&& vendor.message().equals(error.getMessage()) && vendor.exceptionType().equals(cause.getClass().getName())
						&& first.source() == Diagnostic.Source.VENDOR && error.getCode().startsWith("VE");
				return verdict(ok, target + ": " + error.getCode() + " (" + Errors.apiClass(error) + "); cause "
						+ (cause == null ? null : cause.getClass().getName()) + "; vendor code "
						+ (vendor == null ? null : vendor.code()) + "; message kept verbatim: "
						+ (vendor != null && cause != null && vendor.message().equals(String.valueOf(cause.getMessage()))) + ": "
						+ Json.write(String.valueOf(cause == null ? null : cause.getMessage()).lines().findFirst().orElse("")));
			}
		}
	}

	static String[] checkSec2(String url) throws Exception {
		String tricky = Kit.tricky();
		String target = vendorOf(url);
		try (Fresh fresh = new Fresh(url); Connection connection = fresh.connect()) {
			PreparedStatement prepared = connection.prepare(Kit.program(Kit.choice("exec", target)));
			prepared.bind("title", tricky);
			ExecutionResult executed = prepared.execute();
			List<Hit> found = hits(executed.get("findBound"));
			prepared.bind("title", "' OR '1'='1");
			List<Hit> none = hits(prepared.execute("findBound"));
			Object total = executed.get("total").value();
			boolean ok = found.size() == 1 && tricky.equals(found.get(0).fields().get("title"))
					&& Long.valueOf(3).equals(asLong(found.get(0).key())) && none.isEmpty() && Long.valueOf(3).equals(total);
			return verdict(ok, "bound " + Json.write(tricky) + ": stored and matched " + found.size() + " row(s), title equal "
					+ ok + "; an injection attempt matched " + none.size() + " rows; count " + total);
		}
	}

	static Long asLong(Object key) {
		return key instanceof Number n ? n.longValue() : null;
	}

	static String[] checkSec3(String url) throws Exception {
		String literal = Kit.literal();
		try (Fresh fresh = new Fresh(url); Connection connection = fresh.connect()) {
			ExecutionResult executed = runSteps(connection, Kit.program("tck_literals"), null);
			List<Hit> found = hits(executed.get("findLiteral"));
			List<Object> stored = new ArrayList<>();
			for (Hit h : executed.get("everything").rows()) {
				stored.add(h.fields().get("title"));
			}
			boolean ok = found.size() == 1 && literal.equals(found.get(0).fields().get("title")) && stored.contains(literal);
			return verdict(ok, "the program literal " + Json.write(literal) + " (quotes, backslash, braces, $1, %s) was stored "
					+ "and matched literally: " + ok);
		}
	}

	/**
	 * T-SPI-1: the plan's collections against what the generated code passes to the runtime for the same statement.
	 * The Python adapter wraps the runtime's functions during one execution; the Java runtime's static methods cannot
	 * be wrapped, so the adapter reads the arguments where the generated code writes them: the statement's method in
	 * the generated module the core compiled (found in the module cache by IR hash, target and host), checked for every
	 * plan the driver received. DuckDB: the collection's quoted name in the method's SQL texts; LanceDB: name,
	 * key and vector fields with their metrics of every {@code "table", args(...)} argument. pgvector as DuckDB; Qdrant
	 *: the rules of the Python adapter's qdrant_spi1 over every runtime call of the method,
	 * {@code name(client, args(...))}: the {@code collection} argument's name, key and stored vectors, the searched
	 * {@code field} and {@code metric}, and the vectors of a created collection with their size and distance.
	 */
	@SuppressWarnings("unchecked")
	static String[] checkSpi1(String url) throws Exception {
		String target = vendorOf(url);
		List<String> problems = new ArrayList<>();
		int executed = 0;
		try (Fresh fresh = new Fresh(url); Counting counting = new Counting(target);
				Connection connection = Adapter.Reg.R.connect(fresh.instance(), Map.of(), System::getenv)) {
			PreparedStatement prepared = connection.prepare(sampleText(runnableSample(target), target));
			String irHash = String.valueOf(((org.ftn.vecdsl.vdbc.core.PreparedImpl) prepared).irHash());
			String source = moduleSource(irHash, target);
			if (source == null) {
				return new String[] {"fail", "the generated Java module of the program (IR hash " + irHash + ") is not in the "
						+ "module cache " + Adapter.cacheDir};
			}
			Map<String, String> methods = methods(source);
			for (StatementInfo statement : prepared.statements()) {
				if (statement.kind() == StatementResult.Kind.SKIPPED) {
					continue;
				}
				int before = counting.plans.size();
				prepared.execute(statement.index());
				executed++;
				StatementPlan plan = counting.plans.size() > before ? counting.plans.get(counting.plans.size() - 1) : null;
				if (plan == null) {
					problems.add(statement.label() + ": the driver received no plan");
					continue;
				}
				String body = methods.getOrDefault(statement.label(), methods.get(camel(statement.label())));
				if (body == null && target.equals("redis")) { // a label that names a runtime
					body = methods.get(statement.label() + "_"); // function gets a "_", as on Elasticsearch
				}
				if (body == null && target.equals("opensearch")) { // a label that names a runtime
					body = methods.get(statement.label() + "_"); // function gets a "_", as on Elasticsearch
				}
				if (body == null && target.equals("elasticsearch")) { // JAVA_DRIVER_ELASTICSEARCH_SPI1_METHOD:
					body = methods.get(statement.label() + "_"); // a label that names a runtime function gets a "_"
				}
				if (body == null && PineconeOracledb.handlesTarget(target)) {
					body = methods.get(statement.label() + "_"); // a label that names a runtime function gets a "_"
				}
				if (body == null && MongodbVespa.handlesTarget(target)) {
					body = methods.get(statement.label() + "_"); // a label that names a runtime function gets a "_"
				}
				if (body == null) {
					problems.add(statement.label() + ": no generated method");
					continue;
				}
				for (StatementPlan.CollectionInfo info : plan.collections().values()) {
					if (PineconeOracledb.handlesTarget(target)) {
						problems.addAll(PineconeOracledb.spi1(target, plan.label(), info, body));
						continue;
					}
					if (target.equals("vespa")) {
						problems.addAll(MongodbVespa.spi1(target, plan.label(), info, body));
						continue;
					}
					if (target.equals("mongodb")) {
						problems.addAll(MongodbVespa.spi1(target, plan.label(), info, body));
						continue;
					}
					if (ChromaWeaviate.handles(target)) {
						problems.addAll(ChromaWeaviate.spi1(target, plan.label(), info, body));
						continue;
					}
					if (target.equals("milvus")) {
						problems.addAll(MilvusElasticsearch.spi1(target, plan.label(), info, body));
						continue;
					}
					if (target.equals("elasticsearch")) {
						problems.addAll(MilvusElasticsearch.spi1(target, plan.label(), info, body));
						continue;
					}
					if (target.equals("opensearch")) {
						problems.addAll(OpenSearchRedis.spi1(target, plan.label(), info, body));
						continue;
					}
					if (target.equals("redis")) {
						problems.addAll(OpenSearchRedis.spi1(target, plan.label(), info, body));
						continue;
					}
					if (target.equals("qdrant")) {
						problems.addAll(qdrantSpi1(plan.label(), info, calls(body)));
						continue;
					}
					if (target.equals("duckdb") || target.equals("pgvector")) {
						if (!body.contains("\\\"" + info.name() + "\\\"") && !body.contains(info.name())) {
							problems.add(plan.label() + ": collection " + info.name() + " not in the generated SQL");
						}
						continue;
					}
					for (Map<String, Object> table : tables(body)) {
						if (!info.name().equals(table.get("name"))) {
							continue;
						}
						if (table.containsKey("key") && !info.keyField().equals(table.get("key"))) {
							problems.add(plan.label() + ": key " + table.get("key") + " vs plan " + info.keyField());
						}
						if (table.get("vectors") instanceof Map<?, ?> vectors) {
							if (!vectors.keySet().equals(info.vectorFields().keySet())) {
								problems.add(plan.label() + ": vectors " + vectors.keySet() + " vs plan " + info.vectorFields().keySet());
							}
							for (Map.Entry<?, ?> v : vectors.entrySet()) {
								Map<String, Object> field = info.vectorFields().get(String.valueOf(v.getKey()));
								if (field == null || !String.valueOf(field.get("metric")).equals(String.valueOf(v.getValue()))) {
									problems.add(plan.label() + ": metric of " + v.getKey());
								}
							}
						}
					}
				}
			}
		}
		String how = target.equals("duckdb") || target.equals("pgvector")
				? "the collection's quoted name in every generated SQL text"
				: target.equals("qdrant") ? "name, key, vector fields, metrics and dimensions of every `collection` argument "
						+ "and created collection" : "name, key and vector fields with their metrics of every `table` argument";
		if (target.equals("redis")) {
			how = OpenSearchRedis.how(target);
		}
		if (target.equals("opensearch")) {
			how = OpenSearchRedis.how(target);
		}
		if (target.equals("elasticsearch")) {
			how = MilvusElasticsearch.how(target);
		}
		if (target.equals("milvus")) {
			how = MilvusElasticsearch.how(target);
		}
		if (ChromaWeaviate.handles(target)) {
			how = ChromaWeaviate.how(target);
		}
		if (PineconeOracledb.handlesTarget(target)) {
			how = PineconeOracledb.how(target);
		}
		if (MongodbVespa.handlesTarget(target)) {
			how = MongodbVespa.how(target);
		}
		if (!problems.isEmpty()) {
			return new String[] {"fail", String.join("; ", problems.subList(0, Math.min(4, problems.size())))};
		}
		return new String[] {"pass", executed + " statements of " + runnableSample(target) + ": the plans' collections match "
				+ how + " (read from the statement's generated Java method)"};
	}

	static String camel(String label) {
		return label == null ? "" : label;
	}

	/** A file of the generated Java module in the adapter's module cache whose path ends with the name, or null. */
	static String moduleFile(String irHash, String target, String name) throws IOException {
		if (Adapter.cacheDir == null || !Files.isDirectory(Adapter.cacheDir)) {
			return null;
		}
		try (DirectoryStream<Path> folders = Files.newDirectoryStream(Adapter.cacheDir)) {
			for (Path folder : folders) {
				Path manifest = folder.resolve("vecdsl-manifest.json");
				if (!Files.isRegularFile(manifest)) {
					continue;
				}
				Map<String, Object> m = Json.parseObject(Files.readString(manifest, StandardCharsets.UTF_8));
				if (!irHash.equals(m.get("irHash")) || !target.equals(m.get("target")) || !"java".equals(m.get("lang"))) {
					continue;
				}
				for (Object item : (List<?>) m.get("files")) {
					String path = String.valueOf(((Map<?, ?>) item).get("path"));
					if (path.endsWith("/" + name) || path.equals(name)) {
						return Files.readString(folder.resolve(path), StandardCharsets.UTF_8);
					}
				}
			}
		}
		return null;
	}

	/** The program class of the generated Java module in the adapter's module cache, or null. */
	static String moduleSource(String irHash, String target) throws IOException {
		if (Adapter.cacheDir == null || !Files.isDirectory(Adapter.cacheDir)) {
			return null;
		}
		try (DirectoryStream<Path> folders = Files.newDirectoryStream(Adapter.cacheDir)) {
			for (Path folder : folders) {
				Path manifest = folder.resolve("vecdsl-manifest.json");
				if (!Files.isRegularFile(manifest)) {
					continue;
				}
				Map<String, Object> m = Json.parseObject(Files.readString(manifest, StandardCharsets.UTF_8));
				if (!irHash.equals(m.get("irHash")) || !target.equals(m.get("target")) || !"java".equals(m.get("lang"))) {
					continue;
				}
				for (Object item : (List<?>) m.get("files")) {
					String path = String.valueOf(((Map<?, ?>) item).get("path"));
					if (target.equals("opensearch") && path.endsWith("/Shapes.java")) { // JAVA_DRIVER_OPENSEARCH_SHAPES_SOURCE:
						continue; // the shared result-shape module is not the program
					}
					if (path.endsWith(".java") && !path.endsWith("Runtime.java")) {
						return Files.readString(folder.resolve(path), StandardCharsets.UTF_8);
					}
				}
			}
		}
		return null;
	}

	private static final Pattern METHOD = Pattern.compile("(?m)^    public [\\w<>, ?]+ (\\w+)\\(([^)]*)\\) \\{\\s*$");

	/** The generated program's instance methods by name, each with its body. */
	static Map<String, String> methods(String source) {
		Map<String, String> out = new LinkedHashMap<>();
		Matcher m = METHOD.matcher(source);
		List<int[]> starts = new ArrayList<>();
		List<String> names = new ArrayList<>();
		while (m.find()) {
			starts.add(new int[] {m.start(), m.end()});
			names.add(m.group(1));
		}
		for (int i = 0; i < starts.size(); i++) {
			int end = source.indexOf("\n    }\n", starts.get(i)[1]);
			out.put(names.get(i), source.substring(starts.get(i)[1], end < 0 ? source.length() : end));
		}
		return out;
	}

	private static final Pattern CALL = Pattern.compile("(\\w+)\\(\\s*client,\\s*args\\(");
	static final Map<String, String> QDRANT_DISTANCE = Map.of("cosine", "Cosine", "dot", "Dot", "euclidean", "Euclid", "l2",
			"Euclid", "manhattan", "Manhattan");

	/** The runtime calls of a generated method body, {@code name(client, args(...))}, each as its argument map and "call". */
	static List<Map<String, Object>> calls(String body) {
		List<Map<String, Object>> out = new ArrayList<>();
		Matcher m = CALL.matcher(body);
		while (m.find()) {
			int[] at = {m.end()};
			Map<String, Object> call = new LinkedHashMap<>(argsAt(body, at));
			call.put("call", m.group(1));
			out.add(call);
		}
		return out;
	}

	static String unquoted(Object value) {
		return value == null ? null : String.valueOf(value);
	}

	/**
	 * The plan's collection against the Qdrant runtime calls of one statement, the rules of the Python adapter's
	 * qdrant_spi1: the {@code collection} map (name, key, stored vectors: a sparse field Qdrant computes from a text
	 * index may be absent, nothing else may), the searched field and metric, and the vectors of a created collection.
	 */
	@SuppressWarnings("unchecked")
	static List<String> qdrantSpi1(String label, StatementPlan.CollectionInfo info, List<Map<String, Object>> calls) {
		List<String> problems = new ArrayList<>();
		for (Map<String, Object> call : calls) {
			if (call.get("collection") instanceof Map<?, ?> m && info.name().equals(m.get("name"))) {
				Map<String, Object> collection = (Map<String, Object>) m;
				if (!info.keyField().equals(collection.get("key"))) {
					problems.add(label + ": key " + collection.get("key") + " vs plan " + info.keyField());
				}
				if (collection.get("vectors") instanceof List<?> vectors) {
					Set<String> passed = new TreeSet<>();
					for (Object v : vectors) {
						passed.add(String.valueOf(v));
					}
					if (!info.vectorFields().keySet().containsAll(passed)) {
						problems.add(label + ": vectors " + passed + " vs plan " + new TreeSet<>(info.vectorFields().keySet()));
					}
					for (Map.Entry<String, Map<String, Object>> f : info.vectorFields().entrySet()) {
						boolean sparse = String.valueOf(f.getValue().get("type")).toLowerCase(Locale.ROOT).contains("sparse");
						if (!passed.contains(f.getKey()) && !sparse) {
							problems.add(label + ": dense vector field " + f.getKey() + " of the plan not passed");
						}
					}
				}
				String searched = unquoted(call.get("field"));
				String metric = unquoted(call.get("metric"));
				if (searched != null && metric != null && info.vectorFields().containsKey(searched)) {
					String planned = String.valueOf(info.vectorFields().get(searched).get("metric")).toLowerCase(Locale.ROOT);
					if (!planned.equals(metric.toLowerCase(Locale.ROOT))) {
						problems.add(label + ": metric " + metric + " of " + searched + " vs plan " + planned);
					}
				}
			}
			if ("createCollection".equals(call.get("call")) && info.name().equals(call.get("name"))
					&& call.get("vectors") instanceof Map<?, ?> created) {
				for (Map.Entry<?, ?> v : created.entrySet()) {
					Map<String, Object> field = info.vectorFields().get(String.valueOf(v.getKey()));
					Map<String, Object> params = v.getValue() instanceof Map<?, ?> pm ? (Map<String, Object>) pm : Map.of();
					if (field == null) {
						problems.add(label + ": created vector " + v.getKey() + " is not a vector field of the plan");
						continue;
					}
					if (!String.valueOf(params.get("size")).equals(String.valueOf(field.get("dimension")))) {
						problems.add(label + ": size of " + v.getKey() + " " + params.get("size") + " vs plan " + field.get("dimension"));
					}
					String wanted = QDRANT_DISTANCE.get(String.valueOf(field.get("metric")).toLowerCase(Locale.ROOT));
					if (wanted != null && !wanted.equals(params.get("distance"))) {
						problems.add(label + ": distance of " + v.getKey() + " " + params.get("distance") + " vs plan " + wanted);
					}
				}
			}
		}
		return problems;
	}

	private static final Pattern TABLE = Pattern.compile("\"table\",\\s*args\\(");

	/** The {@code "table", args(...)} arguments of a LanceDB method body as maps (strings and nested args only). */
	static List<Map<String, Object>> tables(String body) {
		List<Map<String, Object>> out = new ArrayList<>();
		Matcher m = TABLE.matcher(body);
		while (m.find()) {
			int[] at = {m.end()};
			out.add(argsAt(body, at));
		}
		return out;
	}

	/** Parses {@code "k", v, ...)} starting after "args(" (v a string, a number, or a nested args(...)). */
	static Map<String, Object> argsAt(String text, int[] at) {
		Map<String, Object> out = new LinkedHashMap<>();
		List<Object> items = new ArrayList<>();
		while (at[0] < text.length()) {
			skipSpace(text, at);
			char c = text.charAt(at[0]);
			if (c == ')') {
				at[0]++;
				break;
			}
			if (c == ',') {
				at[0]++;
				continue;
			}
			if (c == '"') {
				int end = at[0] + 1;
				StringBuilder s = new StringBuilder();
				while (text.charAt(end) != '"') {
					if (text.charAt(end) == '\\') {
						end++;
					}
					s.append(text.charAt(end));
					end++;
				}
				at[0] = end + 1;
				items.add(s.toString());
			} else if (text.startsWith("args(", at[0])) {
				at[0] += 5;
				items.add(argsAt(text, at));
			} else if (text.startsWith("list(", at[0])) {
				at[0] += 5;
				items.add(listAt(text, at));
			} else {
				int depth = 0;
				int start = at[0];
				while (at[0] < text.length()) {
					char d = text.charAt(at[0]);
					if (d == '(') {
						depth++;
					} else if (d == ')') {
						if (depth == 0) {
							break;
						}
						depth--;
					} else if (d == ',' && depth == 0) {
						break;
					}
					at[0]++;
				}
				items.add(text.substring(start, at[0]).strip());
			}
		}
		for (int i = 0; i + 1 < items.size(); i += 2) {
			out.put(String.valueOf(items.get(i)), items.get(i + 1));
		}
		return out;
	}

	/** Parses {@code v, ...)} starting after "list(" into the list of its values (as argsAt reads them). */
	static List<Object> listAt(String text, int[] at) {
		Map<String, Object> pairs = new LinkedHashMap<>();
		List<Object> out = new ArrayList<>();
		// read the values as argsAt does, one per slot: a pair map of index to value
		int index = 0;
		while (at[0] < text.length()) {
			skipSpace(text, at);
			char c = text.charAt(at[0]);
			if (c == ')') {
				at[0]++;
				break;
			}
			if (c == ',') {
				at[0]++;
				continue;
			}
			String one = String.valueOf(index++);
			StringBuilder wrapped = new StringBuilder("\"").append(one).append("\", ");
			int start = at[0];
			int depth = 0;
			boolean quoted = false;
			while (at[0] < text.length()) {
				char d = text.charAt(at[0]);
				if (quoted) {
					if (d == '\\') {
						at[0]++;
					} else if (d == '"') {
						quoted = false;
					}
				} else if (d == '"') {
					quoted = true;
				} else if (d == '(') {
					depth++;
				} else if (d == ')') {
					if (depth == 0) {
						break;
					}
					depth--;
				} else if (d == ',' && depth == 0) {
					break;
				}
				at[0]++;
			}
			wrapped.append(text, start, at[0]).append(")");
			int[] inner = {0};
			pairs.putAll(argsAt(wrapped.toString(), inner));
		}
		out.addAll(pairs.values());
		return out;
	}

	private static void skipSpace(String text, int[] at) {
		while (at[0] < text.length() && Character.isWhitespace(text.charAt(at[0]))) {
			at[0]++;
		}
	}

	/**
	 * T-SPI-2: a refusal the runtime raises at execution surfaces as VC003 with the runtime's message. The Python
	 * adapter patches a runtime function; the Java adapter injects the refusal through a driver of its own whose
	 * execute raises the runtime's own UnsupportedFeature (the generated module's class, built by reflection), the
	 * exception the driver turns into a RuntimeRefusal.
	 */
	static String[] checkSpi2(String url) throws Exception {
		String target = vendorOf(url);
		String message = "a value the generator could not see is not supported for target " + target;
		try (Fresh fresh = new Fresh(url); Counting counting = new Counting(target) {
			@Override
			public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
					ExecutionContext context) {
				if ("total".equals(plan.label())) {
					return inner.execute(session, refusing(plan, message), bindings, context);
				}
				return super.execute(session, plan, bindings, context);
			}
		}; Connection connection = Adapter.Reg.R.connect(fresh.instance(), Map.of(), System::getenv)) {
			PreparedStatement prepared = connection.prepare(Kit.program("tck_exec"));
			prepared.execute("dropItems");
			prepared.execute("createItems");
			Object[] raised = expectError("VC003", () -> prepared.execute("total"));
			boolean same = false;
			try {
				prepared.execute("total");
			} catch (VdbcException error) {
				Adapter.log("T-SPI-2: " + error.getMessage() + " / cause " + error.getCause());
				same = message.equals(error.getMessage()) && error.getCause() != null
						&& error.getCause().getClass().getSimpleName().equals("UnsupportedFeature");
			}
			return verdict((Boolean) raised[0] && same, "injected runtime refusal in the plan of total: execute raised "
					+ raised[1] + ", the runtime's message and exception kept: " + same + " (" + counting.plans.size()
					+ " plans reached the driver)");
		}
	}

	/** A plan whose compiled method raises the generated runtime's own UnsupportedFeature with the message. */
	static StatementPlan refusing(StatementPlan plan, String message) {
		java.lang.invoke.MethodHandle raising;
		try {
			raising = java.lang.invoke.MethodHandles.lookup().findStatic(Execute.class, "refuse",
					java.lang.invoke.MethodType.methodType(Object.class, String.class, Object.class, Map.class));
		} catch (ReflectiveOperationException e) {
			throw new IllegalStateException(e);
		}
		java.lang.invoke.MethodHandle compiled = java.lang.invoke.MethodHandles.insertArguments(raising, 0, message);
		return new StatementPlan() {
			@Override
			public int index() {
				return plan.index();
			}

			@Override
			public String label() {
				return plan.label();
			}

			@Override
			public String construct() {
				return plan.construct();
			}

			@Override
			public StatementResult.Kind kind() {
				return plan.kind();
			}

			@Override
			public Map<String, Object> ir() {
				return plan.ir();
			}

			@Override
			public Map<String, CollectionInfo> collections() {
				return plan.collections();
			}

			@Override
			public List<String> parameters() {
				return plan.parameters();
			}

			@Override
			public List<org.ftn.vecdsl.vdbc.ProvenanceEntry> provenance() {
				return plan.provenance();
			}

			@Override
			public java.lang.invoke.MethodHandle compiled() {
				return compiled;
			}
		};
	}

	/** The runtime function the statement calls, refusing: the runtime's own UnsupportedFeature (its unsupported()). */
	@SuppressWarnings("unused")
	private static Object refuse(String message, Object runtimeClient, Map<?, ?> bindings) throws Throwable {
		Class<?> runtime = null;
		runtime = ChromaWeaviate.runtimeFor(runtimeClient, message); // the
		// Weaviate runtime client is the SDK's WeaviateClient, not a runtime's nested Client
		if (MilvusElasticsearch.isMilvus(runtimeClient)) { // the Milvus runtime client
			runtime = Class.forName(runtimeOf(message)); // is the MilvusClientV2 itself, not a runtime's nested Client
		}
		if (runtimeClient instanceof Function<?, ?>) {
			runtime = Class.forName(runtimeOf(message));
		}
		Class<?> owner = runtime != null ? runtime : runtimeClient.getClass().getEnclosingClass();
		Method unsupported = owner.getMethod("unsupported", String.class, String.class);
		String vendor = message.substring(message.lastIndexOf(' ') + 1);
		String feature = message.substring(0, message.indexOf(" is not supported for target "));
		throw (Throwable) unsupported.invoke(null, vendor, feature);
	}

	/** The driver's shipped runtime class (its UnsupportedFeature is the runtime's own type). */
	static String runtimeOf(String message) {
		String vendor = message.substring(message.lastIndexOf(' ') + 1);
		String stem = Character.toUpperCase(vendor.charAt(0)) + vendor.substring(1);
		if (vendor.equals("opensearch")) { // the runtime class is OpenSearchRuntime
			stem = "OpenSearch";
		}
		return "org.ftn.vecdsl.vdbc.driver." + vendor + ".runtime." + stem + "Runtime";
	}

	static String[] checkSpi3(String url) throws Exception {
		String target = vendorOf(url);
		List<Integer> refused = new ArrayList<>();
		List<Integer> allowed = new ArrayList<>();
		Set<Integer> received = new TreeSet<>();
		try (Fresh fresh = new Fresh(url); Counting counting = new Counting(target);
				Connection connection = Adapter.Reg.R.connect(fresh.instance(), Map.of(), System::getenv)) {
			PreparedStatement prepared = connection.prepare(sampleText(runnableSample(target), target),
					new Connection.PrepareOptions(Connection.ConcealedPolicy.DENY, false));
			for (StatementInfo s : prepared.statements()) {
				if (s.findings().stream().anyMatch(d -> REFUSALS.contains(d.code()))) {
					refused.add(s.index());
				} else if (s.kind() != StatementResult.Kind.SKIPPED) {
					allowed.add(s.index());
				}
			}
			for (StatementInfo s : prepared.statements()) {
				try {
					prepared.execute(s.index());
				} catch (VdbcException error) {
					record(error);
				}
			}
			for (StatementPlan plan : counting.plans) {
				received.add(plan.index());
			}
		}
		Set<Integer> overlap = new TreeSet<>(received);
		overlap.retainAll(refused);
		boolean ok = !refused.isEmpty() && overlap.isEmpty() && allowed.containsAll(received);
		return verdict(ok, "every statement of " + runnableSample(target) + " executed one by one under concealed=deny: "
				+ "refused " + refused + ", plans the driver received " + received);
	}

	/** The Execute part of T-ERR-2: the codes raised through a driver have the class and transient flag of SPEC 8.2, 11. */
	static String[] checkErr2Execute(String url) throws Exception {
		String target = vendorOf(url);
		Map<String, String> expected = new LinkedHashMap<>();
		expected.put("VE", "Vendor");
		expected.put("VN", "Connection");
		expected.put("VT", "Timeout");
		expected.put("VS", "State");
		expected.put("VC", "Capability");
		try (Fresh fresh = new Fresh(url)) {
			expectError("VN004", () -> Adapter.Reg.R.wrap(new Object(), target, Map.of(), System::getenv));
			String unknown = Servers.isServer(url) ? url
					: "vecdsl:" + target + ":" + fresh.folder.toString().replace('\\', '/') + "/x";
			expectError("VN000", () -> Adapter.Reg.R.connect(unknown, Map.of("unknownOption", 1), System::getenv));
			Connection connection = fresh.connect();
			PreparedStatement prepared = connection.prepare(Kit.program(Kit.choice("order", target)));
			expectError("VE003", () -> prepared.execute("countMissing"));
			connection.close();
			expectError("VS000", connection::target);
		}
		List<String> problems = new ArrayList<>();
		Set<String> codes = new TreeSet<>();
		for (Object[] item : Adapter.RAISED) {
			String code = String.valueOf(item[0]);
			if (!(code.startsWith("VE") || code.startsWith("VN") || code.startsWith("VT") || code.startsWith("VS")
					|| code.equals("VC003") || code.equals("VC007"))) {
				continue;
			}
			codes.add(code);
			String want = expected.get(code.substring(0, 2));
			boolean transientFlag = Boolean.TRUE.equals(item[2]);
			if (!Adapter.SPEC_CODES.containsKey(code)) {
				problems.add(code + " is not a code of SPEC 8.2");
			} else if (!String.valueOf(item[1]).equals(want) || Adapter.SPEC_CODES.get(code) != transientFlag) {
				problems.add(code + ": " + item[1] + " transient " + transientFlag + ", expected " + want + " transient "
						+ Adapter.SPEC_CODES.get(code));
			}
		}
		if (!problems.isEmpty()) {
			return new String[] {"fail", String.join("; ", problems.subList(0, Math.min(5, problems.size())))};
		}
		return new String[] {"pass", "Execute part: codes " + String.join(", ", codes) + " raised through the " + target
				+ " driver, each with its class and transient flag"};
	}
}
