/*
 * vecdsl-driver-vespa for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.vespa;

import java.io.IOException;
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
import org.ftn.vecdsl.vdbc.driver.vespa.runtime.VespaRuntime;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.Session;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

/**
 * The unit tests of the Java Vespa driver, a main-class runner (no test framework: the build is javac alone), in
 * the style. One line per case and a summary; exit status 1 when a case failed. The offline
 * cases run against FakeVespa (two JDK HttpServers in this JVM, the counterpart of the Python driver's fake_vespa.py;
 * not an engine). The cases that need a node read its query URL from VECDSL_TEST_VESPA_URL (http://127.0.0.1:8090; the
 * config server from VECDSL_TEST_VESPA_CONFIG_URL, default port 19071 of the same host) and are skipped without it; they
 * leave the node as they found it (the demo's documents and application removed).
 */
public final class VespaDriverTests {

	private int passed;
	private int failed;
	private int skipped;
	private final Path root = Path.of("").toAbsolutePath();
	private final Registry registry = Registry.get();
	private final VespaDriver driver = new VespaDriver();
	private final String server = System.getenv("VECDSL_TEST_VESPA_URL");
	private static final String SECRET = "tck-secret-not-in-messages";
	private static final String ITEMS = "schema items {\n    document items {\n        field id type int {\n"
			+ "            indexing: attribute | summary\n        }\n    }\n}\n";
	private static final Map<String, Object> PACKAGE = Map.of("services.xml", services("items"), "schemas/items.sd", ITEMS);
	private static final Map<String, Object> WIDER = Map.of("services.xml", services("items"), "schemas/items.sd", ITEMS.replace(
			"    }\n}\n", "        field title type string {\n            indexing: attribute | summary\n        }\n    }\n}\n"));
	private static final String OVERRIDE = "<validation-overrides><allow until=\"{" + "{until}}\">schema-removal</allow></validation-overrides>";

