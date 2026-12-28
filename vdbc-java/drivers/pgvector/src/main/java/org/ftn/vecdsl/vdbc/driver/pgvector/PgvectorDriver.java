/*
 * vecdsl-driver-pgvector for Java (io.github.evolvec.vecdsl:vecdsl-driver-pgvector 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.pgvector;

import java.lang.invoke.MethodHandle;
import java.lang.reflect.InvocationHandler;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.net.URI;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Function;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.driver.pgvector.runtime.PgvectorRuntime;
import org.ftn.vecdsl.vdbc.spi.Descriptor;
import org.ftn.vecdsl.vdbc.spi.ExecutionContext;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.RuntimeRefusal;
import org.ftn.vecdsl.vdbc.spi.Session;
import org.ftn.vecdsl.vdbc.spi.Spi;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorDriver;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;
import org.postgresql.core.BaseConnection;
import org.postgresql.core.TransactionState;

/**
 * The VDBC 0.1 vendor driver for PostgreSQL with pgvector in Java, through the PostgreSQL JDBC driver (pgjdbc).
 *
 * <p>
 * The driver implements the SPI of SPEC 9.1. It runs the generated statement methods the core hands it in each plan
 * and holds no mapping from vecDSL to SQL. It ships the generated Java runtime library byte for byte, in the package
 * {@code org.ftn.vecdsl.vdbc.driver.pgvector.runtime} instead of the program's (vdbc-java/drivers/tools/sync_runtime.py),
 * and the same source as the resource {@code META-INF/vecdsl/runtime/PgvectorRuntime.java}, against which the core
 * compares the runtime of every generated module (SPEC 9.1, D22).
 *
 * <p>
 * Where the driver adds code, and why (everything else is the generated code and its runtime), as in the Python driver:
 * <ul>
 * <li>URL {@code vecdsl:pgvector:postgresql://<user>@<host>:<port>/<database>[?<pgjdbc options>]} and the option
 * {@code passwordEnv}: the generated program reads VECDSL_PGVECTOR_URL and VECDSL_PGVECTOR_PASSWORD from the
 * environment; a VDBC connection takes the URI from the URL and the password from the variable {@code passwordEnv}
 * names (default VECDSL_PGVECTOR_PASSWORD), through the connection's resolver (SPEC 6.1, 6.3, 10). An unset variable
 * means no password, as in the generated programs. The runtime's {@code Client} reads the password with
 * {@code System.getenv} in its constructor, so the driver sets the field from the resolver.</li>
 * <li>One connection table per VDBC connection: the runtime's {@code Client} holds one JDBC connection per database
 * the program names; the table is shared by the shipped runtime's {@code Client} and the {@code Client} of every
 * generated module, adopted with the same endpoint, so a program's databases are opened once per VDBC
 * connection, by the generated code.</li>
 * <li>{@code wrap}: the runtime's {@code Client} adopted over the application's pgjdbc connection, seated in the
 * connection table for its database; autocommit switched on (the runtime runs every statement in its own BEGIN ...
 * COMMIT) and the runtime's {@code CREATE EXTENSION IF NOT EXISTS vector}, both reported (SPEC 6.3, item 3).</li>
 * <li>Hits: the key field and {@code score} taken out of each row's JSON object (SPEC 9.3).</li>
 * <li>Timeout and cancellation through the SDK: every JDBC statement the runtime opens is tracked;
 * {@code java.sql.Statement.cancel()} stops it at the deadline (VT000) or on {@code cancel()} (VT002, by the core), and
 * {@code setQueryTimeout} bounds each statement as a backstop one second after the deadline. PostgreSQL answers
 * SQLSTATE 57014; the runtime rolls the statement's transaction back, and the driver rolls back what a stopped call left
 * open.</li>
 * <li>{@code translate}: the SQLSTATE of the SQLException in the cause chain to a VDBC code; the message, the SQLSTATE and
 * the exception stay the vendor's (SPEC 8.3).</li>
 * </ul>
 * Not offered: the connection's environment resolver for {@code env("V")} in program text.
 */
public final class PgvectorDriver implements VendorDriver {

