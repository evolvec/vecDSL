/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc.spi;

import java.util.List;
import java.util.Map;

/** The raw result shapes of SPEC 9.3; the plan's kind tells the core which one to expect. */
public sealed interface RawResult {

	/** nativeScore is set only by a driver that declares features().nativeScore() (D8). */
	record CandidateHit(Object key, Double score, Double nativeScore, Map<String, Object> fields,
			Map<String, float[]> vectors, Object highlight, Object explanation) {
	}

	record Hits(List<CandidateHit> hits) implements RawResult {
	}

	record Groups(List<Map.Entry<Object, List<CandidateHit>>> groups) implements RawResult {
	}

	record Windowed(RawResult hits, Long total, Map<String, Object> aggregations) implements RawResult {
	}

	/** generatedKeys: the keys the target gave the records of an insert into an auto-id collection, in their order. */
	record Counts(Map<String, Long> counts, List<Object> generatedKeys) implements RawResult {

		public Counts(Map<String, Long> counts) {
			this(counts, List.of());
		}
	}

	record Value(Object json) implements RawResult {
	}

	record Nothing() implements RawResult {
	}

	record Batch(List<RawResult> items) implements RawResult {
	}
}
