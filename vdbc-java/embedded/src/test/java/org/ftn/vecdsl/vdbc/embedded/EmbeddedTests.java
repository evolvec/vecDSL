/*
 * vecdsl-embedded for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.embedded;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.ExecutionResult;
import org.ftn.vecdsl.vdbc.Hit;
import org.ftn.vecdsl.vdbc.PreparedProgram;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.ProvenanceEntry;
import org.ftn.vecdsl.vdbc.Registry;
import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.VdbcException;

/**
 * The unit tests of the embedded helper, a main-class runner (no test framework: the build is javac alone). One
 * line per case and a summary; exit status 1 when a case failed. Run from the repository root by
 * vdbc-java/embedded/check.sh with the core's jar and the toolchain jar on the class path; the DuckDB cases also need
 * vecdsl-driver-duckdb, its SDK jars and Gson (to read the TCK's recording), and are skipped with the reason
 * when they are absent.
 */
public final class EmbeddedTests {

	private int passed;
	private int failed;
	private int skipped;
	private final Path root = Path.of(System.getProperty("vecdsl.root", "")).toAbsolutePath();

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

	static void equal(Object actual, Object expected, String what) {
		require(java.util.Objects.equals(actual, expected), what + ": " + actual + ", expected " + expected);
	}

	static <T extends Throwable> T raises(Class<T> type, Body body) throws Exception {
		try {
			body.run();
		} catch (Throwable e) {
			if (type.isInstance(e)) {
				return type.cast(e);
			}
			throw new AssertionError("raised " + e + ", expected " + type.getSimpleName(), e);
		}
		throw new AssertionError("nothing raised, expected " + type.getSimpleName());
	}

	static VdbcException raisesCode(String code, Body body) throws Exception {
		VdbcException e = raises(VdbcException.class, body);
		equal(e.getCode(), code, "code (" + e.getMessage() + ")");
		return e;
	}

	private static final String SMALL = """
		script small
		param q : vector
		param maxPrice : float = 60
		createItems: create collection items {
		    primary id
		    field id type int
		    field price type float
		    vector-field embedding type float_vector dim 4 metric cosine
		} if-not-exists
		similar: vector-search in items top 3 query vector $q using embedding output [price] where price lte $maxPrice
		""";

	void values() throws Exception {
		check("program and of: the text unchanged, bindings in order, immutable", () -> {
			Vecdsl.Program empty = Vecdsl.program(SMALL);
			equal(empty.text(), SMALL, "text");
			require(empty.bindings().isEmpty(), "no bindings");
			float[] q = {1f, 0f, 0f, 0f};
			Vecdsl.Program bound = empty.bind("q", q).bind("maxPrice", 12.5);
			require(empty.bindings().isEmpty(), "bind returns a new program");
			equal(new ArrayList<>(bound.bindings().keySet()), List.of("q", "maxPrice"), "binding order");
			require(bound.bindings().get("q") == q, "the value itself is bound");
			raises(UnsupportedOperationException.class, () -> bound.bindings().put("x", 1));
			Map<String, Object> map = new LinkedHashMap<>();
			map.put("q", q);
			map.put("maxPrice", 12.5);
			equal(Vecdsl.of(SMALL, map), bound, "of equals program().bind()");
			equal(Vecdsl.of(SMALL, map).hashCode(), bound.hashCode(), "hashCode");
			equal(bound.bind("maxPrice", 1.0).bindings().get("maxPrice"), 1.0, "rebinding replaces");
			Vecdsl.Program withNull = empty.bind("data", null);
			require(withNull.bindings().containsKey("data") && withNull.bindings().get("data") == null, "a JSON null");
		});
		check("bind: a name with $ or not an identifier is refused at once", () -> {
			IllegalArgumentException dollar = raises(IllegalArgumentException.class, () -> Vecdsl.program(SMALL).bind("$q", 1.0));
			require(dollar.getMessage().contains("without the $"), dollar.getMessage());
			raises(IllegalArgumentException.class, () -> Vecdsl.program(SMALL).bind("max-price", 1.0));
			raises(IllegalArgumentException.class, () -> Vecdsl.program(SMALL).bind("", 1.0));
			raises(NullPointerException.class, () -> Vecdsl.program(null));
			raises(NullPointerException.class, () -> Vecdsl.of(SMALL, null));
		});
		check("toString: the first line and the names, never a value", () -> {
			String shown = Vecdsl.program(SMALL).bind("q", new float[] {0.25f, 0f, 0f, 0f}).bind("maxPrice", 12.5).toString();
			equal(shown, "Vecdsl.Program[script small, bound [q, maxPrice]]", "toString");
			require(!shown.contains("12.5") && !shown.contains("0.25"), shown);
		});
	}

