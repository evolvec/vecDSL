/*
 * vecdsl-driver-oracledb for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.oracledb;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.SQLException;
import java.util.ArrayList;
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
import org.ftn.vecdsl.vdbc.core.Json;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

/**
 * The unit tests of the Java Oracle driver, a main-class runner (no test framework: the build is javac alone), in
 * the style of the other Java drivers' tests. One line per case and a summary; exit status 1 when a case failed. The
 * offline cases open a FakeOracle connection through the driver's opener (the Java counterpart of the Python driver's
 * fake_oracle.py); the cases that need a server read its Easy Connect string from VECDSL_TEST_ORACLEDB_URL
 * (127.0.0.1:1521/FREEPDB1; the user from VECDSL_ORACLEDB_USER, default VECDSL, the password from
 * VECDSL_ORACLEDB_PASSWORD) and are skipped without it.
 */
public final class OracledbDriverTests {

	private int passed;
	private int failed;
	private int skipped;
	private final Path root = Path.of("").toAbsolutePath();
	private final Registry registry = Registry.get();
	private final OracledbDriver driver = new OracledbDriver();
	private final String server = System.getenv("VECDSL_TEST_ORACLEDB_URL");
	private static final String FAKE_URL = "vecdsl:oracledb:127.0.0.1:1521/FREEPDB1";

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

	private final FakeOracle.Driver fakeDriver = new FakeOracle.Driver();

	/**
	 * A case with a fake connection: the fake's entry answers the thin driver's URLs; every other JDBC driver that
	 * accepts them (the real ojdbc17) is deregistered for the case and registered again afterwards.
	 */
	private void fakeCheck(String name, FakeOracle fake, Body body) {
		List<java.sql.Driver> others = new ArrayList<>();
		try {
			for (java.sql.Driver d : java.util.Collections.list(java.sql.DriverManager.getDrivers())) {
				if (d != fakeDriver && d.acceptsURL("jdbc:oracle:thin:@//127.0.0.1:1521/FREEPDB1")) {
					others.add(d);
					java.sql.DriverManager.deregisterDriver(d);
				}
			}
			java.sql.DriverManager.registerDriver(fakeDriver);
		} catch (SQLException e) {
			check(name, () -> {
				throw e;
			});
			return;
		}
		fakeDriver.current = fake;
		try {
			check(name, body);
		} finally {
			fakeDriver.current = null;
			fakeDriver.refuse = null;
			try {
				java.sql.DriverManager.deregisterDriver(fakeDriver);
				for (java.sql.Driver d : others) {
					java.sql.DriverManager.registerDriver(d);
				}
			} catch (SQLException e) {
				System.out.println("     the JDBC drivers could not be restored: " + e.getMessage());
			}
		}
	}

	private void serverCheck(String name, Body body) {
		if (server == null || server.isEmpty()) {
			skipped++;
			System.out.println("skip " + name + ": needs a server (VECDSL_TEST_ORACLEDB_URL)");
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
			try (java.sql.Connection c = application(); java.sql.Statement s = c.createStatement()) {
				for (String object : created) {
					String[] kind = object.split(" ", 2);
					if (kind[0].equals("TABLE")) {
						s.execute("DROP TABLE \"" + kind[1] + "\" CASCADE CONSTRAINTS PURGE");
					} else {
						s.execute("BEGIN CTX_DDL.DROP_PREFERENCE('" + kind[1].replace("'", "''") + "'); END;");
					}
				}
			}
		} catch (SQLException e) {
			System.out.println("     the cleanup after the case failed: " + e.getMessage());
		}
	}

	/** The test user's own tables and Oracle Text preferences (USER_* views only, as tcklib/servers.py lists them). */
	List<String> objects() throws SQLException {
		List<String> out = new ArrayList<>();
		try (java.sql.Connection c = application(); java.sql.Statement s = c.createStatement()) {
			try (java.sql.ResultSet r = s.executeQuery("SELECT table_name FROM user_tables WHERE nested = 'NO' AND "
					+ "secondary = 'N' AND dropped = 'NO' AND iot_type IS NULL")) {
				while (r.next()) {
					if (!r.getString(1).startsWith("DR$") && !r.getString(1).startsWith("VECTOR$")) {
						out.add("TABLE " + r.getString(1));
					}
				}
			}
			try (java.sql.ResultSet r = s.executeQuery("SELECT pre_name FROM ctx_user_preferences")) {
				while (r.next()) {
					out.add("PREFERENCE " + r.getString(1));
				}
			} catch (SQLException e) {
				// Oracle Text views need CTXAPP: nothing to list
			}
		}
		return out;
	}

