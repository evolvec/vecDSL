package org.ftn.vecDSL.generator.redis;

import static org.ftn.vecDSL.generator.code.Code.entries;
import static org.ftn.vecDSL.generator.code.Code.flag;
import static org.ftn.vecDSL.generator.code.Code.items;
import static org.ftn.vecDSL.generator.code.Code.num;
import static org.ftn.vecDSL.generator.code.Code.text;
import static org.ftn.vecDSL.generator.code.Code.texts;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;

import org.eclipse.emf.ecore.EObject;
import org.eclipse.emf.ecore.EStructuralFeature;
import org.ftn.vecDSL.generator.code.Code;
import org.ftn.vecDSL.generator.code.Code.Entries;
import org.ftn.vecDSL.generator.code.Code.Expr;
import org.ftn.vecDSL.generator.code.Literals;
import org.ftn.vecDSL.generator.common.Unsupported;
import org.ftn.vecDSL.generator.redis.RedisIndex.Attr;
import org.ftn.vecDSL.generator.redis.RedisIndex.Index;
import org.ftn.vecDSL.generator.redis.RedisQuery.Params;
import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.AggregationClause;
import org.ftn.vecDSL.vecDSL.BoostBlock;
import org.ftn.vecDSL.vecDSL.BoostFunction;
import org.ftn.vecDSL.vecDSL.EBoostKind;
import org.ftn.vecDSL.vecDSL.EScoreForm;
import org.ftn.vecDSL.vecDSL.ESortDirection;
import org.ftn.vecDSL.vecDSL.Field;
import org.ftn.vecDSL.vecDSL.FieldPath;
import org.ftn.vecDSL.vecDSL.MmrConfig;
import org.ftn.vecDSL.vecDSL.PayloadField;
import org.ftn.vecDSL.vecDSL.SortClause;
import org.ftn.vecDSL.vecDSL.VectorCollection;
import org.ftn.vecDSL.vecDSL.VectorField;

/**
 * The result shape of a Redis search: the clauses the runtime applies to the scored candidates (cursor, boost, mmr, group-by,
 * sort, aggregations, highlight, explain), with the meaning and the restrictions of the pgvector target (its MAPPING notes 25 to
 * 35; redis MAPPING notes 32 to 41). The generator builds every value and every command here; the three runtimes only compute.
 */
public final class RedisShape {

	/** The clauses that make a search a shaped search. */
	private static final List<String> CLAUSES = List.of("cursor", "boost", "mmr", "groupBy", "sortClauses", "aggregations", "highlighted",
			"explain", "prefetches");

	private final RedisSchema schema;
	private final VectorCollection collection;
	private final Index index;

	public RedisShape(RedisSchema schema, VectorCollection collection) {
		this.schema = schema;
		this.collection = collection;
		this.index = schema.index(collection);
	}

	/** Whether the search writes a clause the runtime shapes. */
	public static boolean shaped(EObject search) {
		for (String name : CLAUSES) {
			if (written(search, name)) {
				return true;
			}
		}
		return false;
	}

	/**
	 * The shape of a search: topK and offset are applied by the runtime; searched is the vector field a vector search ranks by
	 * (null for keyword and hybrid searches); every counts the matches when the candidates must be every match (null: the search's
	 * candidates are fixed, as the fused legs of a hybrid search); highlight is the highlight search or null.
	 */
	public Entries shape(EObject search, int topK, int offset, VectorField searched, Entries every, Entries highlight, String explain) {
		String cursor = (String) feature(search, "cursor");
		FieldPath grouping = (FieldPath) feature(search, "groupBy");
		MmrConfig diversity = (MmrConfig) feature(search, "mmr");
		BoostBlock boosting = (BoostBlock) feature(search, "boost");
		List<SortClause> sortClauses = list(search, "sortClauses", SortClause.class);
		List<AggregationClause> aggregations = list(search, "aggregations", AggregationClause.class);
		if (cursor != null && (grouping != null || diversity != null)) {
			throw Unsupported.of("the 'cursor' clause with group-by or mmr; keyset pagination continues after one record in an order that each record's own values decide");
		}
		if (grouping != null && !sortClauses.isEmpty()) {
			throw Unsupported.of("sort with group-by; groups follow the relevance of their best hit");
		}
		if (grouping != null && diversity != null) {
			throw Unsupported.of("mmr with group-by; MMR selects single hits, groups select records per group value");
		}
		if (boosting != null && written(search, "scoreForm") && feature(search, "scoreForm") == EScoreForm.NATIVE) {
			throw Unsupported.of("boosts with score native; boosts apply to the canonical similarity, where higher is better");
		}
		Entries result = entries();
		result.put("limit", num(topK));
		if (offset > 0) {
			result.put("offset", num(offset));
		}
		int fetch = topK + offset;
		boolean everything = cursor != null || boosting != null || grouping != null || !aggregations.isEmpty();
		if (every != null && everything) {
			result.put("every", every);
		}
		if (cursor != null) {
			result.put("cursor", text(cursor));
		}
		if (boosting != null) {
			result.put("boost", boost(boosting));
		}
		if (diversity != null) {
			Entries mmr = mmr(diversity, searched, fetch);
			result.put("mmr", mmr);
			if (every != null && !everything) {
				result.put("pool", mmr.get("candidates"));
			}
		}
		if (grouping != null) {
			result.put("group", RedisSchema.kw("field", texts(path(grouping, "group-by")), "size",
					num(written(search, "groupSize") ? (Integer) feature(search, "groupSize") : 1)));
		}
		if (!sortClauses.isEmpty()) {
			List<Expr> order = new ArrayList<>();
			for (SortClause clause : sortClauses) {
				Entries key = entries();
				if (!clause.isByRelevance()) {
					key.put("field", texts(path(clause.getField(), "sort")));
				}
				key.put("desc", flag(clause.getDirection() == ESortDirection.DESC));
				order.add(key);
			}
			result.put("sort", items(order));
		}
		if (!aggregations.isEmpty()) {
			List<Expr> found = new ArrayList<>();
			for (AggregationClause clause : aggregations) {
				found.add(aggregate(clause));
			}
			result.put("aggregations", items(found));
		}
		if (highlight != null) {
			result.put("highlight", highlight);
		}
		if (explain != null) {
			result.put("explain", text(explain));
		}
		return result;
	}

