/*
 * vecdsl-driver-oracledb for Java (io.github.evolvec.vecdsl:vecdsl-driver-oracledb 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.oracledb;

import java.lang.invoke.MethodHandle;
import java.lang.reflect.InvocationHandler;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.driver.oracledb.runtime.OracledbRuntime;
import org.ftn.vecdsl.vdbc.spi.Descriptor;
import org.ftn.vecdsl.vdbc.spi.ExecutionContext;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.RuntimeRefusal;
import org.ftn.vecdsl.vdbc.spi.Session;
import org.ftn.vecdsl.vdbc.spi.Spi;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorDriver;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

/**
 * The VDBC 0.1 vendor driver for Oracle AI Database 26ai in Java, through the Oracle JDBC thin driver (ojdbc17).
 *
 * <p>
 * The driver implements the SPI of SPEC 9.1. It runs the generated statement methods the core hands it in each plan
 * and holds no mapping from vecDSL to SQL (the generator writes every statement, PL/SQL block and bind list). It ships
 * the generated Java runtime library byte for byte, in the package {@code org.ftn.vecdsl.vdbc.driver.oracledb.runtime}
 * instead of the program's (vdbc-java/drivers/tools/sync_runtime.py), and the same source as the resource
 * {@code META-INF/vecdsl/runtime/OracledbRuntime.java} (SPEC 9.1, D22). Its own classes use java.sql only:
 * the thin driver is reached through DriverManager, as the runtime reaches it.
 *
 * <p>
 * The target is the pluggable database of the generated compose file (service FREEPDB1 on port 1521) and the schema of
 * one user, VECDSL by default. A vecDSL logical database is a table-name prefix in that schema (MAPPING.md, O6).
 *
 * <p>
 * Where the driver adds code, and why (everything else is the generated code and its runtime), as the Python driver:
 * <ul>
 * <li>URL {@code vecdsl:oracledb:<host>:<port>/<service>} and the options {@code user}, {@code passwordEnv},
 * {@code timeoutSeconds}: the generated program reads VECDSL_ORACLEDB_DSN, the user from VECDSL_ORACLEDB_USER (default
 * VECDSL) and the password from VECDSL_ORACLEDB_PASSWORD; a VDBC connection takes the Easy Connect string from the URL
 * and the user and password through the connection's resolver (SPEC 6.1, 6.3, 10).</li>
 * <li>Refusals of the URL: user information (VN000), a password in it ({@code user/password@}, {@code user:password@}:
 * VN002); the core's check covers only {@code scheme://user:password@}, which is not the Easy Connect form.</li>
 * <li>The runtime's {@code Client} built without its constructor (which reads the password from System.getenv and
 * connects lazily), and the connection opened at {@code connect}, so an unreachable listener or a wrong password is a
 * connect error (VN000, VT001 for a connect timeout) rather than the first statement's.</li>
 * <li>{@code wrap}: the runtime's {@code Client} adopted over the application's Oracle {@code java.sql.Connection}; a
 * connection inside a transaction is refused (VN000), because the runtime commits after every call. The runtime calls
 * {@code commit()} and {@code rollback()} itself, which the thin driver refuses with auto-commit on, so wrap switches
 * auto-commit off and reports it (SPEC 6.3, item 3; the Python driver changes nothing, python-oracledb has no
 * auto-commit by default).</li>
 * <li>Cancellation and the statement timeout: every JDBC statement the runtime opens is tracked;
 * {@code Statement.cancel()} stops it at the deadline (VT000) or on {@code cancel()} (VT002, by the core). Oracle stops
 * the call with a break (ORA-01013); the runtime rolls the call's transaction back, and the driver rolls back once more
 * after a stopped or failed call. The runtime's own {@code setQueryTimeout} (the call timeout) is kept, capped at one
 * second after the deadline as a backstop.</li>
 * <li>Hits: the key column, {@code score} and {@code highlight} taken out of each JSON row (SPEC 9.3).</li>
 * <li>{@code translate}: the thin driver's SQLException by its ORA- error code (getErrorCode), else its SQLState; the
 * message, {@code ORA-nnnnn} and the exception stay the vendor's (SPEC 8.3).</li>
 * </ul>
 * Visibility (D26): the runtime commits every call (DDL commits by itself), Oracle Text indexes are created with
 * {@code SYNC (ON COMMIT)}, and {@code CREATE VECTOR INDEX} returns when the index is built; the driver adds no wait
 * (SPEC 9.4, rule 6). Not offered: VDBC transactions (D6), and the connection's environment resolver for
 * {@code env("V")} in program text.
 */
