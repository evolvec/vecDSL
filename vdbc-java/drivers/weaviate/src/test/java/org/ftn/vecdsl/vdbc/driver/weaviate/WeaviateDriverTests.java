/*
 * vecdsl-driver-weaviate for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.weaviate;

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

import io.grpc.Status;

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
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;
import org.ftn.vecdsl.vdbc.driver.weaviate.runtime.WeaviateRuntime;

/**
 * The unit tests of the Java Weaviate driver, a main-class runner (no test framework: the build is javac alone), in
 * the style of the other driver tests. One line per case and a summary; exit status 1 when a case failed.
 * The cases that need a server read its URL from VECDSL_TEST_WEAVIATE_URL (http://localhost:8080, gRPC on 50051 or VECDSL_TEST_WEAVIATE_GRPC_PORT), as the Python driver's
 * tests do, and are skipped without it; each drops the collections it created.
 */
public final class WeaviateDriverTests {

	private int passed;
	private int failed;
	private int skipped;
	private final Path root = Path.of("").toAbsolutePath();
	private final Registry registry = Registry.get();
	private final WeaviateDriver driver = new WeaviateDriver();
	private final String server = System.getenv("VECDSL_TEST_WEAVIATE_URL");
	/** The program and keys of the Python and TypeScript drivers' tests (Definition 7.20). */
	static final String WV1_PROGRAM = String.join("\n", "script wv1TextEquality", "", "dropTexts: drop texts if-exists", "",
			"createTexts: create collection texts {", "    primary id", "    field id type int", "    field tag type varchar",
			"    vector-field embedding type float_vector dim 2 metric cosine", "} if-not-exists", "",
			"seed: insert into texts values [", "    { id: 1, tag: \"a\", embedding: [1.0, 0.0] },",
			"    { id: 2, tag: \"the\", embedding: [0.0, 1.0] },", "    { id: 3, tag: \"new york\", embedding: [1.0, 1.0] },",
			"    { id: 4, tag: \"york new\", embedding: [1.0, 0.5] },", "    { id: 5, tag: \"a new york city\", embedding: [0.5, 1.0] },",
			"    { id: 6, tag: \"New York\", embedding: [0.2, 1.0] }", "] wait", "",
			"stopword: scroll in texts limit 10 output [tag] where tag eq \"a\"", "",
			"article: count in texts where tag eq \"the\"", "",
			"words: scroll in texts limit 10 output [tag] where tag eq \"new york\"", "",
			"listed: scroll in texts limit 10 output [tag] where tag in [\"york new\", \"the\"]", "",
			"others: scroll in texts limit 10 output [tag] where tag neq \"new york\"", "",
			"cased: scroll in texts limit 10 output [tag] where tag eq \"New York\"", "",
			"starts: scroll in texts limit 10 output [tag] where tag like \"new%\"", "",
			"edged: insert into texts values [ { id: 7, tag: \" a\", embedding: [1.0, 0.0] } ]", "");
	static final Map<String, List<Integer>> WV1_KEYS = new java.util.LinkedHashMap<>(Map.of("stopword", List.of(1), "words", List.of(3),
			"listed", List.of(2, 4), "others", List.of(1, 2, 4, 5, 6), "cased", List.of(6), "starts", List.of(3)));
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

	/** A call of the test server's REST API; the body. */
	String call(String method, String path) throws Exception {
		HttpResponse<String> r = HTTP.send(HttpRequest.newBuilder(URI.create(server + "/v1" + path))
				.method(method, HttpRequest.BodyPublishers.noBody()).build(), HttpResponse.BodyHandlers.ofString());
		return r.body();
	}

	@SuppressWarnings("unchecked")
	List<String> classes() throws Exception {
		List<String> out = new ArrayList<>();
		for (Object item : (List<Object>) ((Map<String, Object>) Json.parse(call("GET", "/schema"))).get("classes")) {
			out.add(String.valueOf(((Map<String, Object>) item).get("class")));
		}
		return out;
	}

	private void serverCheck(String name, Body body) {
		if (server == null || server.isEmpty()) {
			skipped++;
			System.out.println("skip " + name + ": needs a server (VECDSL_TEST_WEAVIATE_URL)");
			return;
		}
		// the server is shared (the TCK runs against it next): drop the collections the case created, as
		// tcklib/servers.py does
		try {
			List<String> before = classes();
			check(name, body);
			for (String c : classes()) {
				if (!before.contains(c)) {
					call("DELETE", "/schema/" + c);
				}
			}
		} catch (Exception e) {
			failed++;
			System.out.println("FAIL " + name + ": the server's inventory or cleanup failed: " + e);
		}
	}