	/**
	 * The highlight search of a text query: FT.SEARCH of the text with RETURN and HIGHLIGHT FIELDS of the highlighted full-text
	 * fields and the pgvector target's markers; the runtime adds INKEYS with the keys of the hits (MAPPING note 37). Null when
	 * the search highlights nothing.
	 */
	public Entries highlight(EObject search, String textQuery, Params params) {
		List<Field> fields = list(search, "highlighted", Field.class);
		if (fields.isEmpty()) {
			return null;
		}
		if (textQuery == null) {
			throw Unsupported.of("the 'highlight' clause on a search without text; HIGHLIGHT marks the terms of a text query");
		}
		List<String> attributes = new ArrayList<>();
		List<Expr> pairs = new ArrayList<>();
		for (Field field : fields) {
			String name = schema.name(collection, field);
			Attr attr = index.has(name) ? index.attr(name) : null;
			if (attr == null || !"TEXT".equals(attr.kind()) || attr.array()) {
				throw Unsupported.of("highlighting " + name + ", which is not a single-value full-text field; HIGHLIGHT marks TEXT attributes on single-value JSONPaths");
			}
			attributes.add(attr.name());
			pairs.add(texts(List.of(attr.name(), name)));
		}
		List<String> command = new ArrayList<>(List.of("FT.SEARCH", index.name(), textQuery, "RETURN", String.valueOf(attributes.size())));
		command.addAll(attributes);
		command.addAll(List.of("HIGHLIGHT", "FIELDS", String.valueOf(attributes.size())));
		command.addAll(attributes);
		command.addAll(List.of("TAGS", "<b>", "</b>"));
		if (index.language() != null) {
			command.addAll(List.of("LANGUAGE", index.language()));
		}
		command.addAll(List.of("LIMIT", "0", "0", "DIALECT", RedisQuery.DIALECT));
		Entries result = RedisQuery.search(command, params, index);
		result.put("fields", items(pairs));
		return result;
	}

	/** Boost functions: defaults weight 1, decay rate 0.5 and offset 0, combine and apply multiply (D8, the pgvector target). */
	private Entries boost(BoostBlock block) {
		List<Expr> functions = new ArrayList<>();
		for (BoostFunction fn : block.getFunctions()) {
			Entries entry = entries();
			double weight = written(fn, "weight") ? fn.getWeight() : 1.0;
			entry.put("kind", text(fn.getKind().getLiteral()));
			if (fn.getKind() == EBoostKind.FIELD_VALUE) {
				if (fn.getTarget() == null) {
					throw Unsupported.of("a field_value boost without a field");
				}
				entry.put("field", texts(path(fn.getTarget(), "boost")));
			} else if (fn.getKind() == EBoostKind.DECAY) {
				if (fn.getTarget() == null || !written(fn, "shape")) {
					throw Unsupported.of("a decay boost without a field, decay shape, origin and scale");
				}
				double rate = written(fn, "decayRate") ? fn.getDecayRate() : 0.5;
				if (rate <= 0 || rate >= 1) {
					throw Unsupported.of("a decay rate outside the open interval from 0 to 1");
				}
				entry.put("field", texts(path(fn.getTarget(), "boost")));
				entry.put("shape", text(fn.getShape().getLiteral()));
				entry.put("origin", number(Literals.of(fn.getOrigin())));
				entry.put("scale", number(Literals.of(fn.getScale())));
				if (fn.getDecayOffset() != null) {
					entry.put("offset", number(Literals.of(fn.getDecayOffset())));
				}
				entry.put("rate", num(rate));
			} else if (fn.getCondition() == null) {
				throw Unsupported.of("a condition boost without a condition");
			}
			entry.put("weight", num(weight));
			if (fn.getCondition() != null) {
				Params bound = new Params();
				String where = RedisQuery.where(List.of(new RedisFilter(schema, collection).condition(fn.getCondition())), bound);
				entry.put("when", RedisQuery.search(RedisQuery.keys(index, where, null), bound, index));
			}
			functions.add(entry);
		}
		return RedisSchema.kw("functions", items(functions), "combine",
				text(written(block, "combine") ? block.getCombine().getLiteral() : "multiply"), "apply",
				text(written(block, "apply") ? block.getApply().getLiteral() : "multiply"));
	}

