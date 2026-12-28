package org.ftn.vecDSL.generator.lancedb;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.ftn.vecDSL.generator.code.Code;
import org.ftn.vecDSL.generator.code.Code.Entries;
import org.ftn.vecDSL.generator.code.Code.Expr;
import org.ftn.vecDSL.generator.code.Code.Items;
import org.ftn.vecDSL.generator.code.Code.Text;
import org.ftn.vecDSL.generator.common.ShapeSpec;
import org.ftn.vecDSL.generator.common.Unsupported;
import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.Field;
import org.ftn.vecDSL.vecDSL.VectorCollection;
import org.ftn.vecDSL.vecDSL.VectorField;

/**
 * The shared result-shape module (generator/common/shapes/README.md) on a LanceDB table (MAPPING.md note 30):
 * the candidate window, the columns and vector columns the candidates carry, and the runtime spec in the names of the
 * LanceDB hits. A hit carries its key as {@code id} and its payload under the column names (LancedbSchema.column).
 */
public final class LancedbShapes {

	/** The key of a hit in every LanceDB runtime (vecdsl_lancedb_runtime.py, _record). */
	public static final String HIT_KEY = "id";

	/** The clauses that send a search or a scroll through the module; the others keep the runtime's own paging. */
	public static final List<String> CLAUSES = List.of("cursor", "withTotal", "mmr", "boost", "aggregations");

	private LancedbShapes() {
	}

	/**
	 * The number of candidates the runtime retrieves: Nil (every matching row: the runtime asks LanceDB for as many rows as
	 * the table holds) when with-total, aggregate or group-by is written, so that totals, aggregations and groups cover every match
	 * as on the pgvector target; else the module's window rule (ShapeSpec.window).
	 */
	public static Expr window(ShapeSpec shapes) {
		Entries spec = shapes.spec();
		boolean counted = spec.get("withTotal") instanceof Code.Flag flag && flag.value()
				|| spec.get("aggregations") instanceof Items items && !items.items().isEmpty();
		return counted || spec.get("group") instanceof Entries ? new Code.Nil() : shapes.window();
	}

	/** The columns the candidates return: the output, then every top-level field the spec reads, without the key. */
	public static List<String> fetched(ShapeSpec shapes, LancedbSchema schema, VectorCollection collection, LancedbTable table,
			List<String> output) {
		Set<String> result = new LinkedHashSet<>(output);
		for (String name : shapes.reads()) {
			Field field = declared(collection, name);
			if (field == null || field == collection.getPrimaryKey()) {
				continue;
			}
			if (field instanceof VectorField) {
				throw Unsupported.of("a result-shape clause on vector field " + name);
			}
			String column = schema.column(field);
			if (!table.has(column)) {
				throw Unsupported.of("a result-shape clause on " + column + ", which the table no longer has");
			}
			result.add(column);
		}
		return new ArrayList<>(result);
	}

	/**
	 * The vector columns the candidates carry: every vector column with with-vectors, the vector columns the output names,
	 * and the diversity column of mmr.
	 */
	public static List<String> carried(ShapeSpec shapes, LancedbSchema schema, VectorCollection collection, LancedbTable table,
			List<String> listed, boolean withVectors) {
		Set<String> result = new LinkedHashSet<>();
		if (withVectors) {
			result.addAll(table.vectors().keySet().stream().sorted().toList());
		}
		result.addAll(listed);
		if (shapes.diversityField() != null) {
			result.add(schema.column(declared(collection, shapes.diversityField())));
		}
		return new ArrayList<>(result);
	}

	/**
	 * The spec for the runtime: field paths and exclude in column names (the key's declared name becomes the hit key
	 * {@code id}), the output as the plain path prints it (the payload columns, then the vector columns the output names),
	 * the hit key, and the diversity column's metric where ShapeSpec leaves it to the target (the column's LanceDB metric).
	 */
	public static Entries spec(ShapeSpec shapes, LancedbSchema schema, VectorCollection collection, LancedbTable table,
			List<String> output, List<String> listedVectors) {
		String key = ModelUtil.fieldName(collection.getPrimaryKey());
		Entries result = (Entries) renamed(shapes.spec(), schema, collection, key);
		List<String> shown = new ArrayList<>(output);
		for (String vector : listedVectors) {
			if (!shown.contains(vector)) {
				shown.add(vector);
			}
		}
		result.put("output", Code.texts(shown));
		result.put("keyField", Code.text(HIT_KEY));
		if (result.get("mmr") instanceof Entries mmr) {
			String column = schema.column(declared(collection, shapes.diversityField()));
			mmr.put("vectorField", Code.text(column));
			if (mmr.get("metric") instanceof Code.Nil) {
				mmr.put("metric", Code.text(metric(table.vectors().get(column))));
			}
		}
		return result;
	}

	/** The vecDSL metric of a LanceDB distance type (LancedbSchema.lance in reverse; l2 ranks as euclidean, D3). */
	public static String metric(String lance) {
		return switch (lance) {
		case "l2" -> "euclidean";
		case "cosine" -> "cosine";
		case "dot" -> "dot";
		case "hamming" -> "hamming";
		default -> throw Unsupported.of("mmr over a vector column with LanceDB distance " + lance);
		};
	}

	private static Expr renamed(Expr value, LancedbSchema schema, VectorCollection collection, String key) {
		if (value instanceof Entries entries) {
			Entries result = Code.entries();
			for (Map.Entry<String, Expr> entry : entries.entries().entrySet()) {
				result.put(entry.getKey(), switch (entry.getKey()) {
				case "field" -> path(entry.getValue(), schema, collection, key);
				case "exclude" -> names(entry.getValue(), schema, collection, key);
				default -> renamed(entry.getValue(), schema, collection, key);
				});
			}
			return result;
		}
		if (value instanceof Items items) {
			return Code.items(items.items().stream().map(item -> renamed(item, schema, collection, key)).toList());
		}
		return value;
	}

	private static Expr path(Expr value, LancedbSchema schema, VectorCollection collection, String key) {
		if (!(value instanceof Items segments) || segments.items().isEmpty() || !(segments.items().get(0) instanceof Text first)) {
			return value;
		}
		List<Expr> result = new ArrayList<>(segments.items());
		result.set(0, Code.text(name(schema, collection, first.value(), key)));
		return Code.items(result);
	}

	private static Expr names(Expr value, LancedbSchema schema, VectorCollection collection, String key) {
		if (!(value instanceof Items items)) {
			return value;
		}
		return Code.texts(items.items().stream().map(item -> name(schema, collection, ((Text) item).value(), key)).toList());
	}

	/** A declared field's name in the hits: the hit key for the primary key, else its column. */
	private static String name(LancedbSchema schema, VectorCollection collection, String declared, String key) {
		if (declared.equals(key)) {
			return HIT_KEY;
		}
		Field field = declared(collection, declared);
		return field == null ? declared : schema.column(field);
	}

	private static Field declared(VectorCollection collection, String name) {
		for (Field field : collection.getFields()) {
			if (ModelUtil.fieldName(field).equals(name)) {
				return field;
			}
		}
		return null;
	}
}
