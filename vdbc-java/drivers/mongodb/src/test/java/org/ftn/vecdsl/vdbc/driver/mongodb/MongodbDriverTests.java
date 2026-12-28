/*
 * vecdsl-driver-mongodb for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.mongodb;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.bson.BsonDocument;
import org.bson.BsonInt32;
import org.bson.BsonString;
import org.bson.Document;

import com.mongodb.MongoCommandException;
import com.mongodb.MongoCredential;
import com.mongodb.MongoException;
import com.mongodb.MongoExecutionTimeoutException;
import com.mongodb.MongoSecurityException;
import com.mongodb.MongoSocketOpenException;
import com.mongodb.MongoTimeoutException;
import com.mongodb.MongoWriteException;
import com.mongodb.ServerAddress;
import com.mongodb.WriteError;
import com.mongodb.client.MongoClient;
import com.mongodb.client.MongoClients;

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
import org.ftn.vecdsl.vdbc.spi.Session;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;
import org.ftn.vecdsl.vdbc.driver.mongodb.runtime.MongodbRuntime;

/**
 * The unit tests of the Java MongoDB driver, a main-class runner (no test framework: the build is javac alone), in
 * the style. One line per case and a summary; exit status 1 when a case failed. The offline
 * cases run against FakeMongod (a wire-level stand-in in this JVM: the handshake, ping, buildInfo, listDatabases,
 * listCollections, create and drop; not an engine). The cases that need a server read its URI from
 * VECDSL_TEST_MONGODB_URL (mongodb://127.0.0.1:27017/?directConnection=true; the user and password of the compose file from VECDSL_MONGODB_USER
 * and VECDSL_MONGODB_PASSWORD) and are skipped without it; each drops the databases it created.
 */
public final class MongodbDriverTests {

	private int passed;
	private int failed;
	private int skipped;
	private final Path root = Path.of("").toAbsolutePath();
	private final Registry registry = Registry.get();
	private final MongodbDriver driver = new MongodbDriver();
	private final String server = System.getenv("VECDSL_TEST_MONGODB_URL");
	private static final String SECRET = "tck-secret-not-in-messages";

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

	/** A server case: the databases it creates are dropped afterwards (never admin, config, local or mongot's own). */
	private void serverCheck(String name, Body body) {
		if (server == null || server.isEmpty()) {
			skipped++;
			System.out.println("skip " + name + ": needs a server (VECDSL_TEST_MONGODB_URL)");
			return;
		}
		try (MongoClient admin = admin()) {
			List<String> before = databases(admin);
			check(name, body);
			for (String db : databases(admin)) {
				if (!before.contains(db)) {
					admin.getDatabase(db).drop();
				}
			}
		} catch (Exception e) {
			failed++;
			System.out.println("FAIL " + name + ": the server's inventory or cleanup failed: " + e);
		}
	}

	MongoClient admin() {
		var settings = com.mongodb.MongoClientSettings.builder().applyConnectionString(new com.mongodb.ConnectionString(server));
		String user = System.getenv(MongodbDriver.DEFAULT_USER_ENV);
		String password = System.getenv(MongodbDriver.DEFAULT_PASSWORD_ENV);
		if (user != null && !user.isEmpty() && password != null) {
			settings.credential(MongoCredential.createCredential(user, "admin", password.toCharArray()));
		}
		return MongoClients.create(settings.build());
	}

