/*
 * vecdsl-driver-oracledb for Java (io.github.evolvec.vecdsl:vecdsl-driver-oracledb 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.oracledb;

import java.nio.file.Path;
import java.security.CodeSource;
import java.util.ArrayList;
import java.util.List;
import java.util.jar.Attributes;
import java.util.jar.JarFile;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * The installed SDK's version and the driver's one-version range (the generated pom.xml pins one version, SPEC 5 item
 * 3: the supported range equals the pin).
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

	/**
	 * Whether the version is in the driver's range. The generated pom.xml pins one version (SPEC 5, item 3), so the range
	 * is a Maven range of one version, {@code [v]}: the installed version must equal it, part by part.
	 */
	static boolean inRange(String version, String range) {
		String pinned = range.strip().replaceAll("^[\\[(]|[\\])]$", "").strip();
		return parts(version).equals(parts(pinned));
	}

	private static List<String> parts(String version) {
		List<String> out = new ArrayList<>(List.of(version.strip().split("[.\\-]")));
		while (out.size() > 1 && out.get(out.size() - 1).equals("0")) {
			out.remove(out.size() - 1);
		}
		return out;
	}
}
