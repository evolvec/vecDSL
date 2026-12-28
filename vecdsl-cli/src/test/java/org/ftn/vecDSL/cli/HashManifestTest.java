package org.ftn.vecDSL.cli;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.stream.Stream;

import org.ftn.vecDSL.ir.Json;
import org.junit.jupiter.api.Test;

/** The canonical JSON and the IR hash ({@code vecdsl ir --hash}), and the manifest of {@code vecdsl gen --manifest}. */
public class HashManifestTest {

	static final Path CONFORMANCE = VecdslTest.CONFORMANCE;

	/** The commands end lines with the platform's separator (CRLF on Windows); the tests compare with LF. */
	static String lf(String text) {
		return text.replace("\r\n", "\n");
	}

	@Test
	public void canonicalTextSortsKeysByCodePointAndHasNoWhitespace() {
		Map<String, Object> value = new LinkedHashMap<>();
		value.put("😀", 1);
		value.put("￿", 2);
		value.put("b", List.of(true, false));
		value.put("a", null);
		value.put("A", Map.of());
		// U+FFFF sorts before U+1F600 by code point, although its UTF-16 unit is greater than the high surrogate
		assertEquals("{\"A\":{},\"a\":null,\"b\":[true,false],\"￿\":2,\"😀\":1}",
				Canonical.canonical(value));
		assertEquals("{\"😀\":1,\"￿\":2,\"b\":[true,false],\"a\":null,\"A\":{}}", Canonical.line(value));
	}

	@Test
	public void stringsAreEscapedOnlyWhereJsonRequiresIt() {
		assertEquals("\"q\\\" b\\\\ / \\n\\r\\t\\b\\f \\u0001\\u001f é  \"",
				Canonical.canonical("q\" b\\ / \n\r\t\b\f \u0001\u001f é  "));
	}

	@Test
	public void numbersAreWrittenAsTheIrWriterWritesThem() {
		assertEquals("[1,2.5,100,1.0E-7,0.1]", Canonical.canonical(List.of(1, 2.5, 100.0, 1e-7, new BigDecimal("0.1"))));
	}

	@Test
	public void irHashIsPinnedAndDoesNotDependOnLayout() throws IOException {
		Path demo = CONFORMANCE.resolve("lancedb_demo/program.vecDSL");
		VecdslTest.Run run = VecdslTest.run("ir", demo.toString(), "--hash");
		assertEquals(Vecdsl.OK, run.status(), run.out());
		// computed independently from ir.json by tools/serve_client.py (canonical JSON of the text's tokens)
		assertEquals("cd18973e880888d40e608a63c3f38dc445800f6c6be6647f1faa316fbb53f81e\n", lf(run.out()));
		String text = Files.readString(demo);
		Path relaidOut = Files.createTempFile("relaid-", Toolchain.EXTENSION);
		Files.writeString(relaidOut, "\n\n" + text.replace("\n", "\r\n\t  "));
		assertEquals(run.out(), VecdslTest.run("ir", relaidOut.toString(), "--hash").out());
	}

	@Test
	public void everySampleHasTheHashOfTheProgramMemberOfItsIr() throws IOException {
		Toolchain toolchain = new Toolchain();
		for (Path sample : samples()) {
			Path program = sample.resolve("program.vecDSL");
			String hash = VecdslTest.run("ir", program.toString(), "--hash").out().strip();
			assertEquals(64, hash.length(), sample.toString());
			assertEquals(Canonical.irHash(Toolchain.script(toolchain.load(program))), hash, sample.toString());
			String document = Files.readString(sample.resolve("ir.json"));
			Object parsed = ((Map<?, ?>) Json.parse(document)).get("program");
			// no number of the samples has an exponent, so each parsed number prints as its token in ir.json
			assertEquals(Canonical.sha256(Canonical.canonical(parsed).getBytes(StandardCharsets.UTF_8)), hash,
					sample.toString());
		}
	}

