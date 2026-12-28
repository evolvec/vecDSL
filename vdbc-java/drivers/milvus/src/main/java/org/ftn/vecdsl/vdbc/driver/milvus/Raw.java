/*
 * vecdsl-driver-milvus for Java (io.github.evolvec.vecdsl:vecdsl-driver-qdrant 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.milvus;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.Spi;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;

/**
 * The runtime's return value in the shapes of SPEC 9.3, the counterpart of the Python driver's {@code _adapt}. Only
 * hits change: each hit is one JSON object holding the key, {@code score} (statements with a score) and the output
 * fields, and the vector fields when the statement asks for them. A search hit carries the key under {@code id}
 * (the runtime's hit), a record of get, scroll and sample under the collection's key field (as the Python driver's
 * {@code _hits}). Every other kind is passed on as the
 * runtime gave it: counts as a map of named counts, values as JSON values, nothing for null.
 */
final class Raw {

	private Raw() {
	}

	static RawResult adapt(StatementPlan plan, Object raw, boolean keyUnderId) {
		return adapt(plan.kind(), plan.ir(), plan.collections(), raw, keyUnderId);
	}

	@SuppressWarnings("unchecked")
	static RawResult adapt(StatementResult.Kind kind, Map<String, Object> node,
			Map<String, StatementPlan.CollectionInfo> collections, Object raw, boolean keyUnderId) {
		switch (kind) {
		case ROWS:
			return hits(node, collections, raw, keyUnderId);
		case COUNT:
			return raw instanceof Map<?, ?> map ? Spi.counts(map) : new RawResult.Value(raw);
		case BATCH: {
			Object steps = "BatchQuery".equals(node.get("$type")) ? node.get("queries") : node.get("methods");
			List<Object> children = steps instanceof List<?> l ? (List<Object>) l : List.of();
			List<Object> values = raw instanceof List<?> l ? (List<Object>) l : List.of();
			List<RawResult> items = new ArrayList<>();
			for (int i = 0; i < values.size(); i++) {
				Object child = i < children.size() ? children.get(i) : null;
				if (child instanceof Map<?, ?> m) {
					Map<String, Object> childNode = (Map<String, Object>) m;
					items.add(adapt(Spi.kindOf(childNode), childNode, collections, values.get(i), keyUnderId));
				} else {
					items.add(new RawResult.Value(values.get(i)));
				}
			}
			return new RawResult.Batch(items);
		}
		case VALUE:
			return new RawResult.Value(raw);
		default:
			return raw == null ? new RawResult.Nothing() : new RawResult.Value(raw);
		}
	}

	@SuppressWarnings("unchecked")
	private static RawResult hits(Map<String, Object> node, Map<String, StatementPlan.CollectionInfo> collections,
			Object raw, boolean keyUnderId) {
		if (raw instanceof Map<?, ?> map && (map.containsKey("hits") || map.containsKey("groups"))) {
			Object inner = map.containsKey("groups") ? map.get("groups") : map.get("hits");
			RawResult hits = hits(node, collections, inner, keyUnderId);
			Object total = map.get("total");
			Object aggregations = map.get("aggregations");
			return new RawResult.Windowed(hits, total instanceof Number n ? n.longValue() : null,
					aggregations instanceof Map<?, ?> a ? (Map<String, Object>) a : null);
		}
		List<Object> rows = raw instanceof List<?> l ? (List<Object>) l : List.of();
		Object own = node.get("collection");
		StatementPlan.CollectionInfo collection = own instanceof String name ? collections.get(name) : null;
		if (collection == null && !collections.isEmpty()) {
			collection = collections.values().iterator().next();
		}
		String keyField = keyUnderId ? "id" : collection != null ? collection.keyField() : "id";
		Set<String> vectorNames = collection != null ? collection.vectorFields().keySet() : Set.of();
		boolean scored = node.get("$norm") instanceof Map<?, ?> norm && norm.containsKey("score");
		boolean withVectors = Boolean.TRUE.equals(node.get("withVectors"));
		boolean highlighted = node.get("highlighted") instanceof List<?> marked && !marked.isEmpty();
		boolean grouped = !rows.isEmpty();
		for (Object row : rows) {
			if (!(row instanceof Map<?, ?> m) || !m.containsKey("group") || !m.containsKey("hits")) {
				grouped = false;
				break;
			}
		}
		if (grouped) {
			List<Map.Entry<Object, List<RawResult.CandidateHit>>> groups = new ArrayList<>();
			for (Object row : rows) {
				Map<String, Object> group = (Map<String, Object>) row;
				List<RawResult.CandidateHit> members = new ArrayList<>();
				for (Object hit : (List<Object>) group.get("hits")) {
					members.add(candidate(hit, keyField, scored, withVectors, highlighted, vectorNames));
				}
				groups.add(new java.util.AbstractMap.SimpleImmutableEntry<>(group.get("group"), members));
			}
			return new RawResult.Groups(groups);
		}
		List<RawResult.CandidateHit> hits = new ArrayList<>();
		for (Object row : rows) {
			hits.add(candidate(row, keyField, scored, withVectors, highlighted, vectorNames));
		}
		return new RawResult.Hits(hits);
	}

	@SuppressWarnings("unchecked")
	private static RawResult.CandidateHit candidate(Object row, String keyField, boolean scored, boolean withVectors,
			boolean highlighted, Set<String> vectorNames) {
		Map<String, Object> fields = row instanceof Map<?, ?> m ? new LinkedHashMap<>((Map<String, Object>) m)
				: new LinkedHashMap<>();
		// a search hit carries the key under "id" (the runtime's hit), a record of get/scroll/sample under the key field
		String first = scored ? "id" : keyField;
		String second = scored ? keyField : "id";
		Object key = fields.containsKey(first) ? fields.remove(first) : fields.remove(second);
		Double score = null;
		if (scored) {
			Object s = fields.remove("score");
			score = s instanceof Number n ? n.doubleValue() : null;
		}
		Map<String, float[]> vectors = null;
		if (withVectors) {
			vectors = new LinkedHashMap<>();
			for (String name : new ArrayList<>(fields.keySet())) {
				if (vectorNames.contains(name)) {
					vectors.put(name, floats(fields.remove(name)));
				}
			}
		}
		// the runtime puts a highlighting statement's fragments under "highlight" (MAPPING.md note 12)
		Object highlight = highlighted ? fields.remove("highlight") : null;
		return new RawResult.CandidateHit(key, score, null, fields, vectors, highlight, null);
	}

	private static float[] floats(Object value) {
		if (!(value instanceof List<?> list)) {
			return null;
		}
		float[] out = new float[list.size()];
		for (int i = 0; i < out.length; i++) {
			out[i] = list.get(i) instanceof Number n ? n.floatValue() : Float.NaN;
		}
		return out;
	}
}
