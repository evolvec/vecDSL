/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

/**
 * The content-addressed module cache and the ahead-of-time directory (SPEC 3.1, items 3 and 4), with the key of the
 * Python core: the IR hash, the target, the host language, the toolchain version and the toolchain's build identity.
 * One folder per key, named by the SHA-256 of the five parts joined by line feeds (the build omitted when empty), as
 * {@code vecdsl/_cache.py} names it; the host part is {@code java}, so a Python and a Java module of one program never
 * share a folder even when both cores use one cache directory. A folder holds the generated files, the manifest the
 * toolchain wrote and the refusals it found. A module is used only when its manifest has the same first four key parts
 * and every file has the SHA-256 the manifest records; anything else is a miss.
 */
final class ModuleCache {

	static final String MANIFEST = "vecdsl-manifest.json";
	static final String REFUSALS = "vecdsl-refusals.json";

	private ModuleCache() {
	}

	record Key(String irHash, String target, String lang, String toolchain, String build) {
		String folderName() {
			List<String> parts = new ArrayList<>(List.of(irHash, target, lang, toolchain));
			if (build != null && !build.isEmpty()) {
				parts.add(build);
			}
			return CoverageIndex.sha256(String.join("\n", parts).getBytes(StandardCharsets.UTF_8));
		}

		boolean matches(Map<String, Object> manifest) {
			return Objects.equals(manifest.get("irHash"), irHash) && Objects.equals(manifest.get("target"), target)
					&& Objects.equals(manifest.get("lang"), lang)
					&& Objects.equals(manifest.get("toolchain"), toolchain);
		}
	}

	/** A module on disk; origin is cache, aot or toolchain. */
	record Module(Path folder, Map<String, Object> manifest, List<Map<String, Object>> refusals, String origin) {
	}

	/** The per-user cache directory of the host, the one the Python core uses. */
	static Path defaultDir() {
		String os = System.getProperty("os.name", "").toLowerCase(Locale.ROOT);
		String home = System.getProperty("user.home");
		if (os.contains("win")) {
			String base = System.getenv("LOCALAPPDATA");
			Path root = base != null && !base.isEmpty() ? Path.of(base) : Path.of(home, "AppData", "Local");
			return root.resolve("vecdsl").resolve("Cache").resolve("modules");
		}
		if (os.contains("mac")) {
			return Path.of(home, "Library", "Caches", "vecdsl", "modules");
		}
		String xdg = System.getenv("XDG_CACHE_HOME");
		Path base = xdg != null && !xdg.isEmpty() ? Path.of(xdg) : Path.of(home, ".cache");
		return base.resolve("vecdsl").resolve("modules");
	}

	@SuppressWarnings("unchecked")
	static Map<String, Object> verified(Path folder, Key key) {
		Map<String, Object> manifest;
		try {
			manifest = Json.parseObject(Files.readString(folder.resolve(MANIFEST), StandardCharsets.UTF_8));
		} catch (IOException | IllegalArgumentException e) {
			return null;
		}
		if (!key.matches(manifest)) {
			return null;
		}
		for (Object item : Ir.list(manifest.get("files"))) {
			Map<String, Object> entry = (Map<String, Object>) item;
			try {
				byte[] bytes = Files.readAllBytes(folder.resolve(String.valueOf(entry.get("path"))));
				if (!CoverageIndex.sha256(bytes).equals(entry.get("sha256"))) {
					return null;
				}
			} catch (IOException e) {
				return null;
			}
		}
		return manifest;
	}

	@SuppressWarnings("unchecked")
	static Module lookup(Path cacheDir, Key key) {
		Path folder = cacheDir.resolve(key.folderName());
		Map<String, Object> manifest = verified(folder, key);
		if (manifest == null) {
			return null;
		}
		try {
			Object refusals = Json.parse(Files.readString(folder.resolve(REFUSALS), StandardCharsets.UTF_8));
			List<Map<String, Object>> list = new ArrayList<>();
			for (Object item : Ir.list(refusals)) {
				list.add((Map<String, Object>) item);
			}
			return new Module(folder, manifest, list, "cache");
		} catch (IOException | IllegalArgumentException e) {
			return null;
		}
	}

	static void drop(Module module) {
		deleteTree(module.folder());
	}

	static void deleteTree(Path folder) {
		if (!Files.exists(folder)) {
			return;
		}
		try (Stream<Path> walk = Files.walk(folder)) {
			for (Path p : walk.sorted(Comparator.reverseOrder()).toList()) {
				Files.deleteIfExists(p);
			}
		} catch (IOException e) {
			// a folder that stays is a miss next time (its files do not verify) or is replaced
		}
	}

