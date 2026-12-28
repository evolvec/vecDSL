/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.BiConsumer;

import org.ftn.vecdsl.vdbc.StatementResult;

/**
 * Views of an IR document that the core reads: kinds, parameters, slots, collections, spans. A port of the Python
 * core's {@code vecdsl/_ir.py}, function for function, so that the three hosts read the IR alike.
 */
final class Ir {

	private Ir() {
	}

	static final Map<String, StatementResult.Kind> KIND_OF = new LinkedHashMap<>();
	static final List<String> SECRET_ATTRIBUTES = List.of("apiKey", "password", "token");

	static {
		for (String c : List.of("VectorSearch", "KeywordSearch", "HybridSearch", "RecommendSearch", "GetById", "Scroll",
				"Sample", "GenerativeSearch")) {
			KIND_OF.put(c, StatementResult.Kind.ROWS);
		}
		for (String c : List.of("Insert", "Upsert", "Update", "Delete", "BulkImport")) {
			KIND_OF.put(c, StatementResult.Kind.COUNT);
		}
		for (String c : List.of("Count", "Describe", "DistanceMatrix", "ListObjects", "AwaitIndex")) {
			KIND_OF.put(c, StatementResult.Kind.VALUE);
		}
		for (String c : List.of("Create", "Alter", "Drop", "Load", "Release", "Flush", "Compact", "Snapshot", "Restore",
				"DropSnapshot", "Clone", "RebuildIndex", "SwapAlias", "RefreshExternal", "Truncate",
				"EmbeddingMigration")) {
			KIND_OF.put(c, StatementResult.Kind.DONE);
		}
		for (String c : List.of("BatchQuery", "Transaction")) {
			KIND_OF.put(c, StatementResult.Kind.BATCH);
		}
	}

	@SuppressWarnings("unchecked")
	static Map<String, Object> map(Object value) {
		return value instanceof Map<?, ?> ? (Map<String, Object>) value : null;
	}

	@SuppressWarnings("unchecked")
	static List<Object> list(Object value) {
		return value instanceof List<?> ? (List<Object>) value : List.of();
	}

	static boolean isConnection(Map<String, Object> method) {
		Map<String, Object> definition = map(method.get("definition"));
		return "Create".equals(method.get("$type")) && definition != null
				&& "Connection".equals(definition.get("$type"));
	}

	/** The result kind of a statement: SKIPPED for a connection statement, else the table of SPEC 6.5. */
	static StatementResult.Kind kind(Map<String, Object> method) {
		if (isConnection(method)) {
			return StatementResult.Kind.SKIPPED;
		}
		return KIND_OF.getOrDefault(String.valueOf(method.get("$type")), StatementResult.Kind.DONE);
	}

	/** The JSON value of an IR literal node. */
	static Object literal(Object value) {
		Map<String, Object> node = map(value);
		if (node == null) {
			return value;
		}
		Object type = node.get("$type");
		if ("StringLit".equals(type) || "NumberLit".equals(type) || "BoolLit".equals(type)) {
			return node.get("value");
		}
		if ("NullLit".equals(type)) {
			return null;
		}
		if ("ListLit".equals(type)) {
			List<Object> items = new ArrayList<>();
			for (Object item : list(node.get("items"))) {
				items.add(literal(item));
			}
			return items;
		}
		Map<String, Object> out = new LinkedHashMap<>();
		node.forEach((k, v) -> {
			if (!"$type".equals(k) && !"$norm".equals(k)) {
				out.put(k, literal(v));
			}
		});
		return out;
	}

	/** Every object of a subtree with its JSON pointer, in document order ($norm members excluded). */
	static void walk(Object node, String path, BiConsumer<String, Map<String, Object>> visit) {
		Map<String, Object> object = map(node);
		if (object != null) {
			visit.accept(path, object);
			for (Map.Entry<String, Object> entry : object.entrySet()) {
				if (!"$norm".equals(entry.getKey())) {
					walk(entry.getValue(), path + "/" + escape(entry.getKey()), visit);
				}
			}
		} else if (node instanceof List<?> items) {
			for (int i = 0; i < items.size(); i++) {
				walk(items.get(i), path + "/" + i, visit);
			}
		}
	}

