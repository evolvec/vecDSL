package org.ftn.vecDSL.generator.milvus;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.eclipse.emf.ecore.EObject;
import org.eclipse.emf.ecore.EStructuralFeature;
import org.ftn.vecDSL.generator.code.Code;
import org.ftn.vecDSL.generator.code.Code.Entries;
import org.ftn.vecDSL.generator.code.Code.Expr;
import org.ftn.vecDSL.generator.code.Code.Items;
import org.ftn.vecDSL.generator.code.Code.Text;
import org.ftn.vecDSL.generator.common.ShapeSpec;
import org.ftn.vecDSL.generator.common.Unsupported;
import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.BoostBlock;
import org.ftn.vecDSL.vecDSL.BoostFunction;
import org.ftn.vecDSL.vecDSL.EBoostKind;
import org.ftn.vecDSL.vecDSL.EScalarDType;
import org.ftn.vecDSL.vecDSL.Field;
import org.ftn.vecDSL.vecDSL.HybridSearch;
import org.ftn.vecDSL.vecDSL.PayloadField;
import org.ftn.vecDSL.vecDSL.QueryMethod;
import org.ftn.vecDSL.vecDSL.RecommendSearch;
import org.ftn.vecDSL.vecDSL.Scroll;
import org.ftn.vecDSL.vecDSL.VectorCollection;
import org.ftn.vecDSL.vecDSL.VectorField;

/**
 * The shared result-shape module (generator/common/shapes/README.md) on a Milvus collection (MAPPING.md note 6):
 * which statements go through it, the candidate window, the fields and vectors the candidates carry, and the runtime spec in
 * the names the Milvus hits use. A search hit carries its key as {@code id} and the other fields under their names
 * (vecdsl_milvus_runtime.py, hits); a scroll row carries the key under the primary key's name.
 */
public final class MilvusShapes {

	/** The key of a search hit in every Milvus runtime (hits). */
	public static final String HIT_KEY = "id";

	private MilvusShapes() {
	}

	/**
	 * True when the statement goes through the module: it writes mmr, sort or aggregate, or a boost that Milvus's function score
	 * does not express with the vecDSL meaning (any boost on a hybrid or recommend search, a boost with group-by, and every
	 * boost but a single unweighted, unconditional decay function). Every other statement keeps its native
	 * mapping byte for byte: native group-by and the single decay function score.
	 */
	public static boolean moduled(QueryMethod query) {
		if (query instanceof Scroll) {
			return !list(query, "sortClauses").isEmpty();
		}
		if (feature(query, "mmr") != null || !list(query, "sortClauses").isEmpty() || !list(query, "aggregations").isEmpty()) {
			return true;
		}
		BoostBlock boost = (BoostBlock) feature(query, "boost");
		if (boost == null) {
			return false;
		}
		return query instanceof HybridSearch || query instanceof RecommendSearch || feature(query, "groupBy") != null || !nativeBoost(boost);
	}

	/** A boost that a Milvus decay function score expresses: one decay function on a field, without weight, condition, combine or apply. */
	public static boolean nativeBoost(BoostBlock boost) {
		if (boost.getFunctions().size() != 1 || ModelUtil.written(boost, "combine") || ModelUtil.written(boost, "apply")) {
			return false;
		}
		BoostFunction function = boost.getFunctions().get(0);
		return function.getKind() == EBoostKind.DECAY && function.getTarget() != null && !ModelUtil.written(function, "weight")
				&& function.getCondition() == null;
	}

	/** The number of candidates the search retrieves (the module's window rule), or Nil for every matching record (a scroll that sorts). */
	public static Expr window(ShapeSpec shapes) {
		return shapes.window();
	}

	/** The output fields the candidates carry: the listed ones, then every top-level field the spec reads, then the stored vectors it needs. */
	public static List<String> fetched(ShapeSpec shapes, VectorCollection collection, List<String> output) {
		Set<String> result = new LinkedHashSet<>(output);
		for (String name : shapes.reads()) {
			Field field = declared(collection, name);
			if (field instanceof VectorField) {
				throw Unsupported.of("a result-shape clause on vector field " + name);
			}
			result.add(name);
		}
		if (shapes.diversityField() != null) {
			result.add(shapes.diversityField());
		}
		return new ArrayList<>(result);
	}

	/** The field names of an output_fields list (Code items of texts). */
	public static List<String> names(Expr output) {
		List<String> result = new ArrayList<>();
		for (Expr item : ((Items) output).items()) {
			result.add(((Text) item).value());
		}
		return result;
	}

