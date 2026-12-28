/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

import java.util.List;
import java.util.Map;

/** A prepared program that can be inspected (SPEC 6.1, item 5; 6.4). */
public interface PreparedProgram {

	String target();

	/** The text, or null for a program prepared from IR. */
	String text();

	List<Diagnostic> diagnostics();

	/** The IR document as a JSON tree. */
	Map<String, Object> ir();

	List<ParameterInfo> parameters();

	List<StatementInfo> statements();

	StatementInfo statement(String label);

	StatementInfo statement(int index);

	List<ResultSet.ColumnInfo> columns(String label);

	Capabilities.ProgramReport report();
}
