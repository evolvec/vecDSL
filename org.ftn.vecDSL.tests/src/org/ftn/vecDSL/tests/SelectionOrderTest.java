package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import java.util.Map;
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
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestFactory;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;

/**
 * Which records a search selects: offset and top take the page before the score bounds drop hits of it and the sort clauses
 * order them, the legs of a fused search reach the end of the page, and a group-by that a target answers from the nearest
 * records only says so (SEMANTICS.md section 4, ScoreBounds, ResultShape and HybridSearch).
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class SelectionOrderTest {

	private static final List<String> HOSTS = List.of("python", "typescript", "java");
	private static final String ITEMS = "script s\nc: create collection items { primary id field id type int field g type varchar"
			+ " field n type varchar nullable field title type text full-text vector-field v type float_vector dim 2 metric %s"
			+ " { vector-index vi family hnsw } %s}\n";
	private static final String FUNCTION = "vector-field ts type sparse_float_vector function f type bm25 input [title] output [ts] ";
	private static final String VECTOR = "probe: vector-search in items top 3 query vector [1.0, 0.0] using v ";
	private static final String LEG = "vector { query vector [1.0, 0.0] using v limit 5 %s } ";
	private static final String HYBRID = "probe: hybrid-search in items top 3 fusion %s offset 1 %s { %s"
			+ " keyword { query text \"red\" fields [title] } } output [g]";

	@Inject
	private ParseHelper<Script> parseHelper;

	private XtextResource resource(String text) throws Exception {
		XtextResource resource = (XtextResource) parseHelper.parse(text).eResource();
		assertEquals(List.of(), resource.getErrors(), text);
		return resource;
	}

	private String code(String vendor, String host, String metric, String statement) throws Exception {
		return code(vendor, host, metric, "", statement);
	}

	private String code(String vendor, String host, String metric, String member, String statement) throws Exception {
		return String.join("\n", StatementCode.generate(resource(ITEMS.formatted(metric, member) + statement), null, vendor, host,
				CancelIndicator.NullImpl).files().values()).replace("\\\"", "\"");
	}

	private void everyHost(String vendor, String metric, String statement, Check check) throws Exception {
		for (String host : HOSTS) {
			String code = code(vendor, host, metric, statement);
			check.on(code.substring(code.lastIndexOf("probe")), vendor + " " + host + "\n" + code);
		}
	}

	private interface Check {
		void on(String probe, String message) throws Exception;
	}

	private List<Concealment> concealed(String vendor, String statement) throws Exception {
		return ConcealedParameters.of(resource(ITEMS.formatted("cosine", "") + statement), vendor).getOrDefault(1, List.of());
	}

	// bounds after the page

	@Test
	public void milvusSendsOnlyTheBoundThatCutsTheEndOfTheRanking() throws Exception {
		everyHost("milvus", "cosine", VECTOR + "offset 1 score similarity bounds min 0.5 max 0.75 output [g]", (probe, message) -> {
			assertFalse(message.contains("range_filter"), message);
			assertTrue(message.contains("max_score"), message);
			assertTrue(message.contains("0.4999999701976776"), message);
		});
		everyHost("milvus", "euclidean", VECTOR + "score native bounds min 0.5 max 2.0 output [g]", (probe, message) -> {
			assertFalse(message.contains("range_filter"), message);
			assertTrue(message.contains("min_score"), message);
			assertTrue(message.contains("2.000000238418579"), message);
		});
	}

	@Test
	public void anUpperBoundOfALegIsRefusedWhereTheServerFusesTheLegs() throws Exception {
		String bounded = LEG.formatted("bounds min 0.1 max 0.9");
		for (String vendor : List.of("milvus", "qdrant")) {
			everyHost(vendor, "cosine", HYBRID.formatted("rrf", "", bounded),
					(probe, message) -> assertTrue(message.contains("an upper similarity bound on a "), message));
		}
		everyHost("qdrant", "cosine", HYBRID.formatted("relative_score", "", bounded), (probe, message) -> {
			assertFalse(message.contains("an upper similarity bound on a "), message);
			assertTrue(message.contains("score_max"), message);
		});
	}

	@Test
	public void theBoundsOfAFusedSearchFilterThePage() throws Exception {
		for (String vendor : List.of("duckdb", "pgvector", "oracledb")) {
			everyHost(vendor, "cosine", HYBRID.formatted("rrf", "score similarity bounds min 0.01 max 0.03", LEG.formatted("")), (probe, message) -> {
				int page = message.indexOf("page AS ");
				assertTrue(page > 0, message);
				String after = message.substring(page);
				assertTrue(after.indexOf("OFFSET 1") > 0 && after.indexOf("OFFSET 1") < after.indexOf("f.score >= "), message);
			});
			everyHost(vendor, "cosine", HYBRID.formatted("rrf", "", LEG.formatted("")),
					(probe, message) -> assertFalse(message.contains("page AS "), message));
		}
	}

	@Test
	public void mongodbMatchesTheBoundsAfterTheLimit() throws Exception {
		everyHost("mongodb", "cosine", VECTOR + "offset 1 score similarity bounds max 0.75 output [g]", (probe, message) -> {
			int bounds = message.lastIndexOf("$lte");
			assertTrue(message.lastIndexOf("$skip", bounds) > 0 && message.lastIndexOf("$limit", bounds) > message.lastIndexOf("$skip", bounds), message);
		});
	}

	@Test
	public void milvusReadsEveryLegUpToTheEndOfThePage() throws Exception {
		for (String host : HOSTS) {
			String code = code("milvus", host, "cosine", FUNCTION, HYBRID.formatted("rrf", "", "vector { query vector [1.0, 0.0] using v } "));
			assertEquals(2, code.split("\\blimit(=|: |\\()4\\b", -1).length - 1, code);
		}
	}

	@Test
	public void theWeightsOfAMilvusLegAreTheWrittenOnesOrOne() throws Exception {
		String legs = "vector { query vector [1.0, 0.0] using v weight 0.9 } ";
		for (String host : HOSTS) {
			assertTrue(code("milvus", host, "cosine", FUNCTION, HYBRID.formatted("weighted", "", LEG.formatted(""))).matches("(?s).*[\\[(]1f?, 1f?[\\])].*"));
			assertTrue(code("milvus", host, "cosine", FUNCTION, HYBRID.formatted("weighted", "", legs)).contains("weights on some hybrid legs only"));
			assertTrue(code("milvus", host, "cosine", FUNCTION, HYBRID.formatted("rrf", "", legs)).contains("leg weights or alpha with rrf fusion"));
		}
	}

	@Test
	public void theNormalizationOfMilvusIsReported() throws Exception {
		XtextResource relative = resource(ITEMS.formatted("cosine", FUNCTION) + HYBRID.formatted("relative_score", "", LEG.formatted("")));
		List<Concealment> found = ConcealedParameters.of(relative, "milvus").getOrDefault(1, List.of());
		assertEquals(List.of("fusion"), found.stream().map(Concealment::parameter).toList());
		assertEquals("HybridSearch.fusion", ConcealedParameters.row(found.get(0)));
		assertEquals(Map.of(), ConcealedParameters.of(relative, "duckdb"));
	}

	// the sort clauses

	@Test
	public void theSortClausesOrderTheHitsOfThePage() throws Exception {
		String keyword = "probe: search in items top 3 query text \"red\" fields [title] offset 1 sort { sort-by g asc } output [g]";
		String second = VECTOR + "offset 1 sort { sort-by g asc } output [g]";
		for (String statement : List.of(keyword, second)) {
			everyHost("mongodb", "cosine", statement, (probe, message) -> {
				int skip = message.lastIndexOf("$skip");
				assertTrue(skip > 0 && message.lastIndexOf("$sort") > message.indexOf("$limit", skip), message);
			});
			for (String vendor : List.of("elasticsearch", "opensearch")) {
				everyHost(vendor, "cosine", statement, (probe, message) -> assertFalse(message.contains("track_scores"), message));
			}
		}
		// the nearest records are the page: one request with the server's sort
		for (String vendor : List.of("elasticsearch", "opensearch")) {
			everyHost(vendor, "cosine", VECTOR + "sort { sort-by g asc } output [g]", (probe, message) -> assertTrue(message.contains("track_scores"), message));
		}
	}

	@Test
	public void aSortOfGroupsIsRefused() throws Exception {
		for (String vendor : List.of("mongodb", "elasticsearch", "opensearch")) {
			everyHost(vendor, "cosine", VECTOR + "group-by g sort { sort-by title asc } output [title]",
					(probe, message) -> assertTrue(message.contains("sort with group-by"), message));
		}
	}

	// complete answers

	@Test
	public void pgvectorNamesTheRowsAnUnfilteredSearchMustReturn() throws Exception {
		everyHost("pgvector", "cosine", VECTOR + "output [g]", (probe, message) -> assertTrue(message.matches("(?s).*\\bleast\\b\\W+3\\b.*"), message));
		for (String clauses : List.of("exact output [g]", "output [g] where g eq \"x\"", "score similarity bounds min 0.5 output [g]", "with-total output [g]")) {
			everyHost("pgvector", "cosine", VECTOR + clauses, (probe, message) -> assertFalse(message.matches("(?s).*\\bleast\\b\\W+3\\b.*"), message));
		}
	}

	// groups

	@TestFactory
	public Stream<DynamicTest> aGroupByOverTheNearestRecordsIsReported() {
		return Stream.of("weaviate", "elasticsearch", "opensearch", "mongodb", "vespa", "qdrant", "milvus")
				.map(vendor -> DynamicTest.dynamicTest(vendor, () -> {
					List<Concealment> found = concealed(vendor, VECTOR + "group-by g size 2 output [title]");
					assertEquals(List.of("group-by"), found.stream().map(Concealment::parameter).toList());
					assertEquals("VectorSearch.groupBy", ConcealedParameters.row(found.get(0)));
				}));
	}

	@TestFactory
	public Stream<DynamicTest> aGroupByOverEveryMatchIsNot() {
		return Stream.of("duckdb", "lancedb", "pgvector", "redis", "oracledb").map(vendor -> DynamicTest.dynamicTest(vendor, () -> {
			assertEquals(List.of(), concealed(vendor, VECTOR + "group-by g size 2 output [title]"));
			assertEquals(List.of(), concealed(vendor, VECTOR + "boost { boost-fn byId kind field_value field id weight 2.0 } group-by g output [title]"));
		}));
	}

	@Test
	public void theWindowOfAGroupByIsTheWrittenCandidatesElseTenThousand() throws Exception {
		for (String vendor : List.of("weaviate", "elasticsearch", "opensearch", "mongodb", "vespa")) {
			everyHost(vendor, "cosine", VECTOR + "group-by g output [title]", (probe, message) -> assertTrue(message.contains("10000"), message));
		}
		for (String vendor : List.of("elasticsearch", "mongodb")) {
			everyHost(vendor, "cosine", VECTOR + "group-by g params { candidates 500 } output [title]", (probe, message) -> {
				assertTrue(message.contains("500"), message);
				assertFalse(message.contains("10000"), message);
			});
		}
		assertEquals(List.of(), concealed("elasticsearch", VECTOR + "exact group-by g output [title]"));
	}

	@Test
	public void theRecordsWithoutAGroupValueAreReported() throws Exception {
		for (String vendor : List.of("qdrant", "vespa")) {
			assertTrue(concealed(vendor, VECTOR + "group-by n output [title]").get(0).reason().contains("a record whose group field is null"));
			assertFalse(concealed(vendor, VECTOR + "group-by g output [title]").get(0).reason().contains("null"));
		}
	}
}
