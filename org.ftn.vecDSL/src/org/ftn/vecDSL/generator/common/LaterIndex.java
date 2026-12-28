package org.ftn.vecDSL.generator.common;

import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.VectorIndex;

/** What the generators share for a vector index that a statement creates on an existing field. */
public final class LaterIndex {

	private LaterIndex() {
	}

	/**
	 * Refuses a metric that differs from the metric of the field on a target that would build the index without a word with the
	 * metric of the field.
	 */
	public static void checkMetric(VectorIndex index, String field, String metric, String reason) {
		if (ModelUtil.written(index, "metric") && !index.getMetric().getLiteral().equals(metric)) {
			throw Unsupported.of("metric " + index.getMetric().getLiteral() + " on an index of existing field " + field + ", whose metric is " + metric
					+ "; " + reason + ". Write the metric on the field");
		}
	}
}
