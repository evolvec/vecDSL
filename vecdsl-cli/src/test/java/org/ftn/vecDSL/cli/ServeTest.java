package org.ftn.vecDSL.cli;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.stream.Stream;

import org.ftn.vecDSL.generator.VecDSLOutputConfigurationProvider;
import org.ftn.vecDSL.ir.Json;
import org.junit.jupiter.api.Test;

/**
 * {@code vecdsl serve} through {@link Server} on in-memory streams: framing, ids, notifications, error codes, and
 * prepare against the commands it must agree with (check, ir, explain, gen). One server serves every test, as one
 * process serves a host process.
 */
public class ServeTest {

	static final Path CONFORMANCE = VecdslTest.CONFORMANCE;
	static final Path COVERAGE = VecdslTest.COVERAGE;

	static final ByteArrayOutputStream LOG = new ByteArrayOutputStream();
	static final Server SERVER = new Server(new Toolchain(), new PrintStream(LOG, true, StandardCharsets.UTF_8));

	/** The response objects of the server to the input, a line each. */
	static List<Map<String, Object>> exchange(String input) throws IOException {
		ByteArrayOutputStream out = new ByteArrayOutputStream();
		SERVER.serve(new ByteArrayInputStream(input.getBytes(StandardCharsets.UTF_8)), out);
		List<Map<String, Object>> responses = new ArrayList<>();
		for (String line : out.toString(StandardCharsets.UTF_8).split("\n", -1)) {
			if (!line.isEmpty()) {
				responses.add(object(Json.parse(line)));
			}
		}
		assertTrue(out.toString(StandardCharsets.UTF_8).isEmpty() || out.toString(StandardCharsets.UTF_8)
				.endsWith("\n"), "every response ends its line");
		return responses;
	}

	static String request(Object id, String method, Map<String, Object> params) {
		Map<String, Object> request = new LinkedHashMap<>();
		request.put("jsonrpc", "2.0");
		request.put("id", id);
		request.put("method", method);
		if (params != null) {
			request.put("params", params);
		}
		return Canonical.line(request);
	}

	static Map<String, Object> prepare(Map<String, Object> params) throws IOException {
		List<Map<String, Object>> responses = exchange(request(1, "prepare", params) + "\n");
		assertEquals(1, responses.size());
		assertNull(responses.get(0).get("error"), String.valueOf(responses.get(0).get("error")));
		return object(responses.get(0).get("result"));
	}

	static Map<String, Object> params(String text, String target, String host, boolean generate) {
		Map<String, Object> params = new LinkedHashMap<>();
		params.put("text", text);
		params.put("target", target);
		if (host != null) {
			params.put("host", host);
		}
		params.put("generate", generate);
		return params;
	}

	@SuppressWarnings("unchecked")
	static Map<String, Object> object(Object value) {
		return (Map<String, Object>) value;
	}

	@SuppressWarnings("unchecked")
	static List<Object> list(Object value) {
		return (List<Object>) value;
	}

	static String program(String sample) throws IOException {
		return Files.readString(CONFORMANCE.resolve(sample).resolve("program.vecDSL"));
	}

	static int code(Map<String, Object> response) {
		return ((Number) object(response.get("error")).get("code")).intValue();
	}

	@Test
	public void initializeNamesVersionsHostsAndTheTargetsWithTheirIndexHash() throws IOException {
		Map<String, Object> result = object(exchange(request(1, "initialize", null) + "\n").get(0).get("result"));
		assertEquals("1.1", result.get("language"));
		assertEquals(VersionCommand.tool(), result.get("toolchain"));
		assertEquals(List.of("python", "typescript", "java"), result.get("hosts"));
		assertEquals(List.of("1.1"), object(result.get("ir")).get("writes"));
		assertEquals(List.of("1.0", "1.1"), object(result.get("ir")).get("reads"));
		List<Object> targets = list(result.get("targets"));
		assertEquals(VecDSLOutputConfigurationProvider.VENDORS.size(), targets.size());
		for (Object entry : targets) {
			String vendor = (String) object(entry).get("id");
			assertEquals(Canonical.sha256(Files.readAllBytes(COVERAGE.resolve(vendor + ".json"))),
					object(entry).get("coverageSha256"), vendor);
		}
	}

