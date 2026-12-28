/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

import java.util.List;

/**
 * The base of every VDBC exception (SPEC 8.3). Unchecked, and not an SQLException, because VDBC codes are not
 * SQLSTATEs of a SQL database (D14).
 */
public class VdbcException extends RuntimeException {

	private static final long serialVersionUID = 1L;

	public enum Category {
		PARSE, VALIDATION, CAPABILITY, BINDING, VENDOR, CONNECTION, TIMEOUT, STATE, INTERNAL
	}

	private final String code;
	private final Category category;
	private final boolean transientFailure;
	private final transient List<Diagnostic> diagnostics;

	public VdbcException(String code, Category category, boolean transientFailure, String message,
			List<Diagnostic> diagnostics, Throwable cause) {
		super(message, cause);
		this.code = code;
		this.category = category;
		this.transientFailure = transientFailure;
		this.diagnostics = List.copyOf(diagnostics);
	}

	public String getCode() {
		return code;
	}

	public Category getCategory() {
		return category;
	}

	/** Whether a retry of the same operation may succeed (SPEC 8.2, last column). */
	public boolean isTransient() {
		return transientFailure;
	}

	public List<Diagnostic> getDiagnostics() {
		return diagnostics;
	}

	/** VP, VV, and VC raised by prepare. */
	public static class Prepare extends VdbcException {
		private static final long serialVersionUID = 1L;

		public Prepare(String code, Category category, String message, List<Diagnostic> diagnostics) {
			super(code, category, false, message, diagnostics, null);
		}
	}

	/** VC raised at execution, including the pre-flight check. */
	public static class Capability extends VdbcException {
		private static final long serialVersionUID = 1L;

		public Capability(String code, String message, List<Diagnostic> diagnostics) {
			super(code, Category.CAPABILITY, false, message, diagnostics, null);
		}
	}

	/** VB. */
	public static class Binding extends VdbcException {
		private static final long serialVersionUID = 1L;

		public Binding(String code, String message, List<Diagnostic> diagnostics) {
			super(code, Category.BINDING, false, message, diagnostics, null);
		}
	}

	/** VE; the vendor exception is the cause and its data is in the first diagnostic's vendor detail. */
	public static class Vendor extends VdbcException {
		private static final long serialVersionUID = 1L;

		public Vendor(String code, boolean transientFailure, String message, List<Diagnostic> diagnostics,
				Throwable cause) {
			super(code, Category.VENDOR, transientFailure, message, diagnostics, cause);
		}
	}

	/** VN. */
	public static class Connection extends VdbcException {
		private static final long serialVersionUID = 1L;

		public Connection(String code, boolean transientFailure, String message, List<Diagnostic> diagnostics,
				Throwable cause) {
			super(code, Category.CONNECTION, transientFailure, message, diagnostics, cause);
		}
	}

	/** VT. */
	public static class Timeout extends VdbcException {
		private static final long serialVersionUID = 1L;

		public Timeout(String code, String message, List<Diagnostic> diagnostics) {
			super(code, Category.TIMEOUT, true, message, diagnostics, null);
		}
	}

	/** VS. */
	public static class State extends VdbcException {
		private static final long serialVersionUID = 1L;

		public State(String code, String message) {
			super(code, Category.STATE, false, message, List.of(), null);
		}
	}

	/** VI. */
	public static class Internal extends VdbcException {
		private static final long serialVersionUID = 1L;

		public Internal(String message, Throwable cause) {
			super("VI000", Category.INTERNAL, false, message, List.of(), cause);
		}
	}

	/**
	 * The failure of one statement of a multi-statement execution, with the results that completed (SPEC 6.4,
	 * Execution, item 4, D5). The failure is the cause.
	 */
	public static class Execution extends VdbcException {
		private static final long serialVersionUID = 1L;
		private final int failedIndex;
		private final String failedLabel;
		private final transient List<StatementResult> completed;

		public Execution(VdbcException failure, int failedIndex, String failedLabel, List<StatementResult> completed) {
			super(failure.getCode(), failure.getCategory(), failure.isTransient(), failure.getMessage(),
					failure.getDiagnostics(), failure);
			this.failedIndex = failedIndex;
			this.failedLabel = failedLabel;
			this.completed = List.copyOf(completed);
		}

		public int getFailedIndex() {
			return failedIndex;
		}

		public String getFailedLabel() {
			return failedLabel;
		}

		public List<StatementResult> getCompleted() {
			return completed;
		}
	}
}
