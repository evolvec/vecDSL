/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

import java.util.Map;

/** An executable prepared program (SPEC 6.4), the counterpart of JDBC's PreparedStatement. */
public interface PreparedStatement extends PreparedProgram, AutoCloseable {

	/** SPEC 6.4, Execution, item 5 (D5). CONTINUE is allowed for read-only programs only. */
	enum OnError {
		STOP, CONTINUE
	}

	record ExecuteOptions(OnError onError) {
		public static final ExecuteOptions DEFAULT = new ExecuteOptions(OnError.STOP);
	}

	/**
	 * Binds a value to {@code $name}. Values: float[] (vector), SparseVector, float[][] (multi_vector), String, long,
	 * double, boolean, List of String, List of Map (records), a JSON tree (json).
	 *
	 * @throws VdbcException.Binding VB001 unknown name, VB002 type, VB005 dimension
	 */
	PreparedStatement bind(String name, Object value);

	PreparedStatement bindAll(Map<String, Object> parameters);

	void clearBindings();

	void setTimeout(long milliseconds);

	/** Caps the rows of a scroll statement (SPEC 6.6, item 4, D7); 0 for no cap. */
	void setMaxRows(long rows);

	/**
	 * May be called from another thread.
	 *
	 * @throws VdbcException.Capability VC007 when the driver cannot cancel
	 */
	void cancel();

	/**
	 * Every statement in document order after the pre-flight check, stopping at the first failure with
	 * {@link VdbcException.Execution} (SPEC 6.4, Execution, D5). OnError.CONTINUE is refused with VC007 unless the
	 * program is read-only.
	 */
	ExecutionResult execute(ExecuteOptions options);

	default ExecutionResult execute() {
		return execute(ExecuteOptions.DEFAULT);
	}

	/** One statement by label, after the pre-flight check. */
	StatementResult execute(String label);

	/** One statement by 0-based index, after the pre-flight check. */
	StatementResult execute(int index);

	@Override
	void close();
}
