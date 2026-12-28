package org.ftn.vecDSL.generator.common;

import org.eclipse.emf.ecore.EObject;
import org.eclipse.emf.ecore.EStructuralFeature;
import org.ftn.vecDSL.generator.Concealments;
import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.FieldPath;
import org.ftn.vecDSL.vecDSL.PayloadField;
import org.ftn.vecDSL.vecDSL.QueryMethod;
import org.ftn.vecDSL.vecDSL.SearchParams;

/**
 * The records a grouped search forms its groups from, on a target that does not rank every match for them (T32 in
 * spec/TARGET-DEFINED.md). A group whose best record lies outside these records is missing from the answer, so every generator
 * with such a limit reports the statement's group-by row as concealed, with the limit in the reason.
 */
public final class GroupWindow {

	/** The largest number of records that the engines with such a limit return or examine in one request. */
	private static final int MOST = 10000;

	private GroupWindow() {
	}

	/** The number of nearest records to retrieve: the written candidates, else 10,000; at least the hits the groups can hold. */
	public static int of(QueryMethod query) {
		boolean chosen = feature(query, "params") instanceof SearchParams params && ModelUtil.written(params, "candidatePool");
		return Math.max(chosen ? ((SearchParams) feature(query, "params")).getCandidatePool() : MOST, hits(query));
	}

	/** The hits the groups up to the end of the page can hold: (top + offset) times the group size. */
	public static int hits(QueryMethod query) {
		return groups(query) * (ModelUtil.written(query, "groupSize") ? (Integer) feature(query, "groupSize") : 1);
	}

	/** The groups up to the end of the page: top + offset. */
	public static int groups(QueryMethod query) {
		return (Integer) feature(query, "topK") + (ModelUtil.written(query, "offset") ? (Integer) feature(query, "offset") : 0);
	}

	/** Reports that the groups come from the nearest records only. */
	public static void nearest(QueryMethod query, int records) {
		nearest(query, records, "");
	}

	/** Reports that the groups come from the nearest records only, and what the target does with a null group field. */
	public static void nearest(QueryMethod query, int records, String nulls) {
		report(query, "the groups are formed from the nearest " + records + " records, so a group or a hit further away is missing; "
				+ "narrow the search with a filter" + (nulls.isEmpty() || !nullable(query) ? "" : "; " + nulls));
	}

	/** Reports another limit of the target's groups. */
	public static void report(QueryMethod query, String limit) {
		Concealments.concealed(query, "groupBy", limit);
	}

	/** Whether the field a search groups by may be null. */
	public static boolean nullable(QueryMethod query) {
		return feature(query, "groupBy") instanceof FieldPath path
				&& (path.getRawPath() != null || !path.getSubFields().isEmpty() || path.getField() instanceof PayloadField field && field.isNullable());
	}

	private static Object feature(EObject object, String name) {
		EStructuralFeature feature = object.eClass().getEStructuralFeature(name);
		return feature == null ? null : object.eGet(feature);
	}
}
