package org.ftn.vecDSL.generator.elasticsearch;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.ftn.vecDSL.generator.code.Code;
import org.ftn.vecDSL.generator.code.Code.Entries;
import org.ftn.vecDSL.generator.code.Code.Expr;
import org.ftn.vecDSL.generator.common.Unsupported;

/**
 * The Elasticsearch index of a vecDSL collection as the statements so far leave it: its name, its key field, its fields with
 * their mappings, and the hidden keyword fields that carry tenants, namespaces and partitions. The same descriptor serves the
 * index creation, the writes and the queries; alter statements derive a new one (an added, dropped or renamed field, a new
 * index name).
 */
public record ElasticsearchIndex(String name, String key, List<Field> fields, String tenant, String namespace, String partition,
		Map<String, String> renames, String database) {

	/**
	 * Whether a keyword field with max-length gets {@code ignore_above} in the mapping. false: max-length
	 * is checked by the runtime before each write (the limit's max_length) and the mapping has no ignore_above, so a write from
	 * outside EvolVEC is indexed, or refused by the engine when a term exceeds Lucene's 32766-byte limit, and never stored
	 * unfindable. true keeps ignore_above beside the runtime
	 * check, for an Elasticsearch version that stores an over-long keyword term without an error.
	 */
	public static final boolean IGNORE_ABOVE = false;

	/** A vector field: element type, dimensions, Elasticsearch similarity and the vecDSL metric it implements. */
	public record Vector(String element, int dims, String similarity, String metric, boolean sparse) {
	}

	/**
	 * A mapped field: its mapping, whether it is a full-text (text) field with an exact keyword sub-field, its vector, whether
	 * it is a nested field, and its default value for writes.
	 */
	public record Field(String name, Entries mapping, boolean fullText, Vector vector, boolean nested, Expr defaultValue, Entries limit) {

		/** A field without a runtime limit (the limit is the declared field-limit clauses). */
		public Field(String name, Entries mapping, boolean fullText, Vector vector, boolean nested, Expr defaultValue) {
			this(name, mapping, fullText, vector, nested, defaultValue, null);
		}

		/** The name a filter compares: the keyword sub-field of a full-text field, else the field. */
		public String exact() {
			return fullText ? name + "." + ElasticsearchBodies.RAW : name;
		}
	}

	/** The types of index_options in the order in which a mapping update may replace one by a later one. */
	private static final List<String> UPGRADES = List.of("flat", "int8_flat", "int4_flat", "bbq_flat", "hnsw", "int8_hnsw", "int4_hnsw", "bbq_hnsw");

	/**
	 * Why the server would refuse new index_options for a mapped dense_vector field, null when it takes them: the type never goes
	 * back, bbq_flat goes to bbq_hnsw only, and m never falls (updatableTo in DenseVectorFieldMapper 9.5.6).
	 */
	public static String refusedUpdate(Entries current, Entries next) {
		String from = ((Code.Text) current.get("type")).value();
		String to = ((Code.Text) next.get("type")).value();
		if (UPGRADES.indexOf(to) < UPGRADES.indexOf(from) || from.equals("bbq_flat") && to.endsWith("hnsw") && !to.equals("bbq_hnsw")) {
			return "index_options of type " + to + " on an existing field whose index has type " + from
					+ "; Elasticsearch replaces them by a later type of " + String.join(", ", UPGRADES) + " only. Declare the index in the collection";
		}
		if (from.endsWith("hnsw") && connections(next) < connections(current)) {
			return "max-degree " + connections(next) + " on an existing field whose index has " + connections(current)
					+ "; Elasticsearch never lowers m of a mapped field. Declare the index in the collection";
		}
		return null;
	}

	/** m of index_options; the server's default is 16. */
	private static int connections(Entries options) {
		return options.get("m") instanceof Code.Num m ? (int) m.value() : 16;
	}

	public Field field(String declared) {
		String current = renames.getOrDefault(declared, declared);
		for (Field field : fields) {
			if (field.name().equals(current)) {
				return field;
			}
		}
		throw Unsupported.of("field " + declared + ", which index " + name + " does not have (dropped by an earlier alter statement)");
	}

	public boolean has(String declared) {
		String current = renames.getOrDefault(declared, declared);
		return fields.stream().anyMatch(field -> field.name().equals(current));
	}

	public Field keyField() {
		return field(key);
	}

	public ElasticsearchIndex with(Field field) {
		List<Field> result = new ArrayList<>(fields);
		result.removeIf(existing -> existing.name().equals(field.name()));
		result.add(field);
		return new ElasticsearchIndex(name, key, result, tenant, namespace, partition, renames, database);
	}

	public ElasticsearchIndex without(String declared) {
		String current = renames.getOrDefault(declared, declared);
		List<Field> result = new ArrayList<>(fields);
		result.removeIf(field -> field.name().equals(current));
		return new ElasticsearchIndex(name, key, result, tenant, namespace, partition, renames, database);
	}

	public ElasticsearchIndex renamed(String declared, String newName) {
		Field old = field(declared);
		List<Field> result = new ArrayList<>();
		for (Field field : fields) {
			result.add(field == old ? new Field(newName, field.mapping(), field.fullText(), field.vector(), field.nested(), field.defaultValue(), field.limit()) : field);
		}
		Map<String, String> moved = new LinkedHashMap<>(renames);
		moved.put(declared, newName);
		return new ElasticsearchIndex(name, key, result, tenant, namespace, partition, moved, database);
	}

	public ElasticsearchIndex named(String newName) {
		return new ElasticsearchIndex(newName, key, fields, tenant, namespace, partition, renames, database);
	}

	/**
	 * The declared field limits the runtime checks before each write: max_items of an array_len
	 * clause and max_size of a max_size clause, per field name.
	 */
	public Map<String, Expr> limits() {
		Map<String, Expr> result = new LinkedHashMap<>();
		for (Field field : fields) {
			if (field.limit() != null) {
				result.put(field.name(), field.limit());
			}
		}
		return result;
	}

	/** Default values of the fields that declare one, for the writes that leave them out. */
	public Map<String, Expr> defaults() {
		Map<String, Expr> result = new LinkedHashMap<>();
		for (Field field : fields) {
			if (field.defaultValue() != null) {
				result.put(field.name(), field.defaultValue());
			}
		}
		return result;
	}
}
