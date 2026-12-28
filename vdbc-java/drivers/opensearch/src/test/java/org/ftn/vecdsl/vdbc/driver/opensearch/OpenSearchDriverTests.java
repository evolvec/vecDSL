/*
 * vecdsl-driver-opensearch for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.opensearch;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import org.opensearch.client.opensearch.OpenSearchClient;
import org.opensearch.client.opensearch.generic.Requests;
import org.opensearch.client.opensearch.generic.Response;
import org.opensearch.client.transport.httpclient5.ApacheHttpClient5Transport;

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
import org.ftn.vecdsl.vdbc.driver.opensearch.runtime.OpenSearchRuntime;

/**
 * The unit tests of the Java OpenSearch driver, a main-class runner (no test framework: the build is javac alone,
 * the core needs), in the style of the other driver tests. One line per case and a summary; exit status 1 when a case
 * failed. The offline cases run against a fake server in this JVM (the JDK's HttpServer: {@code GET /}, an index's
 * existence and creation, {@code _count}, and {@code /_status/<code>} with OpenSearch's error body; not an engine),
 * as the Python driver's tests run against fake_os.py. The cases that need a server read its URL from
 * VECDSL_TEST_OPENSEARCH_URL (http://127.0.0.1:9201, the password of user admin in VECDSL_OPENSEARCH_PASSWORD) and
 * are skipped without it; each drops the indices it created.
 */
public final class OpenSearchDriverTests {

	private int passed;
	private int failed;
	private int skipped;
	private final Path root = Path.of("").toAbsolutePath();
	private final Registry registry = Registry.get();
	private final OpenSearchDriver driver = new OpenSearchDriver();
	private final String server = System.getenv("VECDSL_TEST_OPENSEARCH_URL");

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

	private void serverCheck(String name, Body body) {
		if (server == null || server.isEmpty()) {
			skipped++;
			System.out.println("skip " + name + ": needs a server (VECDSL_TEST_OPENSEARCH_URL)");
			return;
		}
		try (ApacheHttpClient5Transport admin = admin()) {
			List<String> before = indices(admin);
			check(name, body);
			for (String index : indices(admin)) {
				if (!before.contains(index)) {
					send(admin, "DELETE", "/" + index);
				}
			}
		} catch (Exception e) {
			failed++;
			System.out.println("FAIL " + name + ": the server's inventory or cleanup failed: " + e);
		}
	}

	ApacheHttpClient5Transport admin() throws Exception {
		String password = System.getenv(OpenSearchDriver.DEFAULT_PASSWORD_ENV);
		return OpenSearchDriver.transport(URI.create(server), password == null ? null
				: "Basic " + Base64.getEncoder().encodeToString(("admin:" + password).getBytes(StandardCharsets.UTF_8)), 30);
	}

	static String send(ApacheHttpClient5Transport admin, String method, String path) throws Exception {
		try (Response response = new org.opensearch.client.opensearch.generic.OpenSearchGenericClient(admin)
				.execute(Requests.create(method, path, List.of(), Map.of(), null))) {
			return response.getBody().map(org.opensearch.client.opensearch.generic.Body::bodyAsString).orElse("");
		}
	}

	static List<String> indices(ApacheHttpClient5Transport admin) throws Exception {
		// format=json: the client sends Accept: application/json, and _cat then answers with one JSON array
		String text = send(admin, "GET", "/_cat/indices?h=index&expand_wildcards=open,closed&format=json");
		List<String> out = new ArrayList<>();
		java.util.regex.Matcher name = java.util.regex.Pattern.compile("\"index\"\\s*:\\s*\"([^\"]+)\"").matcher(text);
		while (name.find()) {
			if (!name.group(1).startsWith(".")) {
				out.add(name.group(1));
			}
		}
		return out;
	}

