/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * A small JSON reader and writer for the core: objects are LinkedHashMap (member order kept), arrays ArrayList,
 * strings String, true and false Boolean, null null. A number token without a fraction or an exponent that fits a long
 * is a Long, every other number a Double. The writer writes Float values with Float.toString, so a float[] vector
 * bound as 0.9f is written 0.9 and not as the double it widens to.
 */
public final class Json {

	private final String text;
	private int at;

	private Json(String text) {
		this.text = text;
	}

	/** Parses one JSON text; trailing whitespace is allowed, anything else is an error. */
	public static Object parse(String text) {
		Json reader = new Json(text);
		reader.space();
		Object value = reader.value(0);
		reader.space();
		if (reader.at != text.length()) {
			throw reader.error("unexpected text after the value");
		}
		return value;
	}

	/** Parses a JSON object. */
	@SuppressWarnings("unchecked")
	public static Map<String, Object> parseObject(String text) {
		Object value = parse(text);
		if (!(value instanceof Map)) {
			throw new IllegalArgumentException("not a JSON object");
		}
		return (Map<String, Object>) value;
	}

	private IllegalArgumentException error(String message) {
		return new IllegalArgumentException("JSON at offset " + at + ": " + message);
	}

	private void space() {
		while (at < text.length()) {
			char c = text.charAt(at);
			if (c == ' ' || c == '\t' || c == '\n' || c == '\r') {
				at++;
			} else {
				break;
			}
		}
	}

	private Object value(int depth) {
		if (depth > 512) {
			throw error("nested too deeply");
		}
		if (at >= text.length()) {
			throw error("unexpected end");
		}
		char c = text.charAt(at);
		switch (c) {
		case '{':
			return object(depth);
		case '[':
			return array(depth);
		case '"':
			return string();
		case 't':
			literal("true");
			return Boolean.TRUE;
		case 'f':
			literal("false");
			return Boolean.FALSE;
		case 'n':
			literal("null");
			return null;
		default:
			if (c == '-' || (c >= '0' && c <= '9')) {
				return number();
			}
			throw error("unexpected character '" + c + "'");
		}
	}

	private void literal(String word) {
		if (!text.startsWith(word, at)) {
			throw error("expected " + word);
		}
		at += word.length();
	}

	private Map<String, Object> object(int depth) {
		Map<String, Object> map = new LinkedHashMap<>();
		at++;
		space();
		if (at < text.length() && text.charAt(at) == '}') {
			at++;
			return map;
		}
		while (true) {
			space();
			if (at >= text.length() || text.charAt(at) != '"') {
				throw error("expected a member name");
			}
			String key = string();
			space();
			if (at >= text.length() || text.charAt(at) != ':') {
				throw error("expected ':'");
			}
			at++;
			space();
			map.put(key, value(depth + 1));
			space();
			if (at >= text.length()) {
				throw error("unexpected end in an object");
			}
			char c = text.charAt(at++);
			if (c == '}') {
				return map;
			}
			if (c != ',') {
				throw error("expected ',' or '}'");
			}
		}
	}

	private List<Object> array(int depth) {
		List<Object> list = new ArrayList<>();
		at++;
		space();
		if (at < text.length() && text.charAt(at) == ']') {
			at++;
			return list;
		}
		while (true) {
			space();
			list.add(value(depth + 1));
			space();
			if (at >= text.length()) {
				throw error("unexpected end in an array");
			}
			char c = text.charAt(at++);
			if (c == ']') {
				return list;
			}
			if (c != ',') {
				throw error("expected ',' or ']'");
			}
		}
	}

	private String string() {
		at++;
		StringBuilder out = new StringBuilder();
		while (true) {
			if (at >= text.length()) {
				throw error("unterminated string");
			}
			char c = text.charAt(at++);
			if (c == '"') {
				return out.toString();
			}
			if (c == '\\') {
				if (at >= text.length()) {
					throw error("unterminated escape");
				}
				char e = text.charAt(at++);
				switch (e) {
				case '"' -> out.append('"');
				case '\\' -> out.append('\\');
				case '/' -> out.append('/');
				case 'b' -> out.append('\b');
				case 'f' -> out.append('\f');
				case 'n' -> out.append('\n');
				case 'r' -> out.append('\r');
				case 't' -> out.append('\t');
				case 'u' -> {
					if (at + 4 > text.length()) {
						throw error("short \\u escape");
					}
					out.append((char) Integer.parseInt(text.substring(at, at + 4), 16));
					at += 4;
				}
				default -> throw error("bad escape \\" + e);
				}
			} else {
				out.append(c);
			}
		}
	}

