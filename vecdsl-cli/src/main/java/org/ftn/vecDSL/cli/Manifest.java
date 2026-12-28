package org.ftn.vecDSL.cli;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/**
 * The manifest of a generated module, {@code vecdsl-manifest.json}: the key a module cache or an ahead-of-time
 * directory matches a program against (IR hash, target, host language, language and toolchain versions) and the
 * SHA-256 of every generated file, by its path relative to the output folder, sorted by path. The manifest does not
 * list itself.
 */
public final class Manifest {

	public static final String FILE_NAME = "vecdsl-manifest.json";

	/** The language version the toolchain implements, the {@code language} field. */
	public static final String LANGUAGE = "1.1";

	private Manifest() {
	}

	/**
	 * The manifest as a JSON object (insertion-ordered map) for the files, given as path (with '/' separators) to the
	 * bytes written.
	 */
	public static Map<String, Object> of(String irHash, String target, String lang, Map<String, byte[]> files) {
		Map<String, Object> manifest = new LinkedHashMap<>();
		manifest.put("irHash", irHash);
		manifest.put("target", target);
		manifest.put("lang", lang);
		manifest.put("language", LANGUAGE);
		manifest.put("toolchain", VersionCommand.tool());
		List<Object> entries = new ArrayList<>();
		new TreeMap<>(files).forEach((path, bytes) -> {
			if (!path.equals(FILE_NAME)) {
				Map<String, Object> entry = new LinkedHashMap<>();
				entry.put("path", path);
				entry.put("sha256", Canonical.sha256(bytes));
				entries.add(entry);
			}
		});
		manifest.put("files", entries);
		return manifest;
	}
}
