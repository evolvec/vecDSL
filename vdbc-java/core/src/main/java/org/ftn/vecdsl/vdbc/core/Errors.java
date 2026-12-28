/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.util.List;
import java.util.Map;
import java.util.Set;

import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.VdbcException;

/**
 * The error taxonomy of SPEC 8.2 and 8.3: the code table, the category and transient flag of every code, and the
 * construction of the exception class of a code. Every exception the core raises carries at least one diagnostic
 * whose detail is set (SPEC 8.1): where the API constructor of a class takes none (State, Internal), the core's
 * subclass supplies the default one, as the Python core does (a diagnostic with the code as detail, source planner).
 */
public final class Errors {

	private Errors() {
	}

	/** Every code of SPEC 8.2. */
	public static final Set<String> CODES = Set.of("VP000", "VV000", "VV001", "VV002", "VC001", "VC002", "VC003",
			"VC004", "VC005", "VC006", "VC007", "VB001", "VB002", "VB003", "VB004", "VB005", "VE000", "VE001", "VE002",
			"VE003", "VN000", "VN001", "VN002", "VN003", "VN004", "VT000", "VT001", "VT002", "VS000", "VS001", "VI000");

	/** The codes whose last column of SPEC 8.2 is "yes". */
	public static final Set<String> TRANSIENT = Set.of("VE001", "VN000", "VN001", "VT000", "VT001", "VT002");

	private static final Map<String, VdbcException.Category> CATEGORY = Map.of("VP", VdbcException.Category.PARSE,
			"VV", VdbcException.Category.VALIDATION, "VC", VdbcException.Category.CAPABILITY, "VB",
			VdbcException.Category.BINDING, "VE", VdbcException.Category.VENDOR, "VN",
			VdbcException.Category.CONNECTION, "VT", VdbcException.Category.TIMEOUT, "VS", VdbcException.Category.STATE,
			"VI", VdbcException.Category.INTERNAL);

	public static VdbcException.Category category(String code) {
		return CATEGORY.getOrDefault(code.length() >= 2 ? code.substring(0, 2) : "", VdbcException.Category.INTERNAL);
	}

	public static boolean transientCode(String code) {
		return TRANSIENT.contains(code);
	}

	/** The default diagnostic of an error raised without one (SPEC 8.1: detail always set). */
	public static Diagnostic defaultDiagnostic(String code, String message) {
		return new Diagnostic(Diagnostic.Severity.ERROR, code, code, Diagnostic.Source.PLANNER, message, null, null,
				null, null, null, null, null);
	}

	private static List<Diagnostic> orDefault(String code, String message, List<Diagnostic> diagnostics) {
		return diagnostics == null || diagnostics.isEmpty() ? List.of(defaultDiagnostic(code, message))
				: List.copyOf(diagnostics);
	}

	/** VB errors carry the name of the parameter (the Python core's {@code Error.parameter}). */
	public static final class BindingError extends VdbcException.Binding {
		private static final long serialVersionUID = 1L;
		private final String parameter;

		public BindingError(String code, String message, List<Diagnostic> diagnostics, String parameter) {
			super(code, message, orDefault(code, message, diagnostics));
			this.parameter = parameter;
		}

		public String parameter() {
			return parameter;
		}
	}

	/** VT with a cause (the API constructor has none: the vendor's interrupt error of VT002 is kept here). */
	public static final class TimeoutError extends VdbcException.Timeout {
		private static final long serialVersionUID = 1L;
		private final transient Throwable reason;

		public TimeoutError(String code, String message, List<Diagnostic> diagnostics, Throwable cause) {
			super(code, message, orDefault(code, message, diagnostics));
			this.reason = cause;
		}

		@Override
		public synchronized Throwable getCause() {
			return reason;
		}
	}

	/**
	 * VC at execution with a cause (the API constructor has none): the runtime's UnsupportedFeature of a refusal the
	 * runtime raises at run time (SPEC 9.4, rule 2).
	 */
	public static final class CapabilityError extends VdbcException.Capability {
		private static final long serialVersionUID = 1L;
		private final transient Throwable reason;

