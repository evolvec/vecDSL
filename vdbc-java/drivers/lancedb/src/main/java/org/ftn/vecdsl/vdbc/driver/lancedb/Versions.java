/*
 * vecdsl-driver-lancedb for Java (io.github.evolvec.vecdsl:vecdsl-driver-duckdb 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.lancedb;

import java.util.ArrayList;
import java.util.List;

/**
 * Maven version ranges, as far as the drivers need them: an exact version {@code [v]}, a bracketed range
 * {@code [a,b)} or {@code (a,b]}, or a bare version, which Maven reads as a soft requirement and the drivers read as
 * exact (the generated pom.xml pins one version, SPEC 5 item 3: the supported range equals the pin).
 */
final class Versions {

	private Versions() {
	}

	static boolean inRange(String version, String range) {
		String r = range.strip();
		if (!r.startsWith("[") && !r.startsWith("(")) {
			return compare(version, r) == 0;
		}
		boolean lowInclusive = r.startsWith("[");
		boolean highInclusive = r.endsWith("]");
		String body = r.substring(1, r.length() - 1);
		if (!body.contains(",")) {
			return compare(version, body.strip()) == 0;
		}
		String low = body.substring(0, body.indexOf(',')).strip();
		String high = body.substring(body.indexOf(',') + 1).strip();
		if (!low.isEmpty()) {
			int c = compare(version, low);
			if (c < 0 || (c == 0 && !lowInclusive)) {
				return false;
			}
		}
		if (!high.isEmpty()) {
			int c = compare(version, high);
			if (c > 0 || (c == 0 && !highInclusive)) {
				return false;
			}
		}
		return true;
	}

	/** Numeric comparison of dotted versions; a non-numeric part compares as text after the numbers. */
	static int compare(String a, String b) {
		List<String> x = parts(a);
		List<String> y = parts(b);
		for (int i = 0; i < Math.max(x.size(), y.size()); i++) {
			String p = i < x.size() ? x.get(i) : "0";
			String q = i < y.size() ? y.get(i) : "0";
			int c;
			if (p.chars().allMatch(Character::isDigit) && q.chars().allMatch(Character::isDigit)) {
				c = Long.compare(Long.parseLong(p), Long.parseLong(q));
			} else {
				c = p.compareTo(q);
			}
			if (c != 0) {
				return c;
			}
		}
		return 0;
	}

	private static List<String> parts(String version) {
		List<String> out = new ArrayList<>();
		for (String part : version.strip().split("[.\\-]")) {
			if (!part.isEmpty()) {
				out.add(part);
			}
		}
		return out;
	}
}
