/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

/**
 * One finding of preparation or execution (SPEC 8.1). Projection 1 of SPEC 8.1 (to the IR diagnostics document) takes
 * severity, detail as code, message, line and column; projection 2 converts to an LSP Diagnostic.
 */
public record Diagnostic(Severity severity, String code, String detail, Source source, String message,
		Integer statementIndex, String statementLabel, String construct, String irPath, SourceRange range,
		CoverageRow coverage, VendorDetail vendor) {

	public enum Severity {
		ERROR, WARNING, INFORMATION
	}

	public enum Source {
		PARSER, LINKER, VALIDATOR, COVERAGE, PLANNER, BINDER, DRIVER, VENDOR
	}

	/** 1-based line and column; offset and length in UTF-16 code units, as Java strings count them. */
	public record SourceRange(int offset, int length, int line, int column, int endLine, int endColumn) {
	}

	/** The vendor's own error data, preserved (SPEC 8.3). */
	public record VendorDetail(String code, String message, String exceptionType) {
	}

}
