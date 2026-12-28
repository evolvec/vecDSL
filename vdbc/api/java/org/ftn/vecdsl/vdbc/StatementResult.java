/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

import java.util.List;
import java.util.Map;
import java.util.Optional;

/** The result of one statement (SPEC 6.5). Accessors of another kind throw VdbcException.State. */
public interface StatementResult {

	enum Kind {
		ROWS, COUNT, VALUE, DONE, BATCH, SKIPPED
	}

	int index();

	String label();

	String construct();

	Kind kind();

	List<ProvenanceEntry> provenance();

	double elapsedMillis();

	ResultSet rows();

	long count();

	Map<String, Long> counts();

	/**
	 * The keys the target gave the records of an insert into an auto-id collection (each a Long or a String), in the order of
	 * the records; empty for every other write.
	 */
	List<Object> generatedKeys();

	/** A JSON tree. */
	Object value();

	Optional<Boolean> applied();

	Map<String, Object> details();

	List<StatementResult> items();

	String skippedReason();
}
