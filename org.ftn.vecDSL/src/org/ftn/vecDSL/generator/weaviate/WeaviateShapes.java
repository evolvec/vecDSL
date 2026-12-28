package org.ftn.vecDSL.generator.weaviate;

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
import org.ftn.vecDSL.util.ModelUtil;
import org.ftn.vecDSL.vecDSL.Field;
import org.ftn.vecDSL.vecDSL.PayloadField;
import org.ftn.vecDSL.vecDSL.VectorCollection;
import org.ftn.vecDSL.vecDSL.VectorField;

/**
 * The shared result-shape module (generator/common/shapes/README.md) on a Weaviate collection (MAPPING.md note 23):
 * the candidate window, the properties and named vectors the candidates carry, and the runtime spec in the names the
 * Weaviate hits use. A search hit carries its key as {@code id} and its payload under the property names, which equal the
 * field names except for the key property (WeaviateSchema.propertyName); a scroll row carries the key under the field name.
 */
public final class WeaviateShapes {

	/** The key of a search hit in every Weaviate runtime (vecdsl_weaviate_runtime.py, _hits). */
	public static final String HIT_KEY = "id";

	private WeaviateShapes() {
	}

	/**
	 * The number of candidates the runtime retrieves: Nil (every matching object) when with-total or aggregate is written,
	 * because Weaviate counts every match (the driver declares windowedTotals false); else the
	 * module's window rule (ShapeSpec.window).
	 */
	public static Expr window(ShapeSpec shapes) {
		Entries spec = shapes.spec();
		boolean counted = spec.get("withTotal") instanceof Code.Flag flag && flag.value()
				|| spec.get("aggregations") instanceof Items items && !items.items().isEmpty();
		return counted ? new Code.Nil() : shapes.window();
	}

	/** The properties the candidates return: the output, then every top-level field the spec reads, without the key. */
	public static List<String> fetched(ShapeSpec shapes, VectorCollection collection, List<String> output) {
		Set<String> result = new LinkedHashSet<>(output);
		for (String name : shapes.reads()) {
			Field field = declared(collection, name);
			if (field == collection.getPrimaryKey()) {
				continue;
			}
			if (field instanceof VectorField) {
				throw org.ftn.vecDSL.generator.common.Unsupported.of("a result-shape clause on vector field " + name);
			}
			result.add(field instanceof PayloadField ? WeaviateSchema.propertyName(collection, field) : name);
		}
		return new ArrayList<>(result);
	}

	/** The named vectors the candidates carry: every stored vector with with-vectors (the runtime already adds them), else the diversity field of mmr. */
	public static List<String> carried(ShapeSpec shapes, List<String> vectors) {
		List<String> result = new ArrayList<>(vectors);
		if (shapes.diversityField() != null && !result.contains(shapes.diversityField())) {
			result.add(shapes.diversityField());
		}
		return result;
	}

	/**
	 * The spec for the runtime: field paths, output and exclude in property names (the key's declared name becomes the
	 * hit's key name), the key name of the hits, and the diversity field's metric where ShapeSpec leaves it to the target.
	 */
	public static Entries spec(ShapeSpec shapes, VectorCollection collection, String keyField, String metric) {
		String key = ModelUtil.fieldName(collection.getPrimaryKey());
		Entries result = (Entries) renamed(shapes.spec(), collection, key, keyField);
		result.put("keyField", Code.text(keyField));
		if (result.get("mmr") instanceof Entries mmr && mmr.get("metric") instanceof Code.Nil) {
			mmr.put("metric", Code.text(metric));
		}
		return result;
	}

	private static Expr renamed(Expr value, VectorCollection collection, String key, String keyField) {
		if (value instanceof Entries entries) {
			Entries result = Code.entries();
			for (Map.Entry<String, Expr> entry : entries.entries().entrySet()) {
				result.put(entry.getKey(), switch (entry.getKey()) {
				case "field" -> path(entry.getValue(), collection, key, keyField);
				case "output", "exclude" -> names(entry.getValue(), collection, key, keyField);
				default -> renamed(entry.getValue(), collection, key, keyField);
				});
			}
			return result;
		}
		if (value instanceof Items items) {
			return Code.items(items.items().stream().map(item -> renamed(item, collection, key, keyField)).toList());
		}
		return value;
	}

	private static Expr path(Expr value, VectorCollection collection, String key, String keyField) {
		if (!(value instanceof Items segments) || segments.items().isEmpty() || !(segments.items().get(0) instanceof Text first)) {
			return value;
		}
		List<Expr> result = new ArrayList<>(segments.items());
		result.set(0, Code.text(name(collection, first.value(), key, keyField)));
		return Code.items(result);
	}

	private static Expr names(Expr value, VectorCollection collection, String key, String keyField) {
		if (!(value instanceof Items items)) {
			return value;
		}
		return Code.texts(items.items().stream().map(item -> name(collection, ((Text) item).value(), key, keyField)).toList());
	}

	/** A declared field's name in the hits: the hit key for the primary key, the property name for a payload field. */
	private static String name(VectorCollection collection, String declared, String key, String keyField) {
		if (declared.equals(key)) {
			return keyField;
		}
		Field field = declared(collection, declared);
		return field instanceof PayloadField ? WeaviateSchema.propertyName(collection, field) : declared;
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
