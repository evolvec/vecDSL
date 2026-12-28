/*
 * vecdsl-driver-milvus for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.milvus;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import io.milvus.v2.client.ConnectConfig;
import io.milvus.v2.client.MilvusClientV2;
import io.milvus.v2.exception.ErrorCode;
import io.milvus.v2.exception.MilvusClientException;
import io.milvus.v2.service.collection.request.DropCollectionReq;
import io.milvus.v2.service.database.request.DropDatabaseReq;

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

/**
 * The unit tests of the Java Milvus driver, a main-class runner (no test framework: the build is javac alone), in
 * the style. One line per case and a summary; exit status 1 when a case failed. The cases that
 * need a server read its URL from VECDSL_TEST_MILVUS_URL (http://localhost:19530; the token, if the server has
 * authentication, in VECDSL_MILVUS_TOKEN), as the Python driver's tests do, and are skipped without it. Each server case
 * drops the collections and databases it created (the server is shared with the TCK).
 */
public final class MilvusDriverTests {

	private int passed;
	private int failed;
	private int skipped;
	private final Path root = Path.of("").toAbsolutePath();
	private final Registry registry = Registry.get();
	private final MilvusDriver driver = new MilvusDriver();
	private final String server = System.getenv("VECDSL_TEST_MILVUS_URL");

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
			System.out.println("skip " + name + ": needs a server (VECDSL_TEST_MILVUS_URL)");
			return;
		}
		MilvusClientV2 admin = null;
		try {
			admin = admin();
			List<String> collections = new ArrayList<>(admin.listCollections().getCollectionNames());
			List<String> databases = new ArrayList<>(admin.listDatabases().getDatabaseNames());
			check(name, body);
			admin.useDatabase("default");
			for (String collection : admin.listCollections().getCollectionNames()) {
				if (!collections.contains(collection)) {
					admin.dropCollection(DropCollectionReq.builder().collectionName(collection).build());
				}
			}
			for (String database : admin.listDatabases().getDatabaseNames()) {
				if (!databases.contains(database)) {
					admin.useDatabase(database);
					for (String collection : admin.listCollections().getCollectionNames()) {
						admin.dropCollection(DropCollectionReq.builder().collectionName(collection).build());
					}
					admin.useDatabase("default");
					admin.dropDatabase(DropDatabaseReq.builder().databaseName(database).build());
				}
			}
		} catch (Exception e) {
			failed++;
			System.out.println("FAIL " + name + ": the server's inventory or cleanup failed: " + e);
		} finally {
			if (admin != null) {
				admin.close();
			}
		}
	}

	MilvusClientV2 admin() {
		ConnectConfig.ConnectConfigBuilder config = ConnectConfig.builder().uri(server);
		String token = System.getenv(MilvusDriver.DEFAULT_TOKEN_ENV);
		if (token != null && !token.isEmpty()) {
			config.token(token);
		}
		return new MilvusClientV2(config.build());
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
		return "vecdsl:milvus:" + server;
	}

	static Object session(Connection c) throws Exception {
		java.lang.reflect.Field field = c.getClass().getDeclaredField("session");
		field.setAccessible(true);
		return field.get(c);
	}

	@SuppressWarnings("unchecked")
	void run() throws Exception {
		check("descriptor and features: VDBC 0.1, the pinned SDK, no cancel, the core's timeout, no native score", () -> {
			var d = driver.descriptor();
			require(d.vendor().equals("milvus") && d.driverVersion().equals("0.1.0") && d.vdbcVersion().equals("0.1")
					&& d.vecdslRange().equals(">=1.0,<2.0") && d.conformance() == Driver.Conformance.EXECUTE, "descriptor " + d);
			require(d.sdk().packageName().equals("io.milvus:milvus-sdk-java") && "3.0.12".equals(d.sdk().installed())
					&& d.sdk().supported().equals("[3.0.12]"), "sdk " + d.sdk());
			Capabilities.DriverFeatures f = driver.features();
			require(!f.cancel() && f.timeout() == Capabilities.TimeoutEnforcement.CORE && !f.nativeScore() && !f.streaming()
					&& f.transactions() == Capabilities.Transactions.NONE && f.async() == Capabilities.AsyncStyle.NONE
					&& !f.windowedTotals() && f.sessionSettings().isEmpty(), "features " + f);
			require(registry.drivers().stream().anyMatch(x -> x.vendor().equals("milvus")), "ServiceLoader finds the driver");
		});
		check("the shipped runtime is the generator's (package line aside) and the range is the generated pom's pin", () -> {
			String template = Files.readString(root.resolve(
					"org.ftn.vecDSL/src/org/ftn/vecDSL/generator/milvus/java/MilvusRuntime.java.template"), StandardCharsets.UTF_8);
			String shipped;
			try (var in = MilvusDriver.class.getClassLoader().getResourceAsStream("META-INF/vecdsl/runtime/MilvusRuntime.java")) {
				require(in != null, "the jar carries META-INF/vecdsl/runtime/MilvusRuntime.java");
				shipped = new String(in.readAllBytes(), StandardCharsets.UTF_8);
			}
			String properties = Files.readString(root.resolve("org.ftn.vecDSL/src/org/ftn/vecDSL/generator/milvus/milvus.properties"));
			// the Milvus template has four placeholders besides the package line, all constants of milvus.properties
			// (the SDK coordinates, the server series), as Qdrant's
			Map<String, String> values = new java.util.HashMap<>();
			Matcher entry = Pattern.compile("(?m)^([\\w.]+)\\s*=\\s*(.*?)\\s*$").matcher(properties);
			while (entry.find()) {
				values.put(entry.group(1), entry.group(2));
			}
			values.put("java.package", "org.ftn.vecdsl.vdbc.driver.milvus.runtime");
			Matcher placeholder = Pattern.compile("\\{\\{([\\w.]+)\\}\\}").matcher(template);
			StringBuilder rendered = new StringBuilder();
			while (placeholder.find()) {
				placeholder.appendReplacement(rendered, Matcher.quoteReplacement(values.get(placeholder.group(1))));
			}
			placeholder.appendTail(rendered);
			require(shipped.equals(rendered.toString()), "the shipped runtime differs from the rendered template");
			Matcher pin = Pattern.compile("(?m)^sdk\\.java\\.version=(\\S+)").matcher(properties);
			require(pin.find() && MilvusDriver.SUPPORTED.equals("[" + pin.group(1) + "]"), "pin " + MilvusDriver.SUPPORTED);
			require(Versions.inRange("3.0.12", "[3.0.12]") && !Versions.inRange("2.6.0", "[3.0.12]"), "version ranges");
		});
		check("URLs: Milvus Lite is VC007 with the server form; VN000 for an unknown option or a bad timeout; VN002 for a "
				+ "secret", () -> {
			require(driver.accepts("vecdsl:milvus:http://localhost:19530") && driver.accepts("vecdsl:milvus:https://m.example")
					&& driver.accepts("vecdsl:milvus:lite:/tmp/m.db") && !driver.accepts("vecdsl:milvus:lite:.db")
					&& !driver.accepts("vecdsl:milvus:lite:/tmp/m") && !driver.accepts("vecdsl:milvus:grpc://h")
					&& !driver.accepts("vecdsl:milvus:http://"), "accepts");
			VdbcException lite = raises("VC007", () -> registry.connect("vecdsl:milvus:lite:/tmp/as.db"));
			require(lite.getMessage().equals(MilvusDriver.NO_LITE) && !lite.isTransient(), "message " + lite.getMessage());
			raises("VN000", () -> registry.connect("vecdsl:milvus:http://127.0.0.1:9", Map.of("unknownOption", 1),
					System::getenv));
			raises("VN000", () -> registry.connect("vecdsl:milvus:http://127.0.0.1:9", Map.of("timeoutSeconds", -1),
					System::getenv));
			raises("VN000", () -> registry.connect("vecdsl:milvus:http://127.0.0.1:9", Map.of("timeoutSeconds", "soon"),
					System::getenv));
			raises("VN002", () -> registry.connect("vecdsl:milvus:http://127.0.0.1:9", Map.of("token", "x"), System::getenv));
			raises("VN002", () -> registry.connect("vecdsl:milvus:http://user:secret@127.0.0.1:9"));
		});
		check("a closed port: one connect attempt, VN000 (transient) with the SDK's message and exception as its cause", () -> {
			long started = System.nanoTime();
			VdbcException e = raises("VN000", () -> registry.connect("vecdsl:milvus:http://127.0.0.1:9"));
			long seconds = (System.nanoTime() - started) / 1_000_000_000L;
			require(e.isTransient() && e.getCause() != null, "transient with a cause " + e);
			require(seconds < 60, "one attempt (the runtime's connect would wait 120 s), took " + seconds + " s");
		});
		check("translate keeps the vendor's message and code: Milvus error codes, SDK error codes and gRPC statuses", () -> {
			Map<Integer, String> server = Map.of(100, "VE003", 200, "VE003", 700, "VE003", 800, "VE003", 8, "VE001",
					65535, "VE000");
			for (Map.Entry<Integer, String> e : server.entrySet()) {
				MilvusClientException m = new MilvusClientException(ErrorCode.SERVER_ERROR, "the server said no", e.getKey(),
						e.getKey());
				VendorFailure f = driver.translate(m);
				require(f.code().equals(e.getValue()) && f.vendorCode().equals(String.valueOf(e.getKey()))
						&& f.vendorMessage().equals(m.getMessage()), e.getKey() + ": " + f);
			}
			require(driver.translate(new MilvusClientException(ErrorCode.SERVER_ERROR, "collection already exist[x]", 65535,
					65535)).code().equals("VE002"), "already exist");
			VendorFailure timeout = driver.translate(new MilvusClientException(ErrorCode.TIMEOUT, "deadline"));
			require(timeout.code().equals("VT000") && timeout.vendorCode().equals("TIMEOUT"), "timeout " + timeout);
			VendorFailure missing = driver.translate(new MilvusClientException(ErrorCode.COLLECTION_NOT_FOUND, "x"));
			require(missing.code().equals("VE003") && missing.vendorCode().equals("COLLECTION_NOT_FOUND"), "missing " + missing);
			Map<String, String> grpc = Map.of("UNIMPLEMENTED", "VE000", "UNAVAILABLE", "VN000", "DEADLINE_EXCEEDED", "VT000",
					"NOT_FOUND", "VE003", "ALREADY_EXISTS", "VE002", "RESOURCE_EXHAUSTED", "VE001");
			for (Map.Entry<String, String> e : grpc.entrySet()) {
				var s = io.milvus.shaded.io.grpc.Status.fromCode(io.milvus.shaded.io.grpc.Status.Code.valueOf(e.getKey()))
						.withDescription("something").asRuntimeException();
				VendorFailure f = driver.translate(new MilvusClientException(ErrorCode.RPC_ERROR, s));
				require(f.code().equals(e.getValue()) && f.vendorCode().equals("gRPC " + e.getKey()), e.getKey() + ": " + f);
				require(driver.translate(s).code().equals(e.getValue()), e.getKey() + " unwrapped");
			}
		});
		check("hits: id and score out of a search hit; the key field out of a record of get, query and sample", () -> {
			StatementPlan.CollectionInfo items = new StatementPlan.CollectionInfo("items", "sku", "int",
					Map.of("v", Map.of("metric", "cosine")));
			Map<String, Object> search = Map.of("$type", "VectorSearch", "collection", "items", "$norm", Map.of("score", true));
			RawResult.Hits hits = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, search, Map.of("items", items),
					List.of(Map.of("id", 7, "score", 0.5, "sku", "kept", "title", "a")), false);
			require(hits.hits().get(0).key().equals(7) && hits.hits().get(0).score() == 0.5
					&& hits.hits().get(0).fields().equals(Map.of("sku", "kept", "title", "a")), "search " + hits);
			Map<String, Object> get = Map.of("$type", "GetById", "collection", "items");
			RawResult.Hits records = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, get, Map.of("items", items),
					List.of(Map.of("sku", 8, "title", "b")), false);
			require(records.hits().get(0).key().equals(8) && records.hits().get(0).score() == null
					&& records.hits().get(0).fields().equals(Map.of("title", "b")), "get " + records);
			Map<String, Object> grouped = Map.of("$type", "VectorSearch", "collection", "items", "$norm", Map.of("score", true));
			RawResult.Groups groups = (RawResult.Groups) Raw.adapt(StatementResult.Kind.ROWS, grouped, Map.of("items", items),
					List.of(Map.of("group", "books", "hits", List.of(Map.of("id", 1, "score", 0.9)))), false);
			require(groups.groups().get(0).getKey().equals("books") && groups.groups().get(0).getValue().get(0).key().equals(1),
					"groups " + groups);
			// the SDK gives the value of a json field as an object of Gson; a hit holds maps, lists, text and whole numbers
			java.lang.reflect.Method values = org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime.class.getDeclaredMethod("values", Map.class);
			values.setAccessible(true);
			require(values.invoke(null, Map.of("id", 1L, "meta", com.google.gson.JsonParser.parseString("{\"a\":[1,2.5],\"b\":\"x\"}")))
					.equals(Map.of("id", 1L, "meta", Map.of("a", List.of(1L, 2.5), "b", "x"))), "a json field");
		});
		check("wrap: VN004 for another client, VN000 for an option; unwrap() is the application's client", () -> {
			raises("VN004", () -> registry.wrap(new Object(), "milvus", Map.of(), System::getenv));
			// an instance whose constructor has not run: wrap only adopts it (nothing is sent)
			MilvusClientV2 app = (MilvusClientV2) Adopt.allocate(MilvusClientV2.class);
			raises("VN000", () -> registry.wrap(app, "milvus", Map.of("database", "x"), System::getenv));
			try (Connection wrapped = registry.wrap(app, "milvus", Map.of(), System::getenv)) {
				require(wrapped.unwrap(Object.class) == app, "unwrap");
				var s = (MilvusDriver.MilvusSession) session(wrapped);
				require(!s.owned() && s.runtimeClient() == app && s.settings().isEmpty(), "session " + s);
			}
		});
		serverCheck("milvus_demo through the core: the statements of the server recording (results.json)", () -> {
			Map<String, Object> recorded = Json.parseObject(Files.readString(root.resolve(
					"vdbc-tck/expected/milvus_demo/milvus/results.json"), StandardCharsets.UTF_8));
			try (Connection c = registry.connect(url(), Map.of(), System::getenv)) {
				PreparedStatement p = c.prepare(sample("milvus_demo"));
				for (Diagnostic d : p.diagnostics()) {
					require(!"VI000".equals(d.code()), "prepare: " + d.message());
				}
				ExecutionResult r = p.execute();
				for (Object s : (List<Object>) recorded.get("statements")) {
					Map<String, Object> st = (Map<String, Object>) s;
					String label = String.valueOf(st.get("label"));
					StatementResult got = r.get(label);
					require(got.kind().name().equals(st.get("kind")), label + ": kind " + got.kind());
					if ("ROWS".equals(st.get("kind")) && !"keywords".equals(label) && !"hybrid".equals(label)) {
						// keywords and hybrid rank by BM25, whose scores differ on Milvus Lite (V's finding); the TCK
						// compares them by the TCK's rules
						List<Object> keys = new ArrayList<>();
						for (Hit h : got.rows()) {
							keys.add(String.valueOf(h.key()));
						}
						List<Object> wantKeys = new ArrayList<>();
						for (Object row : (List<Object>) st.get("rows")) {
							wantKeys.add(String.valueOf(((Map<String, Object>) row).get("key")));
						}
						require(keys.equals(wantKeys), label + ": " + keys + " vs " + wantKeys);
					} else if ("VALUE".equals(st.get("kind"))) {
						require(String.valueOf(st.get("value")).equals(String.valueOf(got.value())), label + ": " + got.value());
					}
				}
				String version = driver.serverVersion((org.ftn.vecdsl.vdbc.spi.Session) session(c));
				require(version != null && (version.startsWith("v3.0") || version.startsWith("3.0") || version.startsWith("milvus_lite")),
						"server version " + version);
			}
		});
		serverCheck("tokenEnv through the connection's resolver; the logical database option", () -> {
			String token = System.getenv(MilvusDriver.DEFAULT_TOKEN_ENV);
			try (Connection c = registry.connect(url(), Map.of("tokenEnv", "VDBC_TEST_OTHER", "database", "default"),
					name -> name.equals("VDBC_TEST_OTHER") ? token : null)) {
				require(c.isValid(5000), "valid through the named variable, in the database default");
			}
			raises("VN000", () -> registry.connect(url(), Map.of("database", "as_no_such_database"), System::getenv));
		});
		serverCheck("two prepared programs share the connection's client, and each module's runtime has its endpoint",
				() -> {
					Connection c = registry.connect(url(), Map.of(), System::getenv);
					MilvusDriver.Client own;
					List<Class<?>> runtimes;
					try {
						c.execute("script a\nmake: create collection as_shared { primary id field id type int vector-field v type "
								+ "float_vector dim 2 metric cosine } if-not-exists\nfill: insert into as_shared values [ { id: 1, v: "
								+ "[1.0, 0.0] } ]\n", Map.of());
						ExecutionResult r = c.execute("script b\nmake: create collection as_shared { primary id field id type int "
								+ "vector-field v type float_vector dim 2 metric cosine } if-not-exists\nhow: count in as_shared\n"
								+ "gone: drop as_shared if-exists\n", Map.of());
						require(Long.valueOf(1).equals(r.get("how").value()), "the second program sees the first's row");
						own = ((MilvusDriver.MilvusSession) session(c)).own;
						runtimes = List.copyOf(own.recorded());
						require(runtimes.size() >= 3, "the driver's runtime and both modules' runtimes hold the endpoint: " + runtimes);
						for (Class<?> runtime : runtimes) {
							require(Adopt.<Object, Object>table(runtime, "ENDPOINTS").containsKey(own), runtime + " has the endpoint");
						}
					} finally {
						c.close();
					}
					for (Class<?> runtime : runtimes) {
						require(!Adopt.<Object, Object>table(runtime, "ENDPOINTS").containsKey(own), runtime + " forgot it");
					}
				});
		check("D32: an SDK answer is JSON (maps of its fields, enum names), never the text of an object", D32Checks::toJson);
		check("D32: await index and describe carry the canonical keys of SPEC 9.3 and the answers in vendor", D32Checks::views);
		check("D32: result values are rounded once, at the end, to six digits half to even", D32Checks::round);
		check("an external collection's spec reads its credentials from the environment, never from the program",
				MilvusDriverTests::externalSpecNeedsTheVariables);
		check("describe results and messages hide the extfs credentials", MilvusDriverTests::redactHidesTheCredentials);
		check("grouped lists the hits of each group in the order of its best hit; hidden drops the group field", () -> {
			List<Map<String, Object>> hits = List.of(Map.of("id", 1, "genre", "a"), Map.of("id", 2, "genre", "b"), Map.of("id", 3, "genre", "a"));
			require(org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime.grouped(Map.of("hits", hits, "path", List.of("genre"))).equals(List.of(
					Map.of("group", "a", "hits", List.of(hits.get(0), hits.get(2))), Map.of("group", "b", "hits", List.of(hits.get(1))))), "groups");
			require(org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime.grouped(Map.of("hits", List.of(Map.of("id", 1, "meta", Map.of("lang", "sr"))), "path", List.of("meta", "lang"),
					"hidden", true)).equals(List.of(Map.of("group", "sr", "hits", List.of(Map.of("id", 1))))), "a hidden nested group");
		});
		check("a scroll may sort by a field named score: its records have no score of their own", () -> {
			Map<String, Object> spec = new java.util.LinkedHashMap<>(Map.of("keyField", "id", "output", List.of("score", "highlight"),
					"sort", List.of(Map.of("field", List.of("score"), "direction", "asc"))));
			spec.put("score", null);
			List<Map<String, Object>> records = List.of(Map.of("id", 1L, "score", 5L, "highlight", "x"), Map.of("id", 2L, "score", 1L, "highlight", "y"));
			Object answer = org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime.shape(Map.of("candidates", records, "spec", spec, "vectors", List.of()));
			require(List.of(records.get(1), records.get(0)).equals(answer), String.valueOf(answer));
		});
		check("whole numbers beyond the doubles are kept by the shape clauses", MilvusDriverTests::wideNumbersKeepTheirDigits);
		check("the declared length counts characters; array-remove finds a stored Long", MilvusDriverTests::writesCheckLengthsAndRemoveItems);
		check("a snapshot is dropped once its export has released it", MilvusDriverTests::aPinnedSnapshotIsDroppedLater);
		System.out.println("unit tests (java driver milvus): " + passed + " passed, " + failed + " failed, " + skipped
				+ " skipped");
	}

	/** The first whole number a double rounds, two neighbouring keys of a server, and the bounds of 64 bits. */
	private static final List<Long> WIDE = List.of(Long.MIN_VALUE, -9007199254740993L, 9007199254740993L, 471396613845947751L, 471396613845947752L, Long.MAX_VALUE);

	/**
	 * The shared module compares numbers as binary64, which takes neighbouring keys for one: a sort, a window, a group and an
	 * aggregation read ranks and return the values; a sum would round them and is refused.
	 */
	@SuppressWarnings("unchecked")
	static void wideNumbersKeepTheirDigits() {
		List<Map<String, Object>> rows = new ArrayList<>();
		WIDE.forEach(key -> rows.add(Map.of("id", key, "score", 0.5, "stock", ~key)));
		List<Map<String, Object>> reversed = new ArrayList<>(rows);
		java.util.Collections.reverse(reversed);
		require(ids(shape(rows, "sort", List.of(Map.of("field", List.of("stock"), "direction", "asc")))).equals(ids(reversed)), "a sort by stock");
		require(ids(shape(reversed, "sort", List.of(Map.of("field", List.of("id"), "direction", "asc")), "limit", 5)).equals(WIDE.subList(0, 5)), "a window");
		List<Map<String, Object>> groups = (List<Map<String, Object>>) shape(rows, "group", Map.of("field", List.of("stock"), "size", 1));
		require(groups.stream().map(group -> group.get("group")).toList().equals(rows.stream().map(row -> row.get("stock")).toList()), String.valueOf(groups));
		Object largest = shape(rows, "aggregations", List.of(Map.of("kind", "max", "field", List.of("id"), "name", "last")));
		require(((Map<String, Object>) largest).get("aggregations").equals(Map.of("last", Long.MAX_VALUE)), String.valueOf(largest));
		try {
			shape(rows, "aggregations", List.of(Map.of("kind", "sum", "field", List.of("id"), "name", "total")));
		} catch (UnsupportedOperationException expected) {
			require(expected.getMessage().contains("sum over the field id, which holds whole numbers beyond 9007199254740991"), expected.getMessage());
			return;
		}
		require(false, "a sum over the keys was computed");
	}

	private static Object shape(List<Map<String, Object>> rows, Object... clauses) {
		Map<String, Object> spec = new java.util.LinkedHashMap<>(Map.of("keyField", "id", "output", List.of("stock"), "integers", List.of("id", "stock")));
		for (int i = 0; i < clauses.length; i += 2) {
			spec.put((String) clauses[i], clauses[i + 1]);
		}
		return org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime.shape(Map.of("candidates", rows, "spec", spec, "vectors", List.of()));
	}

	@SuppressWarnings("unchecked")
	private static List<Object> ids(Object rows) {
		return ((List<Map<String, Object>>) rows).stream().map(row -> row.get("id")).toList();
	}

	/** Milvus counts bytes, so its column takes four for each character; the characters are counted before anything is written. */
	static void writesCheckLengthsAndRemoveItems() {
		List<Object> sent = new ArrayList<>();
		MilvusClientV2 client = new MilvusClientV2(null) {
			@Override
			public io.milvus.v2.service.vector.response.UpsertResp upsert(io.milvus.v2.service.vector.request.UpsertReq request) {
				sent.addAll(request.getData());
				return io.milvus.v2.service.vector.response.UpsertResp.builder().upsertCnt(request.getData().size()).build();
			}

			@Override
			public io.milvus.v2.service.vector.response.GetResp get(io.milvus.v2.service.vector.request.GetReq request) {
				return io.milvus.v2.service.vector.response.GetResp.builder().queryResults(List.of(io.milvus.v2.service.vector.response.QueryResp.QueryResult.builder()
						.entity(new java.util.HashMap<>(Map.of("id", 1L, "ranks", List.of(7L, 471396613845947751L, 8L)))).build())).build();
			}

			@Override
			public io.milvus.v2.service.collection.response.DescribeCollectionResp describeCollection(
					io.milvus.v2.service.collection.request.DescribeCollectionReq request) {
				return io.milvus.v2.service.collection.response.DescribeCollectionResp.builder()
						.collectionSchema(io.milvus.v2.service.collection.request.CreateCollectionReq.CollectionSchema.builder().build()).build();
			}
		};
		Map<String, Object> lengths = Map.of("title", 4, "tags", 2, "passages", Map.of("tag", 3));
		upsert(client, lengths, Map.of("id", 1, "title", "\u0161\u0111\u4e2d\ud83d\ude00", "tags", List.of("ab", "c"),
				"passages", List.of(Map.of("tag", "\u010d\u0107\u017e"), Map.of("pages", 4))));
		for (Map<String, Object> row : List.<Map<String, Object>>of(Map.of("id", 2, "title", "abcde"), Map.of("id", 2, "tags", List.of("ab", "abc")),
				Map.of("id", 2, "passages", List.of(Map.of("tag", "a"), Map.of("tag", "abcd"))))) {
			try {
				upsert(client, lengths, row);
			} catch (IllegalArgumentException expected) {
				require(expected.getMessage().matches("(title is longer than 4|tags is longer than 2|passages\\.tag is longer than 3) characters"), expected.getMessage());
				continue;
			}
			require(false, "a longer text was written");
		}
		require(sent.size() == 1, String.valueOf(sent));
		org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime.updateRows(client, Map.of("collection_name", "c", "primary_key", "id", "ids", List.of(1),
				"values", Map.of("ranks", List.of(7, 471396613845947751L)), "pull", List.of("ranks")));
		require(String.valueOf(sent.get(1)).contains("\"ranks\":[8]"), String.valueOf(sent.get(1)));
	}

	/** The server reports an export as complete a moment before it releases the pin; any other refusal is raised at once. */
	static void aPinnedSnapshotIsDroppedLater() {
		List<String> reasons = new ArrayList<>(List.of("active pins exist, unpin before dropping: snapshot is pinned[snapshot=s]", "", "no such snapshot"));
		MilvusClientV2 client = new MilvusClientV2(null) {
			@Override
			public void dropSnapshot(io.milvus.v2.service.snapshot.request.DropSnapshotReq request) {
				String reason = reasons.remove(0);
				if (!reason.isEmpty()) {
					throw new MilvusClientException(ErrorCode.SERVER_ERROR, reason);
				}
			}
		};
		Map<String, Object> args = Map.of("snapshot_name", "s", "collection_name", "items");
		org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime.dropSnapshot(client, args);
		require(reasons.size() == 1, String.valueOf(reasons));
		try {
			org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime.dropSnapshot(client, args);
		} catch (MilvusClientException expected) {
			require(reasons.isEmpty() && expected.getMessage().contains("no such snapshot"), expected.getMessage());
			return;
		}
		require(false, "another refusal was swallowed");
	}

	private static void upsert(MilvusClientV2 client, Map<String, Object> lengths, Map<String, Object> row) {
		org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime.upsertRows(client, Map.of("collection_name", "c", "rows", List.of(row), "lengths", lengths));
	}

	/**
	 * Without the variables the spec of a derived collection is an error that names
	 * them, before any call to a server; with them, the credentials are in the spec the runtime sends and nowhere in the
	 * program. The Java runtime reads the process environment, which a test cannot change: the case runs without them.
	 */
	static void externalSpecNeedsTheVariables() {
		if (System.getenv(org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime.EXTFS_ACCESS_KEY_ID) != null
				|| System.getenv(org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime.EXTFS_ANONYMOUS) != null
				|| System.getenv(org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime.EXTFS_USE_IAM) != null) {
			return;
		}
		try {
			org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime.externalSpec(Map.of("source", "minio://minio:9000/a-bucket/x", "format", "parquet"));
			require(false, "a spec without credentials was built");
		} catch (IllegalStateException expected) {
			require(expected.getMessage().contains("VECDSL_MILVUS_EXTFS_ACCESS_KEY_ID")
					&& expected.getMessage().contains("VECDSL_MILVUS_EXTFS_ACCESS_KEY_VALUE"), expected.getMessage());
		}
	}

	/** The secret keys of an external_spec become ***, in a nested describe result and in a JSON text. */
	@SuppressWarnings("unchecked")
	static void redactHidesTheCredentials() {
		String spec = "{\"extfs\":{\"access_key_id\":\"key-id\",\"access_key_value\":\"s3cr3t-value\",\"cloud_provider\":\"minio\"},\"format\":\"parquet\"}";
		Map<String, Object> redacted = (Map<String, Object>) org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime.redact(
				Map.of("collection", Map.of("external_spec", spec, "extfs", Map.of("access_key_value", "s3cr3t-value"))));
		String text = redacted.toString();
		require(!text.contains("s3cr3t-value") && !text.contains("key-id"), text);
		Map<String, Object> collection = (Map<String, Object>) redacted.get("collection");
		require(String.valueOf(collection.get("external_spec")).contains("\"access_key_value\":\"***\""), text);
		require(collection.get("extfs").equals(Map.of("access_key_value", "***")), text);
	}

	public static void main(String[] args) throws Exception {
		MilvusDriverTests tests = new MilvusDriverTests();
		tests.run();
		System.exit(tests.failed == 0 ? 0 : 1);
	}
}