	/** Decay origins, scales and offsets are numbers: dates are TAG text in the Redis mapping (MAPPING note 4). */
	private static Expr number(Expr value) {
		if (!(value instanceof Code.Num)) {
			throw Unsupported.of("a decay with an origin, scale or offset that is not a number; dates are TAG text in the Redis mapping, so only numeric fields decay");
		}
		return value;
	}

	/** MMR over a candidate pool (the given size, else ten times limit plus offset), on the named, searched or only vector field. */
	private Entries mmr(MmrConfig config, VectorField searched, int fetch) {
		double lambda = config.getDiversityLambda();
		if (lambda < 0 || lambda > 1) {
			throw Unsupported.of("an mmr lambda outside 0 to 1");
		}
		VectorField field = config.getVectorField() != null ? config.getVectorField() : searched != null ? searched : onlyVectorField();
		if (!collection.getFields().contains(field)) {
			throw Unsupported.of("vector field " + ModelUtil.fieldName(field) + ", which is not a field of collection " + collection.getName());
		}
		String name = schema.name(collection, field);
		int pool = written(config, "candidates") ? Math.max(config.getCandidates(), fetch) : Math.max(10 * fetch, 10);
		return RedisSchema.kw("lambda", num(lambda), "diversity", num(BigDecimal.ONE.subtract(BigDecimal.valueOf(lambda)).doubleValue()),
				"candidates", num(pool), "field", text(name), "metric", text(index.vector(name).vec().metric()));
	}

	private VectorField onlyVectorField() {
		List<VectorField> fields = ModelUtil.vectorFields(collection);
		if (fields.size() != 1) {
			throw Unsupported.of("mmr without 'using' in a collection with " + fields.size() + " vector fields");
		}
		return fields.get(0);
	}

	/** An aggregation over the matching records, named by its alias or kind_field as on the other targets. */
	private Entries aggregate(AggregationClause clause) {
		String kind = clause.getKind().getLiteral();
		List<String> source = path(clause.getField(), "aggregations");
		String name = clause.getAlias() != null ? clause.getAlias() : kind + "_" + String.join("_", source);
		Entries result = RedisSchema.kw("name", text(name), "kind", text(kind), "field", texts(source), "size",
				num(written(clause, "bucketCount") ? clause.getBucketCount() : 10));
		switch (kind) {
		case "range" -> throw Unsupported.of("range aggregations; vecDSL gives no range bounds to count records in");
		case "date_histogram" -> throw Unsupported.of("date histograms; dates are TAG text in the Redis mapping, which has no time value to bin");
		case "histogram" -> {
			if (clause.getInterval() == null || !clause.getInterval().matches("[0-9]+(\\.[0-9]+)?")) {
				throw Unsupported.of("a histogram without a numeric interval");
			}
			result.put("interval", num(Double.parseDouble(clause.getInterval())));
		}
		default -> {
		}
		}
		return result;
	}

	/** The document path of a field path: the field's name in the documents, then its sub-fields. */
	private List<String> path(FieldPath path, String purpose) {
		if (path.getRawPath() != null) {
			throw Unsupported.of("raw paths in " + purpose + "; the generator reads declared fields and their sub-fields");
		}
		if (!(path.getField() instanceof PayloadField)) {
			throw Unsupported.of(purpose + " on vector field " + ModelUtil.fieldName(path.getField()));
		}
		List<String> result = new ArrayList<>();
		result.add(schema.name(collection, path.getField()));
		for (Field sub : path.getSubFields()) {
			result.add(ModelUtil.fieldName(sub));
		}
		return result;
	}

	private static boolean written(EObject object, String name) {
		return object.eClass().getEStructuralFeature(name) != null && ModelUtil.written(object, name);
	}

	private static Object feature(EObject object, String name) {
		EStructuralFeature slot = object.eClass().getEStructuralFeature(name);
		return slot == null ? null : object.eGet(slot);
	}

	private static <T> List<T> list(EObject object, String name, Class<T> type) {
		Object value = feature(object, name);
		List<T> result = new ArrayList<>();
		if (value instanceof List<?> found) {
			for (Object item : found) {
				result.add(type.cast(item));
			}
		}
		return result;
	}
}