	@Test
	public void initializeReportsTheBuildIdentityOfTheToolchainForTheModuleCacheKey() throws IOException {
		Map<String, Object> result = object(exchange(request(1, "initialize", null) + "\n").get(0).get("result"));
		String build = (String) result.get("build");
		assertTrue(build.matches("sha256:[0-9a-f]{64}"), build);
		assertEquals(Server.build(), build);
		assertEquals(build, object(exchange(request(2, "initialize", null) + "\n").get(0).get("result")).get("build"));
	}

	@Test
	public void crlfLinesNotificationsAndBlankLinesAreFramedAsTheProtocolSays() throws IOException {
		String input = request("first", "initialize", null) + "\r\n"
				+ "{\"jsonrpc\":\"2.0\",\"method\":\"initialize\"}\r\n" + "\r\n"
				+ request(7, "coverage", Map.of("target", "chroma")) + "\r\n";
		List<Map<String, Object>> responses = exchange(input);
		assertEquals(2, responses.size(), "the notification and the blank line get no response");
		assertEquals("first", responses.get(0).get("id"));
		assertEquals(7, ((Number) responses.get(1).get("id")).intValue());
		assertEquals("2.0", responses.get(1).get("jsonrpc"));
		List<Object> rows = list(object(responses.get(1).get("result")).get("rows"));
		VecdslTest.Run command = VecdslTest.run("coverage", "--target", "chroma", "--json");
		assertEquals(Json.parse(command.out()), rows);
	}

	@Test
	public void badLinesGetErrorsAndTheServerGoesOn() throws IOException {
		String input = "{not json\n" + "[1,2]\n" + request(2, "frobnicate", null) + "\n"
				+ request(3, "prepare", Map.of("text", "script x")) + "\n"
				+ "{\"jsonrpc\":\"1.0\",\"id\":4,\"method\":\"x\"}\n" + request(5, "initialize", null) + "\n";
		List<Map<String, Object>> responses = exchange(input);
		assertEquals(6, responses.size());
		assertEquals(Server.PARSE_ERROR, code(responses.get(0)));
		assertTrue(responses.get(0).containsKey("id") && responses.get(0).get("id") == null);
		assertEquals(Server.INVALID_REQUEST, code(responses.get(1)));
		assertEquals(Server.METHOD_NOT_FOUND, code(responses.get(2)));
		assertEquals(Server.INVALID_PARAMS, code(responses.get(3)));
		assertEquals(Server.INVALID_REQUEST, code(responses.get(4)));
		assertNotNull(responses.get(5).get("result"));
	}

	@Test
	public void aProgramWithErrorsGetsTheErrorsOfItsDiagnosticsDocumentAndNoModule() throws IOException {
		Map<String, Object> result = prepare(params(program("wf_recall_one"), "milvus", "python", true));
		Object expected = object(Json.parse(Files.readString(CONFORMANCE.resolve("wf_recall_one/diagnostics.json"))))
				.get("diagnostics");
		List<Object> errors = list(result.get("diagnostics")).stream()
				.filter(diagnostic -> "error".equals(object(diagnostic).get("severity"))).toList();
		assertEquals(Canonical.line(expected), Canonical.line(errors));
		assertNull(result.get("ir"));
		assertNull(result.get("irHash"));
		assertNull(result.get("refusals"));
		assertFalse(result.containsKey("module"));
	}

	@Test
	public void aWordThatIsNoVendorIdIsTheValidatorsErrorAndExcludesNoTarget() throws IOException {
		Map<String, Object> result = prepare(params(program("wf_targets_unknown"), "qdrant", "python", true));
		Object expected = object(Json.parse(Files.readString(CONFORMANCE.resolve("wf_targets_unknown/diagnostics.json"))))
				.get("diagnostics");
		List<Object> errors = list(result.get("diagnostics")).stream()
				.filter(diagnostic -> "error".equals(object(diagnostic).get("severity"))).toList();
		assertEquals(Canonical.line(expected), Canonical.line(errors));
		assertEquals(Boolean.TRUE, result.get("admitted"));
		String mixed = program("wf_targets_unknown").replace("targets [ faiss ]", "targets [ milvus, faiss ]");
		assertEquals(Boolean.FALSE, prepare(params(mixed, "qdrant", null, false)).get("admitted"));
		assertEquals(Boolean.TRUE, prepare(params(mixed, "milvus", null, false)).get("admitted"));
		assertFalse(result.containsKey("module"));
	}

