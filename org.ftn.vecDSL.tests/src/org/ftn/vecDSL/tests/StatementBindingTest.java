package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import java.util.stream.Collectors;

import org.eclipse.xtext.generator.GeneratorContext;
import org.eclipse.xtext.generator.GeneratorDelegate;
import org.eclipse.xtext.generator.IOutputConfigurationProvider;
import org.eclipse.xtext.generator.InMemoryFileSystemAccess;
import org.eclipse.xtext.generator.OutputConfiguration;
import org.eclipse.xtext.testing.InjectWith;
import org.eclipse.xtext.testing.extensions.InjectionExtension;
import org.eclipse.xtext.testing.util.ParseHelper;
import org.eclipse.xtext.testing.validation.ValidationTestHelper;
import org.ftn.vecDSL.vecDSL.Script;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;

/**
 * What a statement addresses and assumes when the program leaves it unwritten: the collection of a nested create,
 * the default keyword operator, the index that serves a search, and the write rules of merge, drop and delete
 * (SEMANTICS.md sections 3 to 6).
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class StatementBindingTest {

	private static final String ITEMS = "create collection items { primary id field id type int field title type text full-text"
			+ " field tag type varchar nullable field flag type bool nullable field price type double"
			+ " vector-field v type float_vector dim 4 metric euclidean }\n";
	private static final String LATE_INDEX = "x: create items if-not-exists with { create vector-index late on v family hnsw max-degree 8 }\n";
	private static final String VECTOR = "probe: vector-search in items top 3 query vector [1.0, 0.0, 0.0, 0.0] ";

	@Inject
	private ParseHelper<Script> parseHelper;

	@Inject
	private ValidationTestHelper validation;

	@Inject
	private GeneratorDelegate generator;

	@Inject
	private IOutputConfigurationProvider outputConfigurations;

	// the collection of a nested create

	@Test
	public void aNestedIndexIsCreatedOnTheNamedCollection() throws Exception {
		String shape = " { primary id field id type int field tag type varchar vector-field v type float_vector dim 4 metric euclidean }\n";
		String nested = "probe: create attic if-not-exists with { create %s }\n";
		for (String vendor : List.of("chroma", "duckdb", "elasticsearch", "lancedb", "milvus", "mongodb", "opensearch", "oracledb", "pgvector",
				"qdrant", "redis", "weaviate")) {
			int bound = 0;
			for (String index : List.of("payload-index atticTag on tag kind keyword", "vector-index atticIdx on v family hnsw")) {
				String probe = probe(vendor, "create collection shelf" + shape + "create collection attic" + shape + String.format(nested, index), ".py");
				assertFalse(probe.toLowerCase().contains("shelf"), vendor + "\n" + probe);
				if (probe.toLowerCase().matches("(?s).*attic\\W.*")) bound++;
			}
			assertTrue(bound > 0 || vendor.equals("chroma"), vendor);
		}
	}

	// the default keyword operator

	@Test
	public void theDefaultKeywordOperatorIsOr() throws Exception {
		for (String vendor : List.of("duckdb", "elasticsearch", "lancedb", "mongodb", "opensearch", "oracledb", "pgvector", "qdrant",
				"redis", "vespa", "weaviate")) {
			for (String query : List.of("probe: search in items top 3 query text \"red fox\" fields [title] %s output [title]\n",
					"probe: hybrid-search in items top 3 fusion rrf { vector { query vector [1.0, 0.0, 0.0, 0.0] using v }"
							+ " keyword { query text \"red fox\" fields [title] %s } } output [title]\n")) {
				for (String suffix : List.of(".py", ".ts", ".java")) {
					String unwritten = probe(vendor, ITEMS + String.format(query, ""), suffix);
					String any = probe(vendor, ITEMS + String.format(query, "operator or"), suffix);
					assertEquals(withoutOr(any), withoutOr(unwritten), vendor);
					String all = probe(vendor, ITEMS + String.format(query, "operator and"), suffix);
					assertNotEquals(all, unwritten, vendor);
				}
			}
		}
	}

	/** Elasticsearch, OpenSearch and MongoDB get no operator when the program writes none; their own default is any term. */
	private static String withoutOr(String text) {
		return text.replaceAll(",\\s*\"?(operator|matchCriteria)\"?(:|,) \"(or|any)\"", "").replaceAll("\\s+", "").replaceAll(",(?=[}\\])])", "");
	}

	@Test
	public void redisAppliesTheOperatorToEveryTermType() throws Exception {
		for (String type : List.of("fuzzy", "prefix")) {
			String query = "probe: search in items top 3 query text \"red fox\" text-query " + type + " fields [title] %s output [title]\n";
			assertTrue(probe("redis", ITEMS + String.format(query, ""), ".py").contains("{{any-" + type), type);
			assertTrue(probe("redis", ITEMS + String.format(query, "operator and"), ".py").contains("{{" + type), type);
		}
	}

	// the index that serves a search

	@Test
	public void theEffortReachesAnIndexCreatedByALaterStatement() throws Exception {
		String search = VECTOR + "params { candidates 77 } output [title]\n";
		for (String vendor : List.of("duckdb", "milvus", "oracledb", "pgvector")) {
			String text = probe(vendor, ITEMS + LATE_INDEX + search, ".py");
			assertTrue(text.contains("77"), vendor + "\n" + text);
			assertFalse(text.contains("candidates"), vendor + "\n" + text);
		}
	}

	@Test
	public void milvusReplacesTheAutomaticIndexOfTheField() throws Exception {
		String created = probe("milvus", ITEMS + LATE_INDEX.replace("x:", "probe:"), ".py");
		int release = created.indexOf("release_collection(");
		int drop = created.indexOf("drop_index(collection_name=\"items\", index_name=\"v\")");
		int create = created.indexOf("client.create_index(");
		assertTrue(release > 0 && release < drop && drop < create && create < created.indexOf("load_collection("), created);
	}

	// pgvector

	@Test
	public void pgvectorIteratesInEveryApproximateSearch() throws Exception {
		String indexed = ITEMS + LATE_INDEX;
		String iterates = "\"hnsw.iterative_scan\": \"strict_order\"";
		String planned = "\"plan_cache_mode\": \"force_custom_plan\"";
		String plain = probe("pgvector", indexed + VECTOR + "output [title]\n", ".py");
		assertTrue(plain.contains(iterates) && plain.contains(planned), plain);
		String exact = probe("pgvector", indexed + VECTOR + "exact output [title]\n", ".py");
		assertTrue(exact.contains(planned) && !exact.contains("iterative_scan"), exact);
	}

	@Test
	public void pgvectorDropsTheAliasesOfTheCollection() throws Exception {
		String probe = probe("pgvector", ITEMS + "probe: drop items\n", ".py");
		int views = probe.indexOf("DROP VIEW");
		assertTrue(views > 0 && views < probe.indexOf("DROP TABLE"), probe);
		assertTrue(probe.contains("vecDSL alias"), probe);
	}

	// dimension limits

	@Test
	public void aDimensionLimitIsKeptByTheColumnType() throws Exception {
		String field = "create collection limited { primary id field id type int vector-field v type float_vector dim 4 metric euclidean"
				+ " field-limit wide vector_dim = %d }\n";
		for (String vendor : List.of("oracledb", "pgvector")) {
			String held = generated(vendor, String.format("probe: " + field, 8), ".py");
			assertFalse(method(held).contains("CHECK"), vendor + "\n" + method(held));
			assertTrue(method(generated(vendor, String.format("probe: " + field, 2), ".py")).contains("unsupported("), vendor);
		}
	}

	// filters and writes

	@Test
	public void lancedbKeepsEveryOperandOfAConnectiveInParentheses() throws Exception {
		String probe = probe("lancedb", ITEMS + "probe: scroll in items output [title] where flag neq true and price eq 1.0\n", ".py");
		assertTrue(probe.contains("((`flag` IS DISTINCT FROM TRUE) AND (`price` = 1))"), probe);
	}

	@Test
	public void lancedbQualifiesTheConditionOfAnUpdateFromRecords() throws Exception {
		String probe = probe("lancedb", "param rows : records\n" + ITEMS + "probe: update items from-param $rows mode merge where price gt 1.0\n", ".py");
		assertTrue(probe.contains("`target`.`price`"), probe);
	}

	@Test
	public void qdrantRefusesABooleanGroupField() throws Exception {
		String probe = probe("qdrant", ITEMS + VECTOR + "group-by flag size 2 output [title]\n", ".py");
		assertTrue(probe.contains("group-by on boolean field flag"), probe);
	}

	@Test
	public void milvusReturnsGroupsAndTheDeletedCount() throws Exception {
		for (String suffix : List.of(".py", ".ts", ".java")) {
			String groups = probe("milvus", ITEMS + VECTOR + "group-by tag size 2 output [title]\n", suffix);
			assertTrue(groups.toLowerCase().contains("grouped("), groups);
			String deleted = probe("milvus", ITEMS + "probe: delete from items all\n", suffix);
			assertTrue(deleted.replace("_", "").toLowerCase().contains("deleteall("), deleted);
		}
	}

	@Test
	public void weaviateKnowsItsIntegerProperties() throws Exception {
		String text = generated("weaviate", "create collection counted { primary id field id type int field n type bigint field s type varchar"
				+ " vector-field v type float_vector dim 4 metric cosine }\nprobe: insert into counted values [ { id: 1, n: 2, s: \"a\", v: [1.0, 0.0, 0.0, 0.0] } ]\n", ".py");
		assertTrue(text.contains("\"integers\""), text);
	}

	private String probe(String vendor, String statements, String suffix) throws Exception {
		return method(generated(vendor, statements, suffix));
	}

	/** The method of the statement labelled probe, up to the next blank line outside it. */
	private static String method(String text) {
		int start = text.indexOf(" probe(");
		assertTrue(start > 0, text);
		int end = text.length();
		for (String next : List.of("\n\n\n", "\n    def ", "\n    async ", "\n  async ", "\n    public ", "\n}\n")) {
			int at = text.indexOf(next, start);
			if (at > 0) end = Math.min(end, at);
		}
		return text.substring(start, end);
	}

	private String generated(String vendor, String statements, String suffix) throws Exception {
		Script script = parseHelper.parse("script t\ntargets [ " + vendor + " ]\n" + statements);
		validation.assertNoErrors(script);
		InMemoryFileSystemAccess fsa = new InMemoryFileSystemAccess();
		fsa.setOutputConfigurations(outputConfigurations.getOutputConfigurations().stream()
				.collect(Collectors.toMap(OutputConfiguration::getName, configuration -> configuration)));
		GeneratorContext context = new GeneratorContext();
		context.setCancelIndicator(() -> false);
		generator.generate(script.eResource(), fsa, context);
		return fsa.getTextFiles().entrySet().stream()
				.filter(entry -> entry.getKey().contains(vendor) && entry.getKey().endsWith(suffix) && !entry.getKey().toLowerCase().contains("runtime"))
				.map(entry -> entry.getValue().toString()).collect(Collectors.joining("\n"));
	}
}
