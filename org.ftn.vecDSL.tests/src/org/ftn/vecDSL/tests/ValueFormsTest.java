package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.List;
import java.util.stream.Stream;

import org.eclipse.xtext.resource.XtextResource;
import org.eclipse.xtext.testing.InjectWith;
import org.eclipse.xtext.testing.extensions.InjectionExtension;
import org.eclipse.xtext.testing.util.ParseHelper;
import org.eclipse.xtext.util.CancelIndicator;
import org.ftn.vecDSL.editor.StatementCode;
import org.ftn.vecDSL.vecDSL.Script;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.TestFactory;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;

/**
 * The values of a construct that one form of it needs code of its own for: CSV files, the conditions, bounds, exact, sparse
 * and re-metered forms of a hybrid search's vector legs, an import in a transaction, the types of a text query, an analyzer
 * filter, the rebuild of a vector index, the shards of a cluster. Each case is generated in the three hosts without a refusal,
 * and the Python module holds the fragments that carry the value.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class ValueFormsTest {

	private static final String VECTOR = "query vector [0.1, 0.2, 0.3, 0.4] using embedding";
	private static final String CSV = "run: bulk-import into books from \"file://books.csv\" format csv";
	private static final String IMPORT_STEP = "run: transaction { bulk-import into books from \"file://books.jsonl\" }";

	@Inject
	private ParseHelper<Script> parseHelper;

	record Case(String id, String targets, String program, List<String> fragments) {
	}

	static Case value(String id, String targets, String program, String... fragments) {
		return new Case(id, targets, program, List.of(fragments));
	}

	static String books(String metric, String fields, String members) {
		return "createBooks: create collection books {\n\tprimary id\n\tfield id type int\n"
				+ "\tfield title type varchar max-length 256 full-text\n\tfield genre type varchar max-length 64\n"
				+ "\tfield price type float\n\tfield tags type array element-type varchar\n" + fields
				+ "\tvector-field embedding type float_vector dim 4 " + metric + " { vector-index embeddingIndex family hnsw }\n" + members + "}\n";
	}

	private static final String BOOKS = books("metric cosine", "", "");
	private static final String SPARSE = books("metric cosine", "\tvector-field words type sparse_float_vector\n", "");

	static String hybrid(String leg, String more) {
		return "run: hybrid-search in books top 3 fusion rrf { vector { " + leg + " } keyword { query text \"graph\" fields [title] } } output [genre]" + more;
	}

	static String text(String type) {
		return BOOKS + "run: search in books top 3 query text \"graph data\" text-query " + type + " fields [title] output [genre]";
	}

	static final List<Case> CASES = List.of(
			value("csv", "pgvector", BOOKS + CSV, "location=\"file://books.csv\"", "\"title\": \"text\"", "\"price\": \"number\"", "\"embedding\": \"json\""),
			value("csv", "oracledb", BOOKS + CSV, "location=\"file://books.csv\"", "\"title\": \"text\"", "\"price\": \"number\"", "\"embedding\": \"json\""),
			value("csv", "redis", BOOKS + CSV, "location=\"file://books.csv\"", "\"title\": \"text\"", "\"price\": \"number\"", "\"embedding\": \"json\""),
			value("csv", "vespa", BOOKS + CSV, "location=\"file://books.csv\"", "\"title\": \"text\"", "\"price\": \"number\"", "\"embedding\": \"json\""),
			value("csv", "elasticsearch", BOOKS + CSV, "location=\"file://books.csv\"", "\"title\": \"text\"", "\"price\": \"number\"", "\"embedding\": \"json\""),
			value("csv", "opensearch", BOOKS + CSV, "location=\"file://books.csv\"", "\"title\": \"text\"", "\"price\": \"number\"", "\"embedding\": \"json\""),
			value("csv", "mongodb", BOOKS + CSV, "location=\"file://books.csv\"", "\"title\": \"text\"", "\"price\": \"number\"", "\"embedding\": \"json\""),
			value("leg and search filters", "pgvector", BOOKS + hybrid(VECTOR + " where price lt 40", " where genre eq \"a\""), "(t.\\\"genre\\\" = $1::text) AND (t.\\\"price\\\" < $2::real)"),
			value("leg and search filters", "oracledb", BOOKS + hybrid(VECTOR + " where price lt 40", " where genre eq \"a\""), "(t.\\\"genre\\\" = :2) AND (t.\\\"price\\\" < :3)"),
			value("leg and search filters", "redis", BOOKS + hybrid(VECTOR + " where price lt 40", " where genre eq \"a\""), "\"@genre:{$p2} (@price:[-inf ($p3])\""),
			value("leg and search filters", "vespa", BOOKS + hybrid(VECTOR + " where price lt 40", " where genre eq \"a\""), "nearestNeighbor(embedding, vecdsl_q)) and genre contains @p0 and price < @p1"),
			value("leg bounds", "pgvector", BOOKS + hybrid(VECTOR + " bounds min 0.1 max 0.9", ""), "LIMIT 3) c WHERE (c.score >= $2::double precision) AND (c.score <= $3::double precision)"),
			value("leg bounds", "oracledb", BOOKS + hybrid(VECTOR + " bounds min 0.1 max 0.9", ""), "FETCH APPROX FIRST 3 ROWS ONLY) c WHERE (c.score >= :3) AND (c.score <= :4)"),
			value("leg bounds", "redis", BOOKS + hybrid(VECTOR + " bounds min 0.1 max 0.9", ""), "\"low\": 0.1", "\"high\": 0.9"),
			value("leg bounds", "vespa", BOOKS + hybrid(VECTOR + " bounds min 0.1 max 0.9", ""), "\"low\": 0.1", "\"high\": 0.9"),
			value("leg bounds", "elasticsearch", BOOKS + hybrid(VECTOR + " bounds min 0.1 max 0.9", ""), "\"bounds\": {\"min\": 0.1, \"max\": 0.9}"),
			value("leg bounds", "opensearch", BOOKS + hybrid(VECTOR + " bounds min 0.1 max 0.9", ""), "\"bounds\": {\"min\": 0.1, \"max\": 0.9}"),
			value("leg bounds", "mongodb", BOOKS + hybrid(VECTOR + " bounds min 0.1 max 0.9", ""), "{\"$match\": {\"score\": {\"$gte\": 0.1, \"$lte\": 0.9}}}"),
			value("exact leg", "elasticsearch", BOOKS + hybrid(VECTOR + " exact", ""), "\"source\": \"(cosineSimilarity(params.query_vector, params.field) + 1.0) / 2.0\""),
			value("exact leg", "opensearch", BOOKS + hybrid(VECTOR + " exact", ""), "\"source\": \"knn_score\"", "\"space_type\": \"cosinesimil\""),
			value("exact leg", "mongodb", BOOKS + hybrid(VECTOR + " exact", ""), "\"exact\": True"),
			value("exhaustive leg", "elasticsearch", BOOKS + hybrid(VECTOR + " params { exhaustive }", ""), "\"source\": \"(cosineSimilarity(params.query_vector, params.field) + 1.0) / 2.0\""),
			value("exhaustive leg", "opensearch", BOOKS + hybrid(VECTOR + " params { exhaustive }", ""), "\"source\": \"knn_score\"", "\"space_type\": \"cosinesimil\""),
			value("exhaustive leg", "mongodb", BOOKS + hybrid(VECTOR + " params { exhaustive }", ""), "\"exact\": True"),
			value("leg metric", "elasticsearch", books("", "", "") + hybrid(VECTOR + " metric euclidean", ""), "l2norm(params.query_vector, params.field)"),
			value("leg metric", "opensearch", books("", "", "") + hybrid(VECTOR + " metric euclidean", ""), "\"space_type\": \"l2\""),
			value("leg metric", "mongodb", books("", "", "") + hybrid(VECTOR + " metric euclidean", ""), "{\"$similarityEuclidean\": [\"$embedding\", {\"$literal\": [0.1, 0.2, 0.3, 0.4]}]}"),
			value("sparse leg", "elasticsearch", SPARSE + hybrid("query sparse_vector sparse { 1: 0.5 } using words", ""), "{\"sparse_vector\": {\"field\": \"words\", \"query_vector\": {\"1\": 0.5}}}"),
			value("sparse leg", "opensearch", SPARSE + hybrid("query sparse_vector sparse { 1: 0.5 } using words", ""), "{\"neural_sparse\": {\"words\": {\"query_tokens\": {\"1\": 0.5}}}}"),
			value("import step", "pgvector", BOOKS + IMPORT_STEP, "rt.transaction(", "rt.read_records(self.client, location=\"file://books.jsonl\")"),
			value("import step", "oracledb", BOOKS + IMPORT_STEP, "rt.transaction(", "rt.read_records(self.client, location=\"file://books.jsonl\")"),
			value("import step", "redis", BOOKS + IMPORT_STEP, "rt.transaction(", "\"records\": rt.read_records(self.client, location=\"file://books.jsonl\")"),
			value("text-query prefix", "pgvector", text("prefix"), "CASE WHEN true THEN ':*' ELSE '' END, ' | ' ORDER BY n"),
			value("text-query phrase_prefix", "pgvector", text("phrase_prefix"), "CASE WHEN n = last THEN ':*' ELSE '' END, ' <-> ' ORDER BY n"),
			value("text-query term", "pgvector", text("term"), "unnest(tsvector_to_array(to_tsvector('pg_catalog.simple'::regconfig, $1::text)))"),
			value("text-query query_string", "pgvector", text("query_string"), "@@ websearch_to_tsquery('pg_catalog.simple'::regconfig, $1::text)"),
			value("text-query fuzzy", "oracledb", text("fuzzy"), "rt.text_query(self.client, text=\"graph data\", mode=\"any\", fuzzy=True)"),
			value("ascii_folding", "pgvector", "run: create analyzer folded tokenizer standard language \"en\" { filter fold type ascii_folding }", "CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA public", "ALTER MAPPING FOR hword, hword_part, word WITH public.unaccent, pg_catalog.english_stem"),
			value("rebuild of a vector index", "oracledb", BOOKS + "run: rebuild-index embeddingIndex", "DROP INDEX \\\"books_embeddingIndex\\\"", "CREATE VECTOR INDEX \\\"books_embeddingIndex\\\" ON \\\"books\\\""),
			value("shards of a cluster", "milvus", "createMain: create cluster main {\n\tcollection books {\n\t\tprimary id\n\t\tfield id type int\n\t\tvector-field embedding type float_vector dim 4 metric cosine { vector-index embeddingIndex family hnsw }\n\t}\n\tsharding shards 2\n}", "num_shards=2"),
			value("text-query of a keyword leg", "milvus", books("metric cosine", "\tvector-field words type sparse_float_vector\n", "\tfunction textWords type bm25 input [title] output [words]\n") + hybrid(VECTOR, "").replace("text \"graph\"", "text \"graph data\" text-query phrase"), "PHRASE_MATCH(title"),
			value("operator of a keyword leg", "milvus", books("metric cosine", "\tvector-field words type sparse_float_vector\n", "\tfunction textWords type bm25 input [title] output [words]\n") + hybrid(VECTOR, "").replace("fields [title]", "fields [title] operator and"), "TEXT_MATCH(title"));

	private static String program(Case value) {
		return "script forms\ntargets [ " + value.targets() + " ]\nversion \"1.0\"\n\n" + value.program() + "\n";
	}

	@TestFactory
	public Stream<DynamicTest> everyFormIsGeneratedInTheThreeHosts() {
		List<DynamicTest> tests = new ArrayList<>();
		for (Case value : CASES) {
			for (String host : List.of("python", "typescript", "java")) {
				tests.add(DynamicTest.dynamicTest(value.targets() + " " + value.id() + " " + host, () -> {
					XtextResource resource = (XtextResource) parseHelper.parse(program(value)).eResource();
					assertEquals(List.of(), resource.getErrors(), value.program());
					StatementCode.Code code = StatementCode.generate(resource, null, value.targets(), host, CancelIndicator.NullImpl);
					assertEquals(List.of(), code.refusals());
					if (host.equals("python")) {
						String module = String.join("\n", code.files().values());
						for (String fragment : value.fragments()) assertTrue(module.contains(fragment), fragment + " in\n" + module);
					}
				}));
			}
		}
		return tests.stream();
	}
}