	@Test
	public void aTargetTheTargetsLineExcludesIsNotAdmittedAndGetsNoModule() throws IOException {
		Map<String, Object> result = prepare(params(program("lancedb_demo"), "qdrant", "python", true));
		assertEquals(Boolean.FALSE, result.get("admitted"));
		assertFalse(result.containsKey("module"));
		assertNull(result.get("refusals"));
		assertNotNull(result.get("irHash"), "the IR does not depend on the target");
	}

	@Test
	public void diagnosticsIrHashAndStatementsAgreeWithCheckIrAndExplain() throws IOException {
		String text = program("pinecone_demo");
		Map<String, Object> result = prepare(params(text, "pinecone", null, false));
		Path file = CONFORMANCE.resolve("pinecone_demo/program.vecDSL");
		// pinecone_demo has no warning since the Pinecone rows of the constructs declared in a collection are native or
		// concealed: the diagnostics are compared on the sample with a statement Pinecone lacks appended
		String unsupported = text + "\nreleaseProducts: release products\n";
		Path warned = Files.createTempFile("pinecone_demo_release", ".vecDSL");
		Files.writeString(warned, unsupported, StandardCharsets.UTF_8);
		Object diagnostics = prepare(params(unsupported, "pinecone", null, false)).get("diagnostics");
		List<Object> warnings = new ArrayList<>();
		for (String line : VecdslTest.run("check", warned.toString()).out().split("\\r?\\n")) {
			if (line.startsWith(warned + ":")) {
				String[] parts = line.substring(warned.toString().length() + 1).split(" ", 4);
				String[] position = parts[0].split(":");
				Map<String, Object> diagnostic = new LinkedHashMap<>();
				diagnostic.put("severity", parts[1]);
				diagnostic.put("code", parts[2]);
				diagnostic.put("message", parts[3]);
				diagnostic.put("line", Integer.valueOf(position[0]));
				diagnostic.put("column", Integer.valueOf(position[1]));
				warnings.add(diagnostic);
			}
		}
		Files.delete(warned);
		assertEquals(1, warnings.size(), warnings.toString());
		assertEquals(Canonical.line(warnings), Canonical.line(diagnostics));
		assertEquals("[]", Canonical.line(result.get("diagnostics")));
		assertEquals(Json.parse(Files.readString(CONFORMANCE.resolve("pinecone_demo/ir.json"))), result.get("ir"));
		assertEquals(VecdslTest.run("ir", file.toString(), "--hash").out().strip(), result.get("irHash"));
		Object explained = object(Json.parse(VecdslTest.run("explain", file.toString(), "--target", "pinecone",
				"--json").out())).get("statements");
		assertEquals(Canonical.line(explained), Canonical.line(result.get("statements")));
		assertFalse(result.containsKey("module"));
		assertNull(result.get("refusals"), "no host, no generation");
	}

	@Test
	public void eachHostGetsTheFilesAndManifestOfGen() throws IOException {
		Path file = CONFORMANCE.resolve("lancedb_demo/program.vecDSL");
		for (String host : List.of("python", "typescript", "java")) {
			Map<String, Object> module = object(prepare(params(Files.readString(file), "lancedb", host, true))
					.get("module"));
			Path folder = Files.createTempDirectory("serve-gen-");
			VecdslTest.Run gen = VecdslTest.run("gen", file.toString(), "--target", "lancedb", "--lang", host, "-o",
					folder.toString(), "--manifest");
			assertEquals(Vecdsl.OK, gen.status(), gen.out() + gen.err());
			Map<String, String> written = new TreeMap<>();
			try (Stream<Path> walk = Files.walk(folder)) {
				for (Path path : walk.filter(Files::isRegularFile).toList()) {
					written.put(folder.relativize(path).toString().replace('\\', '/'),
							Files.readString(path, StandardCharsets.UTF_8));
				}
			}
			Object manifest = Json.parse(written.remove(Manifest.FILE_NAME));
			Map<String, String> served = new TreeMap<>();
			for (Object entry : list(module.get("files"))) {
				served.put((String) object(entry).get("path"), (String) object(entry).get("content"));
			}
			assertEquals(written, served, host);
			assertEquals(manifest, Json.parse(Json.write(module.get("manifest"))), host);
			assertEquals(host, object(module.get("manifest")).get("lang"));
		}
	}

