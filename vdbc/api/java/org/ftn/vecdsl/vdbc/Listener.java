/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

import java.util.List;

/**
 * Instrumentation listener (SPEC 13, D13). Event names: prepare.start, prepare.end, execute.start, statement.end,
 * error, connection.open, connection.close, toolchain.start, toolchain.exit. The core has no OpenTelemetry
 * dependency; the adapter is the separate artifact vecdsl-otel.
 */
public interface Listener {

	record Event(String name, long timestampNanos, String target, String programSha256, String programText,
			Integer statementIndex, String construct, StatementResult.Kind kind, Long size, Double durationMillis,
			List<String> codes) {
	}

	/** Program text is passed in events only when this returns true (consent of the study participant). */
	boolean includeProgramText();

	void onEvent(Event event);
}
