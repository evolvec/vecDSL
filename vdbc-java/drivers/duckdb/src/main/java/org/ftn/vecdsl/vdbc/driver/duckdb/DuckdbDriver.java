/*
 * vecdsl-driver-duckdb for Java (io.github.evolvec.vecdsl:vecdsl-driver-duckdb 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.duckdb;

import java.lang.invoke.MethodHandle;
import java.lang.reflect.InvocationHandler;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Function;

import org.duckdb.DuckDBConnection;
import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.driver.duckdb.runtime.DuckdbRuntime;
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
 * The VDBC 0.1 vendor driver for DuckDB in Java (embedded, the vss and fts extensions, through the DuckDB JDBC driver).
 *
 * <p>
 * The driver implements the SPI of SPEC 9.1. It runs the generated statement methods the core hands it in each plan
 * and holds no mapping from vecDSL to SQL. It ships the generated Java runtime library byte for byte, in the package
 * {@code org.ftn.vecdsl.vdbc.driver.duckdb.runtime} instead of the program's (vdbc-java/drivers/tools/sync_runtime.py),
 * and the same source as the resource {@code META-INF/vecdsl/runtime/DuckdbRuntime.java}, against which the core
 * compares the runtime of every generated module (SPEC 9.1, D22).
 *
 * <p>
 * Where the driver adds code, and why (everything else is the generated code and its runtime):
 * <ul>
 * <li>URL {@code vecdsl:duckdb:<path>} or {@code vecdsl:duckdb::memory:} and the options {@code readOnly},
 * {@code extensionDirectory}, {@code extensionDirectoryEnv}: the generated program reads VECDSL_DUCKDB_PATH and its
 * siblings from the environment; a VDBC connection takes them from the URL and the options. Without either option the
 * extension directory is the connection environment's VECDSL_DUCKDB_EXTENSIONS, the variable the generated Java program
 * reads (the Java runtime has no packaged-extension fallback, unlike the Python one).</li>
 * <li>One JDBC connection per VDBC connection, opened by the shipped runtime's own {@code Client} (extensions,
 * HNSW settings, ATTACH, USE); every generated module's runtime {@code Client} is adopted over that same connection
 * (the Java generators copy the runtime into each program's package, so each prepared program has its own runtime
 * class).</li>
 * <li>{@code wrap}: the runtime's {@code Client} adopted over the application's {@code org.duckdb.DuckDBConnection},
 * after the session steps of the runtime's constructor (load vss and fts, the two HNSW settings), which it reports
 * (SPEC 6.3, item 3). A connection out of autocommit mode is refused (VN000): the runtime runs its own BEGIN ...
 * COMMIT.</li>
 * <li>Hits: the key field and {@code score} taken out of each row's JSON object (SPEC 9.3).</li>
 * <li>Timeout and cancellation through the SDK: every JDBC statement the runtime opens on the connection is tracked,
 * and {@code java.sql.Statement.cancel()} stops it at the deadline or on {@code cancel()} (DuckDB answers
 * "INTERRUPT Error: Interrupted!", a {@code java.sql.SQLTimeoutException}).</li>
 * <li>{@code translate}: the SQLException's DuckDB error type to a VDBC code; the message, the type (or SQL state) and
 * the exception stay the vendor's (SPEC 8.3).</li>
 * </ul>
 * Not offered: the connection's environment resolver for {@code env("V")} in program text. The generated Java
 * runtime reads {@code System.getenv} directly, which a driver cannot redirect (generator proposal);
 * the core still checks the variable through the resolver before any call (VB004).
 */
public final class DuckdbDriver implements VendorDriver {

	public static final String VERSION = "0.1.0";
	public static final String VENDOR = "duckdb";
	public static final String ARTIFACT = "org.duckdb:duckdb_jdbc";
	/** The version the generated pom.xml pins (sdk.java.version of duckdb.properties), as a Maven range. */
	public static final String SUPPORTED = "[2.0.0.1]";
	static final String PREFIX = "vecdsl:duckdb:";
	static final List<String> OPTIONS = List.of("readOnly", "extensionDirectory", "extensionDirectoryEnv");
	static final List<String> EXTENSIONS = List.of("vss", "fts");
	static final List<String> SETTINGS = List.of("hnsw_enable_experimental_persistence", "hnsw_prefilter");
	/** What wrap changes on the application's connection (SPEC 6.3, item 3), in this order. */
	static final List<String> SESSION_SETTINGS = List.of("extension vss loaded", "extension fts loaded",
			"hnsw_enable_experimental_persistence", "hnsw_prefilter");
	static final String EXTENSIONS_VARIABLE = "VECDSL_DUCKDB_EXTENSIONS";

