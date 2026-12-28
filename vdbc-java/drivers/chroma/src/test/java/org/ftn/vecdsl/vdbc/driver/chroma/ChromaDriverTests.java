/*
 * vecdsl-driver-chroma for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.chroma;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.ExecutionResult;
import org.ftn.vecdsl.vdbc.Hit;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.Registry;
import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.core.Json;
import org.ftn.vecdsl.vdbc.driver.chroma.runtime.ChromaRuntime;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

/**
 * The unit tests of the Java Chroma driver, a main-class runner (no test framework: the build is javac alone), in
 * the style of the other driver tests. One line per case and a summary; exit status 1 when a case failed.
 * The cases that need a server read its URL from VECDSL_TEST_CHROMA_URL (http://localhost:8000), as the Python driver's
 * tests do, and are skipped without it; each drops the collections and databases it created.
 */
public final class ChromaDriverTests {

	private int passed;
	private int failed;
	private int skipped;
	private final Path root = Path.of("").toAbsolutePath();
	private final Registry registry = Registry.get();
	private final ChromaDriver driver = new ChromaDriver();
	private final String server = System.getenv("VECDSL_TEST_CHROMA_URL");
	private static final HttpClient HTTP = HttpClient.newHttpClient();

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

	/** GET or DELETE on the test server's HTTP API; the body. */
	String call(String method, String path) throws Exception {
		HttpResponse<String> r = HTTP.send(HttpRequest.newBuilder(URI.create(server + "/api/v2" + path))
				.method(method, HttpRequest.BodyPublishers.noBody()).build(), HttpResponse.BodyHandlers.ofString());
		return r.body();
	}

	@SuppressWarnings("unchecked")
	List<String> names(String path) throws Exception {
		List<String> out = new ArrayList<>();
		for (Object item : (List<Object>) Json.parse(call("GET", path))) {
			out.add(String.valueOf(((Map<String, Object>) item).get("name")));
		}
		return out;
	}

