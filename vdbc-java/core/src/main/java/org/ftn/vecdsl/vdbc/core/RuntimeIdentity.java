/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * The runtime identity check of SPEC 9.1 and D22 for Java. The Java
 * generators copy the runtime library into each program's own package; a Java driver ships the same library, rendered
 * into a package of its own, as the resource {@code META-INF/vecdsl/runtime/<Vendor>Runtime.java} (the file
 * vdbc-java/drivers/tools/sync_runtime.py keeps byte for byte equal to the generator's). Before a module is compiled
 * for a driver, every generated {@code *Runtime.java} of the module whose name the driver ships must equal the
 * driver's copy with its package line replaced by the module's; the package line is the template's only
 * program-dependent part ({@code {{java.package}}}). A difference is the VI000 warning {@code vecdsl.core.runtime} at
 * prepare, and execute refuses the program, as in Python. A driver that ships no copy (a test driver) is not checked.
 */
final class RuntimeIdentity {

	private RuntimeIdentity() {
	}

	static final String RESOURCE = "META-INF/vecdsl/runtime/";
	private static final Pattern PACKAGE = Pattern.compile("^package\\s+([\\w.]+)\\s*;", Pattern.MULTILINE);

	/** Null when every runtime file the driver ships equals the module's, else the reason. */
	static String check(ModuleCache.Module module, ClassLoader driver) {
		for (Object item : Ir.list(module.manifest().get("files"))) {
			Map<String, Object> entry = Ir.map(item);
			if (entry == null) {
				continue;
			}
			String path = String.valueOf(entry.get("path"));
			if (!path.endsWith("Runtime.java")) {
				continue;
			}
			String name = path.substring(path.lastIndexOf('/') + 1);
			String shipped;
			try (InputStream in = driver == null ? null : driver.getResourceAsStream(RESOURCE + name)) {
				if (in == null) {
					continue;
				}
				shipped = new String(in.readAllBytes(), StandardCharsets.UTF_8);
			} catch (IOException e) {
				return "the driver's runtime library " + RESOURCE + name + " cannot be read: " + e.getMessage();
			}
			String generated;
			try {
				generated = new String(Files.readAllBytes(module.folder().resolve(path)), StandardCharsets.UTF_8);
			} catch (IOException e) {
				return "the generated runtime library " + path + " cannot be read: " + e.getMessage();
			}
			Matcher own = PACKAGE.matcher(generated);
			Matcher theirs = PACKAGE.matcher(shipped);
			if (!own.find() || !theirs.find()) {
				return "the runtime library " + name + " has no package line";
			}
			String normalized = shipped.substring(0, theirs.start()) + own.group() + shipped.substring(theirs.end());
			if (!normalized.equals(generated)) {
				return "the runtime library " + name + " the toolchain generated (SHA-256 "
						+ CoverageIndex.sha256(generated.getBytes(StandardCharsets.UTF_8)) + ") differs from the copy "
						+ "the driver ships (" + RESOURCE + name + ", package line aside): the driver was built for "
						+ "another toolchain version; install the driver of the core's toolchain (SPEC 9.1)";
			}
		}
		return null;
	}
}
