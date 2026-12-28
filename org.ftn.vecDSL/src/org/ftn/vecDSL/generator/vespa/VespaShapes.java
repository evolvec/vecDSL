package org.ftn.vecDSL.generator.vespa;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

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
 * The shared result-shape module (generator/common/shapes/README.md) on a Vespa document type (MAPPING.md note
 * 40): which clauses send a search through it, the candidate window, the fields the candidates read, and the runtime spec in
 * the names of the Vespa hits. A hit carries its key as {@code id} and its fields under their schema names
 * (VespaSchema.name).
 */
public final class VespaShapes {

	/** The key of a hit in every Vespa runtime (vecdsl_vespa_runtime.py, _project). */
	public static final String HIT_KEY = "id";

	/** The clauses that send a search through the module; the others keep the runtime's own paging, sort and grouping. */
	public static final List<String> CLAUSES = List.of("mmr", "boost", "aggregations");

	private VespaShapes() {
	}

	/** True when with-total or aggregate is written: every match is a candidate. */
	public static boolean counted(ShapeSpec shapes) {
		Entries spec = shapes.spec();
		return spec.get("withTotal") instanceof Code.Flag flag && flag.value()
				|| spec.get("aggregations") instanceof Items items && !items.items().isEmpty();
	}

	/**
	 * The hits (and the nearestNeighbor targetHits) of the candidate query: every match, read in one result of maxHits
	 * (VespaPackage.MAX_HITS, the query profile's limit) whose count the runtime checks against the count query, with
	 * with-total or aggregate; else the module's window rule (ShapeSpec.window).
	 */
	public static int window(ShapeSpec shapes) {
		if (counted(shapes)) {
			return VespaPackage.MAX_HITS;
		}
		if (!(shapes.window() instanceof Code.Num num)) {
			throw Unsupported.of("a result-shape clause without a limit");
		}
		int window = (int) num.value();
		if (window > VespaPackage.MAX_HITS) {
			throw Unsupported.of("a result-shape window of " + window + " hits; the query profile allows " + VespaPackage.MAX_HITS);
		}
		return window;
	}

	/** The fields the candidates return: the output, then every top-level field the spec reads, without the key. */
	public static List<String> fetched(ShapeSpec shapes, VespaSchema schema, VectorCollection collection, List<String> output) {
		List<String> result = new ArrayList<>(output);
		for (String name : shapes.reads()) {
			Field field = declared(collection, name);
			if (field == null || field == collection.getPrimaryKey()) {
				continue;
			}
			if (field instanceof VectorField) {
				throw Unsupported.of("a result-shape clause on vector field " + name);
			}
			String named = schema.name(collection, field);
			if (!result.contains(named)) {
				result.add(named);
			}
		}
		return result;
	}

	/** The vector fields the candidates carry: those the search returns, and the diversity field of mmr. */
	public static List<String> carried(ShapeSpec shapes, VespaSchema schema, VectorCollection collection, List<String> vectors) {
		List<String> result = new ArrayList<>(vectors);
		if (shapes.diversityField() != null) {
			String named = schema.name(collection, declared(collection, shapes.diversityField()));
			if (!result.contains(named)) {
				result.add(named);
			}
		}
		return result;
	}

	/**
	 * The spec for the runtime: field paths and exclude in schema names (the key's declared name becomes the hit key
	 * {@code id}), the output as the plain search prints it (the output fields, then the vector fields it returns), the hit
	 * key, the diversity field's schema name, and its metric where ShapeSpec leaves it to the target.
	 */
	public static Entries spec(ShapeSpec shapes, VespaSchema schema, VectorCollection collection, List<String> output,
			List<String> vectors, String metric) {
		String key = ModelUtil.fieldName(collection.getPrimaryKey());
		Entries result = (Entries) renamed(shapes.spec(), schema, collection, key);
		List<String> shown = new ArrayList<>(output);
		for (String vector : vectors) {
			if (!shown.contains(vector)) {
				shown.add(vector);
			}
		}
		result.put("output", Code.texts(shown));
		result.put("withVectors", Code.flag(false));
		result.put("keyField", Code.text(HIT_KEY));
		if (result.get("mmr") instanceof Entries mmr) {
			mmr.put("vectorField", Code.text(schema.name(collection, declared(collection, shapes.diversityField()))));
			if (mmr.get("metric") instanceof Code.Nil) {
				mmr.put("metric", Code.text(metric));
			}
		}
		return result;
	}

	private static Expr renamed(Expr value, VespaSchema schema, VectorCollection collection, String key) {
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

	private static Expr path(Expr value, VespaSchema schema, VectorCollection collection, String key) {
		if (!(value instanceof Items segments) || segments.items().isEmpty() || !(segments.items().get(0) instanceof Text first)) {
			return value;
		}
		List<Expr> result = new ArrayList<>(segments.items());
		result.set(0, Code.text(name(schema, collection, first.value(), key)));
		return Code.items(result);
	}

	private static Expr names(Expr value, VespaSchema schema, VectorCollection collection, String key) {
		if (!(value instanceof Items items)) {
			return value;
		}
		return Code.texts(items.items().stream().map(item -> name(schema, collection, ((Text) item).value(), key)).toList());
	}

	/** A declared field's name in the hits: the hit key for the primary key, else its schema name. */
	private static String name(VespaSchema schema, VectorCollection collection, String declared, String key) {
		if (declared.equals(key)) {
			return HIT_KEY;
		}
		Field field = declared(collection, declared);
		return field == null ? declared : schema.name(collection, field);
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
