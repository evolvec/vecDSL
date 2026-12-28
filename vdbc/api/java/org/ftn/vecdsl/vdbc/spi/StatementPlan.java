/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc.spi;

import java.lang.invoke.MethodHandle;
import java.util.List;
import java.util.Map;

import org.ftn.vecdsl.vdbc.ProvenanceEntry;
import org.ftn.vecdsl.vdbc.StatementResult;

/** Produced by the core for one statement (SPEC 9.3). */
public interface StatementPlan {

	/** What the generated code passes to the runtime about a collection. */
	record CollectionInfo(String name, String keyField, String keyType, Map<String, Map<String, Object>> vectorFields) {
	}

	int index();

	String label();

	String construct();

	StatementResult.Kind kind();

	/** The IR node of the statement as a JSON tree. */
	Map<String, Object> ir();

	Map<String, CollectionInfo> collections();

	List<String> parameters();

	List<ProvenanceEntry> provenance();

	/**
	 * The generated method of the statement, loaded from the generated module (SPEC 3.1, 9.3, D1). Always present:
	 * a plan without it is an internal error (VI000).
	 */
	MethodHandle compiled();
}
