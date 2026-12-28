/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

import java.util.List;

/** One statement of a prepared program (SPEC 6.4). */
public record StatementInfo(int index, String label, String construct, StatementResult.Kind kind,
		List<String> parameters, List<Diagnostic> findings, List<ProvenanceEntry> provenance) {
}