public final class OracledbDriver implements VendorDriver {

	public static final String VERSION = "0.1.0";
	public static final String VENDOR = "oracledb";
	public static final String ARTIFACT = "com.oracle.database.jdbc:ojdbc17";
	/** The version the generated pom.xml pins (sdk.java.version of oracledb.properties), as a Maven range. */
	public static final String SUPPORTED = "[23.26.4.0.0]";
	/** The thin driver's class, for its version (the jar's manifest). */
	static final String SDK_CLASS = "oracle.jdbc.OracleDriver";
	public static final String DEFAULT_USER = "VECDSL";
	public static final String DEFAULT_USER_ENV = "VECDSL_ORACLEDB_USER";
	public static final String DEFAULT_PASSWORD_ENV = "VECDSL_ORACLEDB_PASSWORD";
	/** The runtime's call timeout (CALL_TIMEOUT_SECONDS), per statement. */
	public static final double DEFAULT_TIMEOUT_SECONDS = 60;
	/** The runtime's connect timeout (CONNECT_TIMEOUT_SECONDS). */
	static final int CONNECT_TIMEOUT_SECONDS = 10;
	/** What wrap may change on the application's connection (SPEC 6.3, item 3). */
	static final List<String> SESSION_SETTINGS = List.of("autocommit");
	static final String PREFIX = "vecdsl:oracledb:";
	static final List<String> OPTIONS = List.of("user", "passwordEnv", "timeoutSeconds");
	static final Pattern EASY_CONNECT = Pattern.compile("^(?:\\[[0-9A-Fa-f:.]+\\]|[A-Za-z0-9_.-]+):\\d{1,5}/[A-Za-z0-9_.$#-]+$");
	/**
	 * ORA- error numbers by VDBC code, as the Python driver's sets: VE002 unique constraint, name used, column, keys,
	 * index, user, role, constraint or CONTEXT index exists; VE003 table, object, index, column, sequence, user, role,
	 * trigger, constraint, synonym or metadata object missing; VE001 deadlock, resource busy, cannot serialize, lock wait,
	 * sessions or processes exceeded, listener without handler, package state discarded; VN000 credentials, account,
	 * privileges, unknown service, no listener, unreachable or unknown host; VN001 end of channel, not connected, lost
	 * contact, not logged on, session killed, instance gone, the thin driver's closed connection and I/O error; VT001 the
	 * thin driver's connect timeouts; VT000 a break (ORA-01013: VT002 when cancel() asked for it, by the core).
	 */
	static final List<Map.Entry<String, Set<Integer>>> CODES = List.of(Map.entry("VT001", Set.of(12170, 18714, 17067, 12571)),
			Map.entry("VT000", Set.of(1013)),
			Map.entry("VE002", Set.of(1, 955, 1430, 2260, 2261, 1408, 1920, 1921, 2275, 29879, 1452)),
			Map.entry("VE003", Set.of(942, 4043, 1418, 904, 2289, 1918, 1919, 4080, 2443, 1434, 31603)),
			Map.entry("VN001", Set.of(3113, 3114, 3135, 1012, 28, 1092, 17008, 17002, 17410)),
			Map.entry("VN000", Set.of(1017, 28000, 28001, 1045, 1031, 12514, 12505, 12541, 12543, 12545, 12154)),
			Map.entry("VE001", Set.of(60, 54, 8177, 30006, 4021, 18, 20, 12516, 12519, 12520, 12528, 12521, 25408, 4068)));
	static final int BREAK = 1013;
	private static final Pattern ORA = Pattern.compile("\\bORA-(\\d{5})\\b");
	private static final Pattern RELEASE = Pattern.compile("\\b(\\d+\\.\\d+\\.\\d+\\.\\d+\\.\\d+)\\b");