	String user() {
		String u = System.getenv(OracledbDriver.DEFAULT_USER_ENV);
		return u == null || u.isEmpty() ? OracledbDriver.DEFAULT_USER : u;
	}

	/** An application's own JDBC connection to the test server (the thin driver from the class path). */
	java.sql.Connection application() throws SQLException {
		return java.sql.DriverManager.getConnection("jdbc:oracle:thin:@//" + server, user(),
				System.getenv(OracledbDriver.DEFAULT_PASSWORD_ENV));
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
		return "vecdsl:oracledb:" + server;
	}

	static Map<String, String> env(String password) {
		return Map.of(OracledbDriver.DEFAULT_PASSWORD_ENV, password);
	}

	static final String TINY = "script tiny\nmake: create collection items { primary id field id type int vector-field v "
			+ "type float_vector dim 2 metric cosine } if-not-exists\nhow: count in items\n";

	static final String LONG_TEXT = "script longText\nparam body : text\nmake: create collection items { primary id field id type int "
			+ "field body type varchar max-length 9000 vector-field v type float_vector dim 2 metric cosine } if-not-exists\n"
			+ "edit: update items set { body: $body } ids [1]\n";

	@SuppressWarnings("unchecked")
	void run() throws Exception {
		check("descriptor and features: VDBC 0.1, the pinned ojdbc17, cancel and a vendor timeout, autocommit reported",
				() -> {
			var d = driver.descriptor();
			require(d.vendor().equals("oracledb") && d.driverVersion().equals("0.1.0") && d.vdbcVersion().equals("0.1")
					&& d.vecdslRange().equals(">=1.0,<2.0") && d.conformance() == Driver.Conformance.EXECUTE, "descriptor " + d);
			require(d.sdk().packageName().equals("com.oracle.database.jdbc:ojdbc17") && "23.26.4.0.0".equals(d.sdk().installed())
					&& d.sdk().supported().equals("[23.26.4.0.0]"), "sdk " + d.sdk());
			Capabilities.DriverFeatures f = driver.features();
			require(f.cancel() && f.timeout() == Capabilities.TimeoutEnforcement.VENDOR && !f.nativeScore() && !f.streaming()
					&& f.transactions() == Capabilities.Transactions.NONE && f.async() == Capabilities.AsyncStyle.NONE
					&& !f.windowedTotals() && f.sessionSettings().equals(List.of("autocommit")), "features " + f);
			require(registry.drivers().stream().anyMatch(x -> x.vendor().equals("oracledb")), "ServiceLoader finds the driver");
		});
		check("the words of a text query: prefixes, wildcards, and the words Oracle Text would misread", () -> {
			for (List<Object> row : List.<List<Object>>of(List.of("Vec sto", "all", true, "Vec% AND sto%"), List.of("vector and", "any", false, "vector ACCUM {and}"),
					List.of("graph_data", "all", false, "graph AND data"), List.of(" d?t*se ", "wildcard", false, "d_t%se"))) {
				String query = org.ftn.vecdsl.vdbc.driver.oracledb.runtime.OracledbRuntime.textQuery(null, Map.of("text", row.get(0), "mode", row.get(1), "prefix", row.get(2)));
				require(query.equals(row.get(3)), row + ": " + query);
			}
			for (List<Object> row : List.<List<Object>>of(List.of("or", "any", true, "reserved word"), List.of("near*", "wildcard", false, "reserved word"),
					List.of("a b*", "wildcard", false, "one word"), List.of("*", "wildcard", false, "one word"))) {
				try {
					org.ftn.vecdsl.vdbc.driver.oracledb.runtime.OracledbRuntime.textQuery(null, Map.of("text", row.get(0), "mode", row.get(1), "prefix", row.get(2)));
				} catch (IllegalArgumentException e) {
					require(e.getMessage().contains((String) row.get(3)), e.getMessage());
					continue;
				}
				throw new AssertionError("accepted " + row);
			}
		});
		check("the shipped runtime is the generator's (package line aside) and the range is the generated pom's pin", () -> {
			String template = Files.readString(root.resolve(
					"org.ftn.vecDSL/src/org/ftn/vecDSL/generator/oracledb/java/OracledbRuntime.java.template"),
					StandardCharsets.UTF_8);
			String properties = Files.readString(root.resolve(
					"org.ftn.vecDSL/src/org/ftn/vecDSL/generator/oracledb/oracledb.properties"), StandardCharsets.UTF_8);
			Map<String, String> values = new java.util.HashMap<>();
			Matcher line = Pattern.compile("(?m)^([\\w.]+)\\s*=\\s*(.*?)\\s*$").matcher(properties);
			while (line.find()) {
				values.put(line.group(1), line.group(2));
			}
			values.put("java.package", "org.ftn.vecdsl.vdbc.driver.oracledb.runtime");
			String rendered = Pattern.compile("\\{\\{([\\w.]+)\\}\\}").matcher(template)
					.replaceAll(m -> Matcher.quoteReplacement(values.get(m.group(1))));
			String shipped;
			try (var in = OracledbDriver.class.getClassLoader().getResourceAsStream("META-INF/vecdsl/runtime/OracledbRuntime.java")) {
				require(in != null, "the jar carries META-INF/vecdsl/runtime/OracledbRuntime.java");
				shipped = new String(in.readAllBytes(), StandardCharsets.UTF_8);
			}
			require(shipped.equals(rendered), "the shipped runtime differs from the rendered template");
			require(OracledbDriver.SUPPORTED.equals("[" + values.get("sdk.java.version") + "]")
					&& OracledbDriver.ARTIFACT.equals(values.get("sdk.java.package")), "pin " + OracledbDriver.SUPPORTED);
			require(Versions.inRange("23.26.4.0.0", "[23.26.4.0.0]") && !Versions.inRange("23.26.3.0.0", "[23.26.4.0.0]"),
					"version ranges");
		});
		check("URLs: an Easy Connect string; VN000 for user information, another form, an unknown option, no password; "
				+ "VN002 for a password in the URL or a secret option", () -> {
			require(driver.accepts(FAKE_URL) && driver.accepts("vecdsl:oracledb:db.example:1521/ORCLPDB1")
					&& !driver.accepts("vecdsl:oracledb:") && !driver.accepts("vecdsl:oracledb:http://h:1521/x")
					&& !driver.accepts("vecdsl:pgvector:postgresql://h/d"), "accepts");
			raises("VN000", () -> registry.connect("vecdsl:oracledb:VECDSL@127.0.0.1:1521/FREEPDB1", Map.of(),
					env("x")::get));
			raises("VN002", () -> registry.connect("vecdsl:oracledb:VECDSL/secret@127.0.0.1:1521/FREEPDB1", Map.of(),
					env("x")::get));
			raises("VN002", () -> registry.connect("vecdsl:oracledb:VECDSL:secret@127.0.0.1:1521/FREEPDB1", Map.of(),
					env("x")::get));
			raises("VN000", () -> registry.connect("vecdsl:oracledb:127.0.0.1/FREEPDB1", Map.of(), env("x")::get));
			raises("VN000", () -> registry.connect(FAKE_URL, Map.of("unknownOption", 1), env("x")::get));
			raises("VN000", () -> registry.connect(FAKE_URL, Map.of("timeoutSeconds", 0), env("x")::get));
			raises("VN002", () -> registry.connect(FAKE_URL, Map.of("password", "x"), env("x")::get));
			VdbcException none = raises("VN000", () -> registry.connect(FAKE_URL, Map.of(), name -> null));
			require(none.getMessage().contains("VECDSL_ORACLEDB_PASSWORD"), "names the variable: " + none.getMessage());
		});
		// The server cases run before every fake case: fakeCheck deregisters the real ojdbc17 driver, and its DriverAction
		// cancels ojdbc's process-wide timeout timer, which registering again does not restart, so a real connection
		// made after it fails with "Timer already cancelled" (oracle.net.nt.Clock, on Windows).
		serverCheck("oracledb_demo through the core: the statements of the server recording (results.json)", () -> {
			Map<String, Object> recorded = Json.parseObject(Files.readString(root.resolve(
					"vdbc-tck/expected/oracledb_demo/oracledb/results.json"), StandardCharsets.UTF_8));
			try (Connection c = registry.connect(url())) {
				PreparedStatement p = c.prepare(sample("oracledb_demo"));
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
				java.lang.reflect.Field field = c.getClass().getDeclaredField("session");
				field.setAccessible(true);
				String version = driver.serverVersion((org.ftn.vecdsl.vdbc.spi.Session) field.get(c));
				require(String.valueOf(version).startsWith("23."), "server version " + version);
			}
		});
		serverCheck("passwordEnv through the connection's resolver; a wrong password is VN000 with ORA-01017", () -> {
			String password = System.getenv(OracledbDriver.DEFAULT_PASSWORD_ENV);
			try (Connection c = registry.connect(url(), Map.of("passwordEnv", "VDBC_TEST_OTHER"),
					name -> name.equals("VDBC_TEST_OTHER") ? password : null)) {
				require(c.isValid(2000), "valid through the named variable");
			}
			VdbcException e = raises("VN000", () -> registry.connect(url(), Map.of("passwordEnv", "VDBC_TEST_OTHER"),
					name -> name.equals("VDBC_TEST_OTHER") ? "wrong-" + password : null));
			require(Adopt.sqlCause(e) != null && Adopt.sqlCause(e).getErrorCode() == 1017, "cause " + e.getCause());
		});
		Path big = Files.createTempDirectory("vdbc-oracledb-slow-").resolve("big.jsonl");
		Files.writeString(big, slowRows(100000), StandardCharsets.UTF_8);
		String slowText = "script tckSlow\n\ndropItems: drop items if-exists\n\ncreateItems: create collection items {\n"
				+ "    primary id\n    field id type int\n    field title type varchar\n"
				+ "    vector-field embedding type float_vector dim 4 metric cosine\n} if-not-exists\n\n"
				+ "bulkLoad: bulk-import into items from \"file://" + big.toString().replace('\\', '/') + "\"\n\ntotal: count in items\n";
		serverCheck("timeout on the server, three times: VT000 (transient) on a bulk import, rolled back, the connection "
				+ "goes on", () -> {
			try (Connection c = registry.connect(url())) {
				PreparedStatement p = c.prepare(slowText);
				p.execute("dropItems");
				p.execute("createItems");
				for (int i = 0; i < 3; i++) {
					p.setTimeout(300 + 97 * i);
					long started = System.nanoTime();
					VdbcException e = raises("VT000", () -> p.execute("bulkLoad"));
					long elapsed = (System.nanoTime() - started) / 1_000_000;
					require(e.isTransient() && elapsed < 10000, "transient, stopped after " + elapsed + " ms");
					p.setTimeout(0);
					require(Long.valueOf(0).equals(p.execute("total").value()), "the import was rolled back");
				}
				p.execute("dropItems");
			}
		});
		serverCheck("cancel() on the server: a running import is VT002 with ORA-01013 in its cause, nothing imported", () -> {
			try (Connection c = registry.connect(url())) {
				PreparedStatement p = c.prepare(slowText);
				p.execute("dropItems");
				p.execute("createItems");
				Thread timer = new Thread(() -> {
					try {
						Thread.sleep(400);
						p.cancel();
					} catch (InterruptedException e) {
						Thread.currentThread().interrupt();
					}
				});
				timer.start();
				VdbcException e = raises("VT002", () -> p.execute("bulkLoad"));
				timer.join();
				SQLException vendor = Adopt.sqlCause(e);
				require(e.isTransient() && vendor != null && vendor.getErrorCode() == 1013, "cause " + e.getCause());
				require(Long.valueOf(0).equals(p.execute("total").value()), "nothing imported, the connection usable");
				p.execute("dropItems");
			}
		});
		fakeCheck("connect errors through the thin driver: VN000 (no listener, wrong password) and VT001 (connect timeout), "
				+ "with ORA- code and cause; the connect timeout is passed as oracle.net.CONNECT_TIMEOUT", null, () -> {
			Map<Integer, String> expected = Map.of(12541, "VN000", 1017, "VN000", 12170, "VT001", 12514, "VN000");
			for (Map.Entry<Integer, String> e : expected.entrySet()) {
				fakeDriver.refuse = FakeOracle.ora(e.getKey(), "refused");
				VdbcException raised = raises(e.getValue(), () -> registry.connect(FAKE_URL, Map.of("timeoutSeconds", 4),
						env("x")::get));
				require(raised.isTransient() && raised.getMessage().contains(String.format("ORA-%05d", e.getKey()))
						&& Adopt.sqlCause(raised) != null, e.getKey() + ": " + raised.getMessage());
			}
			require("4000".equals(fakeDriver.last.getProperty("oracle.net.CONNECT_TIMEOUT"))
					&& "VECDSL".equals(fakeDriver.last.getProperty("user")), "login properties " + fakeDriver.last.keySet());
		});
		check("translate keeps Oracle's message, ORA- code and exception: VE002, VE003, VE001, VN000, VN001, VT000, VT001, "
				+ "VE000", () -> {
			Map<Integer, String> expected = new java.util.LinkedHashMap<>();
			expected.put(1, "VE002");
			expected.put(955, "VE002");
			expected.put(942, "VE003");
			expected.put(904, "VE003");
			expected.put(60, "VE001");
			expected.put(54, "VE001");
			expected.put(1017, "VN000");
			expected.put(12541, "VN000");
			expected.put(3113, "VN001");
			expected.put(17008, "VN001");
			expected.put(1013, "VT000");
			expected.put(12170, "VT001");
			expected.put(1722, "VE000");
			for (Map.Entry<Integer, String> e : expected.entrySet()) {
				SQLException sql = FakeOracle.ora(e.getKey(), "something");
				IllegalStateException wrapped = new IllegalStateException(sql.getMessage(), sql);
				VendorFailure f = driver.translate(wrapped);
				require(f.code().equals(e.getValue()) && f.vendorCode().equals(String.format("ORA-%05d", e.getKey()))
						&& f.vendorMessage().equals(wrapped.getMessage()), e.getKey() + ": " + f);
			}
			VendorFailure none = driver.translate(new IllegalStateException("no vendor error"));
			require(none.code().equals("VE000") && !none.transientFailure(), "no SQLException: " + none);
			VendorFailure byText = driver.translate(new SQLException("ORA-00942: table or view does not exist"));
			require(byText.code().equals("VE003") && byText.vendorCode().equals("ORA-00942"), "code from the text: " + byText);
		});
		check("hits: the key column, score and highlight out of each row (id when the key field is absent); windows, groups,"
				+ " counts", () -> {
			StatementPlan.CollectionInfo items = new StatementPlan.CollectionInfo("items", "sku", "int",
					Map.of("v", Map.of("metric", "cosine")));
			Map<String, Object> search = Map.of("$type", "KeywordSearch", "collection", "items", "$norm", Map.of("score", true),
					"highlighted", List.of("title"));
			RawResult.Hits hits = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, search, Map.of("items", items),
					List.of(Map.of("sku", 7, "score", 0.5, "title", "a", "highlight", Map.of("title", List.of("<b>a</b>"))),
							Map.of("id", 8, "score", 0.25)), false);
			require(hits.hits().get(0).key().equals(7) && hits.hits().get(0).score() == 0.5
					&& hits.hits().get(0).fields().equals(Map.of("title", "a")) && hits.hits().get(0).highlight() != null
					&& hits.hits().get(1).key().equals(8), "hits " + hits);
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
		FakeOracle counted = new FakeOracle("jdbc:oracle:thin:@//127.0.0.1:1521/FREEPDB1", "VECDSL");
		counted.answers.put("COUNT(*)", List.of("7"));
		fakeCheck("through the core on a fake connection: connect at once (auto-commit off), the generated SQL runs, one "
				+ "commit per call, isValid, server version, close", counted, () -> {
			try (Connection c = registry.connect(FAKE_URL, Map.of("user", "SCOTT", "timeoutSeconds", 5), env("tiger")::get)) {
				require(!counted.autoCommit, "auto-commit off at connect");
				ExecutionResult r = c.execute(TINY, Map.of());
				require(Long.valueOf(7).equals(r.get("how").value()), "how = " + r.get("how").value());
				require(counted.statements.stream().anyMatch(s -> s.contains("COUNT(*)")) && counted.commits >= 1,
						"the generated SQL ran and was committed: " + counted.statements);
				require(counted.queryTimeouts.contains(5), "the runtime's call timeout is timeoutSeconds: "
						+ counted.queryTimeouts);
				require(c.isValid(1000), "valid");
				java.lang.reflect.Field field = c.getClass().getDeclaredField("session");
				field.setAccessible(true);
				String version = driver.serverVersion((org.ftn.vecdsl.vdbc.spi.Session) field.get(c));
				require("23.26.3.0.0".equals(version), "server version " + version);
			}
			require(counted.closed, "close() closes the owned connection");
		});
		FakeOracle slow = new FakeOracle("jdbc:oracle:thin:@//127.0.0.1:1521/FREEPDB1", "VECDSL");
		slow.slow = "COUNT(*)";
		fakeCheck("timeout through the SDK, five times: a break (Statement.cancel, ORA-01013) at the deadline is VT000, "
				+ "rolled back, and the connection goes on", slow, () -> {
			try (Connection c = registry.connect(FAKE_URL, Map.of(), env("tiger")::get)) {
				PreparedStatement p = c.prepare(TINY);
				for (int i = 0; i < 5; i++) {
					int rollbacks = slow.rollbacks;
					int cancels = slow.cancels;
					p.setTimeout(100 + 37 * i);
					long started = System.nanoTime();
					VdbcException e = raises("VT000", () -> p.execute("how"));
					long elapsed = (System.nanoTime() - started) / 1_000_000;
					require(e.isTransient() && elapsed < 3000, "transient, stopped after " + elapsed + " ms");
					require(slow.cancels > cancels && slow.rollbacks > rollbacks, "a break and a rollback: " + slow.cancels
							+ " " + slow.rollbacks);
					SQLException vendor = Adopt.sqlCause(e);
					require(vendor != null && vendor.getErrorCode() == 1013, "ORA-01013 in the cause: " + e.getCause());
				}
				require(slow.queryTimeouts.stream().allMatch(t -> t >= 1 && t <= 2), "the backstop caps the runtime's "
						+ "call timeout at one second after the deadline: " + slow.queryTimeouts);
				p.setTimeout(0);
				slow.slow = null;
				slow.answers.put("COUNT(*)", List.of("0"));
				require(Long.valueOf(0).equals(p.execute("how").value()), "the connection goes on");
			}
		});
		FakeOracle cancelled = new FakeOracle("jdbc:oracle:thin:@//127.0.0.1:1521/FREEPDB1", "VECDSL");
		cancelled.slow = "COUNT(*)";
		fakeCheck("cancel() through the SDK: a running call is VT002 with ORA-01013 in its cause, rolled back", cancelled,
				() -> {
			try (Connection c = registry.connect(FAKE_URL, Map.of(), env("tiger")::get)) {
				PreparedStatement p = c.prepare(TINY);
				Thread timer = new Thread(() -> {
					try {
						Thread.sleep(200);
						p.cancel();
					} catch (InterruptedException e) {
						Thread.currentThread().interrupt();
					}
				});
				timer.start();
				VdbcException e = raises("VT002", () -> p.execute("how"));
				timer.join();
				SQLException vendor = Adopt.sqlCause(e);
				require(e.isTransient() && vendor != null && vendor.getErrorCode() == 1013, "cause " + e.getCause());
				require(cancelled.rollbacks >= 1 && !cancelled.transaction, "rolled back");
			}
		});
		FakeOracle texts = new FakeOracle("jdbc:oracle:thin:@//127.0.0.1:1521/FREEPDB1", "VECDSL");
		fakeCheck("text above 4000 bytes is bound as CLOB (setClob): the size counts UTF-8 bytes, not characters", texts, () -> {
			try (Connection c = registry.connect(FAKE_URL, Map.of(), env("tiger")::get)) {
				PreparedStatement p = c.prepare(LONG_TEXT);
				for (String body : List.of("a".repeat(4000), "a".repeat(4001), "\u010d".repeat(2001), "a".repeat(40000))) {
					p.bind("body", body);
					p.execute("edit");
				}
				// each execute binds the text, then the ids as JSON text; the thin driver writes setClob's Reader into a temporary
				// LOB, whatever its length
				require(texts.setters.equals(List.of("setString", "setClob", "setClob", "setClob", "setClob", "setClob", "setClob", "setClob")),
						"setters " + texts.setters);
			}
		});
		FakeOracle keyed = new FakeOracle("jdbc:oracle:thin:@//127.0.0.1:1521/FREEPDB1", "VECDSL");
		keyed.answers.put("NEXTVAL) FROM dual", List.of("7", "8"));
		fakeCheck("auto-id: one query draws the keys in the transaction of the insert, which returns them in the order of its records", keyed, () -> {
			try (Connection c = registry.connect(FAKE_URL, Map.of(), env("tiger")::get)) {
				String program = "script s\ncreateNotes: create collection notes auto-id { primary id field id type bigint field title type varchar"
						+ " vector-field v type float_vector dim 2 }\nseed: insert into notes values [ { title: \"a\", v: [1.0, 0.0] }, { title: \"b\", v: [0.0, 1.0] } ]\n";
				StatementResult seed = c.prepare(program).execute("seed");
				require(seed.generatedKeys().equals(List.of(7L, 8L)), "keys " + seed.generatedKeys());
				int insert = keyed.statements.size() - 1;
				require(keyed.statements.get(insert).startsWith("INSERT INTO") && keyed.statements.get(insert - 1).contains("NEXTVAL"),
						"statements " + keyed.statements);
				java.io.StringWriter text = new java.io.StringWriter();
				((java.io.Reader) keyed.binds.get(insert).get(0)).transferTo(text);
				String written = text.toString().replace(" ", "");
				require(written.contains("\"id\":7") && written.indexOf("\"id\":7") < written.indexOf("\"id\":8") && keyed.commits == 1,
						"written " + written + ", commits " + keyed.commits);
			}
		});
		FakeOracle wrapped = new FakeOracle("jdbc:oracle:thin:@//db.example:1521/ORCLPDB1", "APP");
		wrapped.answers.put("COUNT(*)", List.of("3"));
		check("wrap: an Oracle java.sql.Connection; auto-commit switched off and reported; unwrap is the client; close() "
				+ "leaves it open; VN000 inside a transaction or with options; VN004 for another client", () -> {
			java.sql.Connection app = wrapped.connection();
			try (Connection w = registry.wrap(app, "oracledb", Map.of(), System::getenv)) {
				require(w.unwrap(Object.class) == app, "unwrap");
				require(Long.valueOf(3).equals(w.execute(TINY, Map.of()).get("how").value()), "runs on the application's "
						+ "connection");
			}
			require(!wrapped.closed && !wrapped.autoCommit, "still open, auto-commit off");
			wrapped.transaction = true;
			raises("VN000", () -> registry.wrap(app, "oracledb", Map.of(), System::getenv));
			wrapped.transaction = false;
			raises("VN000", () -> registry.wrap(app, "oracledb", Map.of("user", "x"), System::getenv));
			raises("VN004", () -> registry.wrap(new Object(), "oracledb", Map.of(), System::getenv));
			java.sql.Connection other = new FakeOracle("jdbc:postgresql://h/d", "u").connection();
			raises("VN004", () -> driver.wrap(other, Map.of()));
		});
		System.out.println("unit tests (java driver oracledb): " + passed + " passed, " + failed + " failed, " + skipped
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
		OracledbDriverTests tests = new OracledbDriverTests();
		tests.run();
		System.exit(tests.failed == 0 ? 0 : 1);
	}
}
