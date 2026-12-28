package org.ftn.vecdsl.builder;

import java.util.ArrayList;
import java.util.Collections;
import java.util.EnumMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

/**
 * Every generated node and document-level type, and the generic runtime the generated records call (BUILDERS.md,
 * section 2). Nothing here names a node, a member or an enumeration of the IR.
 */
public interface Node {
    /** The IR object of this node: `$type` first, then every member in schema order (N1), no `$norm`. */
    Map<String, Object> toJson();

    /** The qualified-name pattern of a reference (SEMANTICS N12). */
    Pattern QUALIFIED_NAME = Pattern.compile("^[^.#/]+(\\.[^.#/]+)*(#[1-9][0-9]*)?$");

    /**
     * The IR form of a member value: nodes, enumerations, lists and maps recursively; an integral double below
     * 10^15 becomes a long (SEMANTICS N14), so `40.0` is written `40`.
     */
    static Object json(Object value) {
        if (value instanceof Node node) {
            return node.toJson();
        }
        if (value instanceof IrEnum literal) {
            return literal.value();
        }
        if (value instanceof Double number) {
            double d = number;
            if (d == Math.rint(d) && Math.abs(d) < 1e15) {
                return (long) d;
            }
            return number;
        }
        if (value instanceof Float number) {
            return json(number.doubleValue());
        }
        if (value instanceof Integer number) {
            return number.longValue();
        }
        if (value instanceof List<?> list) {
            List<Object> out = new ArrayList<>(list.size());
            for (Object item : list) {
                out.add(json(item));
            }
            return out;
        }
        if (value instanceof Map<?, ?> map) {
            Map<String, Object> out = new LinkedHashMap<>();
            map.forEach((k, v) -> out.put(k instanceof IrEnum e ? e.value() : String.valueOf(k), json(v)));
            return out;
        }
        return value;
    }

    /** The IR document of a program node (BUILDERS.md, section 6). */
    static Map<String, Object> document(String irVersion, Node program) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("vecdsl-ir", irVersion);
        out.put("program", program.toJson());
        out.put("spans", new LinkedHashMap<String, Object>());
        out.put("literals", new LinkedHashMap<String, Object>());
        return out;
    }

    /** A required component: not null. */
    static <T> T require(T value, String where) {
        if (value == null) {
            throw new BuilderError(where + ": required, got null");
        }
        return value;
    }

    /** A reference: null, or a qualified name such as `products.embedding`. */
    static String qname(String value, String where) {
        if (value != null && !QUALIFIED_NAME.matcher(value).matches()) {
            throw new BuilderError(where + ": expected a qualified name such as 'products.embedding', got '" + value
                + "'");
        }
        return value;
    }

    /** A list of references. */
    static List<String> qnames(List<String> values, String where) {
        List<String> out = list(values, where);
        for (int i = 0; i < out.size(); i++) {
            qname(out.get(i), where + "[" + i + "]");
        }
        return out;
    }

    /** A list member: null becomes the empty list (N1); the copy is immutable; a null item is refused. */
    static <T> List<T> list(List<T> values, String where) {
        if (values == null) {
            return List.of();
        }
        for (int i = 0; i < values.size(); i++) {
            if (values.get(i) == null) {
                throw new BuilderError(where + "[" + i + "]: a list item cannot be null");
            }
        }
        return List.copyOf(values);
    }

    /** Vendor-keyed blocks (N13): null becomes empty; keys in the enumeration's order; immutable. */
    static <K extends Enum<K>, T> Map<K, List<List<T>>> vendorMap(Map<K, List<List<T>>> map, String where) {
        if (map == null || map.isEmpty()) {
            return Map.of();
        }
        Map<K, List<List<T>>> out = new EnumMap<>(map);
        for (Map.Entry<K, List<List<T>>> entry : out.entrySet()) {
            String at = where + "[" + entry.getKey() + "]";
            List<List<T>> blocks = list(entry.getValue(), at);
            List<List<T>> copied = new ArrayList<>(blocks.size());
            for (int i = 0; i < blocks.size(); i++) {
                copied.add(list(blocks.get(i), at + "[" + i + "]"));
            }
            entry.setValue(List.copyOf(copied));
        }
        return Collections.unmodifiableMap(out);
    }

    /** A string-keyed map: null becomes empty; insertion order kept; immutable. */
    static <V> Map<String, V> stringMap(Map<String, V> map, String where) {
        if (map == null || map.isEmpty()) {
            return Map.of();
        }
        Map<String, V> out = new LinkedHashMap<>();
        map.forEach((k, v) -> out.put(require(k, where + " key"), require(v, where + "[" + k + "]")));
        return Collections.unmodifiableMap(out);
    }

    /** An inline enumeration of strings. */
    static String oneOf(String value, String where, String... allowed) {
        for (String candidate : allowed) {
            if (candidate.equals(value)) {
                return value;
            }
        }
        throw new BuilderError(where + ": expected one of " + String.join(", ", allowed) + ", got '" + value + "'");
    }
}