	@Override
	public Descriptor descriptor() {
		return new Descriptor(VENDOR, VERSION, "0.1", ">=1.0,<2.0", sdk(), Driver.Conformance.EXECUTE, null);
	}

	static Driver.SdkInfo sdk() {
		return Spi.sdkInfo(ARTIFACT, SUPPORTED);
	}

	@Override
	public Capabilities.DriverFeatures features() {
		return Spi.driverFeatures(true, Capabilities.TimeoutEnforcement.VENDOR, false, SESSION_SETTINGS, false);
	}

	@Override
	public boolean accepts(String url) {
		return url != null && url.startsWith(PREFIX) && url.length() > PREFIX.length();
	}

	/** VN003 when the installed DuckDB JDBC driver is outside the pinned range (SPEC 5, item 3). */
	static void checkSdk() {
		Driver.SdkInfo sdk = sdk();
		if (sdk.installed() == null) {
			throw Spi.driverError("VN003", "the DuckDB JDBC driver (" + ARTIFACT + ") is not installed (the driver "
					+ "supports " + SUPPORTED + ")", null);
		}
		if (!Versions.inRange(sdk.installed(), SUPPORTED)) {
			throw Spi.driverError("VN003", "the DuckDB JDBC driver " + sdk.installed() + " is not supported (the driver "
					+ "supports " + ARTIFACT + " " + SUPPORTED + ")", null);
		}
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		if (!accepts(url)) {
			throw Spi.driverError("VN000", "not a DuckDB URL: " + url + " (vecdsl:duckdb::memory: or vecdsl:duckdb:<path>)",
					null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "unknown DuckDB connection options " + unknown + "; known: " + OPTIONS, null);
		}
		checkSdk();
		Object directory = given.get("extensionDirectory");
		if (given.get("extensionDirectoryEnv") != null) {
			String named = env.apply(String.valueOf(given.get("extensionDirectoryEnv")));
			directory = named != null ? named : directory;
		}
		if (directory == null && !given.containsKey("extensionDirectory") && !given.containsKey("extensionDirectoryEnv")) {
			directory = env.apply(EXTENSIONS_VARIABLE);
		}
		Map<String, Object> args = new LinkedHashMap<>();
		args.put("path", url.substring(PREFIX.length()));
		args.put("read_only", Boolean.TRUE.equals(given.get("readOnly"))
				|| "true".equalsIgnoreCase(String.valueOf(given.get("readOnly"))));
		args.put("extension_directory", directory == null ? null : String.valueOf(directory));
		DuckdbRuntime.Client own = DuckdbRuntime.connect(args);
		java.sql.Connection connection = (java.sql.Connection) Adopt.get(own, "connection");
		return new DuckdbSession(true, connection, own, (String) args.get("path"), List.of());
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		if (!(client instanceof DuckDBConnection connection)) {
			throw Spi.driverError("VN004", "a DuckDB connection wraps an org.duckdb.DuckDBConnection (a java.sql.Connection "
					+ "of jdbc:duckdb:), not " + (client == null ? "null" : client.getClass().getName()), null);
		}
		if (options != null && !options.isEmpty()) {
			throw Spi.driverError("VN000", "a wrapped DuckDB connection takes no options, got " + new TreeSet<>(options.keySet()),
					null);
		}
		checkSdk();
		List<String> changed;
		try {
			if (connection.isClosed()) {
				throw Spi.driverError("VN000", "the DuckDB connection to wrap is closed", null);
			}
			if (!connection.getAutoCommit()) {
				throw Spi.driverError("VN000", "the DuckDB connection to wrap is not in autocommit mode: the runtime runs "
						+ "every statement in its own BEGIN ... COMMIT; call setAutoCommit(true) before wrap", null);
			}
			changed = adopt(connection);
		} catch (SQLException e) {
			throw Spi.driverError("VN000", "the DuckDB connection to wrap cannot be prepared: " + e.getMessage(), e);
		}
		return new DuckdbSession(false, connection, null, null, changed);
	}

