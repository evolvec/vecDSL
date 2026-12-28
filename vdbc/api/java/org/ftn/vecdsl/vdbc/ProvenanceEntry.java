/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

import java.util.Map;

/** One construct a statement uses and how the target realizes it (SPEC 6.7). */
public record ProvenanceEntry(String construct, String irPath, Diagnostic.SourceRange range, CoverageRow.Status status,
		CoverageRow.Pending pending, String reason, String reference, Map<String, String> calls, CoverageRow coverage) {
}