	public static final String VERSION = "0.1.0";
	public static final String VENDOR = "pgvector";
	public static final String ARTIFACT = "org.postgresql:postgresql";
	/** The version the generated pom.xml pins (sdk.java.version of pgvector.properties), as a Maven range. */
	public static final String SUPPORTED = "[42.7.14]";
	/** The variable the generated programs read the password from; {@code passwordEnv} names another one. */
	public static final String DEFAULT_PASSWORD_ENV = "VECDSL_PGVECTOR_PASSWORD";
	/** What wrap may change on the application's connection (SPEC 6.3, item 3), as in the Python driver. */
	static final List<String> SESSION_SETTINGS = List.of("autocommit", "extension vector");
	static final String PREFIX = "vecdsl:pgvector:";
	static final List<String> OPTIONS = List.of("passwordEnv");
	static final List<String> WRAP_OPTIONS = List.of("passwordEnv");
	static final Set<String> CONFLICT = Set.of("23505", "42P07", "42710", "42P04", "42723");
	static final Set<String> MISSING = Set.of("42P01", "42704", "3D000", "42883", "3F000");
	static final Set<String> TRANSIENT = Set.of("40001", "40P01", "53300", "55P03");
	/** SQLSTATE class 08 at connect: unable to establish (08001) and rejected (08004) are VN000, not VN001. */
	static final Set<String> CANNOT_CONNECT = Set.of("08001", "08004");
	static final String CANCELLED = "57014";

	@Override
	public Descriptor descriptor() {
		return new Descriptor(VENDOR, VERSION, "0.1", ">=1.0,<2.0", sdk(), Driver.Conformance.EXECUTE, null);
	}