	@Test
	public void irHashOfAProgramWithErrorsIsRefused() {
		VecdslTest.Run run = VecdslTest.run("ir", VecdslTest.NEGATIVE.resolve("wf_recall_one.vecDSL").toString(),
				"--hash");
		assertEquals(Vecdsl.FINDINGS, run.status());
		assertTrue(lf(run.out()).endsWith("no IR hash: the program has errors\n"), run.out());
		assertEquals(Vecdsl.USAGE, VecdslTest.run("ir", "--check", CONFORMANCE.toString(), "--hash").status());
	}

	@Test
	public void manifestListsEveryWrittenFileWithItsHashAndTheKey() throws IOException {
		Path program = CONFORMANCE.resolve("qdrant_demo/program.vecDSL");
		Path folder = Files.createTempDirectory("manifest-");
		VecdslTest.Run run = VecdslTest.run("gen", program.toString(), "--target", "qdrant", "--lang", "ts", "-o",
				folder.toString(), "--manifest");
		assertEquals(Vecdsl.OK, run.status(), run.out() + run.err());
		assertTrue(run.out().contains(Manifest.FILE_NAME), run.out());
		Map<String, String> hashes = new TreeMap<>();
		try (Stream<Path> walk = Files.walk(folder)) {
			for (Path path : walk.filter(Files::isRegularFile).toList()) {
				String relative = folder.relativize(path).toString().replace('\\', '/');
				if (!relative.equals(Manifest.FILE_NAME)) {
					hashes.put(relative, Canonical.sha256(Files.readAllBytes(path)));
				}
			}
		}
		Map<?, ?> manifest = (Map<?, ?>) Json.parse(Files.readString(folder.resolve(Manifest.FILE_NAME)));
		assertEquals(List.of("irHash", "target", "lang", "language", "toolchain", "files"),
				List.copyOf(manifest.keySet().stream().map(String::valueOf).toList()));
		assertEquals(VecdslTest.run("ir", program.toString(), "--hash").out().strip(), manifest.get("irHash"));
		assertEquals("qdrant", manifest.get("target"));
		assertEquals("typescript", manifest.get("lang"));
		assertEquals("1.1", manifest.get("language"));
		assertEquals(VersionCommand.tool(), manifest.get("toolchain"));
		Map<String, String> listed = new TreeMap<>();
		for (Object entry : (List<?>) manifest.get("files")) {
			listed.put((String) ((Map<?, ?>) entry).get("path"), (String) ((Map<?, ?>) entry).get("sha256"));
		}
		assertFalse(listed.isEmpty());
		assertEquals(hashes, listed);
	}

	@Test
	public void withoutManifestGenWritesNoManifestAndTheManifestNeedsOneTargetAndOneLanguage() throws IOException {
		Path program = CONFORMANCE.resolve("qdrant_demo/program.vecDSL");
		Path folder = Files.createTempDirectory("no-manifest-");
		assertEquals(Vecdsl.OK, VecdslTest.run("gen", program.toString(), "--target", "qdrant", "--lang", "py", "-o",
				folder.toString()).status());
		assertFalse(Files.exists(folder.resolve(Manifest.FILE_NAME)));
		for (String[] words : List.of(
				new String[] { "--target", "qdrant,milvus", "--lang", "py" },
				new String[] { "--target", "all", "--lang", "py" },
				new String[] { "--target", "qdrant" },
				new String[] { "--target", "qdrant", "--lang", "all" },
				new String[] { "--target", "qdrant", "--lang", "py", "--dry-run" })) {
			String[] args = Stream.concat(Stream.of("gen", program.toString(), "-o", folder.toString(), "--manifest"),
					Stream.of(words)).toArray(String[]::new);
			assertEquals(Vecdsl.USAGE, VecdslTest.run(args).status(), String.join(" ", words));
		}
	}

	static List<Path> samples() throws IOException {
		try (Stream<Path> listing = Files.list(CONFORMANCE)) {
			return listing.filter(folder -> Files.isRegularFile(folder.resolve("ir.json"))).sorted().toList();
		}
	}
}
