/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

/** A program parameter (SPEC 6.4). The default is a JSON tree, or null when there is none. */
public record ParameterInfo(String name, ParamType type, boolean hasDefault, Object defaultValue) {

	/** EParamType of the IR schema. */
	public enum ParamType {
		VECTOR, SPARSE_VECTOR, MULTI_VECTOR, TEXT, INT, FLOAT, BOOL, STRING_LIST, RECORDS, JSON
	}
}