	@Test
	public void refusalsAreTheRefusalCallsOfTheModuleWithTheirStatements() throws IOException {
		String text = program("redis_full").replaceFirst("(?m)^targets \\[[^\\]]*\\]\\r?\\n", "");
		Map<String, Object> result = prepare(params(text, "lancedb", "python", true));
		List<Object> refusals = list(result.get("refusals"));
		assertFalse(refusals.isEmpty());
		Map<String, String> files = new LinkedHashMap<>();
		for (Object entry : list(object(result.get("module")).get("files"))) {
			files.put((String) object(entry).get("path"), (String) object(entry).get("content"));
		}
		int calls = 0;
		for (String content : files.values()) {
			calls += content.split("rt\\.unsupported\\(\"", -1).length - 1;
		}
		assertEquals(calls, refusals.size());
		for (Object value : refusals) {
			Map<String, Object> refusal = object(value);
			assertNotNull(refusal.get("statement"), refusal.toString());
			assertEquals("lancedb", refusal.get("vendor"));
			assertEquals(refusal.get("feature") + " is not supported for target lancedb", refusal.get("message"));
			String line = files.get(refusal.get("path")).lines().toList()
					.get(((Number) refusal.get("line")).intValue() - 1);
			assertTrue(line.contains("rt.unsupported(\"lancedb\""), line);
		}
		assertTrue(refusals.stream().anyMatch(value -> "connectLocal".equals(object(value).get("statement"))));
	}

	@Test
	public void refusalsDependOnTheHostAndLeaveTheRuntimeLibraryOut() throws IOException {
		String text = program("elasticsearch_full").replaceFirst("(?m)^targets \\[[^\\]]*\\]\\r?\\n", "");
		List<Object> python = list(prepare(params(text, "milvus", "python", false)).get("refusals"));
		List<Object> java = list(prepare(params(text, "milvus", "java", false)).get("refusals"));
		List<String> javaOnly = new ArrayList<>();
		for (Object value : java) {
			String feature = (String) object(value).get("feature");
			if (python.stream().noneMatch(entry -> feature.equals(object(entry).get("feature")))) {
				javaOnly.add(object(value).get("statement") + ": " + feature);
			}
		}
		assertEquals(List.of("flagsNearest: binary query vectors in Java",
				"postFiltered: per-request timeouts in Java; set timeout on the connection"), javaOnly.stream().sorted()
						.toList());

		Map<String, Object> lancedb = prepare(params(program("lancedb_demo"), "lancedb", "java", true));
		String runtime = null;
		for (Object entry : list(object(lancedb.get("module")).get("files"))) {
			if (((String) object(entry).get("content")).contains("throw unsupported(\"lancedb\", \"")) {
				String path = (String) object(entry).get("path");
				runtime = path.endsWith("Runtime.java") ? path : runtime;
			}
		}
		assertNotNull(runtime, "the LanceDB Java runtime checks with literal arguments");
		for (Object entry : list(lancedb.get("refusals"))) {
			assertFalse(runtime.equals(object(entry).get("path")), entry.toString());
		}
	}

