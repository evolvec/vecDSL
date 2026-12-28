/*
 * vecdsl-driver-mongodb for Java (io.github.evolvec.vecdsl:vecdsl-driver-mongodb 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.mongodb;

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
 * hits change: the runtime returns one record per hit with the key, {@code score} (canonical) and the source fields
 * side by side, a keyword search's {@code highlights} (or the shared module's {@code highlight}) and {@code explanation}
 * as members; each hit gives the key under the collection's key field (else {@code _id}, else {@code id}), the score of a scored statement, the highlight when the IR asks for
 * {@code highlighted} fields and the explanation when it asks to {@code explain} (as the Python driver's
 * {@code _hits}). Every other kind is passed on as the runtime gave it: counts as a map of named counts, values as JSON
 * values, nothing for null.
 */
final class Raw {

	private Raw() {
	}

	static RawResult adapt(StatementPlan plan, Object raw) {
		return adapt(plan.kind(), plan.ir(), plan.collections(), raw, false);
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
		String keyField = collection != null ? collection.keyField() : "id";
		Set<String> vectorNames = collection != null ? collection.vectorFields().keySet() : Set.of();
		boolean scored = node.get("$norm") instanceof Map<?, ?> norm && norm.containsKey("score");
		boolean withVectors = Boolean.TRUE.equals(node.get("withVectors"));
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
					members.add(candidate(node, hit, keyField, scored, withVectors, vectorNames));
				}
				groups.add(new java.util.AbstractMap.SimpleImmutableEntry<>(group.get("group"), members));
			}
			return new RawResult.Groups(groups);
		}
		List<RawResult.CandidateHit> hits = new ArrayList<>();
		for (Object row : rows) {
			hits.add(candidate(node, row, keyField, scored, withVectors, vectorNames));
		}
		return new RawResult.Hits(hits);
	}

	@SuppressWarnings("unchecked")
	private static RawResult.CandidateHit candidate(Map<String, Object> node, Object row, String keyField, boolean scored,
			boolean withVectors, Set<String> vectorNames) {
		Map<String, Object> fields = row instanceof Map<?, ?> m ? new LinkedHashMap<>((Map<String, Object>) m)
				: new LinkedHashMap<>();
		// the key field, else _id, else id; as the Python driver's _hits, which drops "id" whenever the key field is absent
		Object key;
		if (fields.containsKey(keyField)) {
			key = fields.remove(keyField);
		} else {
			Object id = fields.remove("id");
			key = fields.containsKey("_id") ? fields.remove("_id") : id;
		}
		Double score = null;
		if (scored) {
			Object s = fields.remove("score");
			score = s instanceof Number n ? n.doubleValue() : null;
		}
		// the IR's highlighted (fields to highlight) and explain (a boolean) ask for the two members
		// mongot's highlights ($meta searchHighlights) as the target gives them; the shared module names them highlight
		Object highlight = null;
		if (isTrue(node.get("highlighted"))) {
			highlight = fields.remove("highlights");
			if (highlight == null) {
				highlight = fields.remove("highlight");
			}
		}
		Object explanation = Boolean.TRUE.equals(node.get("explain")) ? fields.remove("explanation") : null;
		Map<String, float[]> vectors = null;
		if (withVectors) {
			vectors = new LinkedHashMap<>();
			for (String name : new ArrayList<>(fields.keySet())) {
				if (vectorNames.contains(name)) {
					vectors.put(name, floats(fields.remove(name)));
				}
			}
		}
		return new RawResult.CandidateHit(key, score, null, fields, vectors, highlight, explanation);
	}

	/** Python's truth of an IR value: a non-empty list or map, a true boolean, a non-empty string. */
	private static boolean isTrue(Object value) {
		if (value instanceof Boolean b) {
			return b;
		}
		if (value instanceof java.util.Collection<?> c) {
			return !c.isEmpty();
		}
		if (value instanceof Map<?, ?> m) {
			return !m.isEmpty();
		}
		if (value instanceof String t) {
			return !t.isEmpty();
		}
		return value != null;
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
