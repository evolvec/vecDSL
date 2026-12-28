/*
 * vecdsl-driver-lancedb for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.lancedb;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.apache.arrow.memory.RootAllocator;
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
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;
import org.lance.namespace.DirectoryNamespace;
import org.lance.namespace.model.ListTablesRequest;

/**
 * The unit tests of the Java LanceDB driver, a main-class runner. Run from the repository root with
 * --add-opens=java.base/java.nio=ALL-UNNAMED and the core's jar, the toolchain jar, the driver's jar and the SDK jars
 * on the class path (vdbc-java/drivers/check.sh). With the argument {@code --probe-without-flag} the class opens a
 * connection and prints the VDBC code it gets (the child JVM of the add-opens case).
 */
public final class LancedbDriverTests {

	private int passed;
	private int failed;
	private int skipped;
	private final Path root = Path.of("").toAbsolutePath();
	private final Registry registry = Registry.get();
	private final LancedbDriver driver = new LancedbDriver();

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

	private void skip(String name, String reason) {
		skipped++;
		System.out.println("skip " + name + ": " + reason);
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

	/** A sample with its targets line rewritten to lancedb (vespa_demo: lancedb_demo is refused there). */
	String sample(String name) throws Exception {
		String text = Files.readString(root.resolve("spec/conformance/" + name + "/program.vecDSL"), StandardCharsets.UTF_8);
		return text.replaceAll("(?m)^targets\\s*\\[[^\\]]*\\]\\s*$", "targets [ lancedb ]");
	}

	static String url(Path folder) {
		return "vecdsl:lancedb:" + folder.toString().replace('\\', '/');
	}

	/** The page (offset, then limit) is taken before the score bounds. */
	static final String SF2B_PAGE = "script sf2bPage\n"
			+ "s1: create collection items { primary id field id type int vector-field v type float_vector dim 2 metric dot }\n"
			+ "s2: insert into items values [ { id: 1, v: [23.402698, 0.0] }, { id: 2, v: [14.133965, 0.0] }, { id: 3, v: [3.046306, 0.0] }, "
			+ "{ id: 4, v: [0.134663, 0.0] }, { id: 5, v: [0.007558, 0.0] }, { id: 6, v: [0.004636, 0.0] }, { id: 7, v: [0.000172, 0.0] } ] wait\n"
			+ "page: vector-search in items top 1291 query vector [1.0, 0.0] exact offset 4 bounds min -5.0 max 5.0 output [id]\n";

	/** An hnsw (IVF_HNSW_SQ) search returns the scores of the exact path (refine_factor). */
	static final String SF2B_REFINE = "script sf2bHnswRefine\nparam recs : records\nparam q : vector\n"
			+ "s1: create collection items { primary id field id type bigint vector-field v type float_vector dim 8 metric cosine }\n"
			+ "s2: insert into items from-param $recs wait\n"
			+ "s3: create items if-not-exists with { create vector-index vix on v family hnsw }\n"
			+ "s4: await-index vix timeout 120\n"
			+ "ann: vector-search in items top 10 query vector $q using v output [id]\n"
			+ "ex: vector-search in items top 10 query vector $q using v exact output [id]\n";

	/** An index declared with its table exists before the first row; only optimize adds later rows to it. */
	static final String AWAIT_INDEX = "script awaitIndex\n"
			+ "make: create collection items {\n"
			+ "primary id\n"
			+ "field id type int\n"
			+ "vector-field v type float_vector dim 2 metric cosine {\n"
			+ "vector-index vectorIndex family hnsw\n"
			+ "}\n"
			+ "}\n"
			+ "fill: insert into items values [ { id: 1, v: [1.0, 0.0] }, { id: 2, v: [0.0, 1.0] } ]\n"
			+ "coverage: await-index vectorIndex until ready timeout 5\n";

	/** Fuzziness covers indexed rows only: the second insert is not in the full-text index until a compact. */
	static final String FUZZY = "script fuzzyText\n"
			+ "create collection items { primary id field id type int field title type varchar full-text "
			+ "vector-field v type float_vector dim 2 metric cosine }\n"
			+ "early: insert into items values [ { id: 1, title: \"wireless headphones\", v: [1.0, 0.0] } ]\n"
			+ "compact items\n"
			+ "near: search in items top 5 query text \"wirless\" text-query fuzzy fields [title] fuzziness \"2\" output [id]\n"
			+ "late: insert into items values [ { id: 2, title: \"wireless speaker\", v: [0.0, 1.0] } ]\n";

	void sf2b() throws Exception {
		check("a fuzzy search is refused while the full-text index lacks rows", () -> {
			Path folder = Files.createTempDirectory("vdbc-lancedb-fuzzy-");
			try (Connection c = registry.connect(url(folder))) {
				org.ftn.vecdsl.vdbc.PreparedStatement p = c.prepare(FUZZY);
				p.execute();
				String message = null;
				try {
					p.execute("near").rows();
				} catch (VdbcException e) {
					message = e.getMessage();
				}
				require(message != null && message.contains("'compact items' adds them"), "message " + message);
			}
		});
		check("await-index: returns for rows written after the index, and reports them as unindexed", () -> {
			Path folder = Files.createTempDirectory("vdbc-lancedb-await-");
			try (Connection c = registry.connect(url(folder))) {
				Map<?, ?> ready = (Map<?, ?>) c.execute(AWAIT_INDEX, Map.of()).get("coverage").value();
				require("vectorIndex".equals(ready.get("index")) && ((Number) ready.get("indexed_rows")).longValue() == 0
						&& ((Number) ready.get("unindexed_rows")).longValue() == 2, "ready " + ready);
			}
		});
		check("offset and limit before the score bounds", () -> {
			Path folder = Files.createTempDirectory("vdbc-lancedb-sf2b-page-");
			try (Connection c = registry.connect(url(folder))) {
				ExecutionResult r = c.execute(SF2B_PAGE, Map.of());
				List<Object> keys = new ArrayList<>();
				for (Hit h : r.get("page").rows()) {
					keys.add(h.key());
				}
				require(keys.equals(List.of(5L, 6L, 7L)), "page " + keys);
			}
		});
		check("an indexed search returns the scores of the exact path (refine_factor)", () -> {
			Path folder = Files.createTempDirectory("vdbc-lancedb-sf2b-refine-");
			Random random = new Random(5);
			List<Map<String, Object>> recs = new ArrayList<>();
			for (long id = 0; id < 600; id++) {
				List<Double> v = new ArrayList<>();
				for (int i = 0; i < 8; i++) {
					v.add(random.nextGaussian());
				}
				Map<String, Object> rec = new LinkedHashMap<>();
				rec.put("id", id);
				rec.put("v", v);
				recs.add(rec);
			}
			try (Connection c = registry.connect(url(folder))) {
				ExecutionResult r = c.execute(SF2B_REFINE, Map.of("recs", recs, "q", recs.get(0).get("v")));
				Map<Object, Double> ann = new LinkedHashMap<>();
				Map<Object, Double> exact = new LinkedHashMap<>();
				for (Hit h : r.get("ann").rows()) {
					ann.put(h.key(), h.score());
				}
				for (Hit h : r.get("ex").rows()) {
					exact.put(h.key(), h.score());
				}
				require(ann.size() == 10, "ann " + ann);
				ann.forEach((key, score) -> require(!exact.containsKey(key) || exact.get(key).equals(score),
						key + ": ann " + score + ", exact " + exact.get(key)));
			}
		});
	}

	void run() throws Exception {
		sf2b();
		check("descriptor and features: VDBC 0.1, lance-core pinned, no cancel, a core timeout, no native score", () -> {
			var d = driver.descriptor();
			require(d.vendor().equals("lancedb") && d.driverVersion().equals("0.1.0") && d.vdbcVersion().equals("0.1")
					&& d.vecdslRange().equals(">=1.0,<2.0") && d.conformance() == Driver.Conformance.EXECUTE, "descriptor " + d);
			require(d.sdk().packageName().equals("org.lance:lance-core") && "14.0.2".equals(d.sdk().installed())
					&& d.sdk().supported().equals("[14.0.2]"), "sdk " + d.sdk());
			Capabilities.DriverFeatures f = driver.features();
			require(!f.cancel() && f.timeout() == Capabilities.TimeoutEnforcement.CORE && !f.nativeScore() && !f.streaming()
					&& f.transactions() == Capabilities.Transactions.NONE && f.sessionSettings().isEmpty(), "features " + f);
			require(registry.drivers().stream().anyMatch(x -> x.vendor().equals("lancedb")), "ServiceLoader finds the driver");
		});
		check("the shipped runtime is the generator's (package line aside) and the range is the generated pom's pin", () -> {
			String properties = Files.readString(root.resolve("org.ftn.vecDSL/src/org/ftn/vecDSL/generator/lancedb/lancedb.properties"));
			Matcher pin = Pattern.compile("(?m)^lance\\.version=(\\S+)").matcher(properties);
			require(pin.find() && LancedbDriver.SUPPORTED.equals("[" + pin.group(1) + "]"), "pin " + LancedbDriver.SUPPORTED);
			String template = Files.readString(root.resolve(
					"org.ftn.vecDSL/src/org/ftn/vecDSL/generator/lancedb/java/LancedbRuntime.java.template"), StandardCharsets.UTF_8);
			String shipped;
			try (var in = LancedbDriver.class.getClassLoader().getResourceAsStream("META-INF/vecdsl/runtime/LancedbRuntime.java")) {
				require(in != null, "the jar carries META-INF/vecdsl/runtime/LancedbRuntime.java");
				shipped = new String(in.readAllBytes(), StandardCharsets.UTF_8);
			}
			require(shipped.equals(template.replace("{{java.package}}", "org.ftn.vecdsl.vdbc.driver.lancedb.runtime")
					.replace("{{lance.version}}", pin.group(1))), "the shipped runtime differs from the rendered template");
		});
		check("open: VN000 for an unknown option or a bad readConsistencySeconds; unwrap is a DirectoryNamespace; close", () -> {
			Path folder = Files.createTempDirectory("vdbc-lancedb-test-");
			raises("VN000", () -> registry.connect(url(folder), Map.of("unknownOption", 1), System::getenv));
			raises("VN000", () -> registry.connect(url(folder), Map.of("readConsistencySeconds", "soon"), System::getenv));
			DirectoryNamespace namespace;
			try (Connection c = registry.connect(url(folder), Map.of("readConsistencySeconds", 0), System::getenv)) {
				namespace = c.unwrap(DirectoryNamespace.class);
				require(LancedbDriver.rootOf(namespace).equals(folder.toString().replace('\\', '/')), "root " + namespace.namespaceId());
				// The first namespace call of a JVM loads about 320 classes (the Lance namespace model
				// and Jackson). On a cold container over a Windows bind mount that took longer than the core's 1 s isValid
				// budget, so the namespace is warmed outside the budget first; the budget is not changed (D33), and the
				namespace.listTables(new ListTablesRequest());
				require(c.isValid(1000), "valid");
			}
			boolean closed;
			try {
				namespace.listTables(new ListTablesRequest());
				closed = false;
			} catch (RuntimeException e) {
				closed = true;
			}
			require(closed, "close() closes the owned namespace");
		});
		check("wrap: an application's DirectoryNamespace, no session settings, close() leaves it usable; VN004", () -> {
			Path folder = Files.createTempDirectory("vdbc-lancedb-wrap-");
			try (RootAllocator allocator = new RootAllocator()) {
				DirectoryNamespace namespace = new DirectoryNamespace();
				namespace.initialize(Map.of("root", folder.toString()), allocator);
				try (Connection c = registry.wrap(namespace, "lancedb", Map.of(), System::getenv)) {
					require(c.unwrap(DirectoryNamespace.class) == namespace, "unwrap is the application's namespace");
					c.execute("script t\nmake: create collection items { primary id field id type int vector-field v type "
							+ "float_vector dim 2 metric cosine } if-not-exists\n", Map.of());
				}
				var tables = namespace.listTables(new ListTablesRequest()).getTables();
				require(tables.contains("items"), "the namespace lists the table the wrapped connection created: " + tables);
				var session = driver.wrap(namespace, Map.of());
				require(session.settings().isEmpty(), "settings " + session.settings());
				driver.close(session);
				namespace.close();
			}
			raises("VN004", () -> registry.wrap(new Object(), "lancedb", Map.of(), System::getenv));
		});
		check("translate keeps the message and the exception's type; VE003, VE002, VE000", () -> {
			VendorFailure f = driver.translate(new IllegalStateException("table items does not exist"));
			require(f.code().equals("VE003") && f.vendorCode().equals("IllegalStateException")
					&& f.vendorMessage().equals("table items does not exist"), "missing " + f);
			require(driver.translate(new IllegalArgumentException("Dataset already exists: x")).code().equals("VE002"), "exists");
			require(driver.translate(new RuntimeException("boom")).code().equals("VE000"), "other");
		});
		check("hits: the key under id whatever the key field is called, score out, fields kept", () -> {
			Map<String, StatementPlan.CollectionInfo> collections = Map.of("products", new StatementPlan.CollectionInfo(
					"products", "sku", "int", Map.of()));
			Map<String, Object> node = new LinkedHashMap<>();
			node.put("$type", "VectorSearch");
			node.put("collection", "products");
			node.put("$norm", Map.of("score", Map.of()));
			RawResult raw = Raw.adapt(StatementResult.Kind.ROWS, node, collections,
					List.of(new LinkedHashMap<>(Map.of("id", 9L, "score", 0.25, "sku", "kept"))), true);
			RawResult.CandidateHit h = ((RawResult.Hits) raw).hits().get(0);
			require(h.key().equals(9L) && h.score() == 0.25 && h.fields().equals(Map.of("sku", "kept")), "hit " + h);
		});
		check("vespa_demo on LanceDB through the core: the keys and scores of the Python driver's recording", () -> {
			Path folder = Files.createTempDirectory("vdbc-lancedb-demo-");
			try (Connection c = registry.connect(url(folder))) {
				PreparedStatement p = c.prepare(sample("vespa_demo"));
				for (Diagnostic d : p.diagnostics()) {
					require(!"VI000".equals(d.code()), "prepare: " + d.message());
				}
				ExecutionResult r = p.execute();
				List<Object> keys = new ArrayList<>();
				List<Double> scores = new ArrayList<>();
				for (Hit h : r.get("similar").rows()) {
					keys.add(h.key());
					scores.add(h.score());
				}
				require(keys.equals(List.of(1L, 2L, 4L)) && scores.equals(List.of(1.0, 0.977841, 0.754831)), "similar " + keys
						+ " " + scores);
				require(Long.valueOf(3).equals(r.get("remaining").value()), "remaining " + r.get("remaining").value());
			}
		});
		check("two prepared programs share the database folder (a runtime Client per module over one root)", () -> {
			Path folder = Files.createTempDirectory("vdbc-lancedb-two-");
			try (Connection c = registry.connect(url(folder))) {
				c.execute("script a\nmake: create collection items { primary id field id type int vector-field v type "
						+ "float_vector dim 2 metric cosine } if-not-exists\nfill: insert into items values [ { id: 1, v: [1.0, 0.0] } ]\n",
						Map.of());
				ExecutionResult r = c.execute("script b\nmake: create collection items { primary id field id type int "
						+ "vector-field v type float_vector dim 2 metric cosine } if-not-exists\nhow: count in items\n", Map.of());
				require(Long.valueOf(1).equals(r.get("how").value()), "the second program sees the first's row");
			}
		});
		check("a timeout is the core's (VT000, transient); cancel() is VC007 (features().cancel false)", () -> {
			Path folder = Files.createTempDirectory("vdbc-lancedb-slow-");
			Path big = folder.resolve("big.jsonl");
			Files.writeString(big, slowRows(100000), StandardCharsets.UTF_8);
			String slow = "script tckSlow\ndropItems: drop items if-exists\ncreateItems: create collection items {\n"
					+ " primary id\n field id type int\n field title type varchar\n"
					+ " vector-field embedding type float_vector dim 4 metric cosine\n} if-not-exists\n"
					+ "bulkLoad: bulk-import into items from \"file://" + big.toString().replace('\\', '/') + "\"\n"
					+ "total: count in items\n";
			try (Connection c = registry.connect(url(folder.resolve("db")))) {
				PreparedStatement p = c.prepare(slow);
				p.execute("dropItems");
				p.execute("createItems");
				raises("VC007", p::cancel);
				p.setTimeout(50);
				VdbcException e = raises("VT000", () -> p.execute("bulkLoad"));
				require(e.isTransient(), "transient");
				p.setTimeout(0);
				Object total = p.execute("total").value();
				require(total instanceof Number, "the connection waits for the abandoned call, then counts " + total);
			}
		});
		String java = Path.of(System.getProperty("java.home"), "bin", "java").toString();
		if (!new File(java).isFile() && !new File(java + ".exe").isFile()) {
			skip("without --add-opens: VN000 naming the flag", "no java launcher in java.home");
		} else {
			check("without --add-opens=java.base/java.nio=ALL-UNNAMED: connect raises VN000 naming the flag", () -> {
				Process child = new ProcessBuilder(java, "-cp", System.getProperty("java.class.path"),
						LancedbDriverTests.class.getName(), "--probe-without-flag").redirectErrorStream(true).start();
				String output = new String(child.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
				child.waitFor();
				require(output.contains("code=VN000") && output.contains("--add-opens=java.base/java.nio=ALL-UNNAMED"),
						"child said: " + output.lines().filter(l -> l.startsWith("code=")).toList());
			});
		}
		check("the result-shape clauses keep whole numbers beyond 2^53: two neighbours stay two groups and terms; a sum is refused", () -> {
			long base = 471396613845947751L;
			List<Object> hits = new java.util.ArrayList<>();
			for (long i = 0; i < 4; i++) {
				hits.add(Map.of("key", base + i, "score", 1.0 - i / 10.0, "fields", Map.of("n", base + i / 2), "vectors", Map.of()));
			}
			java.util.function.Function<Map<String, Object>, Object> shaped = clause -> {
				Map<String, Object> spec = new java.util.HashMap<>(Map.of("limit", 10L, "score", "similarity", "keyField", "id", "output", List.of("n")));
				spec.putAll(clause);
				return org.ftn.vecdsl.vdbc.driver.lancedb.runtime.LancedbRuntime.shape(null, Map.of("candidates", hits, "spec", spec, "vectors", List.of()));
			};
			String groups = String.valueOf(shaped.apply(Map.of("group", Map.of("field", List.of("n"), "size", 2L))));
			require(groups.contains("group=" + base + ",") && groups.contains("group=" + (base + 1) + ","), groups);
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
		System.out.println("unit tests (java driver lancedb): " + passed + " passed, " + failed + " failed, " + skipped
				+ " skipped");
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

	public static void main(String[] args) throws Exception {
		if (args.length > 0 && args[0].equals("--probe-without-flag")) {
			Path folder = Files.createTempDirectory("vdbc-lancedb-probe-");
			try (Connection c = Registry.get().connect(url(folder))) {
				System.out.println("code=none " + c);
			} catch (VdbcException e) {
				System.out.println("code=" + e.getCode() + " " + e.getMessage());
			}
			return;
		}
		LancedbDriverTests tests = new LancedbDriverTests();
		tests.run();
		System.exit(tests.failed == 0 ? 0 : 1);
	}
}