	@Override
	public Descriptor descriptor() {
		return new Descriptor(VENDOR, VERSION, "0.1", ">=1.0,<2.0", sdk(), Driver.Conformance.EXECUTE, null);
	}

	/** ojdbc17's version: the core's lookup (pom.properties, manifest title), else the manifest of the jar holding
	 * oracle.jdbc.OracleDriver. */
	static Driver.SdkInfo sdk() {
		Driver.SdkInfo declared = Spi.sdkInfo(ARTIFACT, SUPPORTED);
		if (declared.installed() != null) {
			return declared;
		}
		return new Driver.SdkInfo(ARTIFACT, Versions.installed(SDK_CLASS, OracledbDriver.class), SUPPORTED);
	}

	/** windowedTotals false: with-total and aggregations rank every match, not a candidate window (MAPPING O24). */
	@Override
	public Capabilities.DriverFeatures features() {
		return Spi.driverFeatures(true, Capabilities.TimeoutEnforcement.VENDOR, false, SESSION_SETTINGS, false);
	}

	@Override
	public boolean accepts(String url) {
		if (url == null || !url.startsWith(PREFIX)) {
			return false;
		}
		String part = url.substring(PREFIX.length());
		return !part.isEmpty() && !part.contains("://");
	}

	/** VN003 when ojdbc17 is missing or outside the pinned range (SPEC 5, item 3). */
	static void checkSdk() {
		Driver.SdkInfo sdk = sdk();
		if (sdk.installed() == null) {
			throw Spi.driverError("VN003", "the Oracle JDBC driver (" + ARTIFACT + ") is not installed (the driver supports "
					+ SUPPORTED + ")", null);
		}
		if (!Versions.inRange(sdk.installed(), SUPPORTED)) {
			throw Spi.driverError("VN003", "the Oracle JDBC driver " + sdk.installed() + " is not supported (the driver "
					+ "supports " + ARTIFACT + " " + SUPPORTED + ")", null);
		}
	}

	/** The Easy Connect string of a VDBC URL; refuses credentials and anything but host:port/service. */
	static String endpoint(String part) {
		int at = part.indexOf('@');
		if (at >= 0) {
			String userinfo = part.substring(0, at);
			if (userinfo.contains("/") || userinfo.contains(":")) {
				throw Spi.driverError("VN002", "the URL carries a password in its user information; name the variable that "
						+ "holds it in the option passwordEnv", null);
			}
			throw Spi.driverError("VN000", "the URL must not contain user information; name the user in the option user",
					null);
		}
		if (!EASY_CONNECT.matcher(part).matches()) {
			throw Spi.driverError("VN000", "not an Oracle URL: " + part + " (vecdsl:oracledb:<host>:<port>/<service>, for "
					+ "example vecdsl:oracledb:127.0.0.1:1521/FREEPDB1)", null);
		}
		return part;
	}

