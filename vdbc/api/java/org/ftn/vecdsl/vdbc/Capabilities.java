/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

import java.util.List;
import java.util.Map;
import java.util.Optional;

/** The DatabaseMetaData counterpart (SPEC 7). */
public interface Capabilities {

	/** SPEC 7.1; host is the Java runtime version (SPEC 6.3, item 11). */
	record Versions(String vdbc, String core, String toolchain, String vecdslRange, String ir, String host,
			String driver, Driver.SdkInfo sdk, String server) {
	}

	record CoverageSummary(String vendor, String source, String sha256, int rows, Map<CoverageRow.Status, Integer> byStatus,
			int pending) {
	}

	enum Transactions {
		NONE, CONNECTION
	}

	enum AsyncStyle {
		NATIVE, EXECUTOR, NONE
	}

	enum TimeoutEnforcement {
		VENDOR, CORE
	}

	/**
	 * SPEC 7.4. In 0.1 transactions is NONE (D6), streaming is false (D7), nativeScore is false unless the driver
	 * declares it (D8) and async is NONE in Java (D4).
	 */
	record DriverFeatures(Transactions transactions, boolean nativeScore, boolean streaming, boolean cancel,
			TimeoutEnforcement timeout, AsyncStyle async, boolean windowedTotals, List<String> sessionSettings) {
	}

	record StatementReport(int index, String label, String construct, boolean runnable, List<CoverageRow> nativeRows,
			List<CoverageRow> concealed, List<CoverageRow> unsupported, List<CoverageRow> pending,
			List<CoverageRow> notApplicable, List<Diagnostic> diagnostics) {
	}

	/** The answer to "can this program run here, and how" (SPEC 7.3). */
	record ProgramReport(String target, boolean runnable, List<Diagnostic> diagnostics, List<StatementReport> statements) {
	}

	String target();

	Versions versions();

	CoverageSummary coverage();

	Optional<CoverageRow> status(String construct);

	/** Rows by status (null for any; "pending" counts pending rows) and construct prefix (null for any). */
	List<CoverageRow> rows(String status, String prefix);

	ProgramReport check(String text);

	ProgramReport check(PreparedProgram program);

	/** Empty at level VDBC Core. */
	Optional<DriverFeatures> features();
}