		public CapabilityError(String code, String message, List<Diagnostic> diagnostics, Throwable cause) {
			super(code, message, orDefault(code, message, diagnostics));
			this.reason = cause;
		}

		@Override
		public synchronized Throwable getCause() {
			return reason;
		}
	}

	/** VS with its default diagnostic. */
	public static final class StateError extends VdbcException.State {
		private static final long serialVersionUID = 1L;
		private final transient List<Diagnostic> own;

		public StateError(String code, String message) {
			super(code, message);
			this.own = List.of(defaultDiagnostic(code, message));
		}

		@Override
		public List<Diagnostic> getDiagnostics() {
			return own;
		}
	}

	/** VI000 with diagnostics (detail names the component: vecdsl.toolchain..., vecdsl.core...). */
	public static final class InternalError extends VdbcException.Internal {
		private static final long serialVersionUID = 1L;
		private final transient List<Diagnostic> own;

		public InternalError(String message, List<Diagnostic> diagnostics, Throwable cause) {
			super(message, cause);
			this.own = orDefault("VI000", message, diagnostics);
		}

		@Override
		public List<Diagnostic> getDiagnostics() {
			return own;
		}
	}

	/** VC raised by prepare and VP, VV: the Prepare class. */
	public static VdbcException.Prepare prepare(String code, String message, List<Diagnostic> diagnostics) {
		return new VdbcException.Prepare(code, category(code), message, orDefault(code, message, diagnostics));
	}

	public static VdbcException.Capability capability(String code, String message, List<Diagnostic> diagnostics) {
		return new VdbcException.Capability(code, message, orDefault(code, message, diagnostics));
	}

	public static VdbcException.Capability capability(String code, String message) {
		return capability(code, message, null);
	}

	public static InternalError internal(String message) {
		return new InternalError(message, null, null);
	}

	public static InternalError internal(String message, String detail, Throwable cause) {
		Diagnostic d = new Diagnostic(Diagnostic.Severity.ERROR, "VI000", detail, Diagnostic.Source.PLANNER, message,
				null, null, null, null, null, null, null);
		return new InternalError(message, List.of(d), cause);
	}

	public static StateError state(String code, String message) {
		return new StateError(code, message);
	}

	/**
	 * An exception of the class of {@code code} (SPEC 8.3, 11) with the given diagnostics, transient flag (null for
	 * the table's) and cause. VP, VV and VC raised at prepare use {@link #prepare}; here VC is a Capability error.
	 */
	public static VdbcException of(String code, String message, List<Diagnostic> diagnostics, Boolean transientFlag,
			Throwable cause) {
		boolean t = transientFlag == null ? transientCode(code) : transientFlag;
		String prefix = code.length() >= 2 ? code.substring(0, 2) : "";
		return switch (prefix) {
		case "VP", "VV" -> prepare(code, message, diagnostics);
		case "VC" -> cause == null ? capability(code, message, diagnostics)
				: new CapabilityError(code, message, orDefault(code, message, diagnostics), cause);
		case "VB" -> new BindingError(code, message, diagnostics, null);
		case "VE" -> new VdbcException.Vendor(code, t, message, orDefault(code, message, diagnostics), cause);
		case "VN" -> new VdbcException.Connection(code, t, message, orDefault(code, message, diagnostics), cause);
		case "VT" -> new TimeoutError(code, message, diagnostics, cause);
		case "VS" -> new StateError(code, message);
		default -> new InternalError(message, diagnostics, cause);
		};
	}

	/** The API class of an exception (the class SPEC 11 names), for reports: Prepare, Capability, Binding, ... */
	public static String apiClass(VdbcException error) {
		Class<?> type = error.getClass();
		while (type != null && type.getEnclosingClass() != VdbcException.class && type != VdbcException.class) {
			type = type.getSuperclass();
		}
		return type == null ? error.getClass().getSimpleName() : type.getSimpleName();
	}
}