	static List<Map.Entry<String, Map<String, Object>>> walk(Object node, String path) {
		List<Map.Entry<String, Map<String, Object>>> found = new ArrayList<>();
		walk(node, path, (p, n) -> found.add(Map.entry(p, n)));
		return found;
	}

	static String escape(String key) {
		return key.replace("~", "~0").replace("/", "~1");
	}

	/** The names of the parameters (or environment variables) a statement reads, in document order, each once. */
	static List<String> slots(Map<String, Object> method, String kindOfSlot) {
		List<String> found = new ArrayList<>();
		walk(method, "", (path, node) -> {
			Map<String, Object> norm = map(node.get("$norm"));
			if (norm != null) {
				Map<String, Object> slot = map(norm.get("slot"));
				if (slot != null && kindOfSlot.equals(slot.get("kind"))) {
					String name = String.valueOf(slot.get("name"));
					if (!found.contains(name)) {
						found.add(name);
					}
				}
			}
		});
		return found;
	}

	/** The collection definitions of the program by name (create collection statements, nested ones included). */
	static Map<String, Map<String, Object>> collections(Map<String, Object> program) {
		Map<String, Map<String, Object>> found = new LinkedHashMap<>();
		walk(program.get("methods") == null ? List.of() : program.get("methods"), "", (path, node) -> {
			if ("VectorCollection".equals(node.get("$type")) && node.get("name") instanceof String name) {
				found.putIfAbsent(name, node);
			}
		});
		return found;
	}

	/** The declared dimension of every vector field, by qualified name collection.field. */
	static Map<String, Integer> vectorDimensions(Map<String, Object> program) {
		Map<String, Integer> dims = new LinkedHashMap<>();
		collections(program).forEach((name, collection) -> {
			for (Object item : list(collection.get("fields"))) {
				Map<String, Object> field = map(item);
				if (field != null && "VectorField".equals(field.get("$type")) && isInt(field.get("dimension"))) {
					dims.put(name + "." + field.get("name"), ((Number) field.get("dimension")).intValue());
				}
			}
		});
		return dims;
	}

	private static boolean isInt(Object value) {
		return value instanceof Long || value instanceof Integer;
	}

	/**
	 * Parameter of type records to the fields of the collections it is written into whose values are binary32: the float
	 * fields, and the array fields of element type float, of every collection that an insert, upsert or update with
	 * from-param writes it into. Only collections defined in the program are known; a collection defined elsewhere keeps
	 * the values as bound (its engine stores them in its own type).
	 */
	static Map<String, List<String>> binary32Fields(Map<String, Object> program) {
		Map<String, Map<String, Object>> defined = collections(program);
		Map<String, List<String>> found = new LinkedHashMap<>();
		walk(program.get("methods") == null ? List.of() : program.get("methods"), "", (path, node) -> {
			Map<String, Object> source = map(node.get("source"));
			if (source == null || !"ParamSource".equals(source.get("$type"))) {
				return;
			}
			Map<String, Object> param = map(source.get("param"));
			Map<String, Object> collection = defined.get(String.valueOf(node.get("collection")));
			if (param == null || collection == null) {
				return;
			}
			List<String> names = found.computeIfAbsent(String.valueOf(param.get("param")), key -> new ArrayList<>());
			for (Object item : list(collection.get("fields"))) {
				Map<String, Object> field = map(item);
				if (field != null && "PayloadField".equals(field.get("$type"))
						&& ("float".equals(field.get("type"))
								|| "array".equals(field.get("type")) && "float".equals(field.get("elementType")))
						&& !names.contains(String.valueOf(field.get("name")))) {
					names.add(String.valueOf(field.get("name")));
				}
			}
		});
		return found;
	}

	/** The comparisons whose value the pre-flight check checks for null. */
	static final List<String> NULL_COMPARED = List.of("eq", "neq", "in", "not_in");