	static List<String> databases(MongoClient admin) {
		List<String> out = new ArrayList<>();
		for (String name : admin.listDatabaseNames()) {
			if (!List.of("admin", "config", "local").contains(name) && !name.startsWith("__mdb_internal")) {
				out.add(name);
			}
		}
		return out;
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

	static MongoCommandException command(int code, String name, String message) {
		return new MongoCommandException(new BsonDocument("ok", new BsonInt32(0)).append("code", new BsonInt32(code))
				.append("codeName", new BsonString(name)).append("errmsg", new BsonString(message)), new ServerAddress());
	}

	/** The runtime's MongodbFailure around a cause (its constructor is package-private), by reflection. */
	static RuntimeException failure(String message, Throwable cause) throws Exception {
		Class<?> type = Class.forName(org.ftn.vecdsl.vdbc.driver.mongodb.runtime.MongodbRuntime.class.getName()
				+ "$MongodbFailure");
		var make = type.getDeclaredConstructor(String.class, Throwable.class);
		make.setAccessible(true);
		return (RuntimeException) make.newInstance(message, cause);
	}

	@SuppressWarnings("unchecked")
	void run() throws Exception {
		check("descriptor and features: VDBC 0.1, the pinned SDK, no cancel, the core's timeout, windowed totals", () -> {
			var d = driver.descriptor();
			require(d.vendor().equals("mongodb") && d.driverVersion().equals("0.1.0") && d.vdbcVersion().equals("0.1")
					&& d.vecdslRange().equals(">=1.0,<2.0") && d.conformance() == Driver.Conformance.EXECUTE, "descriptor " + d);
			require(d.sdk().packageName().equals("org.mongodb:mongodb-driver-sync") && "5.14.0".equals(d.sdk().installed())
					&& d.sdk().supported().equals("[5.14.0]"), "sdk " + d.sdk());
			Capabilities.DriverFeatures f = driver.features();
			require(!f.cancel() && f.timeout() == Capabilities.TimeoutEnforcement.CORE && !f.nativeScore() && !f.streaming()
					&& f.transactions() == Capabilities.Transactions.NONE && f.async() == Capabilities.AsyncStyle.NONE
					&& f.windowedTotals() && f.sessionSettings().isEmpty(), "features " + f);
			require(registry.drivers().stream().anyMatch(x -> x.vendor().equals("mongodb")), "ServiceLoader finds it");
			for (String url : List.of("vecdsl:mongodb:mongodb://127.0.0.1:27017/", "vecdsl:mongodb:mongodb+srv://c.example")) {
				require(driver.accepts(url), url);
			}
			for (String url : List.of("vecdsl:mongodb:", "vecdsl:mongodb:mongodb://", "vecdsl:mongodb:http://127.0.0.1:27017",
					"vecdsl:vespa:http://127.0.0.1:8080")) {
				require(!driver.accepts(url), url);
			}
		});
		check("the shipped runtime and Shapes are the generator's (package line aside); the range is the pom's pin", () -> {
			Path generator = root.resolve("org.ftn.vecDSL/src/org/ftn/vecDSL/generator");
			String properties = Files.readString(generator.resolve("mongodb/mongodb.properties"), StandardCharsets.UTF_8);
			Map<String, String> values = new HashMap<>();
			Matcher pair = Pattern.compile("(?m)^([\\w.]+)\\s*=\\s*(.*?)\\s*$").matcher(properties);
			while (pair.find()) {
				values.put(pair.group(1), pair.group(2));
			}
			values.put("java.package", "org.ftn.vecdsl.vdbc.driver.mongodb.runtime");
			for (String[] file : new String[][] {{"mongodb/java/MongodbRuntime.java.template", "MongodbRuntime.java"},
					{"common/shapes/java/Shapes.java.template", "Shapes.java"}}) {
				String template = Files.readString(generator.resolve(file[0]), StandardCharsets.UTF_8);
				Matcher key = Pattern.compile("\\{\\{([\\w.]+)\\}\\}").matcher(template);
				StringBuilder rendered = new StringBuilder();
				while (key.find()) {
					key.appendReplacement(rendered, Matcher.quoteReplacement(values.get(key.group(1))));
				}
				key.appendTail(rendered);
				String shipped;
				try (var in = MongodbDriver.class.getClassLoader().getResourceAsStream("META-INF/vecdsl/runtime/" + file[1])) {
					require(in != null, "the jar carries META-INF/vecdsl/runtime/" + file[1]);
					shipped = new String(in.readAllBytes(), StandardCharsets.UTF_8);
				}
				require(shipped.equals(rendered.toString()), file[1] + " differs from the rendered template");
			}
			require(MongodbDriver.SUPPORTED.equals("[" + values.get("sdk.java.version") + "]"), "pin " + MongodbDriver.SUPPORTED);
			String pom = Files.readString(generator.resolve("mongodb/java/pom.xml"), StandardCharsets.UTF_8);
			require(pom.contains("<artifactId>mongodb-driver-sync</artifactId>") && !pom.contains("slf4j"),
					"the generated pom.xml pins mongodb-driver-sync and no slf4j");
		});
		check("URLs: VN000 for mongodb+srv, user information, a database in the path, a bad port, an unknown option or a bad "
				+ "timeout; VN002 for a secret", () -> {
					for (String url : List.of("vecdsl:mongodb:mongodb+srv://cluster0.example.net/",
							"vecdsl:mongodb:mongodb://reader@127.0.0.1:27017/", "vecdsl:mongodb:mongodb://127.0.0.1:27017/shop",
							"vecdsl:mongodb:mongodb://127.0.0.1:port/")) {
						raises("VN000", () -> driver.open(url, Map.of(), System::getenv));
					}
					raises("VN000", () -> registry.connect("vecdsl:mongodb:mongodb://127.0.0.1:9/", Map.of("unknownOption", 1),
							System::getenv));
					raises("VN000", () -> registry.connect("vecdsl:mongodb:mongodb://127.0.0.1:9/", Map.of("timeoutSeconds", 0),
							System::getenv));
					VdbcException secret = raises("VN002", () -> registry.connect("vecdsl:mongodb:mongodb://127.0.0.1:9/", Map.of(
							"password", SECRET), System::getenv));
					require(!secret.getMessage().contains(SECRET), "VN002 without the secret");
					raises("VN002", () -> registry.connect("vecdsl:mongodb:mongodb://root:" + SECRET + "@127.0.0.1:27017/"));
				});
		check("credentials through the resolver: a user without its password variable is VN000 naming the variable; an "
				+ "unreachable server is a connect error without the password", () -> {
					List<String> asked = new ArrayList<>();
					VdbcException missing = raises("VN000", () -> driver.open("vecdsl:mongodb:mongodb://127.0.0.1:9/", Map.of(
							"user", "root", "passwordEnv", "MY_PASSWORD"), name -> {
								asked.add(name);
								return null;
							}));
					require(asked.equals(List.of("MY_PASSWORD")) && missing.getMessage().contains("MY_PASSWORD"),
							"asked " + asked + ": " + missing.getMessage());
					long start = System.nanoTime();
					VdbcException down = raises("VN000", () -> driver.open("vecdsl:mongodb:mongodb://127.0.0.1:9/", Map.of(
							"timeoutSeconds", 1), name -> name.equals(MongodbDriver.DEFAULT_USER_ENV) ? "root" : SECRET));
					require(!down.getMessage().contains(SECRET) && (System.nanoTime() - start) / 1e9 < 15,
							"no password in " + down.getMessage());
				});
		check("connect to a mongod: one ping, isValid, the server's version, unwrap the MongoClient; close", () -> {
			try (FakeMongod fake = new FakeMongod()) {
				Connection c = registry.connect("vecdsl:mongodb:" + fake.uri(), Map.of("timeoutSeconds", 5), name -> null);
				require(fake.commands.contains("ping"), "ping at connect: " + fake.commands);
				require(c.isValid(2000), "valid");
				require(FakeMongod.VERSION.equals(c.capabilities().versions().server()), "server version");
				Object client = c.unwrap(Object.class);
				require(client instanceof MongoClient, "unwrap: the MongoClient " + client);
				Session s = (Session) session(c);
				c.close();
				require(!driver.isValid(s, 1000) && !c.isValid(1000), "closed: not valid");
			}
		});
		check("translate: the server's code and code name; network, timeout and authentication failures; waits (D26)", () -> {
			Object[][] commands = {{26, "NamespaceNotFound", "VE003"}, {27, "IndexNotFound", "VE003"}, {48, "NamespaceExists",
					"VE002"}, {68, "IndexAlreadyExists", "VE002"}, {85, "IndexOptionsConflict", "VE002"}, {50, "MaxTimeMSExpired",
							"VT000"}, {13, "Unauthorized", "VN000"}, {18, "AuthenticationFailed", "VN000"}, {91,
									"ShutdownInProgress", "VE001"}, {2, "BadValue", "VE000"}};
			for (Object[] k : commands) {
				MongoCommandException error = command((int) k[0], (String) k[1], "something");
				VendorFailure f = driver.translate(failure("drop on vecdsl failed: " + k[1] + ": something", error));
				require(f.code().equals(k[2]) && f.vendorCode().equals(k[0] + " " + k[1])
						&& f.vendorMessage().startsWith("drop on vecdsl failed"), k[1] + ": " + f);
			}
			VendorFailure duplicate = driver.translate(failure("insert failed", new MongoWriteException(new WriteError(11000,
					"E11000 duplicate key error", new BsonDocument()), new ServerAddress(), java.util.Set.of())));
			require(duplicate.code().equals("VE002") && duplicate.vendorCode().equals("11000"), "duplicate " + duplicate);
			require(driver.translate(new MongoTimeoutException("Timed out while waiting for a server")).code().equals("VN000"),
					"server selection");
			require(driver.translate(new MongoSocketOpenException("Exception opening socket", new ServerAddress())).code()
					.equals("VN000"), "socket");
			require(driver.translate(new MongoExecutionTimeoutException(50, "operation exceeded time limit")).code()
					.equals("VT000"), "maxTimeMS");
			require(driver.translate(new MongoSecurityException(MongoCredential.createCredential("u", "admin", new char[0]),
					"Exception authenticating")).code().equals("VN000"), "authentication");
			MongoException labelled = command(112, "WriteConflict", "conflict");
			labelled.addLabel(MongoException.TRANSIENT_TRANSACTION_ERROR_LABEL);
			require(driver.translate(labelled).code().equals("VE002"), "WriteConflict is a conflict first, as Python");
			MongoException transientOne = command(251, "NoSuchTransaction", "aborted");
			transientOne.addLabel(MongoException.TRANSIENT_TRANSACTION_ERROR_LABEL);
			require(driver.translate(transientOne).code().equals("VE001"), "TransientTransactionError label");
			VendorFailure waited = driver.translate(new IllegalStateException("search index i on vecdsl.c was not queryable "
					+ "within 60.0 seconds (status BUILDING)"));
			require(waited.code().equals("VT000") && waited.vendorCode().equals(MongodbDriver.VISIBILITY), "wait " + waited);
			require(driver.translate(new IllegalStateException("search index i of vecdsl.c did not show the write within 60.0 "
					+ "seconds")).vendorCode().equals(MongodbDriver.VISIBILITY), "write probe");
			require(driver.translate(new IllegalStateException("state should be: open")).code().equals("VN001"), "closed");
			require(driver.translate(new RuntimeException("other")).code().equals("VE000"), "other");
		});
		check("wrap: VN004 for another client, VN000 for an option; the application's MongoClient, left open", () -> {
			raises("VN004", () -> registry.wrap(new Object(), "mongodb", Map.of(), System::getenv));
			try (FakeMongod fake = new FakeMongod(); MongoClient app = MongoClients.create(fake.uri())) {
				raises("VN000", () -> registry.wrap(app, "mongodb", Map.of("user", "u"), System::getenv));
				try (Connection wrapped = registry.wrap(app, "mongodb", Map.of(), System::getenv)) {
					require(wrapped.unwrap(Object.class) == app && wrapped.isValid(2000), "unwrap and valid");
					require(((Session) session(wrapped)).settings().isEmpty(), "no session settings");
				}
				Document pong = app.getDatabase("admin").runCommand(new Document("ping", 1));
				require(pong.get("ok") instanceof Number n && n.doubleValue() == 1.0, "the application's client is open");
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
				return org.ftn.vecdsl.vdbc.driver.mongodb.runtime.MongodbRuntime.shape(null, Map.of("candidates", records, "spec", spec, "vectors", List.of()));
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
		check("hits: the key field (else _id), score, highlights and explanation out of each record", () -> {
			StatementPlan.CollectionInfo items = new StatementPlan.CollectionInfo("items", "sku", "int",
					Map.of("v", Map.of("metric", "cosine")));
			Map<String, Object> scored = Map.of("$type", "KeywordSearch", "collection", "items", "$norm", Map.of("score",
					Map.of()), "withVectors", true, "highlighted", List.of("title"), "explain", true);
			RawResult.Hits hits = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, scored, Map.of("items", items),
					List.of(Map.of("sku", 7, "score", 0.5, "title", "a", "v", List.of(1.0), "highlights", List.of(Map.of(
							"path", "title")), "explanation", Map.of("value", 0.5))), false);
			RawResult.CandidateHit hit = hits.hits().get(0);
			require(hit.key().equals(7) && hit.score() == 0.5 && hit.fields().equals(Map.of("title", "a"))
					&& hit.vectors().get("v")[0] == 1.0f && hit.highlight() instanceof List<?>
					&& hit.explanation() instanceof Map<?, ?>, "search " + hit);
			RawResult.Hits shaped = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, scored, Map.of("items", items),
					List.of(Map.of("sku", 8, "score", 1.0, "highlight", Map.of("title", "x"))), false);
			require(shaped.hits().get(0).highlight() instanceof Map<?, ?>, "the shared module's highlight");
			RawResult.Hits byId = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, Map.of("$type", "GetById",
					"collection", "items"), Map.of("items", items), List.of(Map.of("_id", 9, "id", "x", "title", "b")), false);
			require(byId.hits().get(0).key().equals(9) && byId.hits().get(0).fields().equals(Map.of("title", "b")),
					"_id " + byId.hits().get(0));
		});
		check("programs through the core on the mongod: list collections and databases; a server error fails at the "
				+ "vendor with its code and code name", () -> {
					try (FakeMongod fake = new FakeMongod(); Connection c = registry.connect("vecdsl:mongodb:" + fake.uri(),
							Map.of("timeoutSeconds", 5), name -> null)) {
						ExecutionResult listed = c.prepare("script tckReadOnly\n\ncollectionNames: list collections\n\n"
								+ "databaseNames: list databases\n").execute();
						require(String.valueOf(listed.get("collectionNames").value()).equals("[]")
								&& String.valueOf(listed.get("databaseNames").value()).equals("[]"), "empty lists");
						fake.fail.put("listCollections", new Object[] {26, "NamespaceNotFound", "ns does not exist"});
						VdbcException e = raises("VE003", () -> c.execute("script x\n\nnames: list collections\n", Map.of()));
						String code = e.getDiagnostics().isEmpty() || e.getDiagnostics().get(0).vendor() == null ? null
								: e.getDiagnostics().get(0).vendor().code();
						require("26 NamespaceNotFound".equals(code), "vendor code " + code);
						fake.fail.put("listCollections", new Object[] {13, "Unauthorized", "not authorized on vecdsl"});
						raises("VN000", () -> c.execute("script x\n\nnames: list collections\n", Map.of()));
					}
				});
		serverCheck("mongodb_demo through the core: the statements of the server recording (results.json)", () -> {
			Map<String, Object> recorded = Json.parseObject(Files.readString(root.resolve(
					"vdbc-tck/expected/mongodb_demo/mongodb/results.json"), StandardCharsets.UTF_8));
			String text = Files.readString(root.resolve("spec/conformance/mongodb_demo/program.vecDSL"), StandardCharsets.UTF_8);
			try (Connection c = registry.connect("vecdsl:mongodb:" + server, Map.of(), System::getenv)) {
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
					if ("ROWS".equals(st.get("kind")) && !Boolean.TRUE.equals(st.get("scoreVolatile"))) {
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
				require(version != null && version.startsWith("9."), "server version " + version);
			}
		});
		serverCheck("passwordEnv through the connection's resolver; a wrong password is a connect error (VN000)", () -> {
			String user = System.getenv(MongodbDriver.DEFAULT_USER_ENV);
			String password = System.getenv(MongodbDriver.DEFAULT_PASSWORD_ENV);
			if (user == null || user.isEmpty()) {
				return;
			}
			try (Connection c = registry.connect("vecdsl:mongodb:" + server, Map.of("user", user, "passwordEnv",
					"VDBC_TEST_OTHER"), name -> name.equals("VDBC_TEST_OTHER") ? password : null)) {
				require(c.isValid(5000), "valid through the named variable");
			}
			VdbcException wrong = raises("VN000", () -> registry.connect("vecdsl:mongodb:" + server, Map.of("user", user,
					"passwordEnv", "VDBC_TEST_OTHER", "timeoutSeconds", 10), name -> name.equals("VDBC_TEST_OTHER") ? "wrong"
							: null));
			require(!wrong.getMessage().contains("wrong") || wrong.getMessage().contains("AuthenticationFailed")
					|| wrong.getMessage().contains("authenticat"), wrong.getMessage());
		});
		check("The field limit helper counts max_size in UTF-8 bytes, with a multi-byte value at the "
				+ "boundary; the messages of the Qdrant runtime", () -> {
			java.util.function.BiFunction<Map<String, Object>, String, String> outcome = (limits, value) -> {
				try {
					MongodbRuntime.checkLimits(null, Map.of("limits", limits, "record", Map.of("body", value)));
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
			};
			for (String[] probe : cases) {
				String message = outcome.apply(limits.get(probe[0]), probe[1]);
				if (!java.util.Objects.equals(probe[2], message)) {
					throw new AssertionError(probe[0] + " " + probe[1] + ": expected " + probe[2] + ", got " + message);
				}
			}
		});
		System.out.println("unit tests (java driver mongodb): " + passed + " passed, " + failed + " failed, " + skipped
				+ " skipped");
	}

	public static void main(String[] args) throws Exception {
		MongodbDriverTests tests = new MongodbDriverTests();
		tests.run();
		System.exit(tests.failed == 0 ? 0 : 1);
	}
}