	/** A target without a Java driver, so that these cases stay at level VDBC Core whatever is on the class path. */
	private static final String CORE_URL = "vecdsl:qdrant:http://localhost:6333";

	void core(String jar) throws Exception {
		if (jar == null) {
			skip("with the core at level VDBC Core", "the toolchain jar is needed (vecdsl.cli or VECDSL_CLI_JAR)");
			return;
		}
		Registry registry = Registry.get();
		check("prepare(connection) binds: the pre-flight check passes and execute reaches VC005", () -> {
			try (Connection connection = registry.connect(CORE_URL);
				 PreparedStatement statement = Vecdsl.program(SMALL).bind("q", new float[] {1f, 0f, 0f, 0f}).prepare(connection)) {
				raisesCode("VC005", statement::execute);
			}
		});
		check("the same text unbound: VB003 for $q; the default of $maxPrice needs no binding", () -> {
			try (Connection connection = registry.connect(CORE_URL);
				 PreparedStatement statement = Vecdsl.program(SMALL).prepare(connection)) {
				VdbcException e = raisesCode("VB003", statement::execute);
				require(e.getMessage().contains("q"), e.getMessage());
			}
		});
		check("the core checks the values: VB001 unknown name, VB002 type, VB005 dimension", () -> {
			try (Connection connection = registry.connect(CORE_URL)) {
				raisesCode("VB001", () -> Vecdsl.program(SMALL).bind("nope", 1.0).prepare(connection));
				raisesCode("VB002", () -> Vecdsl.program(SMALL).bind("q", "text").prepare(connection));
				raisesCode("VB005", () -> Vecdsl.program(SMALL).bind("q", new float[] {1f, 0f}).prepare(connection));
			}
		});
		check("check(target): detached preparation, the text's own diagnostics at its own lines", () -> {
			PreparedProgram ok = Vecdsl.program(SMALL).check("qdrant");
			equal(ok.statements().size(), 2, "statements");
			VdbcException e = raisesCode("VV001", () -> Vecdsl.program(SMALL.replace("using embedding", "using missing")).check("qdrant"));
			Diagnostic linking = e.getDiagnostics().stream().filter(d -> "VV001".equals(d.code())).findFirst().orElseThrow();
			equal(linking.range().line(), 10, "line of the unresolved field in the text block");
		});
		check("execute(connection): prepare, bind, execute, close (VC005 at level Core)", () -> {
			try (Connection connection = registry.connect(CORE_URL)) {
				raisesCode("VC005", () -> Vecdsl.program(SMALL).bind("q", new float[] {1f, 0f, 0f, 0f}).execute(connection));
			}
		});
	}

	private static String number(Object value) {
		if (value instanceof Float f) {
			return new BigDecimal(Float.toString(f)).stripTrailingZeros().toPlainString();
		}
		if (value instanceof Number n) {
			return new BigDecimal(n.toString()).stripTrailingZeros().toPlainString();
		}
		return String.valueOf(value);
	}

	/** Numbers as plain decimals, so that Gson's doubles and DuckDB's ints, longs and floats compare. */
	private static Object normal(Object value) {
		if (value instanceof Number) {
			return number(value);
		}
		if (value instanceof Map<?, ?> map) {
			Map<String, Object> out = new LinkedHashMap<>();
			map.forEach((k, v) -> out.put(String.valueOf(k), normal(v)));
			return out;
		}
		if (value instanceof List<?> list) {
			List<Object> out = new ArrayList<>();
			list.forEach(v -> out.add(normal(v)));
			return out;
		}
		return value;
	}

