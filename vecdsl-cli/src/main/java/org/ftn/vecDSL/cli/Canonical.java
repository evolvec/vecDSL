package org.ftn.vecDSL.cli;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;

import org.ftn.vecDSL.ir.IrWriter;
import org.ftn.vecDSL.ir.Json;
import org.ftn.vecDSL.vecDSL.Script;

/**
 * Compact JSON text of the values {@link Json} reads and writes (maps, lists, strings, numbers, booleans, null), in two
 * forms: a single line that keeps the order of the maps (the responses of {@code vecdsl serve}), and the canonical form
 * the IR hash is computed over: object keys sorted by Unicode code point, no whitespace, strings escaped only where
 * JSON requires it, numbers as {@link Json#number} prints them (the text the IR writer writes), UTF-8.
 */
public final class Canonical {

	private Canonical() {
	}

	/** The value on one line, maps in their own order, no whitespace. */
	public static String line(Object value) {
		StringBuilder out = new StringBuilder();
		write(value, false, out);
		return out.toString();
	}

	/** The canonical text of the value: keys sorted by code point, no whitespace. */
	public static String canonical(Object value) {
		StringBuilder out = new StringBuilder();
		write(value, true, out);
		return out.toString();
	}

	/** The IR hash of a valid script: SHA-256, lower-case hex, of the canonical text of the IR's program member. */
	public static String irHash(Script script) {
		return irHash(new IrWriter().document(script));
	}

	/** The IR hash of an IR document as {@link IrWriter#document} returns it. */
	public static String irHash(Map<String, Object> document) {
		return sha256(canonical(document.get("program")).getBytes(StandardCharsets.UTF_8));
	}

	public static String sha256(byte[] bytes) {
		try {
			return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
		} catch (NoSuchAlgorithmException e) {
			throw new IllegalStateException("SHA-256 is not available", e);
		}
	}

	private static void write(Object value, boolean sorted, StringBuilder out) {
		if (value == null) {
			out.append("null");
		} else if (value instanceof String string) {
			string(string, out);
		} else if (value instanceof Boolean flag) {
			out.append(flag.booleanValue());
		} else if (value instanceof Number number) {
			out.append(Json.number(number));
		} else if (value instanceof Map<?, ?> map) {
			List<Map.Entry<?, ?>> entries = new ArrayList<>(map.entrySet());
			if (sorted) {
				entries.sort((a, b) -> compareCodePoints((String) a.getKey(), (String) b.getKey()));
			}
			out.append('{');
			for (int i = 0; i < entries.size(); i++) {
				if (i > 0) {
					out.append(',');
				}
				string((String) entries.get(i).getKey(), out);
				out.append(':');
				write(entries.get(i).getValue(), sorted, out);
			}
			out.append('}');
		} else if (value instanceof List<?> list) {
			out.append('[');
			for (int i = 0; i < list.size(); i++) {
				if (i > 0) {
					out.append(',');
				}
				write(list.get(i), sorted, out);
			}
			out.append(']');
		} else {
			throw new IllegalArgumentException("not a JSON value: " + value.getClass().getName());
		}
	}

	/** Order of two strings by their Unicode code points (not by UTF-16 code units, which differ above U+FFFF). */
	static int compareCodePoints(String a, String b) {
		int i = 0;
		int j = 0;
		while (i < a.length() && j < b.length()) {
			int x = a.codePointAt(i);
			int y = b.codePointAt(j);
			if (x != y) {
				return Integer.compare(x, y);
			}
			i += Character.charCount(x);
			j += Character.charCount(y);
		}
		return Integer.compare(a.length() - i, b.length() - j);
	}

	/**
	 * A JSON string: quotation mark, reverse solidus and the control characters U+0000 to U+001F escaped (the five with
	 * a short form as \b \t \n \f \r, the others as a six-character escape with lower-case hex), every other
	 * character as itself.
	 */
	private static void string(String value, StringBuilder out) {
		out.append('"');
		for (int i = 0; i < value.length(); i++) {
			char c = value.charAt(i);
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
}
