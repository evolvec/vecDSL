/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

import java.util.List;
import java.util.Optional;

/** The results of an execution in statement order (SPEC 6.5). */
public interface ExecutionResult extends Iterable<StatementResult> {

	/** One position of an execution run with OnError.CONTINUE: a result or an error. */
	record Entry(int index, String label, StatementResult result, VdbcException error) {
		public boolean failed() {
			return error != null;
		}
	}

	/**
	 * The counterpart of JDBC getMoreResults, ODBC SQLMoreResults and DB-API nextset; throws the entry's error when
	 * the position holds one (OnError.CONTINUE).
	 */
	Optional<StatementResult> nextResult();

	List<StatementResult> results();

	/** Every position, result or error, in statement order. */
	List<Entry> entries();

	StatementResult get(String label);

	StatementResult get(int index);
}
