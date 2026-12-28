package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

import org.eclipse.xtext.resource.XtextResource;
import org.eclipse.xtext.testing.InjectWith;
import org.eclipse.xtext.testing.extensions.InjectionExtension;
import org.eclipse.xtext.testing.util.ParseHelper;
import org.eclipse.xtext.util.CancelIndicator;
import org.ftn.vecDSL.editor.StatementCode;
import org.ftn.vecDSL.vecDSL.Script;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestFactory;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;

/**
 * A vector index that a later statement creates ({@code create items if-not-exists with { create vector-index ... }}): every
 * parameter reaches the server as it does from an index declared with the collection, or the statement is refused. No target
 * builds the index with its defaults without a word.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class LaterIndexTest {

	private static final List<String> VENDORS = List.of("chroma", "duckdb", "elasticsearch", "lancedb", "milvus", "mongodb", "opensearch", "oracledb",
			"pgvector", "pinecone", "qdrant", "redis", "vespa", "weaviate");
	private static final List<String> HOSTS = List.of("python", "typescript", "java");
	private static final Map<String, String> PARAMETERS = Map.ofEntries(Map.entry("max-degree", "family hnsw max-degree 24"),
			Map.entry("build-candidates", "family hnsw build-candidates 177"), Map.entry("both", "family hnsw max-degree 24 build-candidates 177"),
			Map.entry("search-candidates", "family hnsw search-candidates 133"), Map.entry("centroids", "family ivf centroids 37"),
			Map.entry("ivf", "family ivf"), Map.entry("vamana", "family vamana"), Map.entry("flat", "family flat"),
			Map.entry("on-disk", "family hnsw on-disk"), Map.entry("online", "family hnsw online"), Map.entry("gpu", "family hnsw accelerator gpu"),
			Map.entry("scalar", "family hnsw { quantization type scalar bits 8 }"),
			Map.entry("rescore", "family hnsw { quantization type scalar rescore oversampling 3 }"),
			Map.entry("halfvec", "family hnsw { quantization type scalar bits 16 }"),
			Map.entry("binary", "family hnsw { quantization type binary }"), Map.entry("product", "family hnsw { quantization type product subvectors 4 }"),
			Map.entry("truncate-dim", "family hnsw { quantization type none truncate-dim 8 }"),
			Map.entry("keep-originals", "family hnsw { quantization type scalar keep-originals }"));
	private static final String COLLECTION = "create collection items { primary id field id type int vector-field v type float_vector dim 64 %s%s}\n";
	private static final String SEARCH = "find: vector-search in items top 5 query vector [%s] using v output [id]\n"
			.formatted(String.join(", ", java.util.Collections.nCopies(64, "0.5")));

	@Inject
	private ParseHelper<Script> parseHelper;

	private String code(String vendor, String host, String statements) throws Exception {
		XtextResource resource = (XtextResource) parseHelper.parse("script s\n" + statements).eResource();
		assertEquals(List.of(), resource.getErrors(), statements);
		return String.join("\n", StatementCode.generate(resource, null, vendor, host, CancelIndicator.NullImpl).files().values());
	}

	/** The body of a statement's method. */
	private static String method(String host, String code, String name) {
		String pattern = switch (host) {
			case "python" -> "def %s\\([^\\n]*\\n(.*?)\\n(?:\\ndef |    def )";
			case "typescript" -> "async %s\\([^\\n]*\\n(.*?)\\n  \\}\\n";
			default -> "public [^\\n]* %s\\([^\\n]*\\n(.*?)\\n    \\}\\n";
		};
		Matcher method = Pattern.compile(pattern.formatted(name), Pattern.DOTALL).matcher(code);
		assertTrue(method.find(), code);
		return method.group(1);
	}

	private static Set<String> words(String code) {
		Set<String> result = new TreeSet<>();
		Matcher word = Pattern.compile("[A-Za-z_][A-Za-z_0-9]*|\\d+(?:\\.\\d+)?").matcher(code);
		while (word.find()) {
			result.add(word.group());
		}
		return result;
	}

	private static boolean refused(String code) {
		return code.contains("nsupported(");
	}

	@TestFactory
	public Stream<DynamicTest> everyParameterOfALaterIndexIsAppliedOrRefused() {
		return VENDORS.stream().flatMap(vendor -> PARAMETERS.entrySet().stream().sorted(Map.Entry.comparingByKey())
				.map(parameter -> DynamicTest.dynamicTest(vendor + ", " + parameter.getKey(), () -> check(vendor, parameter.getValue()))));
	}

	private void check(String vendor, String index) throws Exception {
		String plain = "make: " + COLLECTION.formatted("metric cosine ", "");
		String program = plain + "tune: create items if-not-exists with { create vector-index vi on v " + index + " }\n" + SEARCH;
		String inside = "make: " + COLLECTION.formatted("metric cosine ", "vector-index vi on v " + index + " ") + SEARCH;
		String base = "make: " + COLLECTION.formatted("metric cosine ", "vector-index vi on v family auto ") + SEARCH;
		for (String host : HOSTS) {
			String later = code(vendor, host, program);
			String tuned = method(host, later, "tune");
			if (refused(tuned)) {
				continue;
			}
			String declared = code(vendor, host, inside);
			assertTrue(!refused(method(host, declared, "make")), "refused with the collection only\n" + tuned);
			String automatic = code(vendor, host, base);
			for (String name : List.of("make", "find")) {
				String wanted = method(host, declared, name);
				// the statement that names the parameter says that the target ignores it, not every search after it
				Set<String> written = words(name.equals("find") ? wanted.replaceAll("Ignored on [^\\n]*", "") : wanted);
				written.removeAll(words(method(host, automatic, name)));
				written.removeAll(words(name.equals("make") ? tuned : method(host, later, name)));
				written.removeAll(Set.of("PRE", "VectorField", "Quantization", "VectorIndex"));
				assertEquals(Set.of(), written, name + "\n" + tuned + "\n" + method(host, later, name));
			}
		}
	}

	@Test
	public void aLaterIndexCannotGiveTheFieldAnotherMetric() throws Exception {
		for (String vendor : List.of("chroma", "elasticsearch", "lancedb", "mongodb", "pinecone", "qdrant")) {
			for (String metric : List.of("", "metric cosine ")) {
				String program = "make: " + COLLECTION.formatted(metric, "") + "tune: create items if-not-exists with { create vector-index vi on v family hnsw metric euclidean }\n";
				String tuned = method("python", code(vendor, "python", program), "tune");
				assertTrue(refused(tuned) && tuned.contains("metric"), vendor + "\n" + tuned);
				String same = method("python", code(vendor, "python", program.replace("metric euclidean", "metric cosine")), "tune");
				assertTrue(!refused(same), vendor + "\n" + same);
			}
		}
	}

	@Test
	public void elasticsearchRefusesTheUpdatesItsServerRefuses() throws Exception {
		Map<String, Map<String, Boolean>> updates = Map.of(
				"family hnsw", Map.of("family hnsw max-degree 16", true, "family hnsw max-degree 32", true, "family hnsw max-degree 8", false,
						"family flat", false, "family hnsw { quantization type binary }", true),
				"family flat", Map.of("family hnsw max-degree 8", true, "family flat { quantization type scalar }", true),
				"family hnsw max-degree 40", Map.of("family hnsw", false, "family hnsw { quantization type scalar }", false, "family hnsw max-degree 40", true),
				"family hnsw { quantization type binary }", Map.of("family hnsw", false, "family hnsw { quantization type scalar }", false),
				"family flat { quantization type binary }", Map.of("family hnsw { quantization type scalar }", false, "family hnsw { quantization type binary }", true));
		for (Map.Entry<String, Map<String, Boolean>> from : updates.entrySet()) {
			for (Map.Entry<String, Boolean> to : from.getValue().entrySet()) {
				String program = "make: " + COLLECTION.formatted("metric cosine ", "vector-index vi on v " + from.getKey() + " ")
						+ "tune: create items if-not-exists with { create vector-index wi on v " + to.getKey() + " }\n";
				String tuned = method("python", code("elasticsearch", "python", program), "tune");
				assertEquals(to.getValue(), !refused(tuned), from.getKey() + " -> " + to.getKey() + "\n" + tuned);
			}
		}
	}
}