	/** The session steps of the runtime's Client constructor on an adopted connection, and what they changed. */
	static List<String> adopt(java.sql.Connection connection) throws SQLException {
		List<String> changed = new ArrayList<>();
		Set<String> loaded = new LinkedHashSet<>();
		try (Statement statement = connection.createStatement();
				java.sql.ResultSet rows = statement
						.executeQuery("SELECT extension_name FROM duckdb_extensions() WHERE loaded")) {
			while (rows.next()) {
				loaded.add(rows.getString(1));
			}
		}
		for (String name : EXTENSIONS) {
			if (loaded.contains(name)) {
				continue;
			}
			// the runtime's own loader: LOAD, else INSTALL and LOAD (Client.load of the generated runtime)
			Object probe = Adopt.allocate(DuckdbRuntime.Client.class);
			Adopt.set(probe, "connection", connection);
			Adopt.call(probe, "load", name);
			changed.add("extension " + name + " loaded");
		}
		for (String setting : SETTINGS) {
			try (Statement statement = connection.createStatement()) {
				statement.execute("SET " + setting + " = true");
			}
			changed.add(setting);
		}
		return changed;
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		DuckdbSession duck = (DuckdbSession) session;
		duck.tracker.failed = false;
		Watch watch = new Watch(context, duck.tracker);
		Object raw;
		try {
			MethodHandle compiled = plan.compiled();
			raw = compiled.invoke(duck.runtimeClient(), bindings);
		} catch (UnsupportedOperationException refusal) {
			if (Adopt.isRuntimeRefusal(refusal)) {
				throw new RuntimeRefusal(refusal.getMessage(), refusal);
			}
			throw refusal;
		} catch (RuntimeException failure) {
			if (watch.reason() == Watch.Reason.TIMEOUT) {
				throw Spi.driverError("VT000", "the statement exceeded its timeout of " + context.timeoutMillis()
						+ " ms (DuckDB: " + failure.getMessage() + ")", failure);
			}
			throw failure;
		} catch (Error error) {
			throw error;
		} catch (Throwable other) {
			throw new IllegalStateException(other.getMessage(), other);
		} finally {
			watch.close();
			if (watch.reason() != Watch.Reason.NONE) {
				endAborted(duck.connection);
			}
		}
		return Raw.adapt(plan, raw, false);
	}

	/**
	 * After a call stopped at its deadline or by cancel(): roll back a transaction the stopped runtime call may have
	 * left open. DuckDB can deliver the interrupt as the interrupted step finishes, and the runtime's own ROLLBACK then
	 * fails with it, which left the connection in an aborted transaction for the next statement ("Current transaction
	 * is aborted (please ROLLBACK)"). A ROLLBACK without a
	 * transaction is answered with an error, which is the expected case and ignored.
	 */
	static void endAborted(java.sql.Connection connection) {
		for (int attempt = 0; attempt < 3; attempt++) {
			try (Statement statement = connection.createStatement()) {
				statement.execute("ROLLBACK");
				return;
			} catch (SQLException e) {
				String message = String.valueOf(e.getMessage()).toLowerCase(java.util.Locale.ROOT);
				if (message.contains("no transaction") || message.contains("not active") || message.contains("closed")) {
					return;
				}
				// an interrupt still pending on the connection: try again
			}
		}
	}

