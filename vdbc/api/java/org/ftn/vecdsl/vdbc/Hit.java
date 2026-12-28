/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

import java.util.Map;

/**
 * One row (SPEC 6.6, item 1). The key is a String or a Number; field values are JSON trees. score is null for
 * statements without a score; nativeScore is set exactly when prepare requested it and the driver declares
 * features().nativeScore() (D8).
 */
public record Hit(Object key, String keyField, Double score, Double nativeScore, Map<String, Object> fields,
		Map<String, float[]> vectors, Object highlight, Object explanation) {
}