	static double timeout(Object value) {
		if (value == null) {
			return DEFAULT_TIMEOUT_SECONDS;
		}
		double seconds;
		try {
			seconds = value instanceof Number n ? n.doubleValue() : Double.parseDouble(String.valueOf(value));
		} catch (NumberFormatException e) {
			throw Spi.driverError("VN000", "the option timeoutSeconds takes a number of seconds, not " + value, e);
		}
		if (!(seconds > 0)) {
			throw Spi.driverError("VN000", "the option timeoutSeconds must be positive, not " + value, null);
		}
		return seconds;
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		if (!accepts(url)) {
			throw Spi.driverError("VN000", "not an Oracle URL: " + url + " (vecdsl:oracledb:<host>:<port>/<service>)", null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "unknown Oracle connection options " + unknown + "; known: " + OPTIONS, null);
		}
		String dsn = endpoint(url.substring(PREFIX.length()));
		double seconds = timeout(given.get("timeoutSeconds"));
		checkSdk();
		Object namedUser = given.get("user");
		String user = namedUser != null && !String.valueOf(namedUser).isEmpty() ? String.valueOf(namedUser) : null;
		if (user == null) {
			String fromEnv = env.apply(DEFAULT_USER_ENV);
			user = fromEnv != null && !fromEnv.isEmpty() ? fromEnv : DEFAULT_USER;
		}
		Object namedPassword = given.get("passwordEnv");
		String variable = namedPassword == null || String.valueOf(namedPassword).isEmpty() ? DEFAULT_PASSWORD_ENV
				: String.valueOf(namedPassword);
		String password = env.apply(variable);
		if (password == null) {
			throw Spi.driverError("VN000", "the environment variable " + variable + " is not set (the password of the Oracle "
					+ "user " + user + ")", null);
		}
		java.util.Properties login = new java.util.Properties();
		login.setProperty("user", user);
		login.setProperty("password", password);
		// the thin driver's TCP connect timeout (ms): the runtime's 10 s, or less with a shorter timeoutSeconds
		login.setProperty("oracle.net.CONNECT_TIMEOUT", String.valueOf(Math.round(Math.min(CONNECT_TIMEOUT_SECONDS, seconds)
				* 1000)));
		java.sql.Connection raw;
		try {
			raw = DriverManager.getConnection("jdbc:oracle:thin:@//" + dsn, login);
			raw.setAutoCommit(false);
		} catch (SQLException e) {
			VendorFailure failure = translate(e);
			String code = failure.code().equals("VT000") || failure.code().equals("VT001") ? "VT001" : "VN000";
			throw Spi.driverError(code, "cannot connect to Oracle at " + dsn + " as " + user + ": " + failure.vendorCode()
					+ ": " + firstLine(failure.vendorMessage()), e);
		}
		Tracker tracker = new Tracker();
		Object own = adopt(OracledbRuntime.Client.class, dsn, user, password, (int) Math.ceil(seconds),
				tracker.proxy(raw));
		return new OracleSession(true, raw, (OracledbRuntime.Client) own, tracker, List.of());
	}

	/** A runtime Client over an open connection, without its constructor (which reads the environment). */
	static Object adopt(Class<?> type, String dsn, String user, String password, int callTimeoutSeconds,
			java.sql.Connection connection) {
		Object adopted = Adopt.allocate(type);
		Adopt.set(adopted, "dsn", dsn);
		Adopt.set(adopted, "user", user);
		Adopt.set(adopted, "password", password);
		Adopt.set(adopted, "callTimeoutSeconds", callTimeoutSeconds);
		Adopt.set(adopted, "current", connection);
		return adopted;
	}

	/** Whether a java.sql.Connection is the Oracle thin driver's (jdbc:oracle: URL); a pool's proxy included. */
	static boolean isOracle(Object client) {
		if (!(client instanceof java.sql.Connection c)) {
			return false;
		}
		try {
			String url = c.getMetaData().getURL();
			return url != null && url.startsWith("jdbc:oracle:");
		} catch (SQLException | RuntimeException e) {
			return false;
		}
	}

	/** The Easy Connect part of a thin URL (jdbc:oracle:thin:@//host:port/service, or @host:port/service). */
	static String dsnOf(String url) {
		String part = url.substring(url.indexOf('@') + 1);
		return part.startsWith("//") ? part.substring(2) : part;
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		if (!isOracle(client)) {
			throw Spi.driverError("VN004", "an Oracle connection wraps a java.sql.Connection of the Oracle JDBC driver "
					+ "(jdbc:oracle:), not " + (client == null ? "null" : client.getClass().getName()), null);
		}
		if (options != null && !options.isEmpty()) {
			throw Spi.driverError("VN000", "a wrapped Oracle connection takes no options, got "
					+ new TreeSet<>(options.keySet()), null);
		}
		checkSdk();
		java.sql.Connection application = (java.sql.Connection) client;
		List<String> changed = new ArrayList<>();
		String dsn;
		String user;
		try {
			if (application.isClosed()) {
				throw Spi.driverError("VN000", "the Oracle connection to wrap is closed", null);
			}
			if (inTransaction(application)) {
				throw Spi.driverError("VN000", "the application's connection is inside a transaction; the generated runtime "
						+ "commits after every statement, so wrap a connection without pending work", null);
			}
			if (application.getAutoCommit()) {
				application.setAutoCommit(false);
				changed.add("autocommit");
			}
			dsn = dsnOf(application.getMetaData().getURL());
			user = application.getMetaData().getUserName();
		} catch (SQLException e) {
			throw Spi.driverError("VN000", "the Oracle connection to wrap cannot be prepared: " + e.getMessage(), e);
		}
		Tracker tracker = new Tracker();
		Object adopted = adopt(OracledbRuntime.Client.class, dsn, user, null, (int) DEFAULT_TIMEOUT_SECONDS,
				tracker.proxy(application));
		return new OracleSession(false, application, (OracledbRuntime.Client) adopted, tracker, changed);
	}