	/** The body raises IllegalArgumentException with exactly this message (a field limit). */
	static void refused(Body body, String message) throws Exception {
		try {
			body.run();
		} catch (IllegalArgumentException e) {
			require(message.equals(e.getMessage()), "message: " + e.getMessage());
			return;
		}
		throw new AssertionError("not refused: " + message);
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

	static Object session(Connection c) throws Exception {
		java.lang.reflect.Field field = c.getClass().getDeclaredField("session");
		field.setAccessible(true);
		return field.get(c);
	}

	/** The fake server: GET /, HEAD and PUT of an index, _count, and /_status/<code>; every Authorization is kept. */
	static final class Fake implements AutoCloseable {
		final HttpServer http;
		final List<String> authorizations = new CopyOnWriteArrayList<>();
		final List<String> requests = new CopyOnWriteArrayList<>();
		final java.util.Set<String> indices = java.util.concurrent.ConcurrentHashMap.newKeySet();

		Fake() throws IOException {
			http = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
			http.createContext("/", this::handle);
			http.start();
		}

		String url() {
			return "http://127.0.0.1:" + http.getAddress().getPort();
		}

		void handle(HttpExchange exchange) throws IOException {
			String method = exchange.getRequestMethod();
			String path = exchange.getRequestURI().getPath();
			authorizations.add(String.valueOf(exchange.getRequestHeaders().getFirst("Authorization")));
			requests.add(method + " " + path);
			exchange.getRequestBody().readAllBytes();
			int status = 200;
			String body;
			if (path.equals("/") && method.equals("GET")) {
				body = "{\"name\":\"fake\",\"cluster_name\":\"fake\",\"cluster_uuid\":\"u\",\"version\":{\"distribution\":"
						+ "\"opensearch\",\"number\":\"3.9.0\",\"build_type\":\"tar\",\"build_hash\":\"h\",\"build_date\":"
						+ "\"2026-11-01T00:00:00.000Z\",\"build_snapshot\":false,\"lucene_version\":\"10.3.2\","
						+ "\"minimum_wire_compatibility_version\":\"2.19.0\",\"minimum_index_compatibility_version\":\"2.0.0\"},"
						+ "\"tagline\":\"The OpenSearch Project: https://opensearch.org/\"}";
			} else if (path.startsWith("/_status/")) {
				status = Integer.parseInt(path.substring("/_status/".length()));
				body = error(status, status == 404 ? "index_not_found_exception" : "illegal_argument_exception", "fake");
			} else if (path.endsWith("/_count")) {
				body = "{\"count\":0}";
			} else if (path.equals("/groups/_search")) {
				String hit = "{\"_id\":\"%1$d\",\"_score\":%1$d,\"_source\":{\"id\":%1$d}%2$s,\"inner_hits\":{\"group\":{\"hits\":{\"hits\":[{\"_id\":\"%1$d\","
						+ "\"_score\":%1$d,\"_source\":{\"id\":%1$d}}]}}}}";
				body = "{\"hits\":{\"hits\":[" + hit.formatted(2, ",\"fields\":{\"g\":[\"x\"]}") + "," + hit.formatted(1, "") + "]}}";
			} else {
				String index = path.substring(1);
				if (method.equals("HEAD")) {
					status = indices.contains(index) ? 200 : 404;
					body = "";
				} else if (method.equals("PUT")) {
					if (!indices.add(index)) {
						status = 400;
						body = error(400, "resource_already_exists_exception", "index [" + index + "] already exists");
					} else {
						body = "{\"acknowledged\":true,\"index\":\"" + index + "\"}";
					}
				} else if (method.equals("DELETE")) {
					status = indices.remove(index) ? 200 : 404;
					body = status == 200 ? "{\"acknowledged\":true}" : error(404, "index_not_found_exception", "no such index");
				} else {
					status = 400;
					body = error(400, "illegal_argument_exception", "not in the fake: " + method + " " + path);
				}
			}
			byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
			exchange.getResponseHeaders().add("Content-Type", "application/json");
			exchange.sendResponseHeaders(status, method.equals("HEAD") || bytes.length == 0 ? -1 : bytes.length);
			if (!method.equals("HEAD") && bytes.length > 0) {
				try (OutputStream out = exchange.getResponseBody()) {
					out.write(bytes);
				}
			}
			exchange.close();
		}

		static String error(int status, String type, String reason) {
			return "{\"error\":{\"root_cause\":[{\"type\":\"" + type + "\",\"reason\":\"" + reason + "\"}],\"type\":\"" + type
					+ "\",\"reason\":\"" + reason + "\"},\"status\":" + status + "}";
		}

		@Override
		public void close() {
			http.stop(0);
		}
	}

	static final String MAKE = "script x\nmake: create collection ay_items { primary id field id type int vector-field v type "
			+ "float_vector dim 2 metric cosine } if-not-exists\n";

	@SuppressWarnings("unchecked")
	void run() throws Exception {
		check("descriptor and features: VDBC 0.1, the pinned SDK (its Version constant), no cancel, the core's timeout", () -> {
			var d = driver.descriptor();
			require(d.vendor().equals("opensearch") && d.driverVersion().equals("0.1.0") && d.vdbcVersion().equals("0.1")
					&& d.vecdslRange().equals(">=1.0,<2.0") && d.conformance() == Driver.Conformance.EXECUTE, "descriptor " + d);
			require(d.sdk().packageName().equals("org.opensearch.client:opensearch-java")
					&& "3.10.0".equals(d.sdk().installed()) && d.sdk().supported().equals("[3.10.0]"), "sdk " + d.sdk());
			Capabilities.DriverFeatures f = driver.features();
			require(!f.cancel() && f.timeout() == Capabilities.TimeoutEnforcement.CORE && !f.nativeScore() && !f.streaming()
					&& f.transactions() == Capabilities.Transactions.NONE && f.async() == Capabilities.AsyncStyle.NONE
					&& !f.windowedTotals() && f.sessionSettings().isEmpty(), "features " + f);
			require(registry.drivers().stream().anyMatch(x -> x.vendor().equals("opensearch")), "ServiceLoader finds it");
		});
		check("the shipped runtime and Shapes are the generator's (package line aside); the range is the generated pom's pin", () -> {
			String generator = "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/";
			String template = Files.readString(root.resolve(generator + "opensearch/java/OpenSearchRuntime.java.template"),
					StandardCharsets.UTF_8);
			String shipped;
			try (var in = OpenSearchDriver.class.getClassLoader()
					.getResourceAsStream("META-INF/vecdsl/runtime/OpenSearchRuntime.java")) {
				require(in != null, "the jar carries META-INF/vecdsl/runtime/OpenSearchRuntime.java");
				shipped = new String(in.readAllBytes(), StandardCharsets.UTF_8);
			}
			String pkg = "org.ftn.vecdsl.vdbc.driver.opensearch.runtime";
			require(shipped.equals(template.replace("{{java.package}}", pkg)),
					"the shipped runtime differs from the rendered template (its only placeholder is the package line)");
			String shapes = Files.readString(root.resolve(generator + "common/shapes/java/Shapes.java.template"),
					StandardCharsets.UTF_8);
			String copy = Files.readString(root.resolve("vdbc-java/drivers/opensearch/src/main/java/"
					+ pkg.replace('.', '/') + "/Shapes.java"), StandardCharsets.UTF_8);
			require(copy.equals(shapes.replace("{{java.package}}", pkg)), "the shipped Shapes differs from the template");
			require(Class.forName(pkg + ".Shapes") != null, "Shapes is in the driver's jar");
			String properties = Files.readString(root.resolve(generator + "opensearch/opensearch.properties"));
			Matcher pin = Pattern.compile("(?m)^sdk\\.java\\.version=(\\S+)").matcher(properties);
			require(pin.find() && OpenSearchDriver.SUPPORTED.equals("[" + pin.group(1) + "]"), "pin " + OpenSearchDriver.SUPPORTED);
		});
		check("URLs: VN000 for user information, an unknown option (apiKeyEnv too) or a bad timeout; VN002 for a secret", () -> {
			require(driver.accepts("vecdsl:opensearch:http://127.0.0.1:9201") && driver.accepts("vecdsl:opensearch:https://o")
					&& !driver.accepts("vecdsl:opensearch:http://") && !driver.accepts("vecdsl:opensearch:/tmp/x")
					&& !driver.accepts("vecdsl:elasticsearch:http://127.0.0.1:9201"), "accepts");
			raises("VN000", () -> driver.open("vecdsl:opensearch:http://admin@127.0.0.1:9", Map.of(), System::getenv));
			raises("VN000", () -> registry.connect("vecdsl:opensearch:http://127.0.0.1:9", Map.of("unknownOption", 1),
					System::getenv));
			raises("VN000", () -> registry.connect("vecdsl:opensearch:http://127.0.0.1:9", Map.of("apiKeyEnv", "K"),
					System::getenv));
			raises("VN000", () -> registry.connect("vecdsl:opensearch:http://127.0.0.1:9", Map.of("timeoutSeconds", 0),
					System::getenv));
			raises("VN002", () -> registry.connect("vecdsl:opensearch:http://127.0.0.1:9", Map.of("password", "x"),
					System::getenv));
			raises("VN002", () -> registry.connect("vecdsl:opensearch:http://admin:secret@127.0.0.1:9"));
		});
		check("credentials through the resolver: user option, else VECDSL_OPENSEARCH_USER, else admin; unset password is none", () -> {
			try (Fake fake = new Fake()) {
				String url = "vecdsl:opensearch:" + fake.url();
				try (Connection c = registry.connect(url, Map.of("user", "u", "passwordEnv", "P"),
						name -> name.equals("P") ? "pw" : null)) {
					require(c.isValid(2000), "valid");
				}
				String basic = "Basic " + Base64.getEncoder().encodeToString("u:pw".getBytes(StandardCharsets.UTF_8));
				require(fake.authorizations.get(fake.authorizations.size() - 1).equals(basic), "user and password");
				try (Connection c = registry.connect(url, Map.of(), name -> name.equals("VECDSL_OPENSEARCH_USER") ? "v"
						: name.equals("VECDSL_OPENSEARCH_PASSWORD") ? "pw2" : null)) {
					require(c.isValid(2000), "valid");
				}
				basic = "Basic " + Base64.getEncoder().encodeToString("v:pw2".getBytes(StandardCharsets.UTF_8));
				require(fake.authorizations.get(fake.authorizations.size() - 1).equals(basic), "the user variable");
				try (Connection c = registry.connect(url, Map.of(), name -> name.equals("VECDSL_OPENSEARCH_PASSWORD") ? "pw3"
						: null)) {
					require(c.isValid(2000), "valid");
				}
				basic = "Basic " + Base64.getEncoder().encodeToString("admin:pw3".getBytes(StandardCharsets.UTF_8));
				require(fake.authorizations.get(fake.authorizations.size() - 1).equals(basic), "admin by default");
				try (Connection c = registry.connect(url, Map.of(), name -> null)) {
					require(c.isValid(2000), "valid");
					require(driver.serverVersion((org.ftn.vecdsl.vdbc.spi.Session) session(c)).equals("3.9.0"), "version");
					require(c.unwrap(Object.class) instanceof OpenSearchClient, "unwrap: the SDK's OpenSearchClient");
				}
				require(fake.authorizations.get(fake.authorizations.size() - 1).equals("null"), "no credential");
			}
		});
		check("a closed port: isValid() false, a statement is VN000 (transient) with the runtime's message", () -> {
			try (Connection c = registry.connect("vecdsl:opensearch:http://127.0.0.1:9", Map.of("timeoutSeconds", 5),
					name -> null)) {
				require(!c.isValid(2000), "not valid");
				VdbcException e = raises("VN000", () -> c.execute(MAKE, Map.of()));
				require(e.isTransient() && e.getMessage().contains("did not get an answer from OpenSearch"), "message "
						+ e.getMessage());
			}
		});
		check("translate: HTTP status and error type from the runtime's failure; connect and timeout causes", () -> {
			Map<String, String[]> cases = Map.of(
					"GET /x/_search failed with status 404: index_not_found_exception: no such index [x]",
					new String[] {"VE003", "HTTP 404 index_not_found_exception"},
					"PUT /x failed with status 400: resource_already_exists_exception: index [x] already exists",
					new String[] {"VE002", "HTTP 400 resource_already_exists_exception"},
					"POST /_bulk failed with status 429: rejected_execution_exception: rejected",
					new String[] {"VE001", "HTTP 429 rejected_execution_exception"},
					"GET / failed with status 401: security_exception: Unauthorized",
					new String[] {"VN000", "HTTP 401 security_exception"},
					"POST /x/_search failed with status 400: search_phase_execution_exception: all shards failed",
					new String[] {"VE000", "HTTP 400 search_phase_execution_exception"},
					"GET / answered with status 502 and an unreadable body", new String[] {"VE001", "HTTP 502"});
			for (Map.Entry<String, String[]> e : cases.entrySet()) {
				RuntimeException error = new IllegalStateException("wrapped", new RuntimeException(e.getKey()));
				VendorFailure f = driver.translate(new RuntimeException(e.getKey()));
				require(f.code().equals(e.getValue()[0]) && f.vendorCode().equals(e.getValue()[1])
						&& f.vendorMessage().equals(e.getKey()), e.getKey() + ": " + f);
				require(driver.translate(error).code().equals(e.getValue()[0]), "in the cause chain: " + e.getKey());
			}
			require(driver.translate(new RuntimeException("no answer", new java.net.ConnectException("refused"))).code()
					.equals("VN000"), "refused");
			require(driver.translate(new RuntimeException("no answer", new java.net.SocketTimeoutException("read")))
					.code().equals("VT000"), "read timeout");
		});
		check("an error status of the server through the runtime: a second drop is VE003 with the vendor code (the fake's 404)", () -> {
			try (Fake fake = new Fake(); Connection c = registry.connect("vecdsl:opensearch:" + fake.url(), Map.of(),
					name -> null)) {
				VdbcException e = raises("VE003", () -> c.execute(MAKE + "gone: drop ay_items\nagain: drop ay_items\n", Map.of()));
				String code = e.getDiagnostics().isEmpty() || e.getDiagnostics().get(0).vendor() == null ? null
						: e.getDiagnostics().get(0).vendor().code();
				require(String.valueOf(code).equals("HTTP 404 index_not_found_exception"), "vendor code " + code);
			}
		});
		check("the records without a value form the group null: their hit has no fields", () -> {
			try (Fake fake = new Fake(); OpenSearchRuntime.Client client = OpenSearchRuntime.connect(Map.of("url", fake.url(), "password_variable", "PATH"))) {
				Object groups = OpenSearchRuntime.search(client, Map.of("index", "groups", "body", Map.of("query", Map.of()), "key", "id",
						"score", Map.of("kind", "relevance"), "group", "g"));
				List<Object> values = new ArrayList<>();
				((List<?>) groups).forEach(group -> values.add(((Map<?, ?>) group).get("group")));
				require(values.equals(java.util.Arrays.asList("x", null)), String.valueOf(groups));
			}
		});
		check("the result-shape clauses keep whole numbers beyond 2^53: two neighbours stay two groups and terms, also under a boost; a sum is refused", () -> {
			long base = 471396613845947751L;
			List<Object> records = new java.util.ArrayList<>();
			for (long i = 0; i < 4; i++) {
				records.add(Map.of("id", i, "score", 1.0 - i / 10.0, "n", base + i / 2));
			}
			java.util.function.Function<Map<String, Object>, Object> shaped = clause -> {
				Map<String, Object> spec = new java.util.HashMap<>(Map.of("limit", 10L, "score", "similarity", "keyField", "id", "output", List.of("n")));
				spec.putAll(clause);
				return org.ftn.vecdsl.vdbc.driver.opensearch.runtime.OpenSearchRuntime.shape(null, Map.of("candidates", records, "spec", spec, "vectors", List.of()));
			};
			Map<String, Object> boost = Map.of("functions", List.of(Map.of("name", "b", "kind", "condition", "when", Map.of("field", List.of("n"), "op", "eq", "value", base + 1), "weight", 3.0)));
			String groups = String.valueOf(shaped.apply(Map.of("group", Map.of("field", List.of("n"), "size", 2L), "boost", boost)));
			int first = groups.indexOf("group=" + (base + 1) + ",");
			require(first >= 0 && first < groups.indexOf("group=" + base + ","), groups);
			String terms = String.valueOf(shaped.apply(Map.of("aggregations", List.of(Map.of("name", "t", "kind", "terms", "field", List.of("n"))))));
			require(terms.contains("{key=" + base + ", count=2}") && terms.contains("{key=" + (base + 1) + ", count=2}"), terms);
			try {
				shaped.apply(Map.of("aggregations", List.of(Map.of("name", "s", "kind", "sum", "field", List.of("n")))));
			} catch (UnsupportedOperationException e) {
				require(e.getMessage().contains("sum over the field n, which holds whole numbers beyond 9007199254740991"), e.getMessage());
				return;
			}
			throw new AssertionError("a sum was computed");
		});
		check("hits: the key field, score, highlight and explanation out of each record", () -> {
			StatementPlan.CollectionInfo items = new StatementPlan.CollectionInfo("items", "sku", "int",
					Map.of("v", Map.of("metric", "cosine")));
			Map<String, Object> search = Map.of("$type", "KeywordSearch", "collection", "items", "$norm", Map.of("score", true),
					"highlighted", List.of("title"), "explain", true);
			RawResult.Hits hits = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, search, Map.of("items", items),
					List.of(Map.of("sku", 7, "score", 0.5, "title", "a", "highlight", Map.of("title", List.of("<em>a</em>")),
							"explanation", Map.of("value", 1.0))), false);
			RawResult.CandidateHit hit = hits.hits().get(0);
			require(hit.key().equals(7) && hit.score() == 0.5 && hit.fields().equals(Map.of("title", "a"))
					&& hit.highlight() instanceof Map<?, ?> && hit.explanation() instanceof Map<?, ?>, "search " + hit);
			Map<String, Object> get = Map.of("$type", "GetById", "collection", "items");
			RawResult.Hits records = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, get, Map.of("items", items),
					List.of(Map.of("sku", 8, "title", "b", "highlight", "kept")), false);
			require(records.hits().get(0).key().equals(8) && records.hits().get(0).score() == null
					&& records.hits().get(0).fields().equals(Map.of("title", "b", "highlight", "kept")), "get " + records);
		});
		check("wrap: VN004 for another client, VN000 for an option; an OpenSearchClient or its transport, left open", () -> {
			raises("VN004", () -> registry.wrap(new Object(), "opensearch", Map.of(), System::getenv));
			try (Fake fake = new Fake()) {
				ApacheHttpClient5Transport transport = OpenSearchDriver.transport(URI.create(fake.url()), null, 10);
				OpenSearchClient app = new OpenSearchClient(transport);
				raises("VN000", () -> registry.wrap(app, "opensearch", Map.of("user", "u"), System::getenv));
				try (Connection wrapped = registry.wrap(app, "opensearch", Map.of(), System::getenv)) {
					require(wrapped.unwrap(Object.class) == app && wrapped.isValid(2000), "unwrap and valid");
					wrapped.execute(MAKE, Map.of());
				}
				require(fake.indices.contains("ay_items") && app.info().version().number().equals("3.9.0"),
						"the application's client is usable after close");
				try (Connection wrapped = registry.wrap(transport, "opensearch", Map.of(), System::getenv)) {
					require(wrapped.unwrap(Object.class) == transport && wrapped.isValid(2000), "the transport");
				}
				require(app.info().version().number().equals("3.9.0"), "the transport stays open");
				transport.close();
			}
		});
		serverCheck("opensearch_demo through the core: the statements of the server recording (results.json)", () -> {
			Map<String, Object> recorded = Json.parseObject(Files.readString(root.resolve(
					"vdbc-tck/expected/opensearch_demo/opensearch/results.json"), StandardCharsets.UTF_8));
			try (Connection c = registry.connect("vecdsl:opensearch:" + server, Map.of(), System::getenv)) {
				PreparedStatement p = c.prepare(sample("opensearch_demo"));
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
							keys.add(String.valueOf(h.key()));
						}
						List<Object> wantKeys = new ArrayList<>();
						for (Object row : (List<Object>) st.get("rows")) {
							wantKeys.add(String.valueOf(((Map<String, Object>) row).get("key")));
						}
						require(keys.equals(wantKeys), label + ": " + keys + " vs " + wantKeys);
					}
				}
				String version = driver.serverVersion((org.ftn.vecdsl.vdbc.spi.Session) session(c));
				require(version != null && version.startsWith("3."), "server version " + version);
			}
		});
		serverCheck("passwordEnv through the connection's resolver; with a wrong password the connection is not valid", () -> {
			String password = System.getenv(OpenSearchDriver.DEFAULT_PASSWORD_ENV);
			try (Connection c = registry.connect("vecdsl:opensearch:" + server, Map.of("passwordEnv", "VDBC_TEST_OTHER"),
					name -> name.equals("VDBC_TEST_OTHER") ? password : null)) {
				require(c.isValid(5000), "valid through the named variable");
			}
			if (password != null) {
				try (Connection c = registry.connect("vecdsl:opensearch:" + server, Map.of("passwordEnv", "VDBC_TEST_OTHER"),
						name -> name.equals("VDBC_TEST_OTHER") ? "wrong" : null)) {
					require(!c.isValid(5000), "not valid with a wrong password");
				}
			}
		});
		check("Field limits are checked by the runtime before each write, defaults included, and for an update with set"
				+ "; nothing is sent; the messages of the Qdrant and Weaviate runtimes", () -> {
			Map<String, Object> limits = Map.of("tags", Map.of("max_items", 2L), "body", Map.of("max_size", 4L));
			refused(() -> OpenSearchRuntime.write(null, Map.of("index", "notes", "key", "id", "op", "create", "counter", "insert_count", "limits", limits,
					"records", List.of(Map.of("id", 2L, "tags", List.of("a")), Map.of("id", 3L, "tags", List.of("a", "b", "c"))))),
					"tags has 3 items; at most 2 are allowed");
			refused(() -> OpenSearchRuntime.write(null, Map.of("index", "notes", "key", "id", "op", "patch", "counter", "update_count", "limits", limits,
					"records", List.of(Map.of("id", 1L, "body", "abc\u00e9")))), "body is larger than 4 bytes");
			refused(() -> OpenSearchRuntime.write(null, Map.of("index", "notes", "key", "id", "op", "index", "counter", "upsert_count", "limits", limits,
					"defaults", Map.of("body", "longer"), "records", List.of(Map.of("id", 5L)))), "body is larger than 4 bytes");
			Path file = Files.createTempFile("qd3-", ".jsonl");
			try {
				Files.writeString(file, "{\"id\": 6, \"tags\": [\"a\", \"b\", \"c\"]}\n", StandardCharsets.UTF_8);
				refused(() -> OpenSearchRuntime.importFile(null, Map.of("index", "notes", "key", "id", "op", "create", "counter", "insert_count",
						"limits", limits, "location", file.toString())), "tags has 3 items; at most 2 are allowed");
			} finally {
				Files.deleteIfExists(file);
			}
			refused(() -> OpenSearchRuntime.checkLimits(null, Map.of("limits", Map.of("body", Map.of("max_size", 4L)), "record", Map.of("body", "abcde"))),
					"body is larger than 4 bytes");
			require(OpenSearchRuntime.checkLimits(null, Map.of("limits", Map.of("body", Map.of("max_size", 4L)), "record", Map.of("body", "abcd"))) == null,
					"a value within its limit passes");
		});
		check("The field limit helper counts max_size in UTF-8 bytes and max-length in characters, with a multi-byte value at the "
				+ "boundary; the messages of the Qdrant runtime", () -> {
			java.util.function.BiFunction<Map<String, Object>, String, String> outcome = (limits, value) -> {
				try {
					OpenSearchRuntime.checkLimits(null, Map.of("limits", limits, "record", Map.of("body", value)));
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
		System.out.println("unit tests (java driver opensearch): " + passed + " passed, " + failed + " failed, " + skipped
				+ " skipped");
	}

	public static void main(String[] args) throws Exception {
		OpenSearchDriverTests tests = new OpenSearchDriverTests();
		tests.run();
		System.exit(tests.failed == 0 ? 0 : 1);
	}
}