	@Test
	public void twoRequestsInARowAreServedByTheSameServerOneAfterTheOther() throws IOException {
		String text = program("chroma_demo");
		String input = request(1, "prepare", params(text, "chroma", "java", true)) + "\n"
				+ request(2, "prepare", params(text.replace("\n", "\r\n"), "chroma", "java", true)) + "\n";
		int before = LOG.toString(StandardCharsets.UTF_8).split("\n").length;
		List<Map<String, Object>> responses = exchange(input);
		assertEquals(2, responses.size());
		Map<String, Object> lf = object(responses.get(0).get("result"));
		Map<String, Object> crlf = object(responses.get(1).get("result"));
		assertEquals(lf.get("irHash"), crlf.get("irHash"), "a CRLF text has the IR hash of its LF form");
		assertEquals(1, ((Number) responses.get(0).get("id")).intValue());
		assertEquals(2, ((Number) responses.get(1).get("id")).intValue());
		String[] log = LOG.toString(StandardCharsets.UTF_8).split("\n");
		List<String> events = new ArrayList<>();
		for (int i = before - 1; i < log.length; i++) {
			if (log[i].contains(" prepare id=")) {
				events.add(log[i].contains(" begin") ? "begin" : "end");
			}
		}
		assertEquals(List.of("begin", "end", "begin", "end"), events);
	}

	@Test
	public void shutdownAnswersAndEndsServing() throws IOException {
		Server server = new Server(new Toolchain(), new PrintStream(new ByteArrayOutputStream(), true,
				StandardCharsets.UTF_8));
		ByteArrayOutputStream out = new ByteArrayOutputStream();
		String input = request(9, "shutdown", null) + "\n" + request(10, "initialize", null) + "\n";
		server.serve(new ByteArrayInputStream(input.getBytes(StandardCharsets.UTF_8)), out);
		assertTrue(server.stopped());
		assertEquals("{\"jsonrpc\":\"2.0\",\"id\":9,\"result\":null}\n", out.toString(StandardCharsets.UTF_8));
	}

	@Test
	public void aProgramGivenAsIrHasTheHashAndModuleOfItsText() throws IOException {
		Map<String, Object> fromText = prepare(params(program("duckdb_demo"), "duckdb", "python", true));
		Map<String, Object> params = new LinkedHashMap<>();
		params.put("ir", Json.parse(Files.readString(CONFORMANCE.resolve("duckdb_demo/ir.json"))));
		params.put("target", "duckdb");
		params.put("host", "python");
		params.put("generate", true);
		Map<String, Object> fromIr = prepare(params);
		assertEquals(fromText.get("irHash"), fromIr.get("irHash"));
		assertEquals(Canonical.line(object(fromText.get("module")).get("files")),
				Canonical.line(object(fromIr.get("module")).get("files")));
		assertTrue(fromIr.get("text") instanceof String);
	}

	/** The IR document of a conformance sample with its "vecdsl-ir" value replaced. */
	static Map<String, Object> irWithVersion(String sample, String version) throws IOException {
		Map<String, Object> document = new LinkedHashMap<>(
				object(Json.parse(Files.readString(CONFORMANCE.resolve(sample).resolve("ir.json")))));
		document.put("vecdsl-ir", version);
		return document;
	}

	@Test
	public void anIr10DocumentIsReadAndGivesTheProgramOfItsText() throws IOException {
		// specification 1.1 reads every IR 1.0 document (spec/VERSIONING.md, minor): a 1.0 document differs from the 1.1 IR
		// of the same program in the "vecdsl-ir" value only; the answer carries the IR this toolchain writes, 1.1
		Map<String, Object> fromText = prepare(params(program("lancedb_demo"), "lancedb", "python", true));
		Map<String, Object> params = new LinkedHashMap<>();
		params.put("ir", irWithVersion("lancedb_demo", "1.0"));
		params.put("target", "lancedb");
		params.put("host", "python");
		params.put("generate", true);
		Map<String, Object> fromIr = prepare(params);
		assertEquals("1.1", object(fromIr.get("ir")).get("vecdsl-ir"));
		assertEquals(object(fromText.get("ir")).get("program"), object(fromIr.get("ir")).get("program"));
		assertEquals(fromText.get("irHash"), fromIr.get("irHash"));
		assertEquals(Canonical.line(object(fromText.get("module")).get("files")),
				Canonical.line(object(fromIr.get("module")).get("files")));
	}