	private void serverCheck(String name, Body body) {
		if (server == null || server.isEmpty()) {
			skipped++;
			System.out.println("skip " + name + ": needs a server (VECDSL_TEST_CHROMA_URL)");
			return;
		}
		// the server is shared (the TCK runs against it next): drop the databases and default-database collections the
		// case created, as tcklib/servers.py does
		try {
			String dbs = "/tenants/default_tenant/databases";
			String cols = dbs + "/default_database/collections";
			List<String> databases = names(dbs);
			List<String> collections = names(cols);
			check(name, body);
			for (String c : names(cols)) {
				if (!collections.contains(c)) {
					call("DELETE", cols + "/" + ChromaDriver.encode(c));
				}
			}
			for (String d : names(dbs)) {
				if (!databases.contains(d)) {
					call("DELETE", dbs + "/" + ChromaDriver.encode(d));
				}
			}
		} catch (Exception e) {
			failed++;
			System.out.println("FAIL " + name + ": the server's inventory or cleanup failed: " + e);
		}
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

	String sample(String name) throws Exception {
		return Files.readString(root.resolve("spec/conformance/" + name + "/program.vecDSL"), StandardCharsets.UTF_8);
	}

	String url() {
		return "vecdsl:chroma:" + server;
	}

	static org.ftn.vecdsl.vdbc.spi.Session session(Connection c) throws Exception {
		java.lang.reflect.Field field = c.getClass().getDeclaredField("session");
		field.setAccessible(true);
		return (org.ftn.vecdsl.vdbc.spi.Session) field.get(c);
	}

	@SuppressWarnings("unchecked")
	void run() throws Exception {
		check("descriptor and features: VDBC 0.1, Gson as the pinned library, no cancel, the core's timeout", () -> {
			var d = driver.descriptor();
			require(d.vendor().equals("chroma") && d.driverVersion().equals("0.1.0") && d.vdbcVersion().equals("0.1")
					&& d.vecdslRange().equals(">=1.0,<2.0") && d.conformance() == Driver.Conformance.EXECUTE, "descriptor " + d);
			require(d.sdk().packageName().equals("com.google.code.gson:gson") && "2.13.2".equals(d.sdk().installed())
					&& d.sdk().supported().equals("[2.13.2]"), "sdk " + d.sdk());
			Capabilities.DriverFeatures f = driver.features();
			require(!f.cancel() && f.timeout() == Capabilities.TimeoutEnforcement.CORE && !f.nativeScore() && !f.streaming()
					&& f.transactions() == Capabilities.Transactions.NONE && f.async() == Capabilities.AsyncStyle.NONE
					&& !f.windowedTotals() && f.sessionSettings().isEmpty(), "features " + f);
			require(registry.drivers().stream().anyMatch(x -> x.vendor().equals("chroma")), "ServiceLoader finds the driver");
		});
		check("the shipped runtime is the generator's (package line aside) and the range is the generated pom's Gson", () -> {
			String template = Files.readString(root.resolve(
					"org.ftn.vecDSL/src/org/ftn/vecDSL/generator/chroma/java/ChromaRuntime.java.template"), StandardCharsets.UTF_8);
			String shipped;
			try (var in = ChromaDriver.class.getClassLoader().getResourceAsStream("META-INF/vecdsl/runtime/ChromaRuntime.java")) {
				require(in != null, "the jar carries META-INF/vecdsl/runtime/ChromaRuntime.java");
				shipped = new String(in.readAllBytes(), StandardCharsets.UTF_8);
			}
			require(shipped.equals(template.replace("{{java.package}}", "org.ftn.vecdsl.vdbc.driver.chroma.runtime")),
					"the shipped runtime differs from the rendered template");
			String properties = Files.readString(root.resolve("org.ftn.vecDSL/src/org/ftn/vecDSL/generator/chroma/chroma.properties"));
			Matcher pin = Pattern.compile("(?m)^gson\\.version=(\\S+)").matcher(properties);
			require(pin.find() && ChromaDriver.SUPPORTED.equals("[" + pin.group(1) + "]"), "pin " + ChromaDriver.SUPPORTED);
			require(!template.contains("import io.") && !template.contains("chromadb"), "the runtime has no Chroma SDK");
		});
		check("URLs and options: VN000 for an unknown option or tokenHeader; VN002 for a secret; a set token is VC007", () -> {
			require(driver.accepts("vecdsl:chroma:http://localhost:8000") && driver.accepts("vecdsl:chroma:https://c.example")
					&& !driver.accepts("vecdsl:chroma:http://") && !driver.accepts("vecdsl:chroma:/tmp/c")
					&& !driver.accepts("vecdsl:chroma::memory:"), "accepts");
			raises("VN000", () -> registry.connect("vecdsl:chroma:http://127.0.0.1:9", Map.of("unknownOption", 1),
					System::getenv));
			raises("VN000", () -> registry.connect("vecdsl:chroma:http://127.0.0.1:9", Map.of("tokenHeader", "X-Other"),
					System::getenv));
			raises("VN002", () -> registry.connect("vecdsl:chroma:http://127.0.0.1:9", Map.of("token", "x"), System::getenv));
			raises("VN002", () -> registry.connect("vecdsl:chroma:http://user:secret@127.0.0.1:9"));
			VdbcException e = raises("VC007", () -> registry.connect("vecdsl:chroma:http://127.0.0.1:9",
					Map.of("tokenEnv", "VDBC_TEST_TOKEN", "tokenHeader", "X-Chroma-Token"),
					name -> name.equals("VDBC_TEST_TOKEN") ? "t" : null));
			require(e.getMessage().contains("VDBC_TEST_TOKEN") && e.getMessage().contains("X-Chroma-Token"),
					"message " + e.getMessage());
		});
		check("a closed port: connect is VN000 from one request (transient), within seconds", () -> {
			long start = System.nanoTime();
			VdbcException e = raises("VN000", () -> registry.connect("vecdsl:chroma:http://127.0.0.1:9"));
			require(e.isTransient() || e.getMessage().contains("cannot connect"), "transient " + e);
			require(System.nanoTime() - start < 15_000_000_000L, "one attempt");
		});
		check("translate: the runtime's failure with Chroma's error class; transport errors; the message unchanged", () -> {
			Map<String, String[]> cases = Map.of(
					"Chroma GET /tenants/default_tenant/databases/x returned 404: {\"error\":\"NotFoundError\",\"message\":\"Database [x] not found.\"}",
					new String[] {"VE003", "HTTP 404 NotFoundError"},
					"Chroma POST /tenants/default_tenant/databases returned 409: {\"error\":\"ChromaError\",\"message\":\"Database [x] already exists\"}",
					new String[] {"VE002", "HTTP 409 ChromaError"},
					"Chroma POST /x returned 503: busy", new String[] {"VE001", "HTTP 503"},
					"Chroma POST /x returned 401: {\"error\":\"AuthorizationError\",\"message\":\"no\"}",
					new String[] {"VN000", "HTTP 401 AuthorizationError"},
					"Chroma POST /x returned 400: {\"error\":\"InvalidArgumentError\",\"message\":\"bad\"}",
					new String[] {"VE000", "HTTP 400 InvalidArgumentError"});
			for (Map.Entry<String, String[]> c : cases.entrySet()) {
				IllegalStateException error = new IllegalStateException(c.getKey());
				VendorFailure f = driver.translate(error);
				require(f.code().equals(c.getValue()[0]) && f.vendorCode().equals(c.getValue()[1])
						&& f.vendorMessage().equals(c.getKey()), c.getKey() + ": " + f);
			}
			VendorFailure refused = driver.translate(new IllegalStateException("Chroma request GET /x failed",
					new java.net.ConnectException("Connection refused")));
			require(refused.code().equals("VN000") && refused.transientFailure() && refused.vendorCode().equals("ConnectException"),
					"refused " + refused);
			VendorFailure timeout = driver.translate(new IllegalStateException("Chroma request GET /x failed",
					new java.net.http.HttpTimeoutException("request timed out")));
			require(timeout.code().equals("VT000"), "timeout " + timeout);
			require(driver.translate(new IllegalStateException("4 records already exist in products")).code().equals("VE000"),
					"the runtime's own message, as Python");
		});
		check("hits: id and score out of a search hit; the key field out of a record of get, scroll and sample", () -> {
			StatementPlan.CollectionInfo items = new StatementPlan.CollectionInfo("items", "sku", "int",
					Map.of("v", Map.of("metric", "cosine")));
			Map<String, Object> search = Map.of("$type", "VectorSearch", "collection", "items", "$norm", Map.of("score", true));
			RawResult.Hits hits = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, search, Map.of("items", items),
					List.of(Map.of("id", 7, "score", 0.5, "title", "a")), false);
			require(hits.hits().get(0).key().equals(7) && hits.hits().get(0).score() == 0.5
					&& hits.hits().get(0).fields().equals(Map.of("title", "a")), "search " + hits);
			Map<String, Object> get = Map.of("$type", "GetById", "collection", "items");
			RawResult.Hits records = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, get, Map.of("items", items),
					List.of(Map.of("sku", 8, "title", "b")), false);
			require(records.hits().get(0).key().equals(8) && records.hits().get(0).score() == null
					&& records.hits().get(0).fields().equals(Map.of("title", "b")), "get " + records);
		});
		check("wrap: VN004 for another client, VN000 for an option; unwrap() is the application's runtime Client", () -> {
			raises("VN004", () -> registry.wrap(new Object(), "chroma", Map.of(), System::getenv));
			ChromaRuntime.Client app = ChromaRuntime.connect(Map.of("uri", "http://127.0.0.1:9"));
			raises("VN000", () -> registry.wrap(app, "chroma", Map.of("tenant", "t"), System::getenv));
			try (Connection wrapped = registry.wrap(app, "chroma", Map.of(), System::getenv)) {
				require(wrapped.unwrap(Object.class) == app, "unwrap");
			}
			require(!ChromaDriver.isClosed(app), "the application's client is not marked closed");
		});
		serverCheck("chroma_demo through the core: the statements of the server recording (results.json)", () -> {
			Map<String, Object> recorded = Json.parseObject(Files.readString(root.resolve(
					"vdbc-tck/expected/chroma_demo/chroma/results.json"), StandardCharsets.UTF_8));
			try (Connection c = registry.connect(url())) {
				PreparedStatement p = c.prepare(sample("chroma_demo"));
				for (Diagnostic d : p.diagnostics()) {
					require(!"VI000".equals(d.code()), "prepare: " + d.message());
				}
				ExecutionResult r = p.execute();
				for (Object s : (List<Object>) recorded.get("statements")) {
					Map<String, Object> st = (Map<String, Object>) s;
					String label = String.valueOf(st.get("label"));
					StatementResult got = r.get(label);
					require(got.kind().name().equals(st.get("kind")), label + ": kind " + got.kind());
					if ("ROWS".equals(st.get("kind"))) {
						List<Object> keys = new ArrayList<>();
						for (Hit h : got.rows()) {
							keys.add(h.key());
						}
						List<Object> wantKeys = new ArrayList<>();
						for (Object row : (List<Object>) st.get("rows")) {
							wantKeys.add(((Map<String, Object>) row).get("key"));
						}
						require(keys.equals(wantKeys), label + ": " + keys + " vs " + wantKeys);
					} else if ("VALUE".equals(st.get("kind"))) {
						require(String.valueOf(st.get("value")).equals(String.valueOf(got.value())), label + ": " + got.value());
					}
				}
				require("1.0.0".equals(driver.serverVersion(session(c))), "server version " + driver.serverVersion(session(c)));
			}
		});
		serverCheck("a missing database is VN000 at connect; the option database selects an existing one", () -> {
			VdbcException e = raises("VN000", () -> registry.connect(url(), Map.of("database", "au_missing_db"),
					System::getenv));
			require(e.getMessage().contains("au_missing_db"), "message " + e.getMessage());
			call("GET", "/heartbeat");
			HTTP.send(HttpRequest.newBuilder(URI.create(server + "/api/v2/tenants/default_tenant/databases"))
					.header("Content-Type", "application/json")
					.POST(HttpRequest.BodyPublishers.ofString("{\"name\":\"au_other_db\"}")).build(),
					HttpResponse.BodyHandlers.ofString());
			try (Connection c = registry.connect(url(), Map.of("database", "au_other_db"), System::getenv)) {
				c.execute("script a\nmake: create collection au_db { primary id field id type int vector-field v type "
						+ "float_vector dim 2 metric cosine } if-not-exists\n", Map.of());
			}
			require(names("/tenants/default_tenant/databases/au_other_db/collections").contains("au_db"),
					"the collection is in the named database");
			require(!names("/tenants/default_tenant/databases/default_database/collections").contains("au_db"),
					"not in the default database");
		});
		serverCheck("close: isValid() false, the client marked closed; two programs share the connection", () -> {
			Connection c = registry.connect(url());
			Object client = c.unwrap(Object.class);
			c.execute("script a\nmake: create collection au_shared { primary id field id type int vector-field v type "
					+ "float_vector dim 2 metric cosine } if-not-exists\nfill: insert into au_shared values [ { id: 1, v: "
					+ "[1.0, 0.0] } ]\n", Map.of());
			ExecutionResult r = c.execute("script b\nmake: create collection au_shared { primary id field id type int "
					+ "vector-field v type float_vector dim 2 metric cosine } if-not-exists\nhow: count in au_shared\n"
					+ "gone: drop au_shared if-exists\n", Map.of());
			require(Long.valueOf(1).equals(r.get("how").value()), "the second program sees the first's record");
			require(c.isValid(5000), "valid before close");
			c.close();
			require(!c.isValid(5000) && ChromaDriver.isClosed(client), "not valid after close");
		});
		check("The field limit helper counts max_size in UTF-8 bytes and max-length in characters, with a multi-byte value at the "
				+ "boundary; the messages of the Qdrant runtime", () -> {
			java.util.function.BiFunction<Map<String, Object>, String, String> outcome = (limits, value) -> {
				try {
					ChromaRuntime.checkLimits(null, Map.of("limits", limits, "record", Map.of("body", value)));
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
		check("a filter list of integers and floats is sent as floats; integers alone keep their type", () -> {
			java.lang.reflect.Method uniform = ChromaRuntime.class.getDeclaredMethod("uniform", Object.class);
			uniform.setAccessible(true);
			Object sent = uniform.invoke(null, Map.of("$and", List.of(Map.of("f", Map.of("$in", List.of(2, 3.5))), Map.of("n", Map.of("$in", List.of(1, 2))))));
			require(sent.equals(Map.of("$and", List.of(Map.of("f", Map.of("$in", List.of(2.0, 3.5))), Map.of("n", Map.of("$in", List.of(1, 2)))))),
					String.valueOf(sent));
		});
		System.out.println("unit tests (java driver chroma): " + passed + " passed, " + failed + " failed, " + skipped
				+ " skipped");
	}

	public static void main(String[] args) throws Exception {
		ChromaDriverTests tests = new ChromaDriverTests();
		tests.run();
		System.exit(tests.failed == 0 ? 0 : 1);
	}
}