	/** Whether the connection has an open transaction (DBMS_TRANSACTION.LOCAL_TRANSACTION_ID is not null). */
	static boolean inTransaction(java.sql.Connection connection) throws SQLException {
		try (Statement s = connection.createStatement();
				java.sql.ResultSet r = s.executeQuery("SELECT DBMS_TRANSACTION.LOCAL_TRANSACTION_ID FROM DUAL")) {
			return r.next() && r.getString(1) != null;
		}
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		OracleSession s = (OracleSession) session;
		Tracker watch = s.tracker;
		watch.start(context);
		Object raw;
		try {
			MethodHandle compiled = plan.compiled();
			raw = compiled.invoke(s.runtimeClient(), bindings);
		} catch (UnsupportedOperationException refusal) {
			if (Adopt.isRuntimeRefusal(refusal)) {
				throw new RuntimeRefusal(refusal.getMessage(), refusal);
			}
			throw refusal;
		} catch (RuntimeException failure) {
			SQLException sql = Adopt.sqlCause(failure);
			boolean stopped = sql != null && sql.getErrorCode() == BREAK;
			if (watch.reason == Reason.TIMEOUT || (stopped && watch.reason == Reason.NONE && watch.pastDeadline())) {
				throw Spi.driverError("VT000", "the statement exceeded its timeout of " + context.timeoutMillis()
						+ " ms (Oracle: " + firstLine(failure.getMessage()) + ")", failure);
			}
			throw failure;
		} catch (Error error) {
			throw error;
		} catch (Throwable other) {
			throw new IllegalStateException(other.getMessage(), other);
		} finally {
			watch.stop();
			if (watch.reason != Reason.NONE || watch.failed) {
				settle(s.client);
			}
		}
		return Raw.adapt(plan, raw);
	}

	static String firstLine(String text) {
		return text == null ? "" : text.lines().findFirst().orElse("");
	}

	/** After a break or a failed call: roll back what the runtime could not (its own rollback may have met the break). */
	static void settle(java.sql.Connection connection) {
		try {
			if (!connection.isClosed() && !connection.getAutoCommit()) {
				connection.rollback();
			}
		} catch (SQLException e) {
			// a connection that fails here reports it on its next call
		}
	}

	/** The ORA- number of an SQLException: its error code, else the first ORA- code of its message; 0 without one. */
	static int oraNumber(SQLException sql) {
		Matcher m = ORA.matcher(String.valueOf(sql.getMessage()));
		return sql.getErrorCode() > 0 ? sql.getErrorCode() : m.find() ? Integer.parseInt(m.group(1)) : 0;
	}

