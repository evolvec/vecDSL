/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.OptionalLong;

/** The rows of one ROWS result, materialized when the statement returned (SPEC 6.6, D7). */
public interface ResultSet extends Iterable<Hit>, AutoCloseable {

	/** The statement's $norm.score and metric in force; a null range end is an infinite bound. */
	record ScoreInfo(String form, Boolean higherIsBetter, Double rangeMin, Double rangeMax, boolean bounded,
			String metric) {
	}

	record ColumnInfo(String name, String type) {
	}

	/** A group of hits; the value is a JSON tree. */
	record Group(Object value, List<Hit> hits) {
	}

	ScoreInfo scoreInfo();

	List<ColumnInfo> columns();

	/** Number of rows, known once the statement returned. */
	long rowCount();

	/** A hint, as in JDBC. */
	void setFetchSize(int rows);

	Optional<Hit> next();

	List<Hit> fetchMany(int size);

	List<Hit> fetchAll();

	Optional<List<Group>> groups();

	OptionalLong total();

	Optional<Map<String, Object>> aggregations();

	@Override
	void close();
}
