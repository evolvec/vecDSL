/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

import java.util.Map;

/** One row of a vendor's coverage index (SPEC 2, 6.7). */
public record CoverageRow(String vendor, String construct, Status status, Pending pending, String reason,
		String reference, Map<String, String> calls, String indexSource, String indexSha256) {

	public enum Status {
		NATIVE, CONCEALED, UNSUPPORTED, NOT_APPLICABLE
	}

	public enum Pending {
		NONE, PART, CONSTRUCT
	}
}