	@Override
	public VendorFailure translate(Throwable error) {
		SQLException sql = Adopt.sqlCause(error);
		String message = String.valueOf(error.getMessage());
		String type = sql != null ? errorType(sql.getMessage()) : null;
		String code = sql != null && sql.getSQLState() != null && !sql.getSQLState().isEmpty() ? sql.getSQLState()
				: type != null ? type + "Exception" : error.getClass().getSimpleName();
		String lowered = message.toLowerCase(java.util.Locale.ROOT);
		if ("Constraint".equals(type) || lowered.contains("already exists") || lowered.contains("duplicate key")) {
			return new VendorFailure("VE002", false, code, message);
		}
		if ("Catalog".equals(type) && (lowered.contains("does not exist") || lowered.contains("not found"))) {
			return new VendorFailure("VE003", false, code, message);
		}
		if ("Connection".equals(type) || lowered.contains("connection was closed")
				|| lowered.contains("connection is closed") || lowered.contains("database has been closed")) {
			return new VendorFailure("VN001", true, code, message);
		}
		return new VendorFailure("VE000", false, code, message);
	}

	/** DuckDB's error type from its message ("Catalog Error: ..." is Catalog), or null. */
	static String errorType(String message) {
		if (message == null) {
			return null;
		}
		java.util.regex.Matcher m = java.util.regex.Pattern.compile("^([A-Z][A-Za-z ]*?) Error: ").matcher(message);
		return m.find() ? m.group(1).replace(" ", "") : null;
	}

	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		DuckdbSession duck = (DuckdbSession) session;
		if (duck.closed) {
			return false;
		}
		try (Statement statement = duck.connection.createStatement()) {
			if (timeoutMs != null && timeoutMs > 0) {
				statement.setQueryTimeout(Math.max(1, (timeoutMs + 999) / 1000));
			}
			statement.execute("SELECT 1");
			return true;
		} catch (SQLException | RuntimeException e) {
			return false;
		}
	}

	/** Null: DuckDB is embedded, the SDK is the database (SPEC 7.1). */
	@Override
	public String serverVersion(Session session) {
		return null;
	}

	@Override
	public void close(Session session) {
		DuckdbSession duck = (DuckdbSession) session;
		if (duck.closed) {
			return;
		}
		duck.closed = true;
		duck.clients.clear();
		if (duck.owned && duck.own != null) {
			duck.own.close();
		}
	}

	// ------------------------------------------------------------------------------------------------ the session

	/**
	 * The vendor client is the JDBC connection (what unwrap() returns); the runtime client is a function from each
	 * generated module's runtime class to that module's runtime Client, adopted over the connection.
	 */
	static final class DuckdbSession implements Session {
		final boolean owned;
		final java.sql.Connection connection;
		final DuckdbRuntime.Client own;
		final String path;
		final List<String> settings;
		final Tracker tracker = new Tracker();
		final java.sql.Connection tracked;
		final Map<Class<?>, Object> clients = new ConcurrentHashMap<>();
		final Function<Class<?>, Object> factory;
		volatile boolean closed;

		DuckdbSession(boolean owned, java.sql.Connection connection, DuckdbRuntime.Client own, String path,
				List<String> settings) {
			this.owned = owned;
			this.connection = connection;
			this.own = own;
			this.path = path;
			this.settings = List.copyOf(settings);
			this.tracked = tracker.proxy(connection);
			this.factory = runtime -> clients.computeIfAbsent(runtime, this::adoptClient);
		}

		private Object adoptClient(Class<?> runtime) {
			if (closed) {
				throw new IllegalStateException("the DuckDB session is closed");
			}
			Class<?> client = Adopt.nested(runtime, "Client");
			Object adopted = Adopt.allocate(client);
			Adopt.set(adopted, "path", path);
			Adopt.set(adopted, "connection", tracked);
			return adopted;
		}

		@Override
		public boolean owned() {
			return owned;
		}

		@Override
		public Object client() {
			return connection;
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

	/**
	 * The JDBC statements the runtime opened and has not closed yet, with the SQL each runs, so a deadline or cancel()
	 * can stop them.
	 */
	static final class Tracker {
		/** The statements the runtime has open, each with the SQL it runs ("" before execute of a plain statement). */
		final Map<Statement, String> open = new ConcurrentHashMap<>();
		/** Set when an execute of a tracked statement failed (the cancel took effect, or the vendor failed). */
		volatile boolean failed;
		private static final java.util.regex.Pattern CLEANUP = java.util.regex.Pattern
				.compile("^\\s*(ROLLBACK|COMMIT|RESET)\\b", java.util.regex.Pattern.CASE_INSENSITIVE);

		java.sql.Connection proxy(java.sql.Connection connection) {
			InvocationHandler handler = (proxy, method, args) -> {
				Object result = invoke(connection, method, args);
				if (result instanceof Statement statement && method.getName().matches("createStatement|prepareStatement|prepareCall")) {
					String sql = args != null && args.length > 0 && args[0] instanceof String text ? text : "";
					return track(statement, sql);
				}
				return result;
			};
			return (java.sql.Connection) Proxy.newProxyInstance(java.sql.Connection.class.getClassLoader(),
					new Class<?>[] {java.sql.Connection.class}, handler);
		}

		private Statement track(Statement statement, String sql) {
			open.put(statement, sql);
			Class<?>[] interfaces = statement instanceof java.sql.CallableStatement
					? new Class<?>[] {java.sql.CallableStatement.class}
					: statement instanceof java.sql.PreparedStatement ? new Class<?>[] {java.sql.PreparedStatement.class}
							: new Class<?>[] {Statement.class};
			InvocationHandler handler = (proxy, method, args) -> {
				if (method.getName().equals("close") && method.getParameterCount() == 0) {
					open.remove(statement);
				} else if (method.getName().startsWith("execute") && args != null && args.length > 0
						&& args[0] instanceof String text && open.containsKey(statement)) {
					open.put(statement, text);
				}
				if (!method.getName().startsWith("execute")) {
					return invoke(statement, method, args);
				}
				try {
					return invoke(statement, method, args);
				} catch (SQLException e) {
					failed = true;
					throw e;
				}
			};
			return (Statement) Proxy.newProxyInstance(Statement.class.getClassLoader(), interfaces, handler);
		}

		private static Object invoke(Object target, Method method, Object[] args) throws Throwable {
			try {
				return method.invoke(target, args);
			} catch (InvocationTargetException e) {
				throw e.getCause();
			}
		}

		/**
		 * Statement.cancel() on every statement the runtime has open (DuckDB interrupts the running query), except the
		 * runtime's own ROLLBACK, COMMIT and RESET: cancelling the ROLLBACK after a stopped step would leave the
		 * connection inside an aborted transaction ("Current transaction is aborted"); how many.
		 */
		int cancelAll() {
			int cancelled = 0;
			for (Map.Entry<Statement, String> entry : open.entrySet()) {
				if (entry.getValue().isEmpty() || CLEANUP.matcher(entry.getValue()).find()) {
					continue;
				}
				Statement statement = entry.getKey();
				try {
					statement.cancel();
					cancelled++;
				} catch (SQLException | RuntimeException e) {
					// a statement that ended meanwhile
				}
			}
			return cancelled;
		}
	}

	/** Stops the running statement at the deadline (VT000) or when the execution is cancelled (VT002, by the core). */
	static final class Watch implements AutoCloseable {
		enum Reason {
			NONE, TIMEOUT, CANCEL
		}

		private volatile Reason reason = Reason.NONE;
		private volatile boolean done;
		private final Thread thread;

		Watch(ExecutionContext context, Tracker tracker) {
			long timeout = context.timeoutMillis();
			long deadline = timeout > 0 ? System.nanoTime() + timeout * 1_000_000L : Long.MAX_VALUE;
			thread = new Thread(() -> {
				while (!done) {
					if (reason == Reason.NONE && context.cancelled()) {
						reason = Reason.CANCEL;
					} else if (reason == Reason.NONE && System.nanoTime() >= deadline) {
						reason = Reason.TIMEOUT;
					}
					// repeated until a statement of the call fails (a call of several steps is stopped at the next
					// one), then never again: the runtime rolls its transaction back, and a cancel then would interrupt
					// that ROLLBACK and leave the connection in an aborted transaction
					if (reason != Reason.NONE && !tracker.failed) {
						tracker.cancelAll();
					}
					try {
						Thread.sleep(5);
					} catch (InterruptedException e) {
						return;
					}
				}
			}, "vecdsl-duckdb-watch");
			thread.setDaemon(true);
			thread.start();
		}

		Reason reason() {
			return reason;
		}

		@Override
		public void close() {
			done = true;
			thread.interrupt();
		}
	}

}
