package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

import org.eclipse.xtext.resource.XtextResource;
import org.eclipse.xtext.testing.InjectWith;
import org.eclipse.xtext.testing.extensions.InjectionExtension;
import org.eclipse.xtext.testing.util.ParseHelper;
import org.eclipse.xtext.util.CancelIndicator;
import org.ftn.vecDSL.editor.ConcealedParameters;
import org.ftn.vecDSL.editor.StatementCode;
import org.ftn.vecDSL.generator.Concealments.Concealment;
import org.ftn.vecDSL.vecDSL.Script;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;

/**
 * Pgvector reads a real value widened to double precision,
 * so that the runtime rounds the binary value and not the float4 text; and every runtime of the three hosts rounds a
 * result value at one site, with the one expression of its host (the shapes suites test those expressions on the shared
 * vectors of common/shapes/numbers.json). A5: on LanceDB an indexed search recomputes its
 * scores from the stored vectors (refine_factor), and a declared hnsw index is reported as concealed with the warning
 * "hnsw on LanceDB is scalar-quantized". The pgvector and LanceDB cases fail without it.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class RealWideningAndHnswTest {
	static final Path GENERATOR = Path.of("../org.ftn.vecDSL/src/org/ftn/vecDSL/generator");

	@Inject
	private ParseHelper<Script> parseHelper;

	private XtextResource demo(String vendor, String statements) throws Exception {
		String demo = Files.readString(Path.of("../spec/conformance/" + vendor + "_demo/program.vecDSL"), StandardCharsets.UTF_8);
		XtextResource resource = (XtextResource) parseHelper.parse(demo + "\n" + statements + "\n").eResource();
		assertEquals(List.of(), resource.getErrors(), vendor);
		return resource;
	}

	private static String code(XtextResource resource, String vendor, String language) {
		return String.join("\n", StatementCode.generate(resource, null, vendor, language, CancelIndicator.NullImpl).files().values());
	}

	/** A4, the float field price and the vector embedding leave PostgreSQL widened to double precision. */
	@Test
	public void pgvectorReadsRealValuesWidened() throws Exception {
		XtextResource resource = demo("pgvector", "sf2bOut: vector-search in products top 3 query vector [0.9, 0.1, 0.0, 0.1] "
				+ "using embedding with-vectors output [title, price]\n"
				+ "sf2bMax: vector-search in products top 2 query vector [0.9, 0.1, 0.0, 0.1] using embedding with-total "
				+ "aggregate { agg max on price } output [title]");
		for (String language : List.of("python", "typescript", "java")) {
			String text = code(resource, "pgvector", language);
			assertTrue(text.contains("h.\\\"price\\\"::double precision") || text.contains("h.\"price\"::double precision"), language + ": price");
			assertTrue(text.contains("::real[]::double precision[]"), language + ": embedding");
			assertTrue(text.contains("max(") && text.contains(")::double precision"), language + ": max price");
		}
	}

	/** One result-rounding site per runtime file and per shared module, with its host's expression. */
	@Test
	public void everyRuntimeRoundsAtOneSite() throws IOException {
		List<String> problems = new ArrayList<>();
		String canonical = null;
		try (Stream<Path> files = Files.walk(GENERATOR)) {
			for (Path file : files.filter(Files::isRegularFile).sorted().toList()) {
				String name = file.getFileName().toString();
				if (!name.matches("vecdsl_\\w+_runtime\\.py|vecdsl_shapes\\.py|vecdsl\\w+Runtime\\.ts|vecdslShapes\\.ts"
						+ "|\\w+Runtime\\.java\\.template|Shapes\\.java\\.template")) {
					continue;
				}
				String text = Files.readString(file, StandardCharsets.UTF_8);
				if (name.matches("vecdsl_\\w+_runtime\\.py|vecdsl_shapes\\.py")) {
					count(problems, file, text, "round\\(\\s*\\w+\\s*,\\s*_DIGITS\\s*\\)", 1);
					count(problems, file, text, "\\bround\\([^()\\n]*,", 1);
					count(problems, file, text, "quantize\\(|%\\.6f|:\\.6f", 0);
				} else if (name.matches("vecdsl\\w+Runtime\\.ts")) {
					text = text.replaceAll("(?s)/\\*.*?\\*/", "").replaceAll("(?m)^\\s*//.*$", "");
					String function = function(text, "function roundHalfEven(");
					if (canonical == null) {
						canonical = function;
					} else if (!canonical.equals(function)) {
						problems.add(file + ": roundHalfEven differs from the first runtime's");
					}
					int inside = function == null ? 0 : occurrences(function, "toFixed\\((DIGITS|100)\\)");
					if (occurrences(text, "toFixed\\((?![01]\\))") != inside || inside != 2) {
						problems.add(file + ": toFixed outside roundHalfEven");
					}
					count(problems, file, text, "Math\\.round\\((?!\\s*timeout)", 0);
				} else if (name.equals("vecdslShapes.ts")) {
					count(problems, file, text, "function rounded\\(", 1);
					count(problems, file, text, "toFixed\\(|Math\\.round\\(", 0);
				} else if (name.matches("\\w+Runtime\\.java\\.template|Shapes\\.java\\.template")) {
					count(problems, file, text, "setScale\\(DIGITS, RoundingMode\\.HALF_EVEN\\)", 1);
					count(problems, file, text, "setScale\\(", 1);
					count(problems, file, text, "Math\\.round\\((?!\\s*timeoutSeconds|\\s*number\\(args\\.get\\(\"timeout\"\\)\\)|\\(\\(Number\\) ttl\\))", 0);
				}
			}
		}
		assertTrue(canonical != null);
		assertEquals(List.of(), problems);
	}

	/** A5: every indexed vector search on LanceDB writes refine_factor 1, unless it is exact or writes its own. */
	@Test
	public void lancedbIndexedSearchesRefineTheirScores() throws Exception {
		XtextResource resource = demo("lancedb", "sf2bAnn: vector-search in products top 3 query vector [0.9, 0.1, 0.0, 0.1] "
				+ "using embedding output [title]\n"
				+ "sf2bOver: vector-search in products top 3 query vector [0.9, 0.1, 0.0, 0.1] using embedding "
				+ "params { oversampling 3.0 } output [title]\n"
				+ "sf2bExact: vector-search in products top 3 query vector [0.9, 0.1, 0.0, 0.1] using embedding exact output [title]");
		String text = code(resource, "lancedb", "python");
		Matcher method = Pattern.compile("def sf2b_ann\\(self[^\\n]*\\n(.*?)\\n    def ", Pattern.DOTALL).matcher(text);
		assertTrue(method.find(), "sf2b_ann");
		assertTrue(method.group(1).contains("\"refine_factor\": 1"), method.group(1));
		Matcher over = Pattern.compile("def sf2b_over\\(self[^\\n]*\\n(.*?)\\n    def ", Pattern.DOTALL).matcher(text);
		assertTrue(over.find() && over.group(1).contains("\"refine_factor\": 3") && !over.group(1).contains("\"refine_factor\": 1"));
		Matcher exact = Pattern.compile("def sf2b_exact\\(self[^\\n]*\\n(.*?)(\\n    def |\\Z)", Pattern.DOTALL).matcher(text);
		assertTrue(exact.find() && !exact.group(1).contains("refine_factor"), "exact");
	}

	/** A declared hnsw index is reported as concealed; an ivf index is not. */
	@Test
	public void lancedbHnswIsReportedAsScalarQuantized() throws Exception {
		XtextResource resource = demo("lancedb", "sf2bIvf: create products if-not-exists with {\n"
				+ "    create vector-index sf2bIvfIndex on embedding family ivf centroids 1\n}");
		Map<Integer, List<Concealment>> concealed = ConcealedParameters.of(resource, "lancedb");
		List<String> rows = new ArrayList<>();
		concealed.forEach((index, list) -> list.forEach(c -> rows.add(index + " " + ConcealedParameters.row(c) + " "
				+ c.reason().startsWith("hnsw on LanceDB is scalar-quantized"))));
		Script script = (Script) resource.getContents().get(0);
		int create = -1;
		for (int i = 0; i < script.getMethods().size(); i++) {
			if ("createProducts".equals(script.getMethods().get(i).getName())) create = i;
		}
		assertEquals(List.of(create + " Concept VectorIndex true"), rows);
		assertFalse(rows.stream().anyMatch(row -> row.startsWith((script.getMethods().size() - 1) + " ")));
	}

	private static String function(String text, String start) {
		int at = text.indexOf(start);
		if (at < 0) return null;
		int depth = 0;
		for (int i = text.indexOf('{', at); i < text.length(); i++) {
			if (text.charAt(i) == '{') depth++;
			else if (text.charAt(i) == '}' && --depth == 0) return text.substring(at, i + 1);
		}
		return null;
	}

	private static int occurrences(String text, String regex) {
		Matcher m = Pattern.compile(regex).matcher(text);
		int n = 0;
		while (m.find()) n++;
		return n;
	}

	private static void count(List<String> problems, Path file, String text, String regex, int expected) {
		int found = occurrences(text, regex);
		if (found != expected) problems.add(file + ": " + found + " x " + regex + " (expected " + expected + ")");
	}
}
