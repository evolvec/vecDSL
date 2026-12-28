/*
 * vecdsl-driver-oracledb for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.oracledb;

import java.lang.reflect.Proxy;
import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CopyOnWriteArrayList;

/**
 * A small stand-in for a connection of the Oracle JDBC thin driver, for the driver's tests without an Oracle server (the
 * Java counterpart of the Python driver's tests/fake_oracle.py). It records every statement, answers the queries whose
 * text contains a registered fragment with canned JSON rows, answers the transaction probe of wrap, raises SQLException
 * with real ORA- codes, and models a break: a statement whose text contains the slow fragment blocks until
 * Statement.cancel() (or its query timeout) and then fails with ORA-01013. It is not an SQL engine: anything else
 * returns no rows (a query) or no changed rows (DML, DDL, PL/SQL).
 */
final class FakeOracle {

	static final String VERSION = "Oracle AI Database 26ai Free Release 23.26.3.0.0 - Develop, Learn, and Run for Free\n"
			+ "Version 23.26.3.0.0";

	final String url;
	final String user;
	final List<String> statements = new CopyOnWriteArrayList<>();
	/** The setter of each bound value, in order. */
	final List<String> setters = new ArrayList<>();
	final List<List<Object>> binds = new CopyOnWriteArrayList<>();
	final List<Integer> queryTimeouts = new CopyOnWriteArrayList<>();
	final Map<String, List<String>> answers = new LinkedHashMap<>();
	volatile String slow;
	volatile boolean autoCommit = true;
	volatile boolean closed;
	volatile boolean transaction;
	volatile int commits;
	volatile int rollbacks;
	volatile int cancels;

	FakeOracle(String url, String user) {
		this.url = url;
		this.user = user;
	}

	/**
	 * The fake's entry in DriverManager: it accepts the thin driver's URLs and answers with the fake connection of the
	 * running case, or raises the case's connect error; the properties of the last connect are kept.
	 */
	static final class Driver implements java.sql.Driver {
		volatile FakeOracle current;
		volatile SQLException refuse;
		volatile java.util.Properties last;

		@Override
		public Connection connect(String url, java.util.Properties info) throws SQLException {
			if (!acceptsURL(url)) {
				return null;
			}
			last = info;
			if (refuse != null) {
				throw refuse;
			}
			if (current == null || !url.equals(current.url)) {
				throw ora(12541, "Cannot connect. No listener at " + url);
			}
			return current.connection();
		}

		@Override
		public boolean acceptsURL(String url) {
			return url != null && url.startsWith("jdbc:oracle:thin:@//");
		}

		@Override
		public java.sql.DriverPropertyInfo[] getPropertyInfo(String url, java.util.Properties info) {
			return new java.sql.DriverPropertyInfo[0];
		}

		@Override
		public int getMajorVersion() {
			return 0;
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
		public java.util.logging.Logger getParentLogger() throws java.sql.SQLFeatureNotSupportedException {
			throw new java.sql.SQLFeatureNotSupportedException();
		}
	}

	static SQLException ora(int number, String text) {
		return new SQLException(String.format(java.util.Locale.ROOT, "ORA-%05d: %s", number, text),
				number == 1013 ? "72000" : number == 942 ? "42000" : "99999", number);
	}

	Connection connection() {
		return (Connection) Proxy.newProxyInstance(Connection.class.getClassLoader(), new Class<?>[] {Connection.class},
				(proxy, method, args) -> switch (method.getName()) {
				case "getMetaData" -> metaData();
				case "setAutoCommit" -> {
					autoCommit = (Boolean) args[0];
					yield null;
				}
				case "getAutoCommit" -> autoCommit;
				case "commit" -> {
					commits++;
					transaction = false;
					yield null;
				}
				case "rollback" -> {
					rollbacks++;
					transaction = false;
					yield null;
				}
				case "close" -> {
					closed = true;
					yield null;
				}
				case "isClosed" -> closed;
				case "isValid" -> !closed;
				case "createStatement" -> statement(null);
				case "prepareStatement" -> statement((String) args[0]);
				case "setTransactionIsolation", "clearWarnings" -> null;
				case "getTransactionIsolation" -> Connection.TRANSACTION_READ_COMMITTED;
				case "unwrap" -> null;
				case "isWrapperFor" -> false;
				case "hashCode" -> System.identityHashCode(proxy);
				case "equals" -> proxy == args[0];
				case "toString" -> "FakeOracle(" + url + ")";
				default -> throw new SQLException("FakeOracle: " + method.getName() + " is not modelled");
				});
	}

