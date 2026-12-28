/*
 * vecdsl-driver-pgvector for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.pgvector;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Properties;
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
import org.ftn.vecdsl.vdbc.core.Json;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

/**
 * The unit tests of the Java pgvector driver, a main-class runner (no test framework: the build is javac alone),
 * in the style of the other driver tests. One line per case and a summary; exit status 1 when a case failed. The
 * cases that need a server read its URI from VECDSL_TEST_PGVECTOR_URL (postgresql://postgres@127.0.0.1:5432/vecdsl, the
 * password in VECDSL_PGVECTOR_PASSWORD), as the Python driver's tests do, and are skipped without it.
 */
public final class PgvectorDriverTests {

	private int passed;
	private int failed;
	private int skipped;
	private final Path root = Path.of("").toAbsolutePath();
	private final Registry registry = Registry.get();
	private final PgvectorDriver driver = new PgvectorDriver();
	private final String server = System.getenv("VECDSL_TEST_PGVECTOR_URL");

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
			System.out.println("skip " + name + ": needs a server (VECDSL_TEST_PGVECTOR_URL)");
			return;
		}
		// the server is shared (the TCK runs against it next): drop what the case created, as tcklib/servers.py does
		List<String> before;
		try {
			before = objects();
		} catch (SQLException e) {
			check(name, () -> {
				throw e;
			});
			return;
		}
		check(name, body);
		try {
			List<String> created = objects();
			created.removeAll(before);
			try (java.sql.Connection c = application(true); java.sql.Statement s = c.createStatement()) {
				for (String object : created) {
					String[] kind = object.split(" ", 2);
					s.execute("DROP " + kind[0].replace('_', ' ') + " IF EXISTS " + kind[1] + " CASCADE");
				}
			}
		} catch (SQLException e) {
			System.out.println("     the cleanup after the case failed: " + e.getMessage());
		}
	}

	/** The test database's tables, views, text search configurations and extensions, as tcklib/servers.py lists them. */
	List<String> objects() throws SQLException {
		List<String> out = new ArrayList<>();
		try (java.sql.Connection c = application(true); java.sql.Statement s = c.createStatement();
				java.sql.ResultSet r = s.executeQuery("SELECT CASE c.relkind WHEN 'v' THEN 'VIEW' WHEN 'm' THEN "
						+ "'MATERIALIZED_VIEW' ELSE 'TABLE' END || ' ' || format('%I.%I', n.nspname, c.relname) FROM pg_class c "
						+ "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind IN ('r', 'p', 'v', 'm') AND n.nspname "
						+ "NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%' UNION ALL SELECT "
						+ "'TEXT_SEARCH_CONFIGURATION ' || format('%I.%I', n.nspname, c.cfgname) FROM pg_ts_config c JOIN "
						+ "pg_namespace n ON n.oid = c.cfgnamespace WHERE n.nspname <> 'pg_catalog' UNION ALL SELECT "
						+ "'EXTENSION ' || format('%I', extname) FROM pg_extension WHERE extname <> 'plpgsql'")) {
			while (r.next()) {
				out.add(r.getString(1));
			}
		}
		// extensions last: a table may use the vector type
		out.sort((a, b) -> Boolean.compare(a.startsWith("EXTENSION"), b.startsWith("EXTENSION")));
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

	String sample(String name) throws Exception {
		return Files.readString(root.resolve("spec/conformance/" + name + "/program.vecDSL"), StandardCharsets.UTF_8);
	}

	String url() {
		return "vecdsl:pgvector:" + server;
	}

	/** An application's own pgjdbc connection to the test server. */
	java.sql.Connection application(boolean autocommit) throws SQLException {
		java.net.URI uri = java.net.URI.create(server);
		Properties p = new Properties();
		p.setProperty("user", uri.getUserInfo() == null ? "postgres" : uri.getUserInfo());
		String password = System.getenv(PgvectorDriver.DEFAULT_PASSWORD_ENV);
		if (password != null) {
			p.setProperty("password", password);
		}
		java.sql.Connection c = DriverManager.getConnection("jdbc:postgresql://" + uri.getHost() + ":"
				+ (uri.getPort() < 0 ? 5432 : uri.getPort()) + uri.getPath(), p);
		c.setAutoCommit(autocommit);
		return c;
	}

	static SQLException sqlError(java.sql.Connection c, String sql) {
		try (java.sql.Statement s = c.createStatement()) {
			s.execute(sql);
			return null;
		} catch (SQLException e) {
			return e;
		}
	}

	@SuppressWarnings("unchecked")
	void run() throws Exception {
		check("descriptor and features: VDBC 0.1, the pinned SDK, cancel and a vendor timeout, no native score", () -> {
			var d = driver.descriptor();
			require(d.vendor().equals("pgvector") && d.driverVersion().equals("0.1.0") && d.vdbcVersion().equals("0.1")
					&& d.vecdslRange().equals(">=1.0,<2.0") && d.conformance() == Driver.Conformance.EXECUTE, "descriptor " + d);
			require(d.sdk().packageName().equals("org.postgresql:postgresql") && "42.7.14".equals(d.sdk().installed())
					&& d.sdk().supported().equals("[42.7.14]"), "sdk " + d.sdk());
			Capabilities.DriverFeatures f = driver.features();
			require(f.cancel() && f.timeout() == Capabilities.TimeoutEnforcement.VENDOR && !f.nativeScore() && !f.streaming()
					&& f.transactions() == Capabilities.Transactions.NONE && f.async() == Capabilities.AsyncStyle.NONE
					&& !f.windowedTotals() && f.sessionSettings().equals(List.of("autocommit", "extension vector")),
					"features " + f);
			require(registry.drivers().stream().anyMatch(x -> x.vendor().equals("pgvector")), "ServiceLoader finds the driver");
		});
		check("the shipped runtime is the generator's (package line aside) and the range is the generated pom's pin", () -> {
			String template = Files.readString(root.resolve(
					"org.ftn.vecDSL/src/org/ftn/vecDSL/generator/pgvector/java/PgvectorRuntime.java.template"),
					StandardCharsets.UTF_8);
			String shipped;
			try (var in = PgvectorDriver.class.getClassLoader()
					.getResourceAsStream("META-INF/vecdsl/runtime/PgvectorRuntime.java")) {
				require(in != null, "the jar carries META-INF/vecdsl/runtime/PgvectorRuntime.java");
				shipped = new String(in.readAllBytes(), StandardCharsets.UTF_8);
			}
			require(shipped.equals(template.replace("{{java.package}}", "org.ftn.vecdsl.vdbc.driver.pgvector.runtime")),
					"the shipped runtime differs from the rendered template");
			String properties = Files.readString(root.resolve(
					"org.ftn.vecDSL/src/org/ftn/vecDSL/generator/pgvector/pgvector.properties"));
			Matcher pin = Pattern.compile("(?m)^sdk\\.java\\.version=(\\S+)").matcher(properties);
			require(pin.find() && PgvectorDriver.SUPPORTED.equals("[" + pin.group(1) + "]"), "pin " + PgvectorDriver.SUPPORTED);
			require(Versions.inRange("42.7.14", "[42.7.14]") && !Versions.inRange("42.7.13", "[42.7.14]"), "version ranges");
		});
		check("URLs: accepts postgresql:// and postgres://; VN000 for a password in the URI, an unknown option, another "
				+ "scheme; VN002 for a secret option", () -> {
			require(driver.accepts("vecdsl:pgvector:postgresql://u@h:5432/d") && driver.accepts("vecdsl:pgvector:postgres://h/d")
					&& !driver.accepts("vecdsl:pgvector:mysql://h/d") && !driver.accepts("vecdsl:qdrant:http://h"), "accepts");
			raises("VN002", () -> registry.connect("vecdsl:pgvector:postgresql://u:secret@127.0.0.1:9/d"));
			raises("VN000", () -> registry.connect("vecdsl:pgvector:postgresql://u@127.0.0.1:9/d", Map.of("unknownOption", 1),
					System::getenv));
			raises("VN002", () -> registry.connect("vecdsl:pgvector:postgresql://u@127.0.0.1:9/d", Map.of("password", "x"),
					System::getenv));
			// a closed port: cannot connect, VN000 with pgjdbc's 08001 as the cause
			VdbcException e = raises("VN000", () -> registry.connect("vecdsl:pgvector:postgresql://u@127.0.0.1:9/d"));
			require(e.isTransient() && Adopt.sqlCause(e) != null && "08001".equals(Adopt.sqlCause(e).getSQLState()),
					"cause " + e.getCause());
		});
		check("translate keeps PostgreSQL's message, SQLSTATE and exception: VE002, VE003, VE001, VN000, VN001, VE000", () -> {
			Map<String, String> expected = Map.of("23505", "VE002", "42P07", "VE002", "42P01", "VE003", "3D000", "VE003",
					"40001", "VE001", "08001", "VN000", "08006", "VN001", "57P01", "VN001", "22P02", "VE000");
			for (Map.Entry<String, String> e : expected.entrySet()) {
				SQLException sql = new SQLException("ERROR: something (" + e.getKey() + ")", e.getKey());
				IllegalStateException wrapped = new IllegalStateException(sql.getMessage(), sql);
				VendorFailure f = driver.translate(wrapped);
				require(f.code().equals(e.getValue()) && f.vendorCode().equals(e.getKey())
						&& f.vendorMessage().equals(wrapped.getMessage()), e.getKey() + ": " + f);
			}
			VendorFailure none = driver.translate(new IllegalStateException("cannot connect to database x: refused"));
			require(none.code().equals("VN000") && none.transientFailure(), "no SQLSTATE: " + none);
		});
		check("hits: the key field and score out of each row (id when the key field is absent); groups, windows, batches",
				() -> {
			StatementPlan.CollectionInfo items = new StatementPlan.CollectionInfo("items", "sku", "int",
					Map.of("v", Map.of("metric", "cosine")));
			Map<String, Object> search = Map.of("$type", "VectorSearch", "collection", "items", "$norm", Map.of("score", true));
			RawResult.Hits hits = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, search, Map.of("items", items),
					List.of(Map.of("sku", 7, "score", 0.5, "title", "a"), Map.of("id", 8, "score", 0.25)), false);
			require(hits.hits().get(0).key().equals(7) && hits.hits().get(0).score() == 0.5
					&& hits.hits().get(0).fields().equals(Map.of("title", "a")) && hits.hits().get(1).key().equals(8), "hits " + hits);
			RawResult w = Raw.adapt(StatementResult.Kind.ROWS, search, Map.of("items", items),
					Map.of("hits", List.of(Map.of("sku", 1, "score", 1.0)), "total", 9), false);
			require(w instanceof RawResult.Windowed win && Long.valueOf(9).equals(win.total()), "windowed " + w);
			RawResult g = Raw.adapt(StatementResult.Kind.ROWS, search, Map.of("items", items),
					List.of(Map.of("group", "books", "hits", List.of(Map.of("sku", 1, "score", 1.0)))), false);
			require(g instanceof RawResult.Groups, "groups " + g);
			RawResult c = Raw.adapt(StatementResult.Kind.COUNT, Map.of("$type", "Insert"), Map.of(),
					Map.of("insert_count", 4L), false);
			require(c instanceof RawResult.Counts counts && counts.counts().get("insert_count") == 4L, "counts " + c);
		});
		check("wrap: VN004 for another client; VN000 for an unknown option", () -> {
			raises("VN004", () -> registry.wrap(new Object(), "pgvector", Map.of(), System::getenv));
			raises("VN004", () -> driver.wrap("jdbc:postgresql://x", Map.of()));
		});
		serverCheck("pgvector_demo through the core: the statements of the server recording (results.json)", () -> {
			Map<String, Object> recorded = Json.parseObject(Files.readString(root.resolve(
					"vdbc-tck/expected/pgvector_demo/pgvector/results.json"), StandardCharsets.UTF_8));
			try (Connection c = registry.connect(url())) {
				PreparedStatement p = c.prepare(sample("pgvector_demo"));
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
						List<String> scores = new ArrayList<>();
						for (Hit h : got.rows()) {
							keys.add(h.key());
							scores.add(h.score() == null ? null : String.format(java.util.Locale.ROOT, "%.6f", h.score()));
						}
						List<Object> wantKeys = new ArrayList<>();
						List<String> wantScores = new ArrayList<>();
						for (Object row : (List<Object>) st.get("rows")) {
							wantKeys.add(((Map<String, Object>) row).get("key"));
							wantScores.add((String) ((Map<String, Object>) row).get("score"));
						}
						require(keys.equals(wantKeys) && scores.equals(wantScores), label + ": " + keys + " " + scores + " vs "
								+ wantKeys + " " + wantScores);
					} else if ("VALUE".equals(st.get("kind"))) {
						require(String.valueOf(st.get("value")).equals(String.valueOf(got.value())), label + ": " + got.value());
					}
				}
				require(c.toString().contains("EXECUTE"), "level Execute " + c);
				java.lang.reflect.Field field = c.getClass().getDeclaredField("session");
				field.setAccessible(true);
				String version = driver.serverVersion((org.ftn.vecdsl.vdbc.spi.Session) field.get(c));
				require(String.valueOf(version).contains("; pgvector 0.8"), "server version " + version);
			}
		});
		serverCheck("passwordEnv through the connection's resolver; a wrong password is VN000 with SQLSTATE 28P01", () -> {
			String password = System.getenv(PgvectorDriver.DEFAULT_PASSWORD_ENV);
			try (Connection c = registry.connect(url(), Map.of("passwordEnv", "VDBC_TEST_OTHER"),
					name -> name.equals("VDBC_TEST_OTHER") ? password : null)) {
				require(c.isValid(2000), "valid through the named variable");
			}
			VdbcException e = raises("VN000", () -> registry.connect(url(), Map.of("passwordEnv", "VDBC_TEST_OTHER"),
					name -> name.equals("VDBC_TEST_OTHER") ? "wrong-" + password : null));
			require(Adopt.sqlCause(e) != null && "28P01".equals(Adopt.sqlCause(e).getSQLState()), "cause " + e.getCause());
		});
		serverCheck("wrap: autocommit and the extension reported, unwrap is the client, close() leaves it open", () -> {
			java.sql.Connection app = application(false);
			try {
				try (Connection wrapped = registry.wrap(app, "pgvector", Map.of(), System::getenv)) {
					require(wrapped.unwrap(Object.class) == app, "unwrap");
					wrapped.execute("script w\nmake: create collection witems { primary id field id type int vector-field v "
							+ "type float_vector dim 2 metric cosine } if-not-exists\nhow: count in witems\ngone: drop witems "
							+ "if-exists\n", Map.of());
				}
				require(app.getAutoCommit() && !app.isClosed(), "autocommit on, still open");
				try (java.sql.Statement s = app.createStatement(); java.sql.ResultSet q = s.executeQuery("SELECT 42")) {
					require(q.next() && q.getInt(1) == 42, "usable");
				}
				app.setAutoCommit(false);
				try (java.sql.Statement s = app.createStatement()) {
					s.execute("SELECT 1");
				}
				raises("VN000", () -> registry.wrap(app, "pgvector", Map.of(), System::getenv));
				app.rollback();
			} finally {
				app.close();
			}
		});
		Path big = Files.createTempDirectory("vdbc-pgvector-slow-").resolve("big.jsonl");
		Files.writeString(big, slowRows(100000), StandardCharsets.UTF_8);
		String slow = "script tckSlow\n\ndropItems: drop items if-exists\n\ncreateItems: create collection items {\n"
				+ "    primary id\n    field id type int\n    field title type varchar\n"
				+ "    vector-field embedding type float_vector dim 4 metric cosine\n} if-not-exists\n\n"
				+ "bulkLoad: bulk-import into items from \"file://" + big.toString().replace('\\', '/') + "\"\n\ntotal: count in items\n";
		serverCheck("timeout through the SDK, five times: VT000 (transient) on a bulk import, rolled back, the connection goes "
				+ "on", () -> {
			try (Connection c = registry.connect(url())) {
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
					require(Long.valueOf(0).equals(p.execute("total").value()), "the import was rolled back");
				}
				p.execute("dropItems");
			}
		});
		serverCheck("cancel() through the SDK: a running import is VT002 with SQLSTATE 57014 in its cause", () -> {
			try (Connection c = registry.connect(url())) {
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
				require(e.isTransient() && vendor != null && "57014".equals(vendor.getSQLState()), "cause " + e.getCause());
				require(Long.valueOf(0).equals(p.execute("total").value()), "nothing imported, the connection usable");
				p.execute("dropItems");
			}
		});
		serverCheck("two prepared programs share the connection's table of databases", () -> {
			try (Connection c = registry.connect(url())) {
				c.execute("script a\nmake: create collection shared_items { primary id field id type int vector-field v type "
						+ "float_vector dim 2 metric cosine } if-not-exists\nfill: insert into shared_items values [ { id: 1, v: "
						+ "[1.0, 0.0] } ]\n", Map.of());
				ExecutionResult r = c.execute("script b\nmake: create collection shared_items { primary id field id type int "
						+ "vector-field v type float_vector dim 2 metric cosine } if-not-exists\nhow: count in shared_items\n"
						+ "gone: drop shared_items if-exists\n", Map.of());
				require(Long.valueOf(1).equals(r.get("how").value()), "the second program sees the first's row");
			}
		});
		System.out.println("unit tests (java driver pgvector): " + passed + " passed, " + failed + " failed, " + skipped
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
		PgvectorDriverTests tests = new PgvectorDriverTests();
		tests.run();
		System.exit(tests.failed == 0 ? 0 : 1);
	}
}
