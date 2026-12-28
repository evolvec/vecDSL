/*
 * vecdsl-driver-elasticsearch for Java (io.github.evolvec.vecdsl:vecdsl-driver-qdrant 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.elasticsearch;

import java.nio.file.Path;
import java.security.CodeSource;
import java.util.ArrayList;
import java.util.List;
import java.util.jar.Attributes;
import java.util.jar.JarFile;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Maven version ranges, as far as the drivers need them: an exact version {@code [v]}, a bracketed range
 * {@code [a,b)} or {@code (a,b]}, or a bare version, which Maven reads as a soft requirement and the drivers read as
 * exact (the generated pom.xml pins one version, SPEC 5 item 3: the supported range equals the pin).
 */
final class Versions {

	private Versions() {
	}

	private static final Pattern JAR_VERSION = Pattern.compile("-(\\d[\\w.]*)\\.jar$");

	/**
	 * The version of the jar that holds the class, from its manifest (Implementation-Version, else Bundle-Version), else
	 * from the Maven file name {@code <artifact>-<version>.jar}; null when the class is missing (neither
	 * SDK jar is found by the core's pom.properties or manifest-title lookup).
	 */
	static String installed(String className, Class<?> anchor) {
		try {
			Class<?> type = Class.forName(className, false, anchor.getClassLoader());
			CodeSource source = type.getProtectionDomain().getCodeSource();
			if (source == null || source.getLocation() == null) {
				return null;
			}
			Path jar = Path.of(source.getLocation().toURI());
			if (jar.getFileName() != null && jar.getFileName().toString().endsWith(".jar")) {
				try (JarFile file = new JarFile(jar.toFile())) {
					if (file.getManifest() != null) {
						Attributes main = file.getManifest().getMainAttributes();
						String version = main.getValue("Implementation-Version");
						if (version == null) {
							version = main.getValue("Bundle-Version");
						}
						if (version != null && !version.isBlank()) {
							return version.strip();
						}
					}
				}
				Matcher m = JAR_VERSION.matcher(jar.getFileName().toString());
				return m.find() ? m.group(1) : null;
			}
			return null;
		} catch (ClassNotFoundException | java.net.URISyntaxException | java.io.IOException | RuntimeException
				| LinkageError e) {
			return null;
		}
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