	/** Writes a module into the cache (a complete folder or none) and returns it. */
	@SuppressWarnings("unchecked")
	static Module store(Path cacheDir, Key key, List<Object> files, Map<String, Object> manifest,
			List<Map<String, Object>> refusals) throws IOException {
		Files.createDirectories(cacheDir);
		Path target = cacheDir.resolve(key.folderName());
		Path staging = Files.createTempDirectory(cacheDir, ".partial-");
		try {
			for (Object item : files) {
				Map<String, Object> entry = (Map<String, Object>) item;
				Path path = staging.resolve(String.valueOf(entry.get("path")));
				Files.createDirectories(path.getParent());
				Files.write(path, String.valueOf(entry.get("content")).getBytes(StandardCharsets.UTF_8));
			}
			Files.writeString(staging.resolve(MANIFEST), Json.write(manifest), StandardCharsets.UTF_8);
			Files.writeString(staging.resolve(REFUSALS), Json.write(refusals), StandardCharsets.UTF_8);
			if (Files.exists(target) && verified(target, key) == null) {
				deleteTree(target);
			}
			try {
				Files.move(staging, target, StandardCopyOption.ATOMIC_MOVE);
			} catch (FileAlreadyExistsException | AtomicMoveNotSupportedException e) {
				deleteTree(staging);
			} catch (IOException e) {
				// another thread or process stored the same key first: its folder is equivalent
				deleteTree(staging);
			}
		} catch (IOException | RuntimeException e) {
			deleteTree(staging);
			throw e;
		}
		Module module = lookup(cacheDir, key);
		if (module == null) {
			return new Module(target, manifest, refusals, "toolchain");
		}
		return new Module(module.folder(), module.manifest(), module.refusals(), "toolchain");
	}

	/** A module of the ahead-of-time directory whose manifest matches the key and whose files are intact. */
	static Module lookupAot(Path aotDir, Key key, String vendor, List<String> labels) {
		if (aotDir == null || !Files.isDirectory(aotDir)) {
			return null;
		}
		List<Path> manifests;
		try (Stream<Path> walk = Files.walk(aotDir)) {
			manifests = walk.filter(p -> p.getFileName().toString().equals(MANIFEST)).sorted().toList();
		} catch (IOException e) {
			throw new UncheckedIOException(e);
		}
		for (Path path : manifests) {
			Map<String, Object> manifest = verified(path.getParent(), key);
			if (manifest != null) {
				return new Module(path.getParent(), manifest, scanRefusals(path.getParent(), manifest, vendor, labels),
						"aot");
			}
		}
		return null;
	}

	private static final String LITERAL = "(\"(?:[^\"\\\\]|\\\\.)*\"|'(?:[^'\\\\]|\\\\.)*')";
	/** The Java form of a refusal call (vecdsl-cli/PROTOCOL.md, section 7). */
	static final Pattern REFUSAL = Pattern.compile(
			"\\bthrow\\s+(?:[A-Za-z_$][\\w$]*\\.)*unsupported\\(\\s*" + LITERAL + "\\s*,\\s*" + LITERAL + "\\s*\\)");
	private static final Pattern METHOD = Pattern
			.compile("^\\s*(?:public\\s+|private\\s+|protected\\s+)?(?:static\\s+)?[\\w<>,\\[\\]?. ]+\\s+(\\w+)\\s*\\(");

	/**
	 * Refusal calls in the program files of an ahead-of-time module (a .java file that is not the runtime library),
	 * attributed to the statement whose generated method (named after the statement's label) contains them.
	 */
	@SuppressWarnings("unchecked")
	static List<Map<String, Object>> scanRefusals(Path folder, Map<String, Object> manifest, String vendor,
			List<String> labels) {
		List<Map<String, Object>> found = new ArrayList<>();
		for (Object item : Ir.list(manifest.get("files"))) {
			String path = String.valueOf(((Map<String, Object>) item).get("path"));
			String name = path.substring(path.lastIndexOf('/') + 1);
			if (!name.endsWith(".java") || name.endsWith("Runtime.java")) {
				continue;
			}
			List<String> lines;
			try {
				lines = Files.readAllLines(folder.resolve(path), StandardCharsets.UTF_8);
			} catch (IOException e) {
				continue;
			}
			String current = null;
			for (int number = 1; number <= lines.size(); number++) {
				String line = lines.get(number - 1);
				Matcher definition = METHOD.matcher(line);
				if (definition.find() && !line.contains("=") && !line.strip().startsWith("return")
						&& !line.strip().startsWith("throw")) {
					current = definition.group(1);
				}
				Matcher call = REFUSAL.matcher(line);
				while (call.find()) {
					String feature = unquote(call.group(2));
					int index = current == null ? -1 : labels.indexOf(current);
					Map<String, Object> entry = new LinkedHashMap<>();
					entry.put("statement", index >= 0 ? current : null);
					entry.put("index", index >= 0 ? (Object) (long) index : null);
					String v = unquote(call.group(1));
					entry.put("vendor", v.isEmpty() ? vendor : v);
					entry.put("feature", feature);
					entry.put("message", feature + " is not supported for target " + vendor);
					entry.put("path", path);
					entry.put("line", (long) number);
					found.add(entry);
				}
			}
		}
		return found;
	}

	static String unquote(String literal) {
		String body = literal.substring(1, literal.length() - 1);
		try {
			Object value = Json.parse("\"" + body.replace("\\'", "'") + "\"");
			return String.valueOf(value);
		} catch (IllegalArgumentException e) {
			return body;
		}
	}
}