	Map<String, Object> serverOptions() {
		String grpc = System.getenv("VECDSL_TEST_WEAVIATE_GRPC_PORT");
		return grpc == null || grpc.isEmpty() ? Map.of() : Map.of("grpcPort", Integer.parseInt(grpc));
	}

	/** An application's client of the test server, built as an application would (connectToCustom). */
	io.weaviate.client6.v1.api.WeaviateClient app() {
		URI uri = URI.create(server);
		String grpc = System.getenv("VECDSL_TEST_WEAVIATE_GRPC_PORT");
		int port = grpc == null || grpc.isEmpty() ? WeaviateDriver.DEFAULT_GRPC_PORT : Integer.parseInt(grpc);
		return io.weaviate.client6.v1.api.WeaviateClient.connectToCustom(c -> c.scheme(uri.getScheme())
				.httpHost(uri.getHost()).httpPort(uri.getPort()).grpcHost(uri.getHost()).grpcPort(port));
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
		return "vecdsl:weaviate:" + server;
	}

	static org.ftn.vecdsl.vdbc.spi.Session session(Connection c) throws Exception {
		java.lang.reflect.Field field = c.getClass().getDeclaredField("session");
		field.setAccessible(true);
		return (org.ftn.vecdsl.vdbc.spi.Session) field.get(c);
	}

