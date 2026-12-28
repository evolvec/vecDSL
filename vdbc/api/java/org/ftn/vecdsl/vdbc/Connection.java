/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

import java.util.Map;

/**
 * One target, one vendor client, one coverage index (SPEC 6.3). A connection and the prepared statements, results and
 * result sets it produced are used from one thread at a time (SPEC 6.3, item 12); the registry and the module cache
 * are shared by every thread. {@link PreparedStatement#cancel()} is the one method another thread may call.
 */
public interface Connection extends AutoCloseable {

	/** SPEC 6.4, Rejection (D9). Default ALLOW: concealed constructs appear in the provenance only. */
	enum ConcealedPolicy {
		ALLOW, WARN, DENY
	}

	/**
	 * Options of {@link #prepare(String, PrepareOptions)}. nativeScore true raises VdbcException.Capability (VC007) when
	 * the driver does not declare features().nativeScore() (D8).
	 */
	record PrepareOptions(ConcealedPolicy concealed, boolean nativeScore) {
		public static final PrepareOptions DEFAULT = new PrepareOptions(ConcealedPolicy.ALLOW, false);
	}

	String target();

	Capabilities capabilities();

	/**
	 * SPEC 6.4. The toolchain runs in-process (SPEC 3.3, D16).
	 *
	 * @throws VdbcException.Prepare when the program has an error (the editor's errors, plus VC004)
	 */
	PreparedStatement prepare(String text, PrepareOptions options);

	default PreparedStatement prepare(String text) {
		return prepare(text, PrepareOptions.DEFAULT);
	}

	/** Prepares an IR document (a JSON tree of Map, List, String, Number, Boolean and null). */
	PreparedStatement prepareIr(Map<String, Object> document, PrepareOptions options);

	ExecutionResult execute(String text, Map<String, Object> parameters);

	/** No operation: a connection is always in autocommit mode (SPEC 6.3, item 8, D6). */
	void commit();

	/** @throws VdbcException.Capability VC007: autocommit only in 0.1 (SPEC 6.3, item 8, D6) */
	void rollback();

	boolean isValid(int timeoutMillis);

	/** The vendor client, as JDBC's Wrapper.unwrap. */
	<T> T unwrap(Class<T> type);

	void addListener(Listener listener);

	boolean isClosed();

	@Override
	void close();
}