	/**
	 * Statement index to the parameters that a comparison eq, neq, in or not_in takes as its value, alone or as an item of a
	 * list: a null bound to one of them is the comparison with null that the validator refuses at check
	 * (wf.cmp.nullLiteral), so the pre-flight check refuses it the same way.
	 */
	static Map<Integer, List<String>> nullCompared(Map<String, Object> program) {
		Map<Integer, List<String>> found = new LinkedHashMap<>();
		List<Object> methods = list(program.get("methods"));
		for (int index = 0; index < methods.size(); index++) {
			List<String> names = new ArrayList<>();
			walk(methods.get(index), "", (path, node) -> {
				if ("Predicate".equals(node.get("$type")) && NULL_COMPARED.contains(String.valueOf(node.get("op")))) {
					walk(node.get("value"), "", (inner, value) -> {
						String name = String.valueOf(value.get("param"));
						if ("ParamRef".equals(value.get("$type")) && !names.contains(name)) {
							names.add(name);
						}
					});
				}
			});
			if (!names.isEmpty()) {
				found.put(index, names);
			}
		}
		return found;
	}

	/** One use of a parameter as the query vector of a field with a declared dimension. */
	record VectorUse(int statement, String parameter, String field, int dimension) {
	}

	static List<VectorUse> queryVectorUses(Map<String, Object> program) {
		Map<String, Integer> dims = vectorDimensions(program);
		List<VectorUse> uses = new ArrayList<>();
		List<Object> methods = list(program.get("methods"));
		for (int index = 0; index < methods.size(); index++) {
			queryUses(methods.get(index), null, index, dims, uses);
		}
		return uses;
	}

	private static void queryUses(Object node, String field, int index, Map<String, Integer> dims,
			List<VectorUse> uses) {
		Map<String, Object> object = map(node);
		if (object != null) {
			Object own = object.get("vectorField");
			Map<String, Object> norm = map(object.get("$norm"));
			if (own instanceof String s) {
				field = s;
			} else if (norm != null && norm.get("field") instanceof String s) {
				field = s;
			}
			if ("QueryInput".equals(object.get("$type")) && "vector".equals(object.get("kind"))) {
				Map<String, Object> value = map(object.get("value"));
				if (value != null && "ParamRef".equals(value.get("$type")) && field != null
						&& dims.containsKey(field)) {
					VectorUse use = new VectorUse(index, String.valueOf(value.get("param")), field, dims.get(field));
					if (!uses.contains(use)) {
						uses.add(use);
					}
				}
			}
			for (Map.Entry<String, Object> entry : object.entrySet()) {
				if (!"$norm".equals(entry.getKey())) {
					queryUses(entry.getValue(), field, index, dims, uses);
				}
			}
		} else if (node instanceof List<?> items) {
			for (Object item : items) {
				queryUses(item, field, index, dims, uses);
			}
		}
	}

	/** One string literal written in a secret-bearing attribute of a connection. */
	record SecretLiteral(int statement, String pointer, String attribute, String connection) {
	}

	static List<SecretLiteral> secretLiterals(Map<String, Object> program) {
		List<SecretLiteral> found = new ArrayList<>();
		List<Object> methods = list(program.get("methods"));
		for (int index = 0; index < methods.size(); index++) {
			int number = index;
			walk(methods.get(index), "/methods/" + index, (path, node) -> {
				if (!"Connection".equals(node.get("$type"))) {
					return;
				}
				for (String attribute : SECRET_ATTRIBUTES) {
					Map<String, Object> value = map(node.get(attribute));
					if (value != null && "StringLit".equals(value.get("$type"))) {
						found.add(new SecretLiteral(number, path + "/" + attribute, attribute,
								String.valueOf(node.get("name"))));
					}
				}
			});
		}
		return found;
	}

	/** The JSON pointer of the first object of class cls inside a statement. */
	static String firstPointer(Map<String, Object> method, String base, String cls) {
		for (Map.Entry<String, Map<String, Object>> entry : walk(method, base)) {
			if (cls.equals(entry.getValue().get("$type"))) {
				return entry.getKey();
			}
		}
		return null;
	}
}