	/**
	 * pgjdbc's jar has no pom.properties, and its manifest names it neither by Implementation-Title nor by the
	 * Bundle-SymbolicName the core's lookup expects (org.postgresql.jdbc): the installed version is read from the
	 * manifest of the jar that holds org.postgresql.Driver.
	 */
	static Driver.SdkInfo sdk() {
		Driver.SdkInfo declared = Spi.sdkInfo(ARTIFACT, SUPPORTED);
		if (declared.installed() != null) {
			return declared;
		}
		return new Driver.SdkInfo(ARTIFACT, Versions.installed("org.postgresql.Driver", PgvectorDriver.class), SUPPORTED);
	}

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
		return part.startsWith("postgresql://") || part.startsWith("postgres://");
	}

	/** VN003 when pgjdbc is missing or outside the pinned range (SPEC 5, item 3). */
	static void checkSdk() {
		Driver.SdkInfo sdk = sdk();
		if (sdk.installed() == null) {
			throw Spi.driverError("VN003", "the PostgreSQL JDBC driver (" + ARTIFACT + ") is not installed (the driver "
					+ "supports " + SUPPORTED + ")", null);
		}
		if (!Versions.inRange(sdk.installed(), SUPPORTED)) {
			throw Spi.driverError("VN003", "the PostgreSQL JDBC driver " + sdk.installed() + " is not supported (the "
					+ "driver supports " + ARTIFACT + " " + SUPPORTED + ")", null);
		}
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		if (!accepts(url)) {
			throw Spi.driverError("VN000", "not a pgvector URL: " + url
					+ " (vecdsl:pgvector:postgresql://<user>@<host>:<port>/<database>)", null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "unknown pgvector connection options " + unknown + "; known: " + OPTIONS, null);
		}
		checkSdk();
		Object named = given.get("passwordEnv");
		String variable = named == null || String.valueOf(named).isEmpty() ? DEFAULT_PASSWORD_ENV : String.valueOf(named);
		String password = env.apply(variable);
		PgvectorRuntime.Client own;
		Map<String, Object> args = new LinkedHashMap<>();
		args.put("url", url.substring(PREFIX.length()));
		args.put("password_variable", variable);
		try {
			own = PgvectorRuntime.connect(args);
		} catch (IllegalArgumentException e) {
			// the runtime's own URI checks: the scheme, no password in the URI
			throw Spi.driverError("VN000", e.getMessage(), e);
		}
		Adopt.set(own, "password", password);
		Tracker tracker = new Tracker();
		Connections table = new Connections(tracker);
		Adopt.set(own, "connections", table);
		java.sql.Connection primary;
		try {
			Adopt.call(own, "connection", null);
			primary = table.raw((String) Adopt.get(own, "database"));
		} catch (IllegalStateException e) {
			throw Spi.driverError("VN000", e.getMessage(), e.getCause() != null ? e.getCause() : e);
		}
		return new PgSession(true, primary, own, table, tracker, List.of());
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		BaseConnection connection = pgConnection(client);
		if (connection == null) {
			throw Spi.driverError("VN004", "a pgvector connection wraps a java.sql.Connection of the PostgreSQL JDBC driver "
					+ "(jdbc:postgresql:), not " + (client == null ? "null" : client.getClass().getName()), null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(WRAP_OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "a wrapped pgvector connection takes only " + WRAP_OPTIONS + " (for the other "
					+ "databases a program opens), got " + unknown, null);
		}
		checkSdk();
		java.sql.Connection application = (java.sql.Connection) client;
		List<String> changed = new ArrayList<>();
		String host;
		int port;
		String user;
		String database;
		try {
			if (application.isClosed()) {
				throw Spi.driverError("VN000", "the PostgreSQL connection to wrap is closed", null);
			}
			if (connection.getTransactionState() != TransactionState.IDLE) {
				throw Spi.driverError("VN000", "the application's connection is inside a transaction; every generated "
						+ "statement runs in its own BEGIN ... COMMIT, so wrap an idle connection", null);
			}
			if (!application.getAutoCommit()) {
				application.setAutoCommit(true);
				changed.add("autocommit");
			}
			boolean installed;
			try (Statement s = application.createStatement();
					java.sql.ResultSet r = s.executeQuery("SELECT 1 FROM pg_extension WHERE extname = 'vector'")) {
				installed = r.next();
			}
			if (!installed) {
				try (Statement s = application.createStatement()) {
					s.execute("CREATE EXTENSION IF NOT EXISTS vector");
				}
				changed.add("extension vector");
			}
			URI endpoint = URI.create(application.getMetaData().getURL().substring("jdbc:".length()));
			host = endpoint.getHost() == null ? "127.0.0.1" : endpoint.getHost();
			port = endpoint.getPort() < 0 ? 5432 : endpoint.getPort();
			user = application.getMetaData().getUserName();
			database = application.getCatalog();
		} catch (SQLException e) {
			throw Spi.driverError("VN000", "the PostgreSQL connection to wrap cannot be prepared: " + e.getMessage(), e);
		}
		Object named = given.get("passwordEnv");
		String variable = named == null || String.valueOf(named).isEmpty() ? DEFAULT_PASSWORD_ENV : String.valueOf(named);
		Tracker tracker = new Tracker();
		Connections table = new Connections(tracker);
		table.seat(database, application);
		Object adopted = Adopt.allocate(PgvectorRuntime.Client.class);
		Adopt.set(adopted, "host", host);
		Adopt.set(adopted, "port", port);
		Adopt.set(adopted, "user", user);
		Adopt.set(adopted, "database", database);
		Adopt.set(adopted, "query", null);
		// pgjdbc does not expose the password the application connected with; another database a program opens
		// takes the password of passwordEnv (read from the process environment: SPI wrap has no resolver)
		Adopt.set(adopted, "password", System.getenv(variable));
		Adopt.set(adopted, "connections", table);
		return new PgSession(false, application, (PgvectorRuntime.Client) adopted, table, tracker, changed);
	}

	/** The pgjdbc connection behind an application's java.sql.Connection (a pool's proxy included), or null. */
	static BaseConnection pgConnection(Object client) {
		if (client instanceof BaseConnection base) {
			return base;
		}
		if (client instanceof java.sql.Connection c) {
			try {
				if (c.isWrapperFor(BaseConnection.class)) {
					return c.unwrap(BaseConnection.class);
				}
			} catch (SQLException e) {
				return null;
			}
		}
		return null;
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		PgSession pg = (PgSession) session;
		pg.tracker.start(context.timeoutMillis());
		Watch watch = new Watch(context, pg.tracker);
		Object raw;
		try {
			MethodHandle compiled = plan.compiled();
			raw = compiled.invoke(pg.runtimeClient(), bindings);
		} catch (UnsupportedOperationException refusal) {
			if (Adopt.isRuntimeRefusal(refusal)) {
				throw new RuntimeRefusal(refusal.getMessage(), refusal);
			}
			throw refusal;
		} catch (RuntimeException failure) {
			SQLException sql = Adopt.sqlCause(failure);
			boolean stopped = sql != null && CANCELLED.equals(sql.getSQLState());
			if (watch.reason() == Watch.Reason.TIMEOUT || (stopped && watch.reason() == Watch.Reason.NONE
					&& pg.tracker.pastDeadline())) {
				throw Spi.driverError("VT000", "the statement exceeded its timeout of " + context.timeoutMillis()
						+ " ms (PostgreSQL: " + firstLine(failure.getMessage()) + ")", failure);
			}
			throw failure;
		} catch (Error error) {
			throw error;
		} catch (Throwable other) {
			throw new IllegalStateException(other.getMessage(), other);
		} finally {
			watch.close();
			pg.tracker.stop();
			if (watch.reason() != Watch.Reason.NONE || pg.tracker.failed) {
				for (java.sql.Connection c : pg.table.raws()) {
					endAborted(c);
				}
			}
		}
		return Raw.adapt(plan, raw, false);
	}

	static String firstLine(String text) {
		return text == null ? "" : text.lines().findFirst().orElse("");
	}

	/**
	 * After a call stopped at its deadline or by cancel(), or a failed one: roll back a transaction the runtime may have
	 * left open. The runtime's own ROLLBACK runs on the connection the failure came from; when the cancel arrived as that
	 * ROLLBACK started, the connection would stay in a failed transaction for the next statement ("current transaction
	 * is aborted", the same race as on DuckDB). pgjdbc reports the transaction state of each connection.
	 */
	static void endAborted(java.sql.Connection connection) {
		try {
			if (connection.isClosed()) {
				return;
			}
			BaseConnection base = pgConnection(connection);
			if (base == null || base.getTransactionState() == TransactionState.IDLE) {
				return;
			}
			try (Statement statement = connection.createStatement()) {
				statement.execute("ROLLBACK");
			}
		} catch (SQLException e) {
			// a connection that is gone: the next statement reports it
		}
	}

	@Override
	public VendorFailure translate(Throwable error) {
		SQLException sql = Adopt.sqlCause(error);
		String message = String.valueOf(error.getMessage());
		String state = sql == null ? null : sql.getSQLState();
		if (state != null && !state.isEmpty()) {
			if (CONFLICT.contains(state)) {
				return new VendorFailure("VE002", false, state, message);
			}
			if (MISSING.contains(state)) {
				return new VendorFailure("VE003", false, state, message);
			}
			if (TRANSIENT.contains(state)) {
				return new VendorFailure("VE001", true, state, message);
			}
			if (CANNOT_CONNECT.contains(state)) {
				return new VendorFailure("VN000", true, state, message);
			}
			if (state.startsWith("08") || Set.of("57P01", "57P02", "57P03").contains(state)) {
				return new VendorFailure("VN001", true, state, message);
			}
			return new VendorFailure("VE000", false, state, message);
		}
		String code = sql != null ? sql.getClass().getSimpleName() : error.getClass().getSimpleName();
		String lowered = message.toLowerCase(Locale.ROOT);
		if (lowered.contains("cannot connect")) {
			return new VendorFailure("VN000", true, code, message);
		}
		if (lowered.contains("connection has been closed") || lowered.contains("this connection has been closed")) {
			return new VendorFailure("VN001", true, code, message);
		}
		return new VendorFailure("VE000", false, code, message);
	}

	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		PgSession pg = (PgSession) session;
		if (pg.closed) {
			return false;
		}
		try (Statement statement = pg.client.createStatement()) {
			if (timeoutMs != null && timeoutMs > 0) {
				statement.setQueryTimeout(Math.max(1, (timeoutMs + 999) / 1000));
			}
			statement.execute("SELECT 1");
			return true;
		} catch (SQLException | RuntimeException e) {
			return false;
		}
	}

	/** PostgreSQL's server_version and the installed pgvector version, for example "18.6; pgvector 0.8.6". */
	@Override
	public String serverVersion(Session session) {
		PgSession pg = (PgSession) session;
		try (Statement statement = pg.client.createStatement();
				java.sql.ResultSet r = statement.executeQuery("SELECT current_setting('server_version'), (SELECT extversion "
						+ "FROM pg_extension WHERE extname = 'vector')")) {
			if (!r.next()) {
				return null;
			}
			String vector = r.getString(2);
			return vector == null ? r.getString(1) : r.getString(1) + "; pgvector " + vector;
		} catch (SQLException e) {
			return null;
		}
	}

	@Override
	public void close(Session session) {
		PgSession pg = (PgSession) session;
		if (pg.closed) {
			return;
		}
		pg.closed = true;
		pg.clients.clear();
		if (pg.owned) {
			pg.own.close();
			return;
		}
		// a wrapped connection: close what the program opened, never the application's connection
		for (String name : pg.table.names()) {
			if (pg.table.raw(name) != pg.client) {
				pg.table.closeOne(name);
			}
		}
	}

	// ------------------------------------------------------------------------------------------------ the session

	/**
	 * The vendor client is the primary JDBC connection (what unwrap() returns); the runtime client is a function from
	 * each generated module's runtime class to that module's runtime Client, adopted with the same endpoint and the
	 * same connection table.
	 */
	static final class PgSession implements Session {
		final boolean owned;
		final java.sql.Connection client;
		final PgvectorRuntime.Client own;
		final Connections table;
		final Tracker tracker;
		final List<String> settings;
		final Map<Class<?>, Object> clients = new ConcurrentHashMap<>();
		final Function<Class<?>, Object> factory;
		volatile boolean closed;

		PgSession(boolean owned, java.sql.Connection client, PgvectorRuntime.Client own, Connections table, Tracker tracker,
				List<String> settings) {
			this.owned = owned;
			this.client = client;
			this.own = own;
			this.table = table;
			this.tracker = tracker;
			this.settings = List.copyOf(settings);
			this.factory = runtime -> clients.computeIfAbsent(runtime, this::adoptClient);
		}

		private Object adoptClient(Class<?> runtime) {
			if (closed) {
				throw new IllegalStateException("the pgvector session is closed");
			}
			if (runtime == PgvectorRuntime.class) {
				return own;
			}
			Class<?> type = Adopt.nested(runtime, "Client");
			Object adopted = Adopt.allocate(type);
			for (String field : List.of("host", "port", "user", "database", "query", "password")) {
				Adopt.set(adopted, field, Adopt.get(own, field));
			}
			Adopt.set(adopted, "connections", table);
			return adopted;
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

	/**
	 * The runtime's connection table (database name to JDBC connection), shared by every runtime Client of one VDBC
	 * connection. The generated code calls {@code connections.computeIfAbsent(name, opener)} and
	 * {@code connections.remove(name)}: each connection the opener makes is kept as it is (for the driver's own use:
	 * rollback, isValid) and handed to the runtime as a tracking proxy, so a deadline or cancel() reaches every
	 * statement the runtime runs.
	 */
	static final class Connections extends LinkedHashMap<String, java.sql.Connection> {
		private static final long serialVersionUID = 1L;
		private final transient Tracker tracker;
		private final transient Map<String, java.sql.Connection> raw = new LinkedHashMap<>();

		Connections(Tracker tracker) {
			this.tracker = tracker;
		}

		/** The application's connection of a wrapped session, for its database. */
		synchronized void seat(String name, java.sql.Connection connection) {
			raw.put(name, connection);
			super.put(name, tracker.proxy(connection));
		}

		@Override
		public synchronized java.sql.Connection computeIfAbsent(String key,
				Function<? super String, ? extends java.sql.Connection> opener) {
			java.sql.Connection found = super.get(key);
			if (found != null) {
				return found;
			}
			java.sql.Connection opened = opener.apply(key);
			raw.put(key, opened);
			java.sql.Connection proxy = tracker.proxy(opened);
			super.put(key, proxy);
			return proxy;
		}

		@Override
		public synchronized java.sql.Connection remove(Object key) {
			raw.remove(key);
			return super.remove(key);
		}

		@Override
		public synchronized void clear() {
			raw.clear();
			super.clear();
		}

		synchronized java.sql.Connection raw(String name) {
			return raw.get(name);
		}

		synchronized List<java.sql.Connection> raws() {
			return new ArrayList<>(raw.values());
		}

		synchronized List<String> names() {
			return new ArrayList<>(raw.keySet());
		}

		synchronized void closeOne(String name) {
			java.sql.Connection c = raw.remove(name);
			super.remove(name);
			if (c != null) {
				try {
					c.close();
				} catch (SQLException e) {
					// closed already
				}
			}
		}

		@Override
		public boolean equals(Object other) {
			return this == other;
		}

		@Override
		public int hashCode() {
			return System.identityHashCode(this);
		}
	}

	/**
	 * The JDBC statements the runtime opened and has not closed yet, with the SQL each runs, so a deadline or cancel()
	 * can stop them; each statement gets setQueryTimeout one second after the call's deadline as a backstop.
	 */
	static final class Tracker {
		final Map<Statement, String> open = new ConcurrentHashMap<>();
		/** Set when an execute of a tracked statement failed (the cancel took effect, or the vendor failed). */
		volatile boolean failed;
		private volatile long deadline = Long.MAX_VALUE;
		private static final java.util.regex.Pattern CLEANUP = java.util.regex.Pattern
				.compile("^\\s*(ROLLBACK|COMMIT)\\b", java.util.regex.Pattern.CASE_INSENSITIVE);

		void start(long timeoutMillis) {
			failed = false;
			deadline = timeoutMillis > 0 ? System.nanoTime() + timeoutMillis * 1_000_000L : Long.MAX_VALUE;
		}

		void stop() {
			deadline = Long.MAX_VALUE;
		}

		boolean pastDeadline() {
			return deadline != Long.MAX_VALUE && System.nanoTime() >= deadline;
		}

		java.sql.Connection proxy(java.sql.Connection connection) {
			InvocationHandler handler = (proxy, method, args) -> {
				Object result = invoke(connection, method, args);
				if (result instanceof Statement statement
						&& method.getName().matches("createStatement|prepareStatement|prepareCall")) {
					String sql = args != null && args.length > 0 && args[0] instanceof String text ? text : "";
					return track(statement, sql);
				}
				return result;
			};
			return (java.sql.Connection) Proxy.newProxyInstance(java.sql.Connection.class.getClassLoader(),
					new Class<?>[] {java.sql.Connection.class}, handler);
		}

		private Statement track(Statement statement, String sql) throws SQLException {
			open.put(statement, sql);
			long left = deadline;
			if (left != Long.MAX_VALUE) {
				long millis = Math.max(1, (left - System.nanoTime()) / 1_000_000L) + 1000;
				statement.setQueryTimeout((int) Math.max(1, (millis + 999) / 1000));
			}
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
		 * Statement.cancel() on every statement the runtime has open, except its own ROLLBACK and COMMIT (cancelling
		 * the ROLLBACK after a stopped step would leave the connection in a failed transaction). pgjdbc's cancel()
		 * does nothing for a statement that is not running.
		 */
		int cancelAll() {
			int cancelled = 0;
			for (Map.Entry<Statement, String> entry : open.entrySet()) {
				if (CLEANUP.matcher(entry.getValue()).find()) {
					continue;
				}
				try {
					entry.getKey().cancel();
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
					// repeated until a statement of the call fails (a call of several steps is stopped at the next one),
					// then never again: the runtime rolls its transaction back
					if (reason != Reason.NONE && !tracker.failed) {
						tracker.cancelAll();
					}
					try {
						Thread.sleep(5);
					} catch (InterruptedException e) {
						return;
					}
				}
			}, "vecdsl-pgvector-watch");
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