	@Override
	public VendorFailure translate(Throwable error) {
		SQLException sql = Adopt.sqlCause(error);
		String message = String.valueOf(error.getMessage());
		if (sql == null) {
			return new VendorFailure("VE000", false, error.getClass().getSimpleName(), message);
		}
		int number = oraNumber(sql);
		String state = sql.getSQLState();
		String code = number > 0 ? String.format(Locale.ROOT, "ORA-%05d", number) : state != null && !state.isEmpty() ? state
				: sql.getClass().getSimpleName();
		for (Map.Entry<String, Set<Integer>> entry : CODES) {
			if (entry.getValue().contains(number)) {
				String vdbc = entry.getKey();
				return new VendorFailure(vdbc, !vdbc.startsWith("VE00") || vdbc.equals("VE001"), code, message);
			}
		}
		if (sql instanceof java.sql.SQLTimeoutException) {
			return new VendorFailure("VT000", true, code, message);
		}
		if (number == 0 && sql instanceof java.sql.SQLRecoverableException) {
			return new VendorFailure("VN001", true, code, message);
		}
		if (sql instanceof java.sql.SQLTransientException) {
			return new VendorFailure("VE001", true, code, message);
		}
		String lowered = message.toLowerCase(Locale.ROOT);
		if (number == 0 && (lowered.contains("timed out") || lowered.contains("timeout"))) {
			return new VendorFailure("VT001", true, code, message);
		}
		boolean connect = number == 0 && state != null && state.startsWith("08");
		return new VendorFailure(connect ? "VN000" : "VE000", connect, code, message);
	}

	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		OracleSession s = (OracleSession) session;
		if (s.closed) {
			return false;
		}
		try {
			return s.client.isValid(timeoutMs != null && timeoutMs > 0 ? Math.max(1, (timeoutMs + 999) / 1000) : 0);
		} catch (SQLException | RuntimeException e) {
			return false;
		}
	}

	/** The server's release as the connection reports it, for example "23.26.3.0.0" (as the Python driver). */
	@Override
	public String serverVersion(Session session) {
		try {
			Matcher m = RELEASE.matcher(String.valueOf(((OracleSession) session).client.getMetaData()
					.getDatabaseProductVersion()));
			return m.find() ? m.group(1) : null;
		} catch (SQLException | RuntimeException e) {
			return null;
		}
	}

	@Override
	public void close(Session session) {
		OracleSession s = (OracleSession) session;
		if (s.closed) {
			return;
		}
		s.closed = true;
		s.clients.clear();
		if (s.owned) {
			try {
				s.own.close();
			} catch (RuntimeException e) {
				// a connection that is gone: nothing left to close
			}
		}
		// a wrapped connection is the application's: never closed here
	}

	// ------------------------------------------------------------------------------------------------ the session

	/**
	 * The vendor client is the JDBC connection (what unwrap() returns); the runtime client is a function from each
	 * generated module's runtime class to that module's runtime Client over the same tracked connection.
	 */
	static final class OracleSession implements Session {
		final boolean owned;
		final java.sql.Connection client;
		final OracledbRuntime.Client own;
		final Tracker tracker;
		final List<String> settings;
		final Map<Class<?>, Object> clients = new ConcurrentHashMap<>();
		final Function<Class<?>, Object> factory;
		volatile boolean closed;

		OracleSession(boolean owned, java.sql.Connection client, OracledbRuntime.Client own, Tracker tracker,
				List<String> settings) {
			this.owned = owned;
			this.client = client;
			this.own = own;
			this.tracker = tracker;
			this.settings = List.copyOf(settings);
			this.factory = runtime -> clients.computeIfAbsent(runtime, this::adoptClient);
		}

		private Object adoptClient(Class<?> runtime) {
			if (closed) {
				throw new IllegalStateException("the Oracle session is closed");
			}
			if (runtime == OracledbRuntime.class) {
				return own;
			}
			Class<?> type = Adopt.nested(runtime, "Client");
			return adopt(type, (String) Adopt.get(own, "dsn"), (String) Adopt.get(own, "user"),
					(String) Adopt.get(own, "password"), (int) Adopt.get(own, "callTimeoutSeconds"),
					(java.sql.Connection) Adopt.get(own, "current"));
		}

		@Override
		public boolean owned() {
			return owned;
		}

		@Override
		public Object client() {
			return client;
		}

		@Override
		public Object runtimeClient() {
			return factory;
		}

		@Override
		public List<String> settings() {
			return settings;
		}
	}

	enum Reason {
		NONE, TIMEOUT, CANCEL
	}

	/**
	 * The JDBC statements the runtime opened and has not closed yet, and the watch of one call: a thread that stops the
	 * running statement at the deadline (VT000) or when the execution is cancelled (VT002, by the core) with
	 * Statement.cancel() (the thin driver sends a break). The runtime's own setQueryTimeout is capped at one second after
	 * the call's deadline as a backstop.
	 */
	static final class Tracker {
		final Map<Statement, Boolean> open = new ConcurrentHashMap<>();
		/** Set when an execute of a tracked statement failed (the break took effect, or the vendor failed). */
		volatile boolean failed;
		volatile Reason reason = Reason.NONE;
		private volatile long deadline = Long.MAX_VALUE;
		private volatile Thread thread;

		void start(ExecutionContext context) {
			failed = false;
			reason = Reason.NONE;
			long timeout = context.timeoutMillis();
			deadline = timeout > 0 ? System.nanoTime() + timeout * 1_000_000L : Long.MAX_VALUE;
			Thread watch = new Thread(() -> {
				long lastBreak = 0;
				while (!Thread.currentThread().isInterrupted()) {
					if (reason == Reason.NONE && context.cancelled()) {
						reason = Reason.CANCEL;
					} else if (reason == Reason.NONE && pastDeadline()) {
						reason = Reason.TIMEOUT;
					}
					// a break per second at most, until a statement of the call fails, then never again: the runtime
					// rolls its transaction back
					long now = System.nanoTime();
					if (reason != Reason.NONE && !failed && now - lastBreak >= 1_000_000_000L && cancelAll()) {
						lastBreak = now;
					}
					try {
						Thread.sleep(5);
					} catch (InterruptedException e) {
						return;
					}
				}
			}, "vecdsl-oracledb-watch");
			watch.setDaemon(true);
			thread = watch;
			watch.start();
		}

		void stop() {
			deadline = Long.MAX_VALUE;
			Thread watch = thread;
			thread = null;
			if (watch != null) {
				watch.interrupt();
			}
		}

		boolean pastDeadline() {
			return deadline != Long.MAX_VALUE && System.nanoTime() >= deadline;
		}

		/** Seconds of the backstop: one second after the deadline, at least 1; 0 without a deadline. */
		int backstop() {
			long left = deadline;
			return left == Long.MAX_VALUE ? 0 : (int) Math.max(1, (Math.max(1, (left - System.nanoTime()) / 1_000_000L)
					+ 1999) / 1000);
		}

		java.sql.Connection proxy(java.sql.Connection connection) {
			InvocationHandler handler = (proxy, method, args) -> {
				Object result = invoke(connection, method, args);
				return result instanceof Statement statement && method.getName().matches("createStatement|prepareStatement")
						? track(statement) : result;
			};
			return (java.sql.Connection) Proxy.newProxyInstance(java.sql.Connection.class.getClassLoader(),
					new Class<?>[] {java.sql.Connection.class}, handler);
		}

		private Statement track(Statement statement) throws SQLException {
			open.put(statement, Boolean.TRUE);
			if (backstop() > 0) {
				statement.setQueryTimeout(backstop());
			}
			InvocationHandler handler = (proxy, method, args) -> {
				String name = method.getName();
				if (name.equals("close") && method.getParameterCount() == 0) {
					open.remove(statement);
				} else if (name.equals("setQueryTimeout") && backstop() > 0 && args[0] instanceof Integer given
						&& (given == 0 || given > backstop())) {
					return invoke(statement, method, new Object[] {backstop()}); // the call timeout, capped
				} else if (thread != null && reason != Reason.NONE && name.startsWith("execute")) {
					// past the deadline or cancelled, the call's next execute fails at once: a bulk import is many short
					// statements, and a Statement.cancel() that lands between two of them stops none (found on Windows)
					throw new SQLException("ORA-01013: user requested cancel of current operation", "72000", BREAK);
				}
				try {
					return invoke(statement, method, args);
				} catch (SQLException e) {
					failed |= name.startsWith("execute");
					throw e;
				}
			};
			Class<?> type = statement instanceof java.sql.PreparedStatement ? java.sql.PreparedStatement.class
					: Statement.class;
			return (Statement) Proxy.newProxyInstance(Statement.class.getClassLoader(), new Class<?>[] {type}, handler);
		}

		private static Object invoke(Object target, Method method, Object[] args) throws Throwable {
			try {
				return method.invoke(target, args);
			} catch (InvocationTargetException e) {
				throw e.getCause();
			}
		}

		/** Statement.cancel() on every statement the runtime has open; whether there was one. */
		boolean cancelAll() {
			for (Statement statement : open.keySet()) {
				try {
					statement.cancel();
				} catch (SQLException | RuntimeException e) {
					// a statement that ended meanwhile
				}
			}
			return !open.isEmpty();
		}
	}
}