	/** The stored vectors the candidates carry: the diversity field of mmr, and the vector fields of with-vectors. */
	public static List<String> carried(ShapeSpec shapes, VectorCollection collection) {
		Set<String> result = new LinkedHashSet<>();
		if (shapes.diversityField() != null) {
			result.add(shapes.diversityField());
		}
		if (shapes.spec().get("withVectors") instanceof Code.Flag flag && flag.value()) {
			for (VectorField field : ModelUtil.vectorFields(collection)) {
				result.add(ModelUtil.fieldName(field));
			}
		}
		return new ArrayList<>(result);
	}

	/**
	 * The spec for the runtime: field paths, output and exclude with the primary key under the hit's key name, the key name
	 * of the hits, and the diversity field's metric in the module's names where ShapeSpec leaves it to the target.
	 */
	public static Entries spec(ShapeSpec shapes, VectorCollection collection, String keyField, String milvusMetric) {
		String key = ModelUtil.fieldName(collection.getPrimaryKey());
		Entries result = (Entries) renamed(shapes.spec(), key, keyField);
		result.put("keyField", Code.text(keyField));
		if (result.get("mmr") instanceof Entries mmr && mmr.get("metric") instanceof Code.Nil) {
			mmr.put("metric", Code.text(metric(milvusMetric)));
		}
		List<String> integers = integers(collection, keyField);
		if (!integers.isEmpty()) {
			result.put("integers", Code.texts(integers));
		}
		return result;
	}

	/**
	 * The fields whose values the Node SDK returns as text (its loader reads 64-bit integers as strings): the
	 * INT64 fields and the arrays of INT64 of the collection, the primary key under the candidates' key name. The TypeScript
	 * runtime turns their safe integers into numbers before the module compares, sums or boosts them (MAPPING.md note 11);
	 * pymilvus and the Java SDK give numbers, and their runtimes leave the entry unread.
	 */
	public static List<String> integers(VectorCollection collection, String keyField) {
		List<String> result = new ArrayList<>();
		for (PayloadField field : ModelUtil.payloadFields(collection)) {
			if (int64(field.getType()) || field.getType() == EScalarDType.ARRAY && int64(field.getElementType())) {
				result.add(field == collection.getPrimaryKey() ? keyField : ModelUtil.fieldName(field));
			}
		}
		return result;
	}

	private static boolean int64(EScalarDType type) {
		return type == EScalarDType.INT || type == EScalarDType.BIGINT;
	}

	/** A Milvus metric type in the names of the module (vecdsl_shapes.py, _similarity). */
	public static String metric(String milvusMetric) {
		return switch (milvusMetric) {
		case "COSINE" -> "cosine";
		case "IP" -> "dot";
		case "L2" -> "euclidean";
		case "HAMMING" -> "hamming";
		case "JACCARD" -> "jaccard";
		default -> throw Unsupported.of("mmr on a field with metric " + milvusMetric);
		};
	}

	private static Expr renamed(Expr value, String key, String keyField) {
		if (value instanceof Entries entries) {
			Entries result = Code.entries();
			for (Map.Entry<String, Expr> entry : entries.entries().entrySet()) {
				result.put(entry.getKey(), switch (entry.getKey()) {
				case "field" -> path(entry.getValue(), key, keyField);
				case "output", "exclude" -> names(entry.getValue(), key, keyField);
				default -> renamed(entry.getValue(), key, keyField);
				});
			}
			return result;
		}
		if (value instanceof Items items) {
			return Code.items(items.items().stream().map(item -> renamed(item, key, keyField)).toList());
		}
		return value;
	}

	private static Expr path(Expr value, String key, String keyField) {
		if (!(value instanceof Items segments) || segments.items().isEmpty() || !(segments.items().get(0) instanceof Text first)) {
			return value;
		}
		List<Expr> result = new ArrayList<>(segments.items());
		result.set(0, Code.text(first.value().equals(key) ? keyField : first.value()));
		return Code.items(result);
	}

	private static Expr names(Expr value, String key, String keyField) {
		if (!(value instanceof Items items)) {
			return value;
		}
		return Code.texts(items.items().stream().map(item -> ((Text) item).value()).map(name -> name.equals(key) ? keyField : name).toList());
	}

	private static Field declared(VectorCollection collection, String name) {
		for (Field field : collection.getFields()) {
			if (ModelUtil.fieldName(field).equals(name)) {
				return field;
			}
		}
		return null;
	}

	private static Object feature(EObject object, String name) {
		EStructuralFeature feature = object.eClass().getEStructuralFeature(name);
		return feature == null ? null : object.eGet(feature);
	}

	private static List<?> list(EObject object, String name) {
		return feature(object, name) instanceof List<?> items ? items : List.of();
	}
}