	private Object number() {
		int start = at;
		if (text.charAt(at) == '-') {
			at++;
		}
		boolean integral = true;
		while (at < text.length()) {
			char c = text.charAt(at);
			if (c >= '0' && c <= '9') {
				at++;
			} else if (c == '.' || c == 'e' || c == 'E' || c == '+' || c == '-') {
				integral = false;
				at++;
			} else {
				break;
			}
		}
		String token = text.substring(start, at);
		if (integral) {
			try {
				return Long.parseLong(token);
			} catch (NumberFormatException e) {
				// too large for a long: a double, as Python's json would give an int; rare in the IR
			}
		}
		try {
			return Double.parseDouble(token);
		} catch (NumberFormatException e) {
			throw error("bad number " + token);
		}
	}

	// ------------------------------------------------------------------------------------------------ writing

	/** The JSON text of a value (no whitespace). Maps, collections, arrays of primitives, numbers, strings. */
	public static String write(Object value) {
		StringBuilder out = new StringBuilder();
		write(out, value);
		return out.toString();
	}

	private static void write(StringBuilder out, Object value) {
		if (value == null) {
			out.append("null");
		} else if (value instanceof String s) {
			quote(out, s);
		} else if (value instanceof Boolean b) {
			out.append(b.booleanValue());
		} else if (value instanceof Float f) {
			number(out, f.isNaN() || f.isInfinite() ? null : Float.toString(f), f.doubleValue());
		} else if (value instanceof Double d) {
			number(out, null, d);
		} else if (value instanceof Number n) {
			out.append(n.toString());
		} else if (value instanceof Map<?, ?> map) {
			out.append('{');
			boolean first = true;
			for (Map.Entry<?, ?> entry : map.entrySet()) {
				if (!first) {
					out.append(',');
				}
				first = false;
				quote(out, String.valueOf(entry.getKey()));
				out.append(':');
				write(out, entry.getValue());
			}
			out.append('}');
		} else if (value instanceof Collection<?> list) {
			out.append('[');
			boolean first = true;
			for (Object item : list) {
				if (!first) {
					out.append(',');
				}
				first = false;
				write(out, item);
			}
			out.append(']');
		} else if (value instanceof float[] floats) {
			out.append('[');
			for (int i = 0; i < floats.length; i++) {
				if (i > 0) {
					out.append(',');
				}
				write(out, floats[i]);
			}
			out.append(']');
		} else if (value instanceof double[] doubles) {
			out.append('[');
			for (int i = 0; i < doubles.length; i++) {
				if (i > 0) {
					out.append(',');
				}
				write(out, doubles[i]);
			}
			out.append(']');
		} else if (value instanceof int[] ints) {
			out.append('[');
			for (int i = 0; i < ints.length; i++) {
				if (i > 0) {
					out.append(',');
				}
				out.append(ints[i]);
			}
			out.append(']');
		} else if (value instanceof Object[] items) {
			write(out, List.of(items));
		} else {
			quote(out, value.toString());
		}
	}

	private static void number(StringBuilder out, String token, double d) {
		if (Double.isNaN(d) || Double.isInfinite(d)) {
			out.append("null");
			return;
		}
		out.append(token != null ? token : Double.toString(d));
	}

	private static void quote(StringBuilder out, String s) {
		out.append('"');
		for (int i = 0; i < s.length(); i++) {
			char c = s.charAt(i);
			switch (c) {
			case '"' -> out.append("\\\"");
			case '\\' -> out.append("\\\\");
			case '\n' -> out.append("\\n");
			case '\r' -> out.append("\\r");
			case '\t' -> out.append("\\t");
			case '\b' -> out.append("\\b");
			case '\f' -> out.append("\\f");
			default -> {
				if (c < 0x20) {
					out.append(String.format("\\u%04x", (int) c));
				} else {
					out.append(c);
				}
			}
			}
		}
		out.append('"');
	}

	/** A deep copy of a JSON tree (maps and lists copied, leaves shared). */
	@SuppressWarnings("unchecked")
	public static <T> T copy(T value) {
		if (value instanceof Map<?, ?> map) {
			Map<String, Object> out = new LinkedHashMap<>();
			map.forEach((k, v) -> out.put(String.valueOf(k), copy(v)));
			return (T) out;
		}
		if (value instanceof List<?> list) {
			List<Object> out = new ArrayList<>(list.size());
			for (Object item : list) {
				out.add(copy(item));
			}
			return (T) out;
		}
		return value;
	}
}