	static String services(String... names) {
		StringBuilder out = new StringBuilder("<services version=\"1.0\">\n    <content id=\"vecdsl\" version=\"1.0\">\n        <documents>\n");
		for (String name : names) {
			out.append("            <document type=\"").append(name).append("\" mode=\"index\"/>\n");
		}
		return out.append("        </documents>\n    </content>\n</services>\n").toString();
	}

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
			System.out.println("skip " + name + ": needs a Vespa node (VECDSL_TEST_VESPA_URL)");
			return;
		}
		check(name, body);
	}

	String configOf(String query) {
		String given = System.getenv("VECDSL_TEST_VESPA_CONFIG_URL");
		return given != null && !given.isEmpty() ? given : query.replaceAll(":\\d+/*$", "") + ":19071";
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

	static Object session(Connection c) throws Exception {
		java.lang.reflect.Field field = c.getClass().getDeclaredField("session");
		field.setAccessible(true);
		return field.get(c);
	}

	static Map<String, Object> options(FakeVespa fake) {
		return Map.of("configUrl", fake.configUrl, "timeoutSeconds", 5);
	}

	@SuppressWarnings("unchecked")
	void run() throws Exception {
		check("descriptor and features: VDBC 0.1, no vendor SDK (java.net.http), no cancel, the core's timeout", () -> {
			var d = driver.descriptor();
			require(d.vendor().equals("vespa") && d.driverVersion().equals("0.1.0") && d.vdbcVersion().equals("0.1")
					&& d.vecdslRange().equals(">=1.0,<2.0") && d.conformance() == Driver.Conformance.EXECUTE, "descriptor " + d);
			require(d.sdk().packageName().equals("java.net.http") && d.sdk().installed() != null
					&& d.sdk().supported().contains("pins no vendor SDK"), "sdk " + d.sdk());
			Capabilities.DriverFeatures f = driver.features();
			require(!f.cancel() && f.timeout() == Capabilities.TimeoutEnforcement.CORE && !f.nativeScore() && !f.streaming()
					&& f.transactions() == Capabilities.Transactions.NONE && f.async() == Capabilities.AsyncStyle.NONE
					&& !f.windowedTotals() && f.sessionSettings().isEmpty(), "features " + f);
			require(registry.drivers().stream().anyMatch(x -> x.vendor().equals("vespa")), "ServiceLoader finds it");
			for (String url : List.of("vecdsl:vespa:http://127.0.0.1:8090", "vecdsl:vespa:https://search.example:443")) {
				require(driver.accepts(url), url);
			}
			for (String url : List.of("vecdsl:vespa:", "vecdsl:vespa:127.0.0.1:8090", "vecdsl:vespa:http://",
					"vecdsl:opensearch:http://127.0.0.1:9201", "vecdsl:qdrant::memory:")) {
				require(!driver.accepts(url), url);
			}
		});
		check("the shipped runtime is the generator's (package line aside); the generated pom.xml pins Gson only", () -> {
			Path generator = root.resolve("org.ftn.vecDSL/src/org/ftn/vecDSL/generator/vespa");
			String template = Files.readString(generator.resolve("java/VespaRuntime.java.template"), StandardCharsets.UTF_8);
			String shipped;
			try (var in = VespaDriver.class.getClassLoader().getResourceAsStream("META-INF/vecdsl/runtime/VespaRuntime.java")) {
				require(in != null, "the jar carries META-INF/vecdsl/runtime/VespaRuntime.java");
				shipped = new String(in.readAllBytes(), StandardCharsets.UTF_8);
			}
			require(shipped.equals(template.replace("{{java.package}}", "org.ftn.vecdsl.vdbc.driver.vespa.runtime")),
					"the shipped runtime differs from the rendered template (its only placeholder is the package line)");
			require(shipped.contains("import java.net.http.HttpClient;") && !shipped.contains("import com.yahoo"),
					"the runtime speaks java.net.http");
			String pom = Files.readString(generator.resolve("java/pom.xml"), StandardCharsets.UTF_8);
			Matcher dependency = Pattern.compile("<artifactId>([^<]+)</artifactId>\\s*<version>").matcher(
					pom.substring(pom.indexOf("<dependencies>"), pom.indexOf("</dependencies>")));
			List<String> artifacts = new ArrayList<>();
			while (dependency.find()) {
				artifacts.add(dependency.group(1));
			}
			require(artifacts.equals(List.of("gson")), "the generated pom.xml's dependencies " + artifacts);
		});
		check("connect: the config server's health, the token from the resolver, the options; isValid and version", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				String url = "vecdsl:vespa:" + fake.url;
				List<String> seen = new ArrayList<>();
				Map<String, Object> given = new java.util.HashMap<>(options(fake));
				given.put("tokenEnv", "MY_TOKEN");
				given.put("timeoutSeconds", 7);
				Session session = driver.open(url, given, name -> {
					seen.add(name);
					return name.equals("MY_TOKEN") ? SECRET : null;
				});
				require(seen.equals(List.of("MY_TOKEN")), "resolver asked " + seen);
				require(fake.requests.get(0)[0].equals("GET /state/v1/health") && ("Bearer " + SECRET).equals(fake.requests
						.get(0)[1]), "first request " + List.of(fake.requests.get(0)));
				VespaRuntime.Client client = (VespaRuntime.Client) session.client();
				require(Adopt.get(client, "url").equals(fake.url) && Adopt.get(client, "configUrl").equals(fake.configUrl)
						&& (double) Adopt.get(client, "timeout") == 7.0 && SECRET.equals(Adopt.get(client, "token")),
						"the runtime client's fields");
				// no application yet: the container does not answer, the config server does; connect and isValid accept that
				require(driver.isValid(session, 2000) && VespaDriver.VERSION.equals("0.1.0")
						&& FakeVespa.VERSION.equals(driver.serverVersion(session)), "valid, version");
				driver.close(session);
				require(!driver.isValid(session, 2000), "closed: not valid");
				Session anonymous = driver.open(url, options(fake), name -> null);
				require(fake.requests.get(fake.requests.size() - 1)[1] == null, "an unset variable means no token");
				driver.close(anonymous);
				String port = fake.url.substring(fake.url.lastIndexOf(':') + 1);
				List<Object[]> bad = List.of(new Object[] {url, Map.of("unknown", 1)}, new Object[] {url, Map.of(
						"allowReplace", "maybe")}, new Object[] {"vecdsl:vespa:", Map.of()}, new Object[] {
								"vecdsl:vespa:http://reader@127.0.0.1:" + port, options(fake)}, new Object[] {url + "/search",
										options(fake)}, new Object[] {url, Map.of("configUrl", "ftp://127.0.0.1:19071")},
						new Object[] {url, Map.of("configUrl", fake.configUrl, "timeoutSeconds", 0)});
				for (Object[] b : bad) {
					raises("VN000", () -> driver.open((String) b[0], (Map<String, Object>) b[1], System::getenv));
				}
				VdbcException down = raises("VN000", () -> driver.open("vecdsl:vespa:http://vespa.invalid:9", Map.of("configUrl",
						"http://vespa.invalid:9", "timeoutSeconds", 5), name -> SECRET));
				require(!down.getMessage().contains(SECRET), "the token is not in the message");
				VdbcException secret = raises("VN002", () -> registry.connect(url, Map.of("token", SECRET), System::getenv));
				require(!secret.getMessage().contains(SECRET), "VN002 without the secret");
				raises("VN002", () -> registry.connect("vecdsl:vespa:http://user:" + SECRET + "@127.0.0.1:8090"));
			}
		});
		check("without configUrl the config server is the URL's host on port 19071", () -> {
			// a host name that never resolves (RFC 6761, ".invalid"): the result does not depend on what listens on port
			// 19071 of this machine (a real Vespa there made the old form of this case reach it)
			VdbcException e = raises("VN000", () -> driver.open("vecdsl:vespa:http://vespa.invalid:8090", Map.of("timeoutSeconds", 5),
					name -> null));
			require(e.getMessage().contains("config server at http://vespa.invalid:19071 is not up"), e.getMessage());
		});
		check("a foreign application is refused unless allowReplace; a vecDSL package needs the query endpoint", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				String url = "vecdsl:vespa:" + fake.url;
				fake.deployForeign();
				VdbcException e = raises("VN000", () -> driver.open(url, options(fake), name -> null));
				require(e.getMessage().contains("allowReplace"), e.getMessage());
				Map<String, Object> allowed = new java.util.HashMap<>(options(fake));
				allowed.put("allowReplace", "true");
				Session replace = driver.open(url, allowed, name -> null);
				require(driver.isValid(replace, 2000), "allowed: valid");
				driver.close(replace);
				fake.deployOurs("items");
				Session ours = driver.open(url, options(fake), name -> null);
				require(driver.isValid(ours, 2000), "ours: valid");
				fake.fail.put("/status.html", new Object[] {503, Map.of("message", "restarting")});
				require(!driver.isValid(ours, 2000), "the query endpoint down: not valid");
				raises("VN000", () -> driver.open(url, options(fake), name -> null));
				driver.close(ours);
			}
		});
		check("translate: the HTTP status in the runtime's message, transport failures, conflicts, waits (D26)", () -> {
			Object[][] statuses = {{404, "VE003", false}, {409, "VE002", false}, {412, "VE002", false}, {429, "VE001", true},
					{503, "VE001", true}, {408, "VT000", true}, {401, "VN000", true}, {400, "VE000", false}, {500, "VE000",
							false}};
			for (Object[] s : statuses) {
				RuntimeException error = runtimeError("VespaException", "querying failed with HTTP " + s[0] + ": something");
				VendorFailure f = driver.translate(error);
				require(f.code().equals(s[1]) && f.transientFailure() == (boolean) s[2] && f.vendorCode().equals("HTTP " + s[0])
						&& f.vendorMessage().equals(error.getMessage()), s[0] + ": " + f);
				require(driver.translate(new IllegalStateException("wrapped", error)).code().equals(s[1]), "in the chain");
			}
			require(driver.translate(runtimeError("VespaException", "querying failed with HTTP 400: Could not find document "
					+ "type 'items'")).code().equals("VE003"), "unknown type");
			require(driver.translate(runtimeError("VespaException", "GET http://127.0.0.1:9/status.html failed: "
					+ "java.net.ConnectException")).code().equals("VN000"), "refused");
			require(driver.translate(runtimeError("VespaException", "POST http://x/search/ failed: "
					+ "java.net.http.HttpTimeoutException: request timed out")).code().equals("VT000"), "request timeout");
			require(driver.translate(runtimeError("ConflictException", "collection items already exists")).code()
					.equals("VE002"), "conflict");
			VendorFailure waited = driver.translate(new IllegalStateException("the application did not converge on session "
					+ "3 within 600 s (serviceconverge: {})"));
			require(waited.code().equals("VT000") && waited.vendorCode().equals(VespaDriver.VISIBILITY), "wait " + waited);
			require(driver.translate(new IllegalStateException("reindexing items did not finish within 1 s (state null)"))
					.vendorCode().equals(VespaDriver.VISIBILITY), "reindexing wait");
			require(driver.translate(runtimeError("VespaException", "collection items does not exist")).code().equals("VE003"),
					"missing");
			require(driver.translate(new RuntimeException("other")).code().equals("VE000"), "other");
		});
		check("wrap: VN004 for another object, VN000 for an option; the runtime's Client, valid until it is closed", () -> {
			raises("VN004", () -> registry.wrap(new Object(), "vespa", Map.of(), System::getenv));
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client client = VespaDriver.newClient(fake.url, fake.configUrl, null, 30.0);
				raises("VN000", () -> registry.wrap(client, "vespa", Map.of("timeoutSeconds", 3), System::getenv));
				Session session = driver.wrap(client, Map.of());
				require(!session.owned() && session.client() == client && session.settings().isEmpty()
						&& driver.isValid(session, 2000), "wrapped session");
				try (Connection wrapped = registry.wrap(client, "vespa", Map.of(), System::getenv)) {
					require(wrapped.unwrap(Object.class) == client && wrapped.isValid(2000), "unwrap");
				}
				require(driver.isValid(session, 2000), "the application's client is usable after the connection's close");
				client.close();
				require(!driver.isValid(session, 2000), "the Java runtime's Client has a closed state (its HttpClient)");
			}
		});
		check("a generated module's VespaRuntime.Client is adopted over the session's HttpClient", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				Session session = driver.open("vecdsl:vespa:" + fake.url, options(fake), name -> SECRET);
				@SuppressWarnings("unchecked")
				java.util.function.Function<Class<?>, Object> factory = (java.util.function.Function<Class<?>, Object>) session
						.runtimeClient();
				require(factory.apply(VespaRuntime.class) == session.client(), "the driver's copy is the session's client");
				driver.close(session);
				boolean refused;
				try {
					factory.apply(VespaRuntime.class);
					refused = false;
				} catch (IllegalStateException e) {
					refused = true;
				}
				require(refused, "a closed session adopts nothing");
			}
		});
		check("rebuild index waits for the reindexing run it triggered (D26), a wait past its limit is vecdsl.visibility",
				() -> {
					try (FakeVespa fake = new FakeVespa()) {
						fake.deployOurs("items");
						VespaRuntime.Client client = VespaDriver.newClient(fake.url, fake.configUrl, null, 30.0);
						Object first = VespaRuntime.reindex(client, VespaRuntime.args("document_type", "items", "timeout", 20));
						require(first.equals(Map.of("collection", "items", "state", "successful")), "first " + first);
						Object ready = fake.reindexing.get("items").get("readyMillis");
						fake.reindexPolls = 2;
						long polls = fake.requests.stream().filter(r -> r[0].endsWith("/reindexing")).count();
						VespaRuntime.reindex(client, VespaRuntime.args("document_type", "items", "timeout", 30));
						require(!fake.reindexing.get("items").get("readyMillis").equals(ready), "a new run");
						require(fake.requests.stream().filter(r -> r[0].endsWith("/reindexing")).count() - polls >= 3,
								"polled until the new run");
						fake.reindexPolls = 1_000_000;
						IllegalStateException late = null;
						try {
							VespaRuntime.reindex(client, VespaRuntime.args("document_type", "items", "timeout", 1));
						} catch (IllegalStateException e) {
							late = e;
						}
						require(late != null && driver.translate(late).vendorCode().equals(VespaDriver.VISIBILITY),
								"late " + late);
						client.close();
					}
				});
		check("hits: id, score, highlight and explanation out of each record; groups and windows", () -> {
			StatementPlan.CollectionInfo items = new StatementPlan.CollectionInfo("items", "sku", "int",
					Map.of("v", Map.of("metric", "cosine")));
			Map<String, Object> scored = Map.of("$type", "KeywordSearch", "collection", "items", "$norm", Map.of("score",
					Map.of()), "withVectors", true, "highlighted", List.of("items.title"), "explain", true);
			RawResult.Hits hits = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, scored, Map.of("items", items),
					List.of(Map.of("id", 7, "score", 0.5, "title", "a", "v", List.of(1.0), "highlight", Map.of("title", List.of(
							"<hi>a</hi>")), "explanation", Map.of("bm25(title)", 0.5))), false);
			RawResult.CandidateHit hit = hits.hits().get(0);
			require(hit.key().equals(7) && hit.score() == 0.5 && hit.fields().equals(Map.of("title", "a"))
					&& hit.vectors().get("v")[0] == 1.0f && hit.highlight() instanceof Map<?, ?>
					&& hit.explanation() instanceof Map<?, ?>, "search " + hit);
			Map<String, Object> scroll = Map.of("$type", "Scroll", "collection", "items");
			RawResult.Hits rows = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, scroll, Map.of("items", items), List.of(
					Map.of("id", 1, "sku", 1, "score", 3)), false);
			require(rows.hits().get(0).key().equals(1) && rows.hits().get(0).score() == null
					&& rows.hits().get(0).fields().equals(Map.of("score", 3)), "scroll " + rows);
			RawResult.Windowed shaped = (RawResult.Windowed) Raw.adapt(StatementResult.Kind.ROWS, scored, Map.of("items",
					items), Map.of("hits", List.of(Map.of("id", 2, "score", 1.0)), "total", 9), false);
			require(shaped.total() == 9L, "window " + shaped);
			RawResult.Groups groups = (RawResult.Groups) Raw.adapt(StatementResult.Kind.ROWS, scored, Map.of("items", items),
					List.of(Map.of("group", "g", "hits", List.of(Map.of("id", 3, "score", 1)))), false);
			require(groups.groups().get(0).getKey().equals("g") && groups.groups().get(0).getValue().get(0).key().equals(3),
					"groups " + groups);
		});
		check("D39: deploy only when the package changes", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = VespaDriver.newClient(fake.url, fake.configUrl, null, 30.0);
				VespaRuntime.deploy(c, VespaRuntime.args("files", PACKAGE, "created", List.of("items")));
				require(fake.deployments() == 1, "first " + fake.deployments());
				VespaRuntime.deploy(c, VespaRuntime.args("files", PACKAGE, "created", List.of("items"), "skip_existing", true));
				VespaRuntime.deploy(c, VespaRuntime.args("files", PACKAGE));
				VespaRuntime.deploy(c, VespaRuntime.args("files", PACKAGE, "overrides", OVERRIDE));
				require(fake.deployments() == 1, "an unchanged package deploys nothing: " + fake.deployments());
				require(fake.count("GET /status.html") >= 3, "the unchanged path still waits until the node serves (D26)");
				VespaRuntime.deploy(c, VespaRuntime.args("files", WIDER));
				VespaRuntime.deploy(c, VespaRuntime.args("files", WIDER));
				require(fake.deployments() == 2, "a field more, once: " + fake.deployments());
				Map<String, Object> more = new java.util.LinkedHashMap<>(WIDER);
				more.put("services.xml", services("items", "more"));
				more.put("schemas/more.sd", "schema more {\n    document more {\n    }\n}\n");
				VespaRuntime.deploy(c, VespaRuntime.args("files", more));
				require(fake.deployments() == 3 && fake.types().equals(List.of("items", "more")), "a schema more");
				VespaRuntime.deploy(c, VespaRuntime.args("files", WIDER, "dropped", List.of("more"), "overrides", OVERRIDE));
				require(fake.deployments() == 4 && fake.types().equals(List.of("items")), "a schema less");
			}
		});
		check("D39: a drop of the last collection parks the application; the TCK's reset still removes it", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = VespaDriver.newClient(fake.url, fake.configUrl, null, 30.0);
				VespaRuntime.deploy(c, VespaRuntime.args("files", PACKAGE, "created", List.of("items")));
				VespaRuntime.deploy(c, VespaRuntime.args("files", Map.of(), "dropped", List.of("items")));
				require(fake.types().equals(List.of(VespaRuntime.PARKED)), "parked: " + fake.types());
				require(fake.files.get("services.xml").contains("type=\"vecdsl_parked\""), "services.xml");
				require(fake.count("DELETE /application/v2/tenant/default/application/default") == 0, "no removal");
				try {
					VespaRuntime.requireCollection(c, VespaRuntime.args("document_type", "items"));
					throw new AssertionError("items is not a collection any more");
				} catch (VespaRuntime.VespaException e) {
					require(e.getMessage().contains("collection items does not exist"), e.getMessage());
				}
				long before = fake.deployments();
				VespaRuntime.deploy(c, VespaRuntime.args("files", Map.of(), "dropped", List.of("items"), "ignore_missing", true));
				require(fake.deployments() == before, "drop if-exists on a parked node changes nothing");
				VespaRuntime.deploy(c, VespaRuntime.args("files", WIDER, "created", List.of("items")));
				require(fake.types().equals(List.of("items")) && fake.files.get("validation-overrides.xml").contains("schema-removal"),
						"unparked with the override");
				VespaRuntime.count(c, VespaRuntime.args("body", VespaRuntime.args("yql", "select * from items where title contains @t"),
						"texts", VespaRuntime.args("t", "x")));
				VespaRuntime.deploy(c, VespaRuntime.args("files", Map.of()));
				require(fake.files == null && fake.count("DELETE /application/v2/tenant/default/application/default") == 1,
						"the reset removes the application");
			}
		});
		check("D39: a config change that leaves documents unusable fails the statement", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = VespaDriver.newClient(fake.url, fake.configUrl, null, 30.0);
				VespaRuntime.deploy(c, VespaRuntime.args("files", PACKAGE, "created", List.of("items")));
				fake.changeActions = Map.of("restart", List.of(Map.of("clusterName", "vecdsl", "messages",
						List.of("Document type 'items': Field 'id' changed: add fast-search attribute"))));
				VespaRuntime.deploy(c, VespaRuntime.args("files", WIDER));
				fake.changeActions = Map.of("restart", List.of(Map.of("clusterName", "vecdsl", "messages",
						List.of("Document type 'items': Field 'title' changed: add attribute aspect"))));
				try {
					VespaRuntime.deploy(c, VespaRuntime.args("files", PACKAGE));
					throw new AssertionError("an attribute aspect change must fail the statement");
				} catch (VespaRuntime.VespaException e) {
					require(e.getMessage().contains("D39") && e.getMessage().contains(
							"restart: Document type 'items': Field 'title' changed: add attribute aspect"), e.getMessage());
				}
				fake.changeActions = Map.of("refeed", List.of(Map.of("name", "field-type-change", "documentType", "items", "messages",
						List.of("Field 'id' changed: data type: 'int' -> 'long'"))));
				try {
					VespaRuntime.deploy(c, VespaRuntime.args("files", WIDER));
					throw new AssertionError("a refeed must fail the statement");
				} catch (VespaRuntime.VespaException e) {
					require(e.getMessage().contains("refeed: Field 'id' changed"), e.getMessage());
				}
			}
		});
		check("D39: a missing attribute at query time is explained after a reset", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = VespaDriver.newClient(fake.url, fake.configUrl, null, 30.0);
				VespaRuntime.deploy(c, VespaRuntime.args("files", PACKAGE, "created", List.of("items")));
				VespaRuntime.deploy(c, VespaRuntime.args("files", Map.of()));
				VespaRuntime.deploy(c, VespaRuntime.args("files", WIDER, "created", List.of("items")));
				try {
					VespaRuntime.count(c, VespaRuntime.args("body", VespaRuntime.args("yql",
							"select * from items where title contains @t"), "texts", VespaRuntime.args("t", "x")));
					throw new AssertionError("the stale type must fail the filter");
				} catch (VespaRuntime.VespaException e) {
					require(e.getMessage().contains("HTTP 500") && e.getMessage().contains("attribute not found: title")
							&& e.getMessage().contains("restart the Vespa node"), e.getMessage());
					require(driver.translate(e).code().startsWith("VE"), "a vendor error");
				}
			}
		});
		check("programs through the core on the fake: list collections empty without an application; deploy; describe of a "
				+ "missing type fails at the vendor", () -> {
					try (FakeVespa fake = new FakeVespa(); Connection c = registry.connect("vecdsl:vespa:" + fake.url,
							options(fake), name -> null)) {
						ExecutionResult listed = c.prepare("script tckReadOnly\n\ncollectionNames: list collections\n\n"
								+ "databaseNames: list databases\n").execute();
						require(String.valueOf(listed.get("collectionNames").value()).equals("[]")
								&& String.valueOf(listed.get("databaseNames").value()).equals("[]"), "empty lists");
						PreparedStatement order = c.prepare("script tckOrder\n\ndropItems: drop items if-exists\n\n"
								+ "countMissing: describe items\n\ncreateItems: create collection items {\n    primary id\n"
								+ "    field id type int\n    vector-field embedding type float_vector dim 2 metric cosine\n"
								+ "} if-not-exists\n");
						VdbcException e = null;
						try {
							order.execute();
						} catch (VdbcException failure) {
							e = failure;
						}
						require(e != null && e.getCode().startsWith("VE"), "countMissing fails at the vendor: " + e);
						require(order.execute("createItems").kind() == StatementResult.Kind.DONE && fake.types().equals(List.of(
								"items")), "createItems deployed " + fake.types());
						require(fake.files.get("services.xml").contains("<content id=\"vecdsl\""), "a vecDSL package");
						require(FakeVespa.VERSION.equals(c.capabilities().versions().server()), "server version");
					}
				});
		serverCheck("vespa_demo through the core on a node: the statements of the server recording (results.json)", () -> {
			Map<String, Object> recorded = Json.parseObject(Files.readString(root.resolve(
					"vdbc-tck/expected/vespa_demo/vespa/results.json"), StandardCharsets.UTF_8));
			String text = Files.readString(root.resolve("spec/conformance/vespa_demo/program.vecDSL"), StandardCharsets.UTF_8);
			try (Connection c = registry.connect("vecdsl:vespa:" + server, Map.of("configUrl", configOf(server)),
					System::getenv)) {
				PreparedStatement p = c.prepare(text);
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
						List<Object> want = new ArrayList<>();
						for (Object row : (List<Object>) st.get("rows")) {
							want.add(String.valueOf(((Map<String, Object>) row).get("key")));
						}
						require(keys.equals(want), label + ": " + keys + " vs " + want);
					}
				}
				String version = c.capabilities().versions().server();
				require(version != null && version.startsWith("8."), "server version " + version);
			} finally {
				VespaRuntime.Client client = VespaDriver.newClient(server.replaceAll("/+$", ""), configOf(server), System
						.getenv("VECDSL_VESPA_TOKEN"), 60.0);
				VespaRuntime.deploy(client, VespaRuntime.args("files", Map.of(), "dropped", List.of("products"),
						"ignore_missing", true));
				// the drop parks the application (D39); a deploy without files and without a drop removes it
				VespaRuntime.deploy(client, VespaRuntime.args("files", Map.of()));
				client.close();
			}
		});
		serverCheck("tokenEnv through the resolver and isValid on a node; a closed owned connection is not valid", () -> {
			Connection c = registry.connect("vecdsl:vespa:" + server, Map.of("configUrl", configOf(server), "tokenEnv",
					"VDBC_TEST_OTHER"), name -> null);
			require(c.isValid(5000), "valid on the node");
			c.close();
			require(!c.isValid(5000), "closed: not valid");
		});
		check("companion values on the shared vector: packed sign bits, int8 scaled to 127, bfloat16 values as written", () -> {
			List<Double> vector = List.of(0.9, 0.1, 0.3, -0.2, 0.5, -0.4, 0.1, 0.7, -0.05, 0.0, 0.25, -1.0, 0.5, 0.5, -0.5, 0.125);
			require(String.valueOf(VespaRuntime.companionValue(vector, "bits")).equals("[-21, 45]"), "bits");
			require(String.valueOf(VespaRuntime.companionValue(vector, "byte")).equals(
					"[114, 13, 38, -25, 64, -51, 13, 89, -6, 0, 32, -127, 64, 64, -64, 16]"), "byte " + VespaRuntime.companionValue(vector, "byte"));
			require(VespaRuntime.companionValue(vector, "half").equals(vector), "half");
			require(String.valueOf(VespaRuntime.companionValue(List.of(0.0, 0.0), "byte")).equals("[0, 0]"), "zeros");
			try {
				VespaRuntime.companionValue(List.of(1.0), "pq");
				require(false, "an unknown form is refused");
			} catch (IllegalArgumentException expected) {
				require(String.valueOf(expected.getMessage()).contains("unknown companion form"), expected.getMessage());
			}
		});
		check("a write and an update set the companion; a search sends the query tensor its YQL names", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = VespaDriver.newClient(fake.url, fake.configUrl, null, 30.0);
				VespaRuntime.deploy(c, VespaRuntime.args("files", PACKAGE, "created", List.of("items")));
				List<Double> vector = List.of(0.9, 0.1, 0.3, -0.2, 0.5, -0.4, 0.1, 0.7, -0.05, 0.0, 0.25, -1.0, 0.5, 0.5, -0.5, 0.125);
				Map<String, Object> companions = Map.of("vecdsl_byte_v", List.of("v", "byte"), "vecdsl_half_w", List.of("w", "half"));
				VespaRuntime.write(c, VespaRuntime.args("document_type", "items", "key", "id", "records", List.of(Map.of("id", 1, "v", vector,
						"w", List.of(0.5, 0.25))), "policy", "replace", "counter", "upsert_count", "vectors", Map.of("v", 16, "w", 2), "companions",
						companions));
				Map<String, Object> stored = fake.documents.get("items::1");
				require(String.valueOf(stored.get("vecdsl_byte_v")).equals(String.valueOf(VespaRuntime.companionValue(vector, "byte")))
						&& String.valueOf(stored.get("vecdsl_half_w")).equals("[0.5, 0.25]"), "written " + stored);
				List<Double> ones = new ArrayList<>();
				for (int i = 0; i < 16; i++) {
					ones.add(1.0);
				}
				VespaRuntime.update(c, VespaRuntime.args("document_type", "items", "key", "id", "ids", List.of(1), "set", Map.of("v", ones),
						"clear", List.of("w"), "vectors", Map.of("v", 16, "w", 2), "companions", companions));
				stored = fake.documents.get("items::1");
				require(String.valueOf(stored.get("vecdsl_byte_v")).replace(".0", "").equals(String.valueOf(java.util.Collections.nCopies(16, 127)))
						&& stored.containsKey("vecdsl_half_w") && stored.get("vecdsl_half_w") == null, "updated " + stored);
				Map<String, Object> body = VespaRuntime.args("yql", "select * from items where ({targetHits: 2}nearestNeighbor(vecdsl_bits_v, vecdsl_qb))",
						"hits", 1, "input", Map.of("query(vecdsl_q)", vector));
				VespaRuntime.search(c, VespaRuntime.args("body", body, "key", "id", "output", List.of("title"), "metric", "cosine", "feature",
						"vecdsl_distance"));
				Map<String, Object> sent = VespaRuntime.args();
				sent.putAll((Map<String, Object>) fake.queries.get(fake.queries.size() - 1).get("input"));
				require(String.valueOf(sent.get("query(vecdsl_qb)")).replace(".0", "").equals("[-21, 45]") && sent.size() == 2, "sent " + sent);
				Map<String, Object> plain = VespaRuntime.args("yql", "select * from items where ({targetHits: 2}nearestNeighbor(v, vecdsl_q))",
						"hits", 1, "input", Map.of("query(vecdsl_q)", vector));
				VespaRuntime.search(c, VespaRuntime.args("body", plain, "key", "id", "output", List.of("title"), "metric", "cosine", "feature",
						"distance(field,v)"));
				require(((Map<?, ?>) fake.queries.get(fake.queries.size() - 1).get("input")).size() == 1, "a plain search sends one input");
				c.close();
			}
		});
		check("auto-id: an insert returns the keys in the order of its records; a record that brings one stops it before a request", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = VespaDriver.newClient(fake.url, fake.configUrl, null, 30.0);
				VespaRuntime.deploy(c, VespaRuntime.args("files", PACKAGE, "created", List.of("items")));
				List<?> keys = (List<?>) VespaRuntime.writeKeyed(c, VespaRuntime.args("document_type", "items", "key", "id", "records",
						List.of(Map.of("title", "a"), Map.of("title", "b")), "policy", "error", "counter", "insert_count")).get("generated_keys");
				require(keys.size() == 2 && !keys.get(0).equals(keys.get(1)) && fake.documents.size() == 2, "keys " + keys);
				require("a".equals(fake.documents.get("items::" + keys.get(0)).get("title"))
						&& "b".equals(fake.documents.get("items::" + keys.get(1)).get("title")), "documents " + fake.documents);
				try {
					VespaRuntime.writeKeyed(c, VespaRuntime.args("document_type", "items", "key", "id", "records", List.of(Map.of("title", "c"),
							Map.of("id", "own")), "policy", "error", "counter", "insert_count"));
					require(false, "a record with a key is refused");
				} catch (IllegalArgumentException refused) {
					require(refused.getMessage().contains("a record with the key id for an auto-id collection"), refused.getMessage());
				}
				require(fake.documents.size() == 2, "nothing is written after the refusal");
				c.close();
			}
		});
		check("a bulk import keeps FEED_WINDOW documents in flight; an insert writes one by one", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = VespaDriver.newClient(fake.url, fake.configUrl, null, 30.0);
				VespaRuntime.deploy(c, VespaRuntime.args("files", PACKAGE, "created", List.of("items")));
				fake.delayMillis = 10;
				Object counts = VespaRuntime.importFile(c, VespaRuntime.args("location", rows(400), "document_type", "items", "key", "id",
						"policy", "error", "counter", "insert_count"));
				require(String.valueOf(counts).equals("{insert_count=400}") && fake.documents.size() == 400, "counts " + counts);
				require(fake.peak > 1 && fake.peak <= VespaRuntime.FEED_WINDOW, "peak " + fake.peak);
				fake.peak = 0;
				VespaRuntime.write(c, VespaRuntime.args("document_type", "items", "key", "id", "records", List.of(Map.of("id", 1000),
						Map.of("id", 1001)), "policy", "error", "counter", "insert_count"));
				require(fake.peak == 1, "an insert: peak " + fake.peak);
				c.close();
			}
		});
		check("the first failed document in file order is reported; nothing is sent after it beyond the window", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = VespaDriver.newClient(fake.url, fake.configUrl, null, 30.0);
				VespaRuntime.deploy(c, VespaRuntime.args("files", PACKAGE, "created", List.of("items")));
				fake.delayMillis = 5;
				fake.fail.put("/document/v1/vecdsl/items/docid/50", new Object[] {500, Map.of("message", "disk full")});
				try {
					VespaRuntime.importFile(c, VespaRuntime.args("location", rows(400), "document_type", "items", "key", "id",
							"policy", "replace", "counter", "upsert_count"));
					throw new AssertionError("the import must fail");
				} catch (VespaRuntime.VespaException e) {
					require(e.getMessage().contains("writing document 50 failed with HTTP 500: disk full"), e.getMessage());
					require(driver.translate(e).code().equals("VE000"), "mapped as before");
				}
				require(fake.count("POST /document/v1/vecdsl/items/docid/50") == 1
						&& fake.documents.size() < 50 + 2 * VespaRuntime.FEED_WINDOW, "documents " + fake.documents.size());
				c.close();
			}
		});
		check("close() of the client stops a running feed; nothing is written after close() returns", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = VespaDriver.newClient(fake.url, fake.configUrl, null, 30.0);
				VespaRuntime.deploy(c, VespaRuntime.args("files", PACKAGE, "created", List.of("items")));
				fake.delayMillis = 10;
				String location = rows(5000);
				Object[] outcome = new Object[1];
				Thread feed = Thread.ofPlatform().daemon().start(() -> {
					try {
						outcome[0] = VespaRuntime.importFile(c, VespaRuntime.args("location", location, "document_type", "items", "key",
								"id", "policy", "replace", "counter", "upsert_count"));
					} catch (RuntimeException e) {
						outcome[0] = e;
					}
				});
				while (size(fake) < 200) {
					Thread.sleep(10);
				}
				c.close();
				int afterClose = size(fake);
				feed.join(10_000);
				Thread.sleep(500);
				require(!feed.isAlive() && String.valueOf(outcome[0]).contains("closed while the feed ran"), "outcome " + outcome[0]);
				require(size(fake) == afterClose && afterClose < 5000, "written after close: " + afterClose + " then " + size(fake));
			}
		});
		check("a bulk import abandoned at deadline.statementMs (VT000) stops when the connection closes", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				fake.delayMillis = 10;
				Map<String, Object> given = new java.util.HashMap<>(options(fake));
				given.put("deadline.statementMs", 3000);
				String text = "script slow\n\ndropItems: drop items if-exists\n\ncreateItems: create collection items {\n    primary id\n"
						+ "    field id type int\n} if-not-exists\n\nbulkLoad: bulk-import into items from \"file://" + rows(20000)
						+ "\" on-conflict update\n";
				Connection c = registry.connect("vecdsl:vespa:" + fake.url, given, name -> null);
				try {
					PreparedStatement p = c.prepare(text);
					VdbcException e = raises("VT000", p::execute);
					require(e instanceof VdbcException.Execution x && "bulkLoad".equals(x.getFailedLabel()), "failed label " + e);
				} finally {
					c.close();
				}
				int afterClose = size(fake);
				Thread.sleep(1000);
				require(afterClose > 0 && size(fake) == afterClose && afterClose < 20000, "written after close: " + afterClose + " then "
						+ size(fake));
			}
		});
		vs4();
		check("a whole number that a 64-bit floating point number would round is refused", () -> {
			require(VespaRuntime.plain(9007199254740991L).equals("9007199254740991"), "2^53 - 1");
			require(VespaRuntime.plain(1L << 60).equals("1152921504606846976"), "2^60");
			for (long value : new long[] {9007199254740993L, -9007199254740993L}) {
				try {
					VespaRuntime.plain(value);
				} catch (IllegalArgumentException e) {
					require(e.getMessage().startsWith("the whole number " + value + ": ") && e.getMessage().endsWith("varchar field"), e.getMessage());
					continue;
				}
				throw new AssertionError("accepted " + value);
			}
		});
		System.out.println("unit tests (java driver vespa): " + passed + " passed, " + failed + " failed, " + skipped
				+ " skipped");
	}

	private static final String SHELF = "schema shelf {\n    document shelf {\n        field id type int {\n        }\n    }\n}\n";
	private static final Map<String, Object> SHELF_PACKAGE = Map.of("services.xml", services("shelf"), "schemas/shelf.sd", SHELF);
	private static final Map<String, Object> BOTH = Map.of("services.xml", services("shelf", "copy"), "schemas/shelf.sd", SHELF,
			"schemas/copy.sd", SHELF.replace("shelf", "copy"));
	private static final Map<String, Object> COPY = Map.of("services.xml", services("copy"), "schemas/copy.sd", SHELF.replace("shelf", "copy"));
	private static final Map<String, Object> KIND = Map.of("services.xml", services("shelf"), "schemas/shelf.sd",
			SHELF.replace("    }\n}\n", "        field kind type string {\n        }\n    }\n}\n"));
	private static final Object[][] RECORDS = { { 1, "databases", List.of(0.9, 0.1, 0.0, 0.1) }, { 2, "databases", List.of(0.8, 0.2, 0.1, 0.0) },
			{ 3, "kitchen", List.of(0.0, 0.1, 0.9, 0.3) }, { 4, "databases", List.of(0.5, 0.5, 0.2, 0.1) }, { 5, "databases", List.of(0.7, 0.3, 0.0, 0.2) },
			{ 6, "kitchen", List.of(0.1, 0.0, 0.8, 0.5) } };

	private static VespaRuntime.Client shelf(FakeVespa fake) {
		fake.answersQueries = true;
		VespaRuntime.Client c = VespaDriver.newClient(fake.url, fake.configUrl, null, 30.0);
		VespaRuntime.deploy(c, VespaRuntime.args("files", SHELF_PACKAGE, "created", List.of("shelf")));
		List<Object> records = new ArrayList<>();
		for (Object[] record : RECORDS) {
			records.add(Map.of("id", record[0], "genre", record[1], "embedding", record[2]));
		}
		VespaRuntime.write(c, VespaRuntime.args("document_type", "shelf", "key", "id", "records", records, "policy", "error", "counter", "insert_count"));
		return c;
	}

	private static Map<String, Object> nearest(int limit, List<Double> vector, String where) {
		String condition = "({targetHits: " + limit + "}nearestNeighbor(embedding, vecdsl_q))";
		return VespaRuntime.args("yql", "select * from shelf where " + (where.isEmpty() ? condition : "(" + condition + " and " + where + ")"),
				"hits", limit, "ranking", Map.of("profile", "vecdsl_nn_embedding"), "input", Map.of("query(vecdsl_q)", vector));
	}

	private static long shelfDocuments(FakeVespa fake, String type) {
		return fake.documents.keySet().stream().filter(k -> k.startsWith(type + "::")).count();
	}

	@SuppressWarnings("unchecked")
	private void vs4() {
		Path recording = root.resolve("../../../vdbc-tck/expected/lancedb_coverage/lancedb/results.json").normalize();
		if (!Files.isRegularFile(recording)) {
			recording = root.resolve("vdbc-tck/expected/lancedb_coverage/lancedb/results.json");
		}
		Path recorded = recording;
		if (!Files.isRegularFile(recorded)) {
			skipped++;
			System.out.println("skip: prefetch stages against LanceDB's recording (no " + recorded + ")");
		} else {
			check("prefetch stages return LanceDB's recorded keys and scores of vectorStaged and vectorNested", () -> {
			Map<String, Object> rows = new java.util.HashMap<>();
			for (Object statement : (List<Object>) ((Map<String, Object>) Json.parse(Files.readString(recorded, StandardCharsets.UTF_8))).get("statements")) {
				Map<String, Object> s = (Map<String, Object>) statement;
				rows.put(String.valueOf(s.get("label")), s.get("rows"));
			}
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = shelf(fake);
				List<Double> q = List.of(0.9, 0.1, 0.0, 0.1);
				Object staged = VespaRuntime.search(c, VespaRuntime.args("body", nearest(2, q, VespaRuntime.STAGED), "key", "id", "output", List.of(),
						"metric", "cosine", "feature", "distance(field,embedding)", "stages", List.of(Map.of("body", nearest(3, List.of(0.0, 0.1, 0.9, 0.3), "")))));
				Object nested = VespaRuntime.search(c, VespaRuntime.args("body", nearest(2, q, VespaRuntime.STAGED), "key", "id", "output", List.of(),
						"metric", "cosine", "feature", "distance(field,embedding)", "stages", List.of(Map.of("body", nearest(3, q, VespaRuntime.STAGED),
								"stages", List.of(Map.of("body", nearest(5, List.of(0.5, 0.5, 0.2, 0.1), "genre contains @p0"), "texts", Map.of("p0", "databases")))))));
				for (Object[] pair : new Object[][] { { "vectorStaged", staged }, { "vectorNested", nested } }) {
					List<String> got = new ArrayList<>();
					for (Object hit : (List<Object>) pair[1]) {
						Map<String, Object> h = (Map<String, Object>) hit;
						got.add(((Number) h.get("id")).longValue() + " " + String.format(java.util.Locale.ROOT, "%.6f", ((Number) h.get("score")).doubleValue()));
					}
					List<String> want = new ArrayList<>();
					for (Object row : (List<Object>) rows.get(pair[0])) {
						Map<String, Object> r = (Map<String, Object>) row;
						want.add(((Number) r.get("key")).longValue() + " " + r.get("score"));
					}
					require(got.equals(want), pair[0] + ": " + got + " against " + want);
				}
				require(String.valueOf(fake.queries.get(fake.queries.size() - 1).get("yql")).contains("(id = @vecdsl_k0 or id = @vecdsl_k1 or id = @vecdsl_k2)"),
						"the keys as parameters");
				c.close();
			}
		});
		}
		check("a stage without records sends no search, and with-total counts 0", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = shelf(fake);
				int sent = fake.queries.size();
				Object result = VespaRuntime.search(c, VespaRuntime.args("body", nearest(2, List.of(0.9, 0.1, 0.0, 0.1), VespaRuntime.STAGED), "key", "id",
						"output", List.of(), "metric", "cosine", "feature", "distance(field,embedding)", "stages", List.of(Map.of("body",
								nearest(3, List.of(0.9, 0.1, 0.0, 0.1), VespaRuntime.STAGED), "stages", List.of(Map.of("body",
										nearest(5, List.of(0.5, 0.5, 0.2, 0.1), "genre contains @p0"), "texts", Map.of("p0", "poetry"))))),
						"total", Map.of("body", Map.of("yql", "select * from shelf where " + VespaRuntime.STAGED, "hits", 0))));
				require(String.valueOf(result).equals("{hits=[], total=0}") && fake.queries.size() == sent + 1, result + " after " + (fake.queries.size() - sent));
				c.close();
			}
		});
		check("a clone visits, writes and verifies by count, and carries the warning", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = shelf(fake);
				Object result = VespaRuntime.copy(c, VespaRuntime.args("what", "clone", "source", "shelf", "target", "copy", "key", "id", "files", BOTH,
						"created", true));
				require(String.valueOf(result).equals("{applied=true, copied=6, warning=not atomic on Vespa; copies 6 documents}"), String.valueOf(result));
				require(shelfDocuments(fake, "copy") == 6 && String.valueOf(fake.documents.get("copy::4")).equals(String.valueOf(fake.documents.get("shelf::4"))),
						"copied " + fake.documents.keySet());
				c.close();
			}
		});
		check("a clone to an existing collection writes nothing; the source is intact", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = shelf(fake);
				VespaRuntime.copy(c, VespaRuntime.args("what", "clone", "source", "shelf", "target", "copy", "key", "id", "files", BOTH, "created", true));
				try {
					VespaRuntime.copy(c, VespaRuntime.args("what", "clone", "source", "shelf", "target", "copy", "key", "id", "files", BOTH, "created", true));
					throw new AssertionError("the second clone must fail");
				} catch (VespaRuntime.ConflictException e) {
					require(e.getMessage().startsWith("clone of shelf to copy: collection copy exists already; nothing was copied and shelf is intact"), e.getMessage());
				}
				require(fake.visits == 1, "visits " + fake.visits);
				c.close();
			}
		});
		check("a failed copy names the partial target and the source stays", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = shelf(fake);
				fake.fail.put("/document/v1/vecdsl/copy/docid/4", new Object[] { 507, Map.of("message", "insufficient storage") });
				long deployed = fake.deployments();
				try {
					VespaRuntime.copy(c, VespaRuntime.args("what", "rename", "source", "shelf", "target", "copy", "key", "id", "files", BOTH, "created", true,
							"after", COPY, "overrides", OVERRIDE));
					throw new AssertionError("the rename must fail");
				} catch (VespaRuntime.VespaException e) {
					require(e.getMessage().matches("(?s)rename of shelf to copy failed after .* the partial collection copy holds the documents written so far.*"), e.getMessage());
				}
				require(shelfDocuments(fake, "shelf") == 6 && fake.deployments() == deployed + 1, "source " + shelfDocuments(fake, "shelf"));
				c.close();
			}
		});
		check("a rename removes the source only after the count", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = shelf(fake);
				Object result = VespaRuntime.copy(c, VespaRuntime.args("what", "rename", "source", "shelf", "target", "copy", "key", "id", "files", BOTH,
						"created", true, "after", COPY, "overrides", OVERRIDE));
				require(((Map<String, Object>) result).get("copied").equals(6L) && fake.types().equals(List.of("copy")) && shelfDocuments(fake, "shelf") == 0
						&& shelfDocuments(fake, "copy") == 6, result + " " + fake.types());
				c.close();
			}
		});
		check("rename-field assigns the new field from the old one where it has a value", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = shelf(fake);
				fake.documents.get("shelf::6").remove("genre");
				Object result = VespaRuntime.copy(c, VespaRuntime.args("what", "rename-field", "source", "shelf", "target", "shelf", "key", "id", "files", KIND,
						"fields", Map.of("genre", "kind"), "after", KIND));
				require(String.valueOf(result).equals("{applied=true, copied=6, warning=not atomic on Vespa; copies 6 documents}"), String.valueOf(result));
				require("databases".equals(fake.documents.get("shelf::1").get("kind")) && !fake.documents.get("shelf::6").containsKey("kind"),
						"after " + fake.documents);
				c.close();
			}
		});
		check("a package Vespa refuses fails before anything is copied, with the way out", () -> {
			try (FakeVespa fake = new FakeVespa()) {
				VespaRuntime.Client c = shelf(fake);
				fake.refuse = "field-type-change: Field 'kind' changed: data type: 'int' -> 'string'";
				try {
					VespaRuntime.copy(c, VespaRuntime.args("what", "rename-field", "source", "shelf", "target", "shelf", "key", "id", "files", KIND,
							"fields", Map.of("genre", "kind"), "after", KIND));
					throw new AssertionError("the deployment must be refused");
				} catch (VespaRuntime.VespaException e) {
					require(e.getMessage().matches("(?s)rename-field of shelf: Vespa refuses the application package with the field kind of shelf: .*"
							+ "field-type-change.*Nothing was copied and shelf is intact\\. Choose another.*"), e.getMessage());
				}
				require(fake.visits == 0, "visits " + fake.visits);
				c.close();
			}
		});
		check("the words of a term-level query become expressions", () -> {
			found("vect sto", "prefix", "Storing vectors.", "[true, true]");
			found("vector", "term", "vectors", "[false]");
			found("vector", "term", "database-VECTOR", "[true]");
			found("searching vec", "phrase_prefix", "Storing; searching, vectors", "[true]");
			found("dat*s?", "wildcard", "the database", "[true]");
			for (List<String> wrong : List.of(List.of("a b*", "wildcard"), List.of("...", "prefix"))) {
				try {
					VespaRuntime.termPatterns(wrong.get(0), wrong.get(1));
					throw new AssertionError("accepted " + wrong);
				} catch (IllegalArgumentException e) {
					require(e.getMessage().contains("one word"), e.getMessage());
				}
			}
		});
		check("sparse, multi-vector and binary values are stored as tensors and read back", () -> {
			List<Object> bits = List.of(1, 0, 1, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 1);
			kind(List.of("sparse", 0), Map.of("indices", List.of(7, 0), "values", List.of(0.5, 1)), "{0=1, 7=0.5}", "{indices=[0, 7], values=[1, 0.5]}");
			kind(List.of("sparse", 0), Map.of(7, 0.5, 0, 1), "{0=1, 7=0.5}", "{indices=[0, 7], values=[1, 0.5]}");
			kind(List.of("multi", 2), List.of(List.of(1, 0), List.of(0, 2)), "{0=[1, 0], 1=[0, 2]}", "[[1, 0], [0, 2]]");
			kind(List.of("multi", 2), List.of(1, 0), "{0=[1, 0]}", "[[1, 0]]");
			kind(List.of("binary", 16), bits, "[-78, 1]", bits.toString());
			unfit(List.of("sparse", 8), Map.of("indices", List.of(8), "values", List.of(1)), "has no dimension 8");
			unfit(List.of("sparse", 0), Map.of("indices", List.of(1, 1), "values", List.of(1, 2)), "dimension 1 twice");
			unfit(List.of("multi", 2), List.of(List.of(1, 2, 3)), "has 3 dimensions, the schema expects 2");
			unfit(List.of("binary", 8), List.of(1, 0, 2, 0, 0, 0, 0, 0), "the values 0 and 1");
		});
	}

	static void found(String text, String mode, String value, String expected) {
		String result = VespaRuntime.termPatterns(text, mode).stream().map(expression -> java.util.regex.Pattern.compile(expression).matcher(value).find()).toList().toString();
		require(expected.equals(result), text + " in " + value + ": " + result);
	}

	static void kind(List<Object> form, Object value, String tensor, String read) {
		Object encoded = VespaRuntime.encoded("f", value, form);
		require(tensor.equals(String.valueOf(encoded)), "stored " + encoded);
		require(read.equals(String.valueOf(VespaRuntime.decoded(encoded, form))), "read " + VespaRuntime.decoded(encoded, form));
	}

	static void unfit(List<Object> form, Object value, String message) {
		try {
			VespaRuntime.encoded("f", value, form);
		} catch (IllegalArgumentException e) {
			require(e.getMessage().contains(message), e.getMessage());
			return;
		}
		throw new AssertionError("accepted " + value);
	}

	/** A JSON Lines file of count records {"id": n}, as a path the runtime reads. */
	static String rows(int count) throws IOException {
		Path file = Files.createTempFile("vecdsl-rows", ".jsonl");
		StringBuilder out = new StringBuilder();
		for (int n = 1; n <= count; n++) {
			out.append("{\"id\": ").append(n).append("}\n");
		}
		Files.writeString(file, out.toString(), StandardCharsets.UTF_8);
		file.toFile().deleteOnExit();
		return file.toAbsolutePath().toString().replace('\\', '/');
	}

	static int size(FakeVespa fake) {
		synchronized (fake) {
			return fake.documents.size();
		}
	}

	/** An instance of the runtime's own exception class (package-private constructors), by reflection. */
	static RuntimeException runtimeError(String simple, String message) throws Exception {
		Class<?> type = Class.forName(VespaRuntime.class.getName() + "$" + simple);
		var make = type.getDeclaredConstructor(String.class);
		make.setAccessible(true);
		return (RuntimeException) make.newInstance(message);
	}

	public static void main(String[] args) throws Exception {
		VespaDriverTests tests = new VespaDriverTests();
		tests.run();
		System.exit(tests.failed == 0 ? 0 : 1);
	}
}