	@Test
	public void anIrOutsideTheReadVersionsOrA10DocumentNamingDuckdbIsInvalidParams() throws IOException {
		for (Map<String, Object> document : List.of(irWithVersion("lancedb_demo", "0.9"),
				irWithVersion("lancedb_demo", "2.0"), irWithVersion("duckdb_demo", "1.0"))) {
			Map<String, Object> params = new LinkedHashMap<>();
			params.put("ir", document);
			params.put("target", "duckdb");
			List<Map<String, Object>> responses = exchange(request(1, "prepare", params) + "\n");
			assertEquals(Server.INVALID_PARAMS, code(responses.get(0)), String.valueOf(document.get("vecdsl-ir")));
			String message = String.valueOf(object(responses.get(0).get("error")).get("message"));
			assertTrue(message.contains("ir is not a vecDSL IR 1.0 or 1.1 document"), message);
		}
		// the 1.1 IR of duckdb_demo names duckdb in its targets; labelled 1.0 it is not a 1.0 document
		assertTrue(String.valueOf(irWithVersion("duckdb_demo", "1.1").get("program")).contains("targets=[duckdb]"));
	}

	/**
	 * {@code vecdsl check --target} and prepare judge every program alike: over the samples, the rejected programs and
	 * the programs of the TCK, for every target, the same diagnostics and the same refusals of the same statements.
	 */
	@Test
	public void checkWithATargetReportsWhatPrepareReports() throws IOException {
		List<Path> programs = new ArrayList<>();
		for (Path folder : List.of(CONFORMANCE, VecdslTest.WORKSPACE.resolve("vdbc-tck/programs"), VecdslTest.NEGATIVE)) {
			try (Stream<Path> files = Files.walk(folder)) {
				programs.addAll(files.filter(path -> path.toString().endsWith(Toolchain.EXTENSION)).sorted().toList());
			}
		}
		assertTrue(programs.size() > 40, programs.size() + " programs");
		int refused = 0;
		for (Path program : programs) {
			String text = Files.readString(program);
			for (String target : VecDSLOutputConfigurationProvider.VENDORS) {
				TreeMap<String, Integer> expected = new TreeMap<>();
				Map<List<Object>, List<String>> refusals = new LinkedHashMap<>();
				List<Object> statements = List.of();
				int hosts = 0;
				for (String host : List.of("python", "typescript", "java")) {
					Map<String, Object> prepared = prepare(params(text, target, host, false));
					if (hosts++ == 0) {
						for (Object diagnostic : list(prepared.get("diagnostics"))) {
							expected.merge(String.valueOf(diagnostic), 1, Integer::sum);
						}
						statements = list(prepared.get("statements"));
						if (Boolean.FALSE.equals(prepared.get("admitted")) && !statements.isEmpty()) {
							expected.merge("excluded", 1, Integer::sum);
						}
					}
					if (prepared.get("refusals") != null) {
						for (Object refusal : list(prepared.get("refusals"))) {
							List<String> in = refusals.computeIfAbsent(
									List.of(object(refusal).get("index"), object(refusal).get("feature")), key -> new ArrayList<>());
							if (!in.contains(host)) {
								in.add(host);
							}
						}
					}
				}
				for (Map.Entry<List<Object>, List<String>> refusal : refusals.entrySet()) {
					Object line = object(statements.get(((Number) refusal.getKey().get(0)).intValue())).get("line");
					String in = refusal.getValue().size() == 3 ? "" : " in " + String.join(", ", refusal.getValue());
					expected.merge(line + " refused on " + target + in + ": " + refusal.getKey().get(1), 1, Integer::sum);
					refused++;
				}
				TreeMap<String, Integer> reported = new TreeMap<>();
				VecdslTest.Run run = VecdslTest.run("check", "--json", "--target", target, program.toString());
				assertTrue(run.err().isEmpty(), run.err());
				for (Object diagnostic : list(object(Json.parse(run.out())).get("diagnostics"))) {
					Object code = object(diagnostic).get("code");
					reported.merge(TargetFindings.REFUSED.equals(code) ? object(diagnostic).get("line") + " " + object(diagnostic).get("message")
							: TargetFindings.EXCLUDED.equals(code) ? "excluded" : String.valueOf(diagnostic), 1, Integer::sum);
				}
				assertEquals(expected, reported, program + " on " + target);
			}
		}
		assertTrue(refused > 100, refused + " refusals compared");
	}
}
