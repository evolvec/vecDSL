/*
 * vecdsl-driver-duckdb for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.duckdb;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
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
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

/**
 * The unit tests of the Java DuckDB driver, a main-class runner (no test framework: the build is javac alone).
 * One line per case and a summary; exit status 1 when a case failed. Run from the repository root with the core's
 * jar, the toolchain jar, the driver's jar and the SDK jars on the class path (vdbc-java/drivers/check.sh). The DuckDB
 * extensions come from VECDSL_DUCKDB_EXTENSIONS when it is set, else DuckDB's own extension folder (INSTALL downloads
 * them once).
 */
public final class DuckdbDriverTests {

	private int passed;
	private int failed;
	private int skipped;
	private final Path root = Path.of("").toAbsolutePath();
	private final Registry registry = Registry.get();
	private final DuckdbDriver driver = new DuckdbDriver();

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

	String sample(String name) throws Exception {
		return Files.readString(root.resolve("spec/conformance/" + name + "/program.vecDSL"), StandardCharsets.UTF_8);
	}

	/** A fresh application connection with the extension folder of the environment, as an application sets it. */
	static java.sql.Connection application() throws SQLException {
		java.sql.Connection c = DriverManager.getConnection("jdbc:duckdb:");
		String directory = System.getenv("VECDSL_DUCKDB_EXTENSIONS");
		if (directory != null && !directory.isEmpty()) {
			try (java.sql.Statement s = c.createStatement()) {
				s.execute("SET extension_directory = '" + directory.replace("'", "''") + "'");
			}
		}
		return c;
	}