	private static Map<String, Object> observed(StatementResult result) {
		Map<String, Object> out = new LinkedHashMap<>();
		out.put("index", number(result.index()));
		out.put("label", result.label());
		out.put("construct", result.construct());
		out.put("kind", result.kind().name());
		List<Object> provenance = new ArrayList<>();
		for (ProvenanceEntry p : result.provenance()) {
			provenance.add(List.of(p.construct(), p.status().name().toLowerCase(Locale.ROOT).replace('_', '-')));
		}
		out.put("provenance", provenance);
		switch (result.kind()) {
			case COUNT -> {
				out.put("count", number(result.count()));
				out.put("counts", normal(result.counts()));
			}
			case VALUE -> out.put("value", normal(result.value()));
			case SKIPPED -> out.put("reason", result.skippedReason());
			case DONE -> out.put("applied", result.applied().orElse(null));
			case ROWS -> {
				List<Hit> hits = result.rows().fetchAll();
				out.put("keyField", hits.isEmpty() ? null : hits.get(0).keyField());
				List<Object> rows = new ArrayList<>();
				for (Hit h : hits) {
					Map<String, Object> row = new LinkedHashMap<>();
					row.put("key", number(h.key()));
					row.put("score", h.score() == null ? null : String.format(Locale.ROOT, "%.6f", h.score()));
					row.put("fields", normal(h.fields()));
					rows.add(row);
				}
				out.put("rows", rows);
			}
			default -> {
			}
		}
		return out;
	}

	void duckdb(String jar) throws Exception {
		String name = "the embedded tutorial on DuckDB: every statement as the TCK recorded duckdb_demo";
		if (jar == null) {
			skip(name, "the toolchain jar is needed");
			return;
		}
		try {
			Class.forName("org.ftn.vecdsl.vdbc.driver.duckdb.DuckdbDriver");
			Class.forName("com.google.gson.Gson");
		} catch (ClassNotFoundException e) {
			skip(name, "vecdsl-driver-duckdb or Gson is not on the class path: " + e.getMessage());
			return;
		}
		check(name, () -> {
			Vecdsl.Program program = (Vecdsl.Program) Class.forName("EmbeddedTutorial").getMethod("bound").invoke(null);
			Path recording = root.resolve("vdbc-tck/expected/duckdb_demo/duckdb/results.json");
			Object parsed = new com.google.gson.Gson().fromJson(Files.readString(recording, StandardCharsets.UTF_8), Object.class);
			@SuppressWarnings("unchecked")
			List<Map<String, Object>> statements = (List<Map<String, Object>>) ((Map<String, Object>) parsed).get("statements");
			try (Connection connection = Registry.get().connect("vecdsl:duckdb::memory:");
				 PreparedStatement statement = program.prepare(connection)) {
				ExecutionResult result = statement.execute();
				List<StatementResult> results = result.results();
				equal(results.size(), statements.size(), "statements");
				for (int i = 0; i < results.size(); i++) {
					@SuppressWarnings("unchecked")
					Map<String, Object> want = (Map<String, Object>) normal(statements.get(i));
					Map<String, Object> got = observed(results.get(i));
					equal(got, want, "statement " + want.get("label"));
				}
			}
		});
		check("the embedded tutorial on DuckDB with other values: the same text, other rows", () -> {
			Vecdsl.Program tutorial = (Vecdsl.Program) Class.forName("EmbeddedTutorial").getField("PROGRAM").get(null);
			Vecdsl.Program other = tutorial.bind("queryVector", new float[] {0.0f, 0.1f, 0.9f, 0.3f}).bind("maxPrice", 30.0)
				.bind("queryText", "espresso");
			try (Connection connection = Registry.get().connect("vecdsl:duckdb::memory:");
				 PreparedStatement statement = other.prepare(connection)) {
				statement.execute("dropOld");
				statement.execute("createProducts");
				statement.execute("seed");
				List<Hit> similar = statement.execute("similar").rows().fetchAll();
				equal(similar.stream().map(h -> number(h.key())).toList(), List.of("4"), "books at most 30");
				List<Hit> keywords = statement.execute("keywords").rows().fetchAll();
				equal(keywords.stream().map(h -> number(h.key())).toList(), List.of("3"), "espresso");
			}
		});
	}

	public static void main(String[] args) throws Exception {
		EmbeddedTests tests = new EmbeddedTests();
		long started = System.nanoTime();
		String jar = System.getProperty("vecdsl.cli");
		if (jar == null || jar.isEmpty()) {
			jar = System.getenv("VECDSL_CLI_JAR");
		}
		if (jar != null && !Files.isRegularFile(Path.of(jar))) {
			jar = null;
		}
		tests.values();
		tests.core(jar);
		tests.duckdb(jar);
		System.out.println("unit tests (java embedded): " + tests.passed + " passed, " + tests.failed + " failed, "
			+ tests.skipped + " skipped (" + (System.nanoTime() - started) / 1_000_000 + " ms)");
		System.exit(tests.failed == 0 ? 0 : 1);
	}
}
