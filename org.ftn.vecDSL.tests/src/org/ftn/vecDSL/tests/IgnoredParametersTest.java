package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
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
import org.ftn.vecDSL.coverage.CoverageEntry;
import org.ftn.vecDSL.coverage.CoverageIndex;
import org.ftn.vecDSL.coverage.CoverageStatus;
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
 * No written search parameter is accepted and only noted.
 * One case per site: the site reports the parameter, so that the statement's row
 * is concealed for that statement on that target ({@link ConcealedParameters}); the ignored {@code exhaustive}s are
 * refused; and an architecture check forbids a search-parameter note that does not go through Concealments. Each case
 * fails without it (no Concealments, the sites only noted).
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class IgnoredParametersTest {

	private static final String Q = "query vector [0.9, 0.1, 0.0, 0.1] using embedding";
	private static final String HNSW = "vector-index embeddingIndex family hnsw max-degree 16 build-candidates 200";

	@Inject
	private ParseHelper<Script> parseHelper;

	/** One site: vendor, the index line of the demo replaced (or null), the statement, the row and the parameters. */
	record Site(String id, String vendor, String index, String statement, String row, List<String> parameters) {
	}

	static Site site(String id, String vendor, String statement, String row, String... parameters) {
		return new Site(id, vendor, null, statement, row, List.of(parameters));
	}

	static Site indexed(String id, String vendor, String index, String statement, String row, String... parameters) {
		return new Site(id, vendor, index, statement, row, List.of(parameters));
	}

	static String vector(String tail) {
		int where = tail.indexOf(" where ");
		return "x: vector-search in products top 3 " + Q + " " + (where < 0 ? tail + " output [title]"
				: tail.substring(0, where) + " output [title]" + tail.substring(where));
	}

	static String keyword(String params) {
		return "x: search in products top 3 query text \"vector\" fields [title] params { " + params + " } output [title]";
	}

	static String hybrid(String top, String legParams) {
		return "x: hybrid-search in products top 3 fusion rrf " + (top == null ? "" : "params { " + top + " } ")
				+ "{ vector { " + Q + (legParams == null ? "" : " params { " + legParams + " }")
				+ " } keyword { query text \"vector\" fields [title] } } output [title]";
	}

	static final List<Site> SITES = List.of(
			site("1", "chroma", vector("params { candidates 100 timeout 500 }"), "VectorSearch.params", "candidates", "timeout"),
			site("2", "duckdb", keyword("timeout 500"), "KeywordSearch.params", "timeout"),
			site("3", "duckdb", hybrid("timeout 500", null), "HybridSearch.params", "timeout"),
			site("4", "duckdb", vector("params { timeout 500 oversampling 2.0 }"), "VectorSearch.params", "timeout", "oversampling"),
			site("5", "duckdb", vector("params { candidates 50 exhaustive }"), "VectorSearch.params", "candidates"),
			site("6", "duckdb", vector("prefetch { stage weight 0.5 limit 10 }"), "VectorSearch.prefetches", "weight"),
			site("7", "elasticsearch", vector("params { candidates 50 exhaustive }"), "VectorSearch.params", "candidates"),
			site("8", "elasticsearch", vector("prefetch { stage weight 0.5 limit 10 }"), "VectorSearch.prefetches", "weight"),
			site("9", "elasticsearch", vector("prefetch { stage limit 10 params { candidates 20 } }"), "VectorSearch.prefetches", "params"),
			site("10", "elasticsearch", vector("params { rescore }"), "VectorSearch.params", "rescore"),
			site("11", "elasticsearch", keyword("candidates 50"), "KeywordSearch.params", "candidates"),
			site("12", "elasticsearch", hybrid(null, "filter-strategy post_filter"), "HybridSearch.legs", "filter-strategy"),
			site("13", "lancedb", vector("prefetch { stage weight 0.5 limit 10 }"), "VectorSearch.prefetches", "weight"),
			site("14", "lancedb", vector("params { timeout 500 }"), "VectorSearch.params", "timeout"),
			site("15", "lancedb", keyword("timeout 500"), "KeywordSearch.params", "timeout"),
			site("16", "lancedb", hybrid("timeout 500", null), "HybridSearch.params", "timeout"),
			indexed("17", "milvus", "vector-index embeddingIndex family ivf centroids 4", vector("params { candidates 50 }"), "VectorSearch.params", "candidates"),
			site("18", "milvus", vector("params { probes 4 }"), "VectorSearch.params", "probes"),
			site("19", "milvus", vector("params { scan-budget 100 }"), "VectorSearch.params", "scan-budget"),
			site("20", "mongodb", vector("prefetch { stage weight 0.5 limit 10 }"), "VectorSearch.prefetches", "weight"),
			site("21", "mongodb", vector("prefetch { stage limit 10 params { candidates 20 } }"), "VectorSearch.prefetches", "params"),
			site("22", "mongodb", keyword("candidates 50"), "KeywordSearch.params", "candidates"),
			site("23", "mongodb", hybrid(null, "filter-strategy post_filter"), "HybridSearch.legs", "filter-strategy"),
			site("24", "opensearch", vector("params { candidates 50 exhaustive }"), "VectorSearch.params", "candidates"),
			site("25", "opensearch", vector("prefetch { stage weight 0.5 limit 10 }"), "VectorSearch.prefetches", "weight"),
			site("26", "opensearch", vector("prefetch { stage limit 10 params { candidates 20 } }"), "VectorSearch.prefetches", "params"),
			site("27", "opensearch", keyword("candidates 50"), "KeywordSearch.params", "candidates"),
			site("28", "opensearch", hybrid(null, "filter-strategy post_filter"), "HybridSearch.legs", "filter-strategy"),
			site("29", "oracledb", keyword("candidates 50"), "KeywordSearch.params", "candidates"),
			site("30", "oracledb", vector("params { scan-budget 100 }"), "VectorSearch.params", "scan-budget"),
			site("31", "oracledb", vector("params { filter-strategy post_filter }"), "VectorSearch.params", "filter-strategy"),
			site("32", "oracledb", vector("params { candidates 50 exhaustive }"), "VectorSearch.params", "candidates"),
			site("33", "oracledb", vector("prefetch { stage weight 0.5 limit 10 }"), "VectorSearch.prefetches", "weight"),
			site("34", "pgvector", keyword("candidates 50"), "KeywordSearch.params", "candidates"),
			indexed("35", "pgvector", "vector-index embeddingIndex family flat", vector("params { candidates 50 }"), "VectorSearch.params", "candidates"),
			site("36", "pgvector", vector("params { rescore }"), "VectorSearch.params", "rescore"),
			site("37", "pgvector", vector("prefetch { stage weight 0.5 limit 10 }"), "VectorSearch.prefetches", "weight"),
			site("F1", "pgvector", vector("params { candidates 50 exhaustive }"), "VectorSearch.params", "candidates"),
			site("38", "pinecone", vector("params { timeout 500 }"), "VectorSearch.params", "timeout"),
			site("39", "qdrant", vector("params { timeout 500 }"), "VectorSearch.params", "timeout"),
			site("40", "qdrant", keyword("candidates 50"), "KeywordSearch.params", "candidates"),
			site("41", "redis", vector("prefetch { stage weight 0.5 limit 10 }"), "VectorSearch.prefetches", "weight"),
			indexed("42", "redis", "vector-index embeddingIndex family flat", vector("params { candidates 50 }"), "VectorSearch.params", "candidates"),
			site("43", "redis", vector("params { oversampling 2.0 }"), "VectorSearch.params", "oversampling"),
			site("44", "redis", vector("params { candidates 50 filter-strategy pre_filter } where category eq \"books\""), "VectorSearch.params", "candidates"),
			site("45", "redis", keyword("candidates 50"), "KeywordSearch.params", "candidates"),
			site("46", "vespa", vector("params { oversampling 2.0 }"), "VectorSearch.params", "oversampling"),
			site("47", "vespa", keyword("candidates 50"), "KeywordSearch.params", "candidates"),
			site("48", "weaviate", vector("params { timeout 500 }"), "VectorSearch.params", "timeout"));

	/** The demo program of the vendor's conformance sample, with its index line replaced, and one statement more. */
	private XtextResource program(Site site) throws Exception {
		return program(site.vendor(), site.index(), site.statement());
	}

	private XtextResource program(String vendor, String index, String statement) throws Exception {
		String demo = Files.readString(Path.of("../spec/conformance/" + vendor + "_demo/program.vecDSL"), StandardCharsets.UTF_8);
		if (index != null) {
			assertTrue(demo.contains(HNSW), vendor);
			demo = demo.replace(HNSW, index);
		}
		XtextResource resource = (XtextResource) parseHelper.parse(demo + "\n" + statement + "\n").eResource();
		assertEquals(List.of(), resource.getErrors(), statement);
		return resource;
	}

	private static int last(XtextResource resource) {
		return ((Script) resource.getContents().get(0)).getMethods().size() - 1;
	}

	@TestFactory
	public Stream<DynamicTest> everySiteReportsItsParameter() {
		return SITES.stream().map(site -> DynamicTest.dynamicTest("site " + site.id() + " " + site.vendor(), () -> {
			XtextResource resource = program(site);
			Map<Integer, List<Concealment>> found = ConcealedParameters.of(resource, site.vendor());
			List<Concealment> concealed = found.getOrDefault(last(resource), List.of());
			List<String> parameters = new ArrayList<>();
			for (Concealment concealment : concealed) {
				assertEquals(site.row(), ConcealedParameters.row(concealment), site.id());
				assertTrue(!concealment.reason().isBlank(), site.id());
				parameters.add(concealment.parameter());
			}
			assertEquals(site.parameters(), parameters, "site " + site.id() + ": " + concealed);
		}));
	}

	@Test
	public void theRowOfTheStatementBecomesConcealed() throws Exception {
		XtextResource resource = program("duckdb", null, vector("params { timeout 500 }"));
		List<Concealment> concealed = ConcealedParameters.of(resource, "duckdb").get(last(resource));
		CoverageEntry row = CoverageIndex.fromClasspath().entry("duckdb", "VectorSearch.params").orElseThrow();
		assertEquals(CoverageStatus.NATIVE, row.status());
		CoverageEntry applied = ConcealedParameters.apply(row, concealed);
		assertEquals(CoverageStatus.CONCEALED, applied.status());
		assertTrue(applied.reason().contains("timeout (DuckDB has no statement timeout"), applied.reason());
		CoverageEntry other = CoverageIndex.fromClasspath().entry("duckdb", "VectorSearch.topK").orElseThrow();
		assertEquals(other, ConcealedParameters.apply(other, concealed));
	}

	/**
	 * a target that the program's targets line does not name is still the target asked about, as in the prepare
	 * of the TCK, which rewrites the line to [ t ]. The targets line is restored afterwards.
	 */
	@Test
	public void aTargetOutsideTheTargetsLineIsGeneratedForTheQuestion() throws Exception {
		XtextResource resource = program("duckdb", null, vector("params { scan-budget 100 }"));
		Script script = (Script) resource.getContents().get(0);
		assertEquals(List.of("duckdb"), List.copyOf(script.getTargets()));
		List<Concealment> concealed = ConcealedParameters.of(resource, "oracledb").getOrDefault(last(resource), List.of());
		assertEquals(List.of("scan-budget"), concealed.stream().map(Concealment::parameter).toList());
		assertEquals(List.of("duckdb"), List.copyOf(script.getTargets()));
	}

	@Test
	public void anAppliedParameterIsNotReported() throws Exception {
		XtextResource resource = program("duckdb", null, vector("params { candidates 200 filter-strategy post_filter }"));
		assertTrue(ConcealedParameters.of(resource, "duckdb").getOrDefault(last(resource), List.of()).isEmpty());
	}

	@Test
	public void aRefusedStatementReportsItsRefusalOnly() throws Exception {
		XtextResource resource = program("weaviate", null, vector("params { timeout 500 exhaustive }"));
		assertTrue(ConcealedParameters.of(resource, "weaviate").getOrDefault(last(resource), List.of()).isEmpty());
	}

	private void refused(String vendor, String statement, String message) throws Exception {
		XtextResource resource = program(vendor, null, statement);
		StatementCode.Code code = StatementCode.generate(resource, null, vendor, "python", CancelIndicator.NullImpl);
		assertTrue(code.refusals().stream().anyMatch(r -> r.index() == last(resource) && r.feature().startsWith(message)),
				code.refusals().toString());
	}

	@Test
	public void exhaustiveIsRefusedWhereItWouldBeIgnored() throws Exception {
		refused("weaviate", vector("params { exhaustive }"), "exhaustive; Weaviate has no per-query exact search");
		refused("milvus", vector("params { exhaustive }"), "exhaustive on a Milvus HNSW index; a Milvus search is exact only on a FLAT index");
	}

	/**
	 * Architecture: a generator may name a written search parameter or a stage's weight or params in a
	 * method note only through Concealments, which reports it to the policy.
	 */
	@Test
	public void noSearchParameterIsOnlyNoted() throws IOException {
		Pattern note = Pattern.compile("\\bnote\\(\\s*([\\w.]+)\\s*,(.*)\\)");
		Pattern append = Pattern.compile("notes\\s*\\+=\\s*(.*)");
		Pattern search = Pattern.compile("'(targetRecall|candidatePool|probes|scanBudget|timeoutMillis|oversampling|rescore|filterStrategy|exhaustive)'");
		List<String> found = new ArrayList<>();
		try (Stream<Path> files = Files.walk(Path.of("../org.ftn.vecDSL/src/org/ftn/vecDSL/generator"))) {
			for (Path file : files.filter(p -> p.toString().endsWith(".xtend")).toList()) {
				List<String> lines = Files.readAllLines(file, StandardCharsets.UTF_8);
				for (int n = 0; n < lines.size(); n++) {
					String line = lines.get(n).strip();
					if (line.startsWith("*") || line.startsWith("//") || line.contains("Concealments.")) {
						continue;
					}
					Matcher m = note.matcher(line);
					if (m.find() && (m.group(1).matches("(it\\.|leg\\.|stage\\.)?params|bound|searchParams")
							&& search.matcher(m.group(2)).find()
							|| m.group(1).equals("stage") && m.group(2).matches(".*'(weight|params)'.*"))) {
						found.add(file.getFileName() + ":" + (n + 1));
					}
					Matcher a = append.matcher(line);
					if (a.find() && a.group(1).matches(".*(on SearchParams|on Prefetch|for index type).*")) {
						found.add(file.getFileName() + ":" + (n + 1));
					}
				}
			}
		}
		assertEquals(List.of(), found);
	}
}