	void run() throws Exception {
		check("descriptor and features: VDBC 0.1, the pinned SDK, cancel and a vendor timeout, no native score", () -> {
			var d = driver.descriptor();
			require(d.vendor().equals("duckdb") && d.driverVersion().equals("0.1.0") && d.vdbcVersion().equals("0.1")
					&& d.vecdslRange().equals(">=1.0,<2.0") && d.conformance() == Driver.Conformance.EXECUTE, "descriptor " + d);
			require(d.sdk().packageName().equals("org.duckdb:duckdb_jdbc") && "2.0.0.1".equals(d.sdk().installed())
					&& d.sdk().supported().equals("[2.0.0.1]"), "sdk " + d.sdk());
			Capabilities.DriverFeatures f = driver.features();
			require(f.cancel() && f.timeout() == Capabilities.TimeoutEnforcement.VENDOR && !f.nativeScore() && !f.streaming()
					&& f.transactions() == Capabilities.Transactions.NONE && f.async() == Capabilities.AsyncStyle.NONE
					&& !f.windowedTotals() && f.sessionSettings().equals(DuckdbDriver.SESSION_SETTINGS), "features " + f);
			require(registry.drivers().stream().anyMatch(x -> x.vendor().equals("duckdb")), "ServiceLoader finds the driver");
		});
		check("the shipped runtime is the generator's (package line aside) and the range is the generated pom's pin", () -> {
			String template = Files.readString(root.resolve(
					"org.ftn.vecDSL/src/org/ftn/vecDSL/generator/duckdb/java/DuckdbRuntime.java.template"), StandardCharsets.UTF_8);
			String shipped;
			try (var in = DuckdbDriver.class.getClassLoader().getResourceAsStream("META-INF/vecdsl/runtime/DuckdbRuntime.java")) {
				require(in != null, "the jar carries META-INF/vecdsl/runtime/DuckdbRuntime.java");
				shipped = new String(in.readAllBytes(), StandardCharsets.UTF_8);
			}
			require(shipped.equals(template.replace("{{java.package}}", "org.ftn.vecdsl.vdbc.driver.duckdb.runtime")),
					"the shipped runtime differs from the rendered template");
			String properties = Files.readString(root.resolve("org.ftn.vecDSL/src/org/ftn/vecDSL/generator/duckdb/duckdb.properties"));
			Matcher pin = Pattern.compile("(?m)^sdk\\.java\\.version=(\\S+)").matcher(properties);
			require(pin.find() && DuckdbDriver.SUPPORTED.equals("[" + pin.group(1) + "]"), "pin " + DuckdbDriver.SUPPORTED);
			require(Versions.inRange("2.0.0.1", "[2.0.0.1]") && !Versions.inRange("2.0.0.0", "[2.0.0.1]")
					&& !Versions.inRange("1.4.1.0", "[2.0.0.1]") && Versions.inRange("2.0.5", "[2.0.0,2.1)")
					&& !Versions.inRange("2.1.0", "[2.0.0,2.1)"), "version ranges");
		});
		check("open: options, VN000 for an unknown one or a non-DuckDB URL, read-only, close closes the connection", () -> {
			Path folder = Files.createTempDirectory("vdbc-duckdb-test-");
			String url = "vecdsl:duckdb:" + folder.resolve("t.duckdb").toString().replace('\\', '/');
			raises("VN000", () -> registry.connect(url, Map.of("unknownOption", 1), System::getenv));
			raises("VN002", () -> registry.connect(url, Map.of("password", "x"), System::getenv));
			java.sql.Connection client;
			try (Connection c = registry.connect(url)) {
				require(c.toString().contains("EXECUTE"), "level Execute " + c);
				c.execute("script t\nmake: create collection items { primary id field id type int vector-field v type "
						+ "float_vector dim 2 metric cosine } if-not-exists\n", Map.of());
				client = c.unwrap(java.sql.Connection.class);
				require(c.isValid(1000), "valid");
			}
			require(client.isClosed(), "close() closes the owned JDBC connection");
			try (Connection ro = registry.connect(url, Map.of("readOnly", true), System::getenv)) {
				VdbcException e = raises("VE000", () -> ro.execute("script t\nmake: create collection more { primary id "
						+ "field id type int vector-field v type float_vector dim 2 metric cosine } if-not-exists\n", Map.of()));
				require(String.valueOf(e.getMessage()).contains("read-only"), "read-only: " + e.getMessage());
			}
		});
		check("wrap: the session settings it reports, unwrap is the client, close() leaves it open; VN004, VN000", () -> {
			java.sql.Connection app = application();
			try (Connection c = registry.wrap(app, "duckdb", Map.of(), System::getenv)) {
				require(c.unwrap(java.sql.Connection.class) == app, "unwrap is the application's connection");
				c.execute("script t\nnames: list collections\n", Map.of());
			}
			require(!app.isClosed(), "the wrapped connection stays open");
			try (java.sql.Statement s = app.createStatement(); var r = s.executeQuery(
					"SELECT current_setting('hnsw_prefilter'), current_setting('hnsw_enable_experimental_persistence')")) {
				r.next();
				require(r.getBoolean(1) && r.getBoolean(2), "the two HNSW settings are on");
			}
			var session = (DuckdbDriver.DuckdbSession) driver.wrap(app, Map.of());
			require(session.settings().equals(List.of("hnsw_enable_experimental_persistence", "hnsw_prefilter")),
					"a second wrap loads nothing more: " + session.settings());
			driver.close(session);
			java.sql.Connection fresh = application();
			var first = (DuckdbDriver.DuckdbSession) driver.wrap(fresh, Map.of());
			require(first.settings().equals(DuckdbDriver.SESSION_SETTINGS), "a fresh connection: " + first.settings());
			driver.close(first);
			fresh.setAutoCommit(false);
			raises("VN000", () -> registry.wrap(fresh, "duckdb", Map.of(), System::getenv));
			raises("VN004", () -> registry.wrap(new Object(), "duckdb", Map.of(), System::getenv));
			raises("VN000", () -> registry.wrap(app, "duckdb", Map.of("readOnly", true), System::getenv));
			fresh.close();
			app.close();
		});
		check("translate keeps DuckDB's message, type and exception; VE003, VE002, VE000, VN001", () -> {
			java.sql.Connection c = application();
			SQLException missing = sqlError(c, "SELECT * FROM nope");
			VendorFailure f = driver.translate(new IllegalStateException(missing.getMessage(), missing));
			require(f.code().equals("VE003") && f.vendorCode().equals("CatalogException")
					&& f.vendorMessage().equals(missing.getMessage()) && !f.transientFailure(), "missing " + f);
			sqlError(c, "CREATE TABLE t(i INT PRIMARY KEY)");
			SQLException dup = sqlError(c, "INSERT INTO t VALUES (1), (1)");
			f = driver.translate(new IllegalStateException(dup.getMessage(), dup));
			require(f.code().equals("VE002") && f.vendorCode().equals("ConstraintException"), "duplicate " + f);
			SQLException syntax = sqlError(c, "SELEC 1");
			require(driver.translate(syntax).code().equals("VE000") && driver.translate(syntax).vendorCode().equals("ParserException"),
					"syntax " + driver.translate(syntax));
			c.close();
			SQLException closed = sqlError(c, "SELECT 1");
			require(driver.translate(closed).code().equals("VN001") && driver.translate(closed).transientFailure(),
					"closed " + driver.translate(closed) + " " + closed.getMessage());
		});
		check("hits: the key and score out of each row; groups, windows, batches; vectors when asked", () -> {
			Map<String, StatementPlan.CollectionInfo> collections = Map.of("products", new StatementPlan.CollectionInfo(
					"products", "sku", "int", Map.of("embedding", Map.of("dimension", 2, "metric", "cosine"))));
			Map<String, Object> node = new LinkedHashMap<>();
			node.put("$type", "VectorSearch");
			node.put("collection", "products");
			node.put("$norm", Map.of("score", Map.of("form", "similarity")));
			node.put("withVectors", true);
			List<Object> rows = new ArrayList<>();
			rows.add(new LinkedHashMap<>(Map.of("id", 7L, "score", 0.5, "title", "a", "embedding", List.of(1.0, 0.0))));
			RawResult raw = Raw.adapt(StatementResult.Kind.ROWS, node, collections, rows, false);
			RawResult.CandidateHit h = ((RawResult.Hits) raw).hits().get(0);
			require(h.key().equals(7L) && h.score() == 0.5 && h.fields().equals(Map.of("title", "a"))
					&& h.vectors().get("embedding")[0] == 1.0f, "hit " + h);
			RawResult grouped = Raw.adapt(StatementResult.Kind.ROWS, node, collections, List.of(Map.of("group", "g",
					"hits", List.of(Map.of("id", 1L, "score", 0.1)))), false);
			require(grouped instanceof RawResult.Groups g && g.groups().get(0).getKey().equals("g"), "groups " + grouped);
			RawResult record = Raw.adapt(StatementResult.Kind.ROWS, Map.of("$type", "Scroll", "collection", "products"), collections,
					List.of(Map.of("sku", 2L, "score", 3L)), false);
			RawResult.CandidateHit scrolled = ((RawResult.Hits) record).hits().get(0);
			require(scrolled.key().equals(2L) && scrolled.score() == null && scrolled.fields().equals(Map.of("score", 3L)), "record " + scrolled);
			RawResult windowed = Raw.adapt(StatementResult.Kind.ROWS, node, collections, Map.of("hits", List.of(),
					"total", 3L), false);
			require(windowed instanceof RawResult.Windowed w && w.total() == 3L, "window " + windowed);
			require(Raw.adapt(StatementResult.Kind.COUNT, Map.of("$type", "Insert"), collections, Map.of("insert_count", 4L), false)
					instanceof RawResult.Counts counts && counts.counts().get("insert_count") == 4L, "counts");
			require(Raw.adapt(StatementResult.Kind.DONE, Map.of("$type", "Create"), collections, null, false)
					instanceof RawResult.Nothing, "nothing");
			Map<String, Object> batch = Map.of("$type", "Transaction", "methods", List.of(Map.of("$type", "Insert"),
					Map.of("$type", "Count")));
			RawResult b = Raw.adapt(StatementResult.Kind.BATCH, batch, collections, List.of(Map.of("insert_count", 1L), 3L), false);
			require(b instanceof RawResult.Batch items && items.items().get(0) instanceof RawResult.Counts
					&& items.items().get(1) instanceof RawResult.Value, "batch " + b);
		});
		check("duckdb_demo through the core: the generated module's statements, the values of run-java.txt", () -> {
			try (Connection c = registry.connect("vecdsl:duckdb::memory:")) {
				PreparedStatement p = c.prepare(sample("duckdb_demo"));
				for (Diagnostic d : p.diagnostics()) {
					require(!"VI000".equals(d.code()), "prepare: " + d.message());
				}
				ExecutionResult r = p.execute();
				require(r.get("seed").counts().get("insert_count") == 4L, "seed");
				List<Object> keys = new ArrayList<>();
				List<Double> scores = new ArrayList<>();
				for (Hit h : r.get("similar").rows()) {
					keys.add(h.key());
					scores.add(h.score());
				}
				require(keys.equals(List.of(1L, 2L, 4L)) && scores.equals(List.of(1.0, 0.977841, 0.754831)), "similar " + keys
						+ " " + scores);
				require(Long.valueOf(2).equals(r.get("cheapBooks").value()) && Long.valueOf(3).equals(r.get("remaining").value()),
						"values");
				require(r.get("connectLocal").kind() == StatementResult.Kind.SKIPPED, "the connection statement is skipped");
			}
		});
		check("two prepared programs share the connection's database (one JDBC connection per VDBC connection)", () -> {
			try (Connection c = registry.connect("vecdsl:duckdb::memory:")) {
				c.execute("script a\nmake: create collection items { primary id field id type int vector-field v type "
						+ "float_vector dim 2 metric cosine } if-not-exists\nfill: insert into items values [ { id: 1, v: [1.0, 0.0] } ]\n",
						Map.of());
				ExecutionResult r = c.execute("script b\nmake: create collection items { primary id field id type int "
						+ "vector-field v type float_vector dim 2 metric cosine } if-not-exists\nhow: count in items\n", Map.of());
				require(Long.valueOf(1).equals(r.get("how").value()), "the second program sees the first's row: " + r.get("how").value());
			}
		});
		Path big = Files.createTempDirectory("vdbc-duckdb-slow-").resolve("big.jsonl");
		Files.writeString(big, slowRows(100000), StandardCharsets.UTF_8);
		String slow = "script tckSlow\n\ndropItems: drop items if-exists\n\ncreateItems: create collection items {\n"
				+ "    primary id\n    field id type int\n    field title type varchar\n"
				+ "    vector-field embedding type float_vector dim 4 metric cosine\n} if-not-exists\n\n"
				+ "bulkLoad: bulk-import into items from \"file://" + big.toString().replace('\\', '/') + "\"\n\ntotal: count in items\n";
		check("timeout through the SDK, five times: VT000 (transient) on a bulk import, rolled back, the connection goes on",
				() -> {
			try (Connection c = registry.connect("vecdsl:duckdb::memory:")) {
				PreparedStatement p = c.prepare(slow);
				p.execute("dropItems");
				p.execute("createItems");
				for (int i = 0; i < 5; i++) {
					p.setTimeout(100 + 37 * i);
					long started = System.nanoTime();
					VdbcException e = raises("VT000", () -> p.execute("bulkLoad"));
					long elapsed = (System.nanoTime() - started) / 1_000_000;
					require(e.isTransient() && elapsed < 5000, "transient, stopped after " + elapsed + " ms");
					p.setTimeout(0);
					// no aborted transaction left behind: the next statement runs
					require(Long.valueOf(0).equals(p.execute("total").value()), "the import was rolled back");
				}
			}
		});
		check("cancel() through the SDK: a running import is VT002 with DuckDB's interrupt error as its cause", () -> {
			try (Connection c = registry.connect("vecdsl:duckdb::memory:")) {
				PreparedStatement p = c.prepare(slow);
				p.execute("dropItems");
				p.execute("createItems");
				Thread timer = new Thread(() -> {
					try {
						Thread.sleep(200);
						p.cancel();
					} catch (InterruptedException e) {
						Thread.currentThread().interrupt();
					}
				});
				timer.start();
				VdbcException e = raises("VT002", () -> p.execute("bulkLoad"));
				timer.join();
				SQLException vendor = Adopt.sqlCause(e);
				require(e.isTransient() && vendor != null && String.valueOf(vendor.getMessage()).contains("INTERRUPT"),
						"cause " + e.getCause());
				require(Long.valueOf(0).equals(p.execute("total").value()), "nothing imported, the connection usable");
			}
		});
		if (Class.forName("org.ftn.vecdsl.vdbc.core.CoreRegistry").getClassLoader().getResource(
				"org/ftn/vecdsl/vdbc/core/RuntimeIdentity.class") == null) {
			skip("on-conflict ignore: count() in the runtime's order", "the core does not provide it");
			skip("runtime identity (D22)", "the core has no RuntimeIdentity yet");
		} else {
			check("on-conflict ignore: count() is insert_count 0, skipped 1, in the runtime's order", () -> {
				try (Connection c = registry.connect("vecdsl:duckdb::memory:")) {
					PreparedStatement p = c.prepare(sample("duckdb_full"));
					StatementResult reseed = null;
					for (var s : p.statements()) {
						StatementResult r = p.execute(s.index());
						if ("reseed".equals(s.label())) {
							reseed = r;
							break;
						}
					}
					require(reseed != null && reseed.count() == 0 && reseed.counts().get("skipped") == 1L
							&& List.copyOf(reseed.counts().keySet()).equals(List.of("insert_count", "skipped")),
							"reseed " + (reseed == null ? null : reseed.counts()));
				}
			});
			check("runtime identity (D22): the shipped copy passes; a driver whose copy differs gets VI000", () -> {
				try (Connection c = registry.connect("vecdsl:duckdb::memory:")) {
					PreparedStatement p = c.prepare(sample("duckdb_demo"));
					require(p.diagnostics().stream().noneMatch(d -> "vecdsl.core.runtime".equals(d.detail())),
							"no runtime warning for the toolchain's own runtime");
				}
				// the same driver behind a class loader whose shipped runtime has one more line
				Path changed = Files.createTempFile("DuckdbRuntime", ".java");
				try (var in = DuckdbDriver.class.getClassLoader().getResourceAsStream("META-INF/vecdsl/runtime/DuckdbRuntime.java")) {
					Files.write(changed, (new String(in.readAllBytes(), StandardCharsets.UTF_8) + "// another build\n")
							.getBytes(StandardCharsets.UTF_8));
				}
				ClassLoader other = new ClassLoader(DuckdbDriver.class.getClassLoader()) {
					@Override
					public java.net.URL getResource(String name) {
						if (name.equals("META-INF/vecdsl/runtime/DuckdbRuntime.java")) {
							try {
								return changed.toUri().toURL();
							} catch (java.net.MalformedURLException e) {
								throw new IllegalStateException(e);
							}
						}
						return super.getResource(name);
					}
				};
				DuckdbDriver real = new DuckdbDriver();
				org.ftn.vecdsl.vdbc.spi.VendorDriver stale = (org.ftn.vecdsl.vdbc.spi.VendorDriver) java.lang.reflect.Proxy
						.newProxyInstance(other, new Class<?>[] {org.ftn.vecdsl.vdbc.spi.VendorDriver.class}, (proxy, method, a) -> {
							try {
								return method.invoke(real, a);
							} catch (java.lang.reflect.InvocationTargetException e) {
								throw e.getCause();
							}
						});
				org.ftn.vecdsl.vdbc.core.CoreRegistry.register(stale);
				try (Connection c = registry.connect("vecdsl:duckdb::memory:")) {
					PreparedStatement p = c.prepare(sample("duckdb_demo") + "\n");
					require(p.diagnostics().stream().anyMatch(d -> "VI000".equals(d.code()) && "vecdsl.core.runtime".equals(d.detail())),
							"a VI000 vecdsl.core.runtime warning at prepare: " + p.diagnostics());
					raises("VI000", () -> p.execute("seed"));
				} finally {
					org.ftn.vecdsl.vdbc.core.CoreRegistry.unregister(stale);
				}
			});
		}
		System.out.println("unit tests (java driver duckdb): " + passed + " passed, " + failed + " failed, " + skipped
				+ " skipped");
	}

	static SQLException sqlError(java.sql.Connection c, String sql) {
		try (java.sql.Statement s = c.createStatement()) {
			s.execute(sql);
			return null;
		} catch (SQLException e) {
			return e;
		}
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
		DuckdbDriverTests tests = new DuckdbDriverTests();
		tests.run();
		System.exit(tests.failed == 0 ? 0 : 1);
	}
}