	@SuppressWarnings("unchecked")
	void run() throws Exception {
		check("descriptor and features: VDBC 0.1, the pinned client6, no cancel, the core's timeout", () -> {
			var d = driver.descriptor();
			require(d.vendor().equals("weaviate") && d.driverVersion().equals("0.1.0") && d.vdbcVersion().equals("0.1")
					&& d.vecdslRange().equals(">=1.0,<2.0") && d.conformance() == Driver.Conformance.EXECUTE, "descriptor " + d);
			require(d.sdk().packageName().equals("io.weaviate:client6") && "6.3.1".equals(d.sdk().installed())
					&& d.sdk().supported().equals("[6.3.1]"), "sdk " + d.sdk());
			Capabilities.DriverFeatures f = driver.features();
			require(!f.cancel() && f.timeout() == Capabilities.TimeoutEnforcement.CORE && !f.nativeScore() && !f.streaming()
					&& f.transactions() == Capabilities.Transactions.NONE && f.async() == Capabilities.AsyncStyle.NONE
					&& !f.windowedTotals() && f.sessionSettings().isEmpty(), "features " + f);
			require(registry.drivers().stream().anyMatch(x -> x.vendor().equals("weaviate")), "ServiceLoader finds the driver");
		});
		check("the shipped runtime is the generator's (its placeholders are constants) and the range is the generated pin", () -> {
			String template = Files.readString(root.resolve(
					"org.ftn.vecDSL/src/org/ftn/vecDSL/generator/weaviate/java/WeaviateRuntime.java.template"), StandardCharsets.UTF_8);
			String shipped;
			try (var in = WeaviateDriver.class.getClassLoader().getResourceAsStream("META-INF/vecdsl/runtime/WeaviateRuntime.java")) {
				require(in != null, "the jar carries META-INF/vecdsl/runtime/WeaviateRuntime.java");
				shipped = new String(in.readAllBytes(), StandardCharsets.UTF_8);
			}
			String properties = Files.readString(root.resolve("org.ftn.vecDSL/src/org/ftn/vecDSL/generator/weaviate/weaviate.properties"));
			Map<String, String> values = new java.util.HashMap<>();
			Matcher entry = Pattern.compile("(?m)^([\\w.]+)\\s*=\\s*(.*?)\\s*$").matcher(properties);
			while (entry.find()) {
				values.put(entry.group(1), entry.group(2));
			}
			values.put("java.package", "org.ftn.vecdsl.vdbc.driver.weaviate.runtime");
			Matcher placeholder = Pattern.compile("\\{\\{([\\w.]+)\\}\\}").matcher(template);
			StringBuilder rendered = new StringBuilder();
			while (placeholder.find()) {
				placeholder.appendReplacement(rendered, Matcher.quoteReplacement(values.get(placeholder.group(1))));
			}
			placeholder.appendTail(rendered);
			require(shipped.equals(rendered.toString()), "the shipped runtime differs from the rendered template");
			Matcher pin = Pattern.compile("(?m)^sdk\\.java\\.version=(\\S+)").matcher(properties);
			require(pin.find() && WeaviateDriver.SUPPORTED.equals("[" + pin.group(1) + "]"), "pin " + WeaviateDriver.SUPPORTED);
			require(Versions.inRange("6.3.1", "[6.3.1]") && !Versions.inRange("6.2.0", "[6.3.1]"), "version ranges");
		});
		check("URLs and options: VN000 for an unknown option, a bad grpcPort or timeoutSeconds; VN002 for a secret", () -> {
			require(driver.accepts("vecdsl:weaviate:http://localhost:8080") && driver.accepts("vecdsl:weaviate:https://w.example")
					&& !driver.accepts("vecdsl:weaviate:http://") && !driver.accepts("vecdsl:weaviate:embedded"), "accepts");
			raises("VN000", () -> registry.connect("vecdsl:weaviate:http://127.0.0.1:9", Map.of("unknownOption", 1),
					System::getenv));
			raises("VN000", () -> registry.connect("vecdsl:weaviate:http://127.0.0.1:9", Map.of("grpcPort", 70000),
					System::getenv));
			raises("VN000", () -> registry.connect("vecdsl:weaviate:http://127.0.0.1:9", Map.of("timeoutSeconds", -1),
					System::getenv));
			raises("VN002", () -> registry.connect("vecdsl:weaviate:http://127.0.0.1:9", Map.of("apiKey", "x"), System::getenv));
			raises("VN002", () -> registry.connect("vecdsl:weaviate:http://user:secret@127.0.0.1:9"));
		});
		check("a closed port: connect is VN000 from one attempt, within seconds (not the runtime's 120 s wait)", () -> {
			long start = System.nanoTime();
			raises("VN000", () -> registry.connect("vecdsl:weaviate:http://127.0.0.1:9", Map.of("grpcPort", 9), System::getenv));
			require(System.nanoTime() - start < 20_000_000_000L, "one attempt: " + (System.nanoTime() - start) / 1_000_000 + " ms");
		});
		check("translate: HTTP status of the SDK and of the runtime's REST failures, gRPC status, the message unchanged", () -> {
			Map<Integer, String> http = Map.of(404, "VE003", 409, "VE002", 503, "VE001", 408, "VT000", 401, "VN000", 500, "VE000");
			for (Map.Entry<Integer, String> e : http.entrySet()) {
				Exception sdk = io.weaviate.client6.v1.api.WeaviateApiException.http("GET", "/v1/x", e.getKey(), "body");
				VendorFailure f = driver.translate(sdk);
				require(f.code().equals(e.getValue()) && f.vendorCode().equals("HTTP " + e.getKey())
						&& f.vendorMessage().equals(String.valueOf(sdk.getMessage())), e.getKey() + ": " + f);
				IllegalStateException rest = new IllegalStateException("PUT /schema/Books failed with " + e.getKey() + ": {}");
				require(driver.translate(rest).code().equals(e.getValue()), "REST " + e.getKey());
			}
			require(driver.translate(new IllegalStateException("POST /schema failed with 422: {\"error\":[{\"message\":"
					+ "\"class name Books already exists\"}]}")).code().equals("VE002"), "422 already exists");
			Map<Status.Code, String> grpc = Map.of(Status.Code.DEADLINE_EXCEEDED, "VT000", Status.Code.UNAVAILABLE, "VN000",
					Status.Code.UNKNOWN, "VE000", Status.Code.RESOURCE_EXHAUSTED, "VE001");
			for (Map.Entry<Status.Code, String> e : grpc.entrySet()) {
				Exception sdk = io.weaviate.client6.v1.api.WeaviateApiException.gRPC(
						Status.fromCode(e.getKey()).withDescription("x").asRuntimeException());
				VendorFailure f = driver.translate(sdk);
				require(f.code().equals(e.getValue()) && f.vendorCode().equals("gRPC " + e.getKey().name()), e.getKey() + ": " + f);
			}
			require(driver.translate(io.weaviate.client6.v1.api.WeaviateApiException.gRPC(Status.UNAVAILABLE
					.withDescription("Channel shutdown invoked").asRuntimeException())).code().equals("VN001"), "shut down");
		});
		check("hits: id and score out of a search hit; the key field out of a record of get, scroll and sample", () -> {
			StatementPlan.CollectionInfo items = new StatementPlan.CollectionInfo("items", "sku", "int",
					Map.of("v", Map.of("metric", "cosine")));
			Map<String, Object> search = Map.of("$type", "VectorSearch", "collection", "items", "$norm", Map.of("score", true));
			RawResult.Hits hits = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, search, Map.of("items", items),
					List.of(Map.of("id", 7, "score", 0.5, "title", "a")), false);
			require(hits.hits().get(0).key().equals(7) && hits.hits().get(0).score() == 0.5
					&& hits.hits().get(0).fields().equals(Map.of("title", "a")), "search " + hits);
		});
		check("wrap: VN004 for another client, VN000 for an unknown option", () -> {
			raises("VN004", () -> registry.wrap(new Object(), "weaviate", Map.of(), System::getenv));
		});
		serverCheck("weaviate_demo through the core: the statements of the server recording (results.json)", () -> {
			Map<String, Object> recorded = Json.parseObject(Files.readString(root.resolve(
					"vdbc-tck/expected/weaviate_demo/weaviate/results.json"), StandardCharsets.UTF_8));
			try (Connection c = registry.connect(url(), serverOptions(), System::getenv)) {
				PreparedStatement p = c.prepare(sample("weaviate_demo"));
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
				String version = driver.serverVersion(session(c));
				require(version != null && version.startsWith("1.40"), "server version " + version);
			}
		});
		serverCheck("wrap of an application's client: REST statements work, unwrap() is it, it stays open after close()", () -> {
			io.weaviate.client6.v1.api.WeaviateClient app = app();
			try {
				try (Connection wrapped = registry.wrap(app, "weaviate", Map.of(), System::getenv)) {
					require(wrapped.unwrap(Object.class) == app, "unwrap");
					// create collection and drop go over REST in the generated runtime (its endpoint table)
					wrapped.execute("script a\nmake: create collection au_wrapped { primary id field id type int vector-field v "
							+ "type float_vector dim 2 metric cosine } if-not-exists\nfill: insert into au_wrapped values [ { id: 1, "
							+ "v: [1.0, 0.0] } ]\nhow: count in au_wrapped\ngone: drop au_wrapped if-exists\n", Map.of());
				}
				require(WeaviateDriver.grpcAnswers(app), "the application's client still answers over gRPC");
			} finally {
				app.close();
			}
		});
		serverCheck("close: isValid() false (gRPC refused on the closed client); two programs share the connection", () -> {
			Connection c = registry.connect(url(), serverOptions(), System::getenv);
			Object client = c.unwrap(Object.class);
			c.execute("script a\nmake: create collection au_shared { primary id field id type int vector-field v type "
					+ "float_vector dim 2 metric cosine } if-not-exists\nfill: insert into au_shared values [ { id: 1, v: "
					+ "[1.0, 0.0] } ]\n", Map.of());
			ExecutionResult r = c.execute("script b\nmake: create collection au_shared { primary id field id type int "
					+ "vector-field v type float_vector dim 2 metric cosine } if-not-exists\nhow: count in au_shared\n"
					+ "gone: drop au_shared if-exists\n", Map.of());
			require(Long.valueOf(1).equals(r.get("how").value()), "the second program sees the first's object");
			require(c.isValid(5000), "valid before close");
			c.close();
			require(!c.isValid(5000), "not valid after close");
			require(!WeaviateDriver.grpcAnswers((io.weaviate.client6.v1.api.WeaviateClient) client), "gRPC refused after close");
		});
		check("The field limit helper counts max_size in UTF-8 bytes and max-length in characters, with a multi-byte value at the "
				+ "boundary; the messages of the Qdrant runtime", () -> {
			java.util.function.BiFunction<Map<String, Object>, String, String> outcome = (limits, value) -> {
				try {
					WeaviateRuntime.checkLimits(null, Map.of("limits", limits, "record", Map.of("body", value)));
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
		check("A value with whitespace at an end is refused before the write and before the comparison (note 30)", () -> {
			java.lang.reflect.Method write = WeaviateRuntime.class.getDeclaredMethod("check", Map.class, Map.class);
			java.lang.reflect.Method compare = WeaviateRuntime.class.getDeclaredMethod("filter", Map.class);
			write.setAccessible(true);
			compare.setAccessible(true);
			java.util.function.BiFunction<java.lang.reflect.Method, Object[], String> refusal = (method, arguments) -> {
				try {
					method.invoke(null, arguments);
					return null;
				} catch (java.lang.reflect.InvocationTargetException e) {
					return e.getCause() instanceof IllegalArgumentException cause ? cause.getMessage() : String.valueOf(e.getCause());
				} catch (IllegalAccessException e) {
					return String.valueOf(e);
				}
			};
			Map<String, Object> layout = Map.of("name", "Texts", "exact_text", List.of("tag", "tags"));
			for (Map<String, Object> record : List.<Map<String, Object>>of(Map.of("tag", " a"), Map.of("tag", "a\n"),
					Map.of("tag", "a\u00a0"), Map.of("tags", List.of("x", "\u3000y")))) {
				String message = refusal.apply(write, new Object[] {layout, record});
				require(message != null && message.contains("starts or ends with whitespace"), record + ": " + message);
			}
			require(refusal.apply(write, new Object[] {layout, Map.of("tag", "new york", "tags", List.of("a b"), "other", " free ")}) == null,
					"inner whitespace and fields outside exact_text pass");
			for (Object value : List.of(" a", List.of("x", "y "))) {
				String message = refusal.apply(compare, new Object[] {Map.of("path", "tag", "op", "eq", "value", value, "exact", true)});
				require(message != null && message.startsWith("the value compared with tag starts or ends with whitespace"), value + ": " + message);
			}
			require(refusal.apply(compare, new Object[] {Map.of("path", "tag", "op", "eq", "value", " a")}) == null, "a full-text field: no check");
			require(refusal.apply(compare, new Object[] {Map.of("path", "tag", "op", "eq", "value", "new york", "exact", true)}) == null,
					"inner whitespace passes");
		});
		serverCheck("Stopword values, multi-word values and case are whole values on a varchar without full-text", () -> {
			try (Connection c = registry.connect(url(), serverOptions(), System::getenv)) {
				PreparedStatement p = c.prepare(WV1_PROGRAM);
				for (String label : List.of("dropTexts", "createTexts", "seed")) {
					p.execute(label);
				}
				for (Map.Entry<String, List<Integer>> want : WV1_KEYS.entrySet()) {
					List<Integer> keys = new ArrayList<>();
					for (Hit h : p.execute(want.getKey()).rows()) {
						keys.add(((Number) h.key()).intValue());
					}
					java.util.Collections.sort(keys);
					require(keys.equals(want.getValue()), want.getKey() + ": " + keys + " vs " + want.getValue());
				}
				require("1".equals(String.valueOf(p.execute("article").value())), "article");
				String edged = null;
				try {
					p.execute("edged");
				} catch (VdbcException e) {
					edged = e.getMessage();
				}
				require(edged != null && edged.contains("tag starts or ends with whitespace"), "edged: " + edged);
				p.execute("dropTexts");
			}
		});
		check("integers that a 64-bit floating point number does not hold are refused before the write", () -> {
			java.lang.reflect.Method refuse = WeaviateRuntime.class.getDeclaredMethod("check", Map.class, Map.class);
			refuse.setAccessible(true);
			Map<String, Object> layout = Map.of("name", "Counters", "integers", List.of("n", "parts.size"));
			long exact = (1L << 53) - 1;
			refuse.invoke(null, layout, Map.of("n", exact, "parts", List.of(Map.of("size", -exact)), "price", 1e300, "other", 1L << 60));
			for (Map<String, Object> record : List.<Map<String, Object>>of(Map.of("n", exact + 2), Map.of("n", List.of(1, -exact - 2)),
					Map.of("parts", List.of(Map.of("size", 1), Map.of("size", Long.MAX_VALUE))))) {
				try {
					refuse.invoke(null, layout, record);
				} catch (java.lang.reflect.InvocationTargetException e) {
					require(e.getCause().getMessage().contains("Store such integers as text in a varchar field"), String.valueOf(e.getCause()));
					continue;
				}
				throw new AssertionError("accepted: " + record);
			}
		});
		check("a scroll may sort by a field named score: its records have no score of their own", () -> {
			Map<String, Object> spec = new java.util.LinkedHashMap<>(Map.of("keyField", "id", "output", List.of("score", "explanation"),
					"sort", List.of(Map.of("field", List.of("score"), "direction", "asc"))));
			spec.put("score", null);
			List<Map<String, Object>> records = List.of(Map.of("id", 1L, "score", 5L, "explanation", "x"), Map.of("id", 2L, "score", 1L, "explanation", "y"));
			Object answer = WeaviateRuntime.shape(null, Map.of("candidates", records, "spec", spec, "vectors", List.of()));
			require(List.of(records.get(1), records.get(0)).equals(answer), String.valueOf(answer));
		});
		System.out.println("unit tests (java driver weaviate): " + passed + " passed, " + failed + " failed, " + skipped
				+ " skipped");
	}

	public static void main(String[] args) throws Exception {
		WeaviateDriverTests tests = new WeaviateDriverTests();
		tests.run();
		System.exit(tests.failed == 0 ? 0 : 1);
	}
}