	private DatabaseMetaData metaData() {
		return (DatabaseMetaData) Proxy.newProxyInstance(DatabaseMetaData.class.getClassLoader(),
				new Class<?>[] {DatabaseMetaData.class}, (proxy, method, args) -> switch (method.getName()) {
				case "getURL" -> url;
				case "getUserName" -> user;
				case "getDatabaseProductVersion" -> VERSION;
				case "getDatabaseProductName" -> "Oracle";
				default -> throw new SQLException("FakeOracle metadata: " + method.getName() + " is not modelled");
				});
	}

	private Statement statement(String prepared) {
		final Object[] state = {prepared, null, -1, Boolean.FALSE, 0};
		// state: sql, result rows, update count, cancelled, query timeout
		List<Object> bound = new ArrayList<>();
		Class<?> type = prepared == null ? Statement.class : PreparedStatement.class;
		return (Statement) Proxy.newProxyInstance(type.getClassLoader(), new Class<?>[] {type}, (proxy, method, args) -> {
			String name = method.getName();
			if (name.startsWith("set") && args != null && args.length >= 2 && args[0] instanceof Integer index
					&& !name.equals("setQueryTimeout")) {
				while (bound.size() < index) {
					bound.add(null);
				}
				bound.set(index - 1, name.equals("setNull") ? null : args[1]);
				setters.add(name);
				return null;
			}
			switch (name) {
			case "setQueryTimeout":
				state[4] = args[0];
				queryTimeouts.add((Integer) args[0]);
				return null;
			case "getQueryTimeout":
				return state[4];
			case "cancel":
				state[3] = Boolean.TRUE;
				cancels++;
				return null;
			case "close":
				return null;
			case "getUpdateCount":
				return state[2];
			case "getResultSet":
				return rows(cast(state[1]));
			case "execute":
			case "executeQuery":
			case "executeUpdate": {
				String sql = args != null && args.length > 0 ? (String) args[0] : (String) state[0];
				statements.add(sql);
				binds.add(new ArrayList<>(bound));
				if (closed) {
					throw ora(17008, "Closed Connection");
				}
				if (sql.contains("LOCAL_TRANSACTION_ID")) {
					state[1] = transaction ? List.of("7.1.42") : java.util.Collections.singletonList((String) null);
					return name.equals("executeQuery") ? rows(cast(state[1])) : Boolean.TRUE;
				}
				String hold = slow;
				if (hold != null && sql.contains(hold)) {
					transaction = true;
					long limit = (Integer) state[4] > 0 ? System.nanoTime() + (Integer) state[4] * 1_000_000_000L
							: Long.MAX_VALUE;
					while (!(Boolean) state[3] && System.nanoTime() < limit) {
						Thread.sleep(5);
					}
					throw ora(1013, "user requested cancel of current operation");
				}
				if (sql.contains("missing_table")) {
					throw ora(942, "table or view \"VECDSL\".\"MISSING_TABLE\" does not exist");
				}
				for (Map.Entry<String, List<String>> answer : answers.entrySet()) {
					if (sql.contains(answer.getKey())) {
						state[1] = answer.getValue();
						state[2] = -1;
						return name.equals("executeQuery") ? rows(answer.getValue()) : Boolean.TRUE;
					}
				}
				boolean query = sql.strip().toUpperCase(java.util.Locale.ROOT).startsWith("SELECT")
						|| sql.strip().toUpperCase(java.util.Locale.ROOT).startsWith("WITH");
				if (query) {
					state[1] = List.of();
					state[2] = -1;
					return name.equals("executeQuery") ? rows(List.of()) : Boolean.TRUE;
				}
				transaction = !autoCommit;
				state[1] = null;
				state[2] = 0;
				return name.equals("executeUpdate") ? 0 : Boolean.FALSE;
			}
			case "unwrap":
				return null;
			case "isWrapperFor":
				return false;
			case "hashCode":
				return System.identityHashCode(proxy);
			case "equals":
				return proxy == args[0];
			case "toString":
				return "FakeOracle statement";
			default:
				throw new SQLException("FakeOracle statement: " + name + " is not modelled");
			}
		});
	}

	@SuppressWarnings("unchecked")
	private static List<String> cast(Object rows) {
		return rows == null ? List.of() : (List<String>) rows;
	}

	private static ResultSet rows(List<String> rows) {
		final int[] at = {-1};
		return (ResultSet) Proxy.newProxyInstance(ResultSet.class.getClassLoader(), new Class<?>[] {ResultSet.class},
				(proxy, method, args) -> switch (method.getName()) {
				case "next" -> ++at[0] < rows.size();
				case "getString" -> rows.get(at[0]);
				case "close" -> null;
				case "wasNull" -> rows.get(at[0]) == null;
				case "hashCode" -> System.identityHashCode(proxy);
				case "equals" -> proxy == args[0];
				default -> throw new SQLException("FakeOracle result set: " + method.getName() + " is not modelled");
				});
	}
}
