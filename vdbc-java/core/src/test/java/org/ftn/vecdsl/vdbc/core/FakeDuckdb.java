package org.ftn.vecdsl.vdbc.core;

import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.sql.Connection;
import java.sql.Driver;
import java.sql.DriverPropertyInfo;
import java.sql.SQLFeatureNotSupportedException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.function.Function;
import java.util.logging.Logger;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver.Conformance;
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
 * A fake DuckDB driver for the unit tests: it proves the execute path of the core end to end without a vendor
 * instance. The core compiles and loads the generated Java module of the program (DuckdbRuntime and the program
 * class, the real generated code), plans each statement as a MethodHandle, binds and calls it; the generated runtime
 * talks JDBC to a fake {@code jdbc:duckdb:} connection (a dynamic proxy) that answers canned rows. The driver then
 * turns the runtime's return values into raw results (rows, counts, values, nothing), so every result kind of the core
 * is exercised. A runtime refusal (the runtime's UnsupportedFeature) is a RuntimeRefusal, as SPEC 9.4, rule 2 asks.
 */
final class FakeDuckdb implements VendorDriver {

	/** Every SQL text the fake JDBC connection received, and every plan the driver received. */
	static final List<String> SQL = new CopyOnWriteArrayList<>();
	static final List<String> PLANS = new CopyOnWriteArrayList<>();
	/** The label of a statement whose execution fails with a vendor error (null for none). */
	static volatile String FAIL_AT;

	@Override
	public Descriptor descriptor() {
		return new Descriptor("duckdb", "0.0.1-test", "0.1", ">=1.0,<2.0",
				Spi.sdkInfo("org.duckdb:duckdb_jdbc", ">=2.0.0.1,<2.0.1"), Conformance.CORE, null);
	}

	@Override
	public Capabilities.DriverFeatures features() {
		return Spi.driverFeatures(false, Capabilities.TimeoutEnforcement.CORE, true, List.of(), false);
	}

	@Override
	public boolean accepts(String url) {
		return url.startsWith("vecdsl:duckdb:");
	}

	record FakeSession(boolean owned, Object client, Object runtimeClient, List<String> settings) implements Session {
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		registerJdbc();
		Map<Class<?>, Object> clients = new LinkedHashMap<>();
		Function<Class<?>, Object> factory = runtime -> clients.computeIfAbsent(runtime, r -> {
			try {
				Method connect = r.getMethod("connect", Map.class);
				Map<String, Object> args = new LinkedHashMap<>();
				args.put("path", ":memory:");
				return connect.invoke(null, args);
			} catch (ReflectiveOperationException e) {
				throw new IllegalStateException("cannot build the runtime client of " + r.getName(), e);
			}
		});
		return new FakeSession(true, "fake-duckdb-client", factory, List.of());
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		return new FakeSession(false, client, null, List.of());
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		PLANS.add(plan.label());
		if (plan.label() != null && plan.label().equals(FAIL_AT)) {
			throw new IllegalStateException("boom");
		}
		Object value;
		try {
			value = plan.compiled().invoke(session.runtimeClient(), bindings);
		} catch (UnsupportedOperationException e) {
			throw new RuntimeRefusal(e.getMessage(), e);
		} catch (RuntimeException e) {
			throw e;
		} catch (Throwable e) {
			throw new IllegalStateException(e);
		}
		return raw(plan, value);
	}

	@SuppressWarnings("unchecked")
	static RawResult raw(StatementPlan plan, Object value) {
		switch (plan.kind()) {
		case ROWS: {
			List<RawResult.CandidateHit> hits = new ArrayList<>();
			for (Object row : (List<Object>) value) {
				Map<String, Object> fields = new LinkedHashMap<>((Map<String, Object>) row);
				Object key = fields.remove("id");
				Object score = fields.remove("score");
				hits.add(new RawResult.CandidateHit(key, score instanceof Number n ? n.doubleValue() : null, null,
						fields, null, null, null));
			}
			return new RawResult.Hits(hits);
		}
		case COUNT: {
			Map<String, Long> counts = new LinkedHashMap<>();
			((Map<String, Object>) value).forEach((k, v) -> counts.put(k, ((Number) v).longValue()));
			return new RawResult.Counts(counts);
		}
		case VALUE:
			return new RawResult.Value(value);
		default:
			return value == null ? new RawResult.Nothing() : new RawResult.Value(value);
		}
	}

	@Override
	public VendorFailure translate(Throwable error) {
		return new VendorFailure("VE000", false, error.getClass().getSimpleName(), String.valueOf(error.getMessage()));
	}

	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		return true;
	}

	@Override
	public String serverVersion(Session session) {
		return null;
	}

	@Override
	public void close(Session session) {
		// nothing to release
	}

	// ------------------------------------------------------------------------------------------------ fake JDBC

	private static volatile boolean registered;

	static synchronized void registerJdbc() {
		if (registered) {
			return;
		}
		try {
			java.sql.DriverManager.registerDriver(new Jdbc());
		} catch (java.sql.SQLException e) {
			throw new IllegalStateException(e);
		}
		registered = true;
	}

	/** A java.sql.Driver for jdbc:duckdb: whose connection answers canned rows. */
	static final class Jdbc implements Driver {
		@Override
		public Connection connect(String url, Properties info) {
			return url.startsWith("jdbc:duckdb:") ? connection() : null;
		}

		@Override
		public boolean acceptsURL(String url) {
			return url.startsWith("jdbc:duckdb:");
		}

		@Override
		public DriverPropertyInfo[] getPropertyInfo(String url, Properties info) {
			return new DriverPropertyInfo[0];
		}

		@Override
		public int getMajorVersion() {
			return 2;
		}

		@Override
		public int getMinorVersion() {
			return 0;
		}

		@Override
		public boolean jdbcCompliant() {
			return false;
		}

		@Override
		public Logger getParentLogger() throws SQLFeatureNotSupportedException {
			throw new SQLFeatureNotSupportedException();
		}
	}

	private static <T> T proxy(Class<T> type, java.lang.reflect.InvocationHandler handler) {
		return type.cast(Proxy.newProxyInstance(FakeDuckdb.class.getClassLoader(), new Class<?>[] {type}, handler));
	}

	private static Object defaultValue(Class<?> type) {
		if (type == boolean.class) {
			return false;
		}
		if (type == int.class) {
			return 0;
		}
		if (type == long.class) {
			return 0L;
		}
		return null;
	}

	static Connection connection() {
		return proxy(Connection.class, (p, method, args) -> switch (method.getName()) {
		case "createStatement" -> proxy(java.sql.Statement.class, (q, m, a) -> {
			if (m.getName().equals("execute")) {
				SQL.add(String.valueOf(a[0]));
				return false;
			}
			return defaultValue(m.getReturnType());
		});
		case "prepareStatement" -> prepared(String.valueOf(args[0]));
		case "isClosed" -> false;
		case "toString" -> "FakeDuckdbConnection";
		case "hashCode" -> System.identityHashCode(p);
		case "equals" -> p == args[0];
		default -> defaultValue(method.getReturnType());
		});
	}

	/** The canned answer of one SQL text: rows of JSON strings, or an update count. */
	static java.sql.PreparedStatement prepared(String sql) {
		SQL.add(sql);
		boolean query = sql.startsWith("WITH") || sql.startsWith("SELECT");
		List<String> rows = new ArrayList<>();
		if (sql.contains("to_json(count(*))")) {
			rows.add("3");
		} else if (query) {
			rows.add("{\"id\":1,\"score\":0.98,\"title\":\"one\"}");
			rows.add("{\"id\":2,\"score\":0.75,\"title\":\"two\"}");
		}
		return proxy(java.sql.PreparedStatement.class, (p, method, args) -> switch (method.getName()) {
		case "execute" -> query;
		case "getResultSet" -> resultSet(rows);
		case "getLargeUpdateCount" -> 1L;
		case "toString" -> "FakePreparedStatement";
		case "hashCode" -> System.identityHashCode(p);
		case "equals" -> p == args[0];
		default -> defaultValue(method.getReturnType());
		});
	}

	static java.sql.ResultSet resultSet(List<String> rows) {
		int[] position = {-1};
		java.sql.ResultSetMetaData meta = proxy(java.sql.ResultSetMetaData.class,
				(p, m, a) -> m.getName().equals("getColumnCount") ? 1 : defaultValue(m.getReturnType()));
		return proxy(java.sql.ResultSet.class, (p, method, args) -> switch (method.getName()) {
		case "next" -> ++position[0] < rows.size();
		case "getString" -> rows.get(position[0]);
		case "getLong" -> Long.parseLong(rows.get(position[0]));
		case "getMetaData" -> meta;
		case "toString" -> "FakeResultSet";
		case "hashCode" -> System.identityHashCode(p);
		case "equals" -> p == args[0];
		default -> defaultValue(method.getReturnType());
		});
	}

	static Throwable unwrap(Throwable e) {
		return e instanceof InvocationTargetException i && i.getCause() != null ? i.getCause() : e;
	}
}
