package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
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
 * The kinds of vector fields, text queries, index options and undeclared fields that an engine carries with a structure of its
 * own. An accepted case is generated in the three hosts without a refusal, and the Python module holds the fragments that carry
 * the value; a refused case names its reason and the way out in every host.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class FieldAndQueryKindsTest {

	@Inject
	private ParseHelper<Script> parseHelper;

	/** fragments of the Python module of an accepted case, or of the refusal of a refused one. */
	record Case(String id, String target, String program, boolean accepted, List<String> fragments) {
	}

	static Case accepted(String id, String target, String program, String... fragments) {
		return new Case(id, target, program, true, List.of(fragments));
	}

	static Case refused(String id, String target, String program, String... fragments) {
		return new Case(id, target, program, false, List.of(fragments));
	}

	static String signals(String field) {
		return "create collection signals {\n\tprimary id\n\tfield id type int\n\tfield grp type varchar\n\t" + field + "\n}\n";
	}

	private static final String SPARSE = signals("vector-field words type sparse_float_vector");
	private static final String BINARY = signals("vector-field flags type binary_vector dim 16 metric hamming { vector-index flagsIndex family hnsw }");
	private static final String MULTI = signals("vector-field parts type float_vector dim 2 metric cosine multivector comparator max_sim");
	private static final String UNIT = signals("vector-field unit type float_vector dim 2 metric cosine normalized");
	private static final String BY_WORDS = "run: vector-search in signals top 3 query sparse_vector sparse { 0: 1.0, 7: 0.5 } using words";

	static final List<Case> VECTORS = List.of(
			accepted("sparse field", "vespa", SPARSE + "run: insert into signals values [{ id: 1, words: sparse { 7: 0.5, 0: 1.0 } }]",
					"field words type tensor<float>(t{})", "field vecdsl_dims_words type array<long>", "sum(query(vecdsl_q) * attribute(words))",
					"\"words\": {\"indices\": [7, 0], \"values\": [0.5, 1]}", "forms={\"words\": [\"sparse\", 0]}", "\"vecdsl_dims_words\": [\"words\", \"dims\"]"),
			accepted("sparse search", "vespa", SPARSE + BY_WORDS + " output [id]", "where vecdsl_dims_words in ({vecdsl_shared})", "form=[\"sparse\", 0]", "feature=\"vecdsl_similarity\""),
			accepted("sparse search by id", "vespa", SPARSE + "run: vector-search in signals top 3 query id 1 using words output [id]", "\"positive_ids\": [1]", "form=[\"sparse\", 0]"),
			accepted("sparse leg", "vespa", SPARSE.replace("grp type varchar", "grp type varchar full-text") + "run: hybrid-search in signals top 3 fusion rrf { vector { query sparse_vector sparse { 0: 1.0 } using words } keyword { query text \"a\" } } output [id]",
					"where vecdsl_dims_words in ({vecdsl_shared})", "\"feature\": \"vecdsl_similarity\""),
			accepted("binary field", "vespa", BINARY + "run: vector-search in signals top 3 query vector [1,0,1,1,0,0,1,0,0,0,0,0,0,0,0,1] using flags output [id]",
					"field flags type tensor<int8>(x[2])", "indexing: attribute | index | summary", "nearestNeighbor(flags, vecdsl_q)", "form=[\"binary\", 16]", "metric=\"hamming\""),
			accepted("multi-vector field", "vespa", MULTI + "run: vector-search in signals top 3 query multi_vector [[1.0, 0.0], [0.0, 1.0]] using parts output [id]",
					"field parts type tensor<float>(p{},x[2])", "query(vecdsl_q) tensor<float>(q{},x[2])", ", max, p), q)", "where vecdsl_rows_parts > 0", "form=[\"multi\", 2]"),
			accepted("one vector on a multi-vector field", "vespa", MULTI + "run: vector-search in signals top 3 query vector [1.0, 0.0] using parts output [id]", "form=[\"multi\", 2]"),
			accepted("score of unit vectors", "vespa", UNIT + "run: vector-search in signals top 3 query vector [1.0, 0.0] using unit bounds min 0.25 output [id]",
					"expression: 1.0 - distance(field,unit)", "distanceThreshold: 0.75", "feature=\"vecdsl_similarity\""),
			refused("sparse metric", "vespa", signals("vector-field words type sparse_float_vector metric cosine"), "the cosine metric on sparse field words", "Write metric dot"),
			refused("binary dimension", "vespa", signals("vector-field flags type binary_vector dim 12 metric hamming"), "must be a multiple of 8"),
			refused("graph over multi-vectors", "vespa", signals("vector-field parts type float_vector dim 2 metric cosine multivector comparator max_sim { vector-index partsIndex family hnsw }"),
					"hnsw index on multi-vector field parts", "Write family flat"),
			refused("mmr on a sparse field", "vespa", SPARSE + BY_WORDS + " mmr lambda 0.5 output [id]", "the 'mmr' clause on words", "Omit the clause"),
			refused("recommend on a sparse field", "vespa", SPARSE + "run: recommend in signals top 3 positive [1] using words output [id]", "recommendations on words"),
			refused("dense input on a sparse field", "vespa", SPARSE + "run: vector-search in signals top 3 query vector [1.0] using words output [id]", "vector input on words, which stores sparse vectors"));

	private static String program(Case value) {
		return "script kinds\ntargets [ " + value.target() + " ]\nversion \"1.0\"\n\n" + value.program() + "\n";
	}

	private DynamicTest test(Case value, String host) {
		return DynamicTest.dynamicTest(value.target() + " " + value.id() + " " + host, () -> {
			XtextResource resource = (XtextResource) parseHelper.parse(program(value)).eResource();
			assertEquals(List.of(), resource.getErrors(), value.program());
			StatementCode.Code code = StatementCode.generate(resource, null, value.target(), host, CancelIndicator.NullImpl);
			String text = value.accepted() ? String.join("\n", code.files().values()) : String.valueOf(code.refusals());
			assertEquals(value.accepted(), code.refusals().isEmpty(), text);
			if (!value.accepted() || host.equals("python")) {
				for (String fragment : value.fragments()) assertTrue(text.contains(fragment), fragment + " in\n" + text);
			}
		});
	}

	private Stream<DynamicTest> tests(List<Case> cases) {
		assertFalse(cases.isEmpty());
		List<DynamicTest> tests = new ArrayList<>();
		for (Case value : cases) for (String host : List.of("python", "typescript", "java")) tests.add(test(value, host));
		return tests.stream();
	}

	private static final String DYNAMIC = signals("field meta type json\n\tvector-field unit type float_vector dim 2 metric cosine").replace("signals {", "signals dynamic {");

	static final List<Case> UNDECLARED = List.of(
			accepted("dynamic collection", "pgvector", "param rows : records\n" + DYNAMIC + "run: insert into signals from-param $rows", "\\\"vecdsl_undeclared\\\" jsonb",
					"nullif((e.doc - ARRAY['id', 'grp', 'meta', 'unit', 'vecdsl_undeclared']::text[]), '{}'::jsonb)"),
			accepted("undeclared fields in a result", "pgvector", DYNAMIC + "run: scroll in signals limit 3 output *", "(coalesce(t.\\\"vecdsl_undeclared\\\", '{}'::jsonb) || json_build_object('id'"),
			accepted("number on a path", "pgvector", DYNAMIC + "run: count in signals where path \"size.w\" gte 5",
					"(CASE WHEN jsonb_typeof((t.\\\"vecdsl_undeclared\\\" #> '{size,w}')) = 'number' THEN (t.\\\"vecdsl_undeclared\\\" #>> '{size,w}')::numeric END) >= $1::numeric"),
			accepted("text parameter on a path", "pgvector", "param word : text\n" + DYNAMIC + "run: count in signals where path \"lang\" eq $word", "= 'string' THEN", "= $1::text"),
			accepted("path of a declared field", "pgvector", DYNAMIC + "run: count in signals where path \"grp\" eq \"a\"", "WHERE t.\\\"grp\\\" = $1::text"),
			accepted("path below a json field", "pgvector", DYNAMIC + "run: count in signals where path \"meta.k\" exists", "(t.\\\"meta\\\" #>> '{k}') IS NOT NULL"),
			accepted("sort by a path", "pgvector", DYNAMIC + "run: scroll in signals limit 3 sort { sort-by path \"pages\" desc } output [grp]",
					"nullif(t.\\\"vecdsl_undeclared\\\" #> '{pages}', 'null'::jsonb) DESC NULLS LAST"),
			accepted("dynamic by alter", "pgvector", signals("vector-field unit type float_vector dim 2") + "alter signals { set dynamic = true }\nrun: count in signals where path \"a\" eq true",
					"ADD COLUMN IF NOT EXISTS \\\"vecdsl_undeclared\\\" jsonb", "= 'boolean' THEN"),
			refused("path without dynamic", "pgvector", signals("vector-field unit type float_vector dim 2") + "run: count in signals where path \"a\" eq 1", "declares no field a and is not dynamic", "declare the collection dynamic"),
			refused("length of a path", "pgvector", DYNAMIC + "run: count in signals where path \"a\" length gt 1", "has no declared type to read it by", "Declare the field"),
			refused("values of two kinds", "pgvector", DYNAMIC + "run: count in signals where path \"a\" in [1, \"b\"]", "values of several kinds", "write one list per kind"),
			refused("not dynamic again", "pgvector", DYNAMIC + "alter signals { set dynamic = false }", "would delete them", "Leave the property"));

	@TestFactory
	public Stream<DynamicTest> undeclaredFields() {
		return tests(UNDECLARED);
	}

	private static final String TEXTS_OF = signals("field body type varchar full-text\n\tfield pages type int\n\tvector-field unit type float_vector dim 2 metric cosine");

	static final List<Case> EMPTY = List.of(
			accepted("empty text", "redis", TEXTS_OF + "run: count in signals where grp is_empty", "\"INDEXEMPTY\",", "@grp:{\\\"\\\"}"),
			accepted("empty full-text field", "redis", TEXTS_OF + "run: count in signals where not body is_empty", "\"INDEXEMPTY\",", "-@vecdsl_exact_body:{\\\"\\\"}"),
			refused("empty number", "redis", TEXTS_OF + "run: count in signals where pages is_empty", "is_empty on pages, which is not a text field", "use is_null"));

	@TestFactory
	public Stream<DynamicTest> emptyValues() {
		return tests(EMPTY);
	}

	private static String sparseIndex(String dim, String index) {
		return signals("vector-field words type sparse_float_vector" + dim + " metric dot { vector-index wordsIndex " + index + " }") + BY_WORDS + " output [id]";
	}

	static final List<Case> SPARSE_INDEXES = List.of(
			accepted("hnsw over sparse vectors", "oracledb", sparseIndex(" dim 100", "family hnsw max-degree 16"), "VECTOR(100, FLOAT32, SPARSE)", "ORGANIZATION INMEMORY NEIGHBOR GRAPH DISTANCE DOT", "FETCH APPROX"),
			refused("ivf over sparse vectors", "oracledb", sparseIndex(" dim 100", "family ivf"), "an ivf index on sparse field words", "Write family hnsw"),
			refused("sparse index without dim", "oracledb", sparseIndex("", "family hnsw"), "without dim", "Declare the dim"),
			refused("quantized sparse index", "oracledb", sparseIndex(" dim 100", "family hnsw { quantization type scalar }"), "quantization of an index on sparse field words", "Omit the quantization"));

	@TestFactory
	public Stream<DynamicTest> sparseIndexes() {
		return tests(SPARSE_INDEXES);
	}

	private static final String LISTS = signals("field tags type array element-type varchar\n\tvector-field parts type float_vector dim 2 metric cosine multivector comparator max_sim\n\tpayload-index tagWords on tags kind full_text");

	static final List<Case> LISTS_OF_VALUES = List.of(
			accepted("full-text index over an array of texts", "lancedb", LISTS + "run: search in signals top 3 query text \"graph\" fields [tags] output [id]", "\"tagWords\"", "\"fts\""),
			accepted("one vector on a multi-vector field", "lancedb", LISTS + "run: vector-search in signals top 3 query vector [1.0, 0.0] using parts output [id]", "[[1, 0]]"),
			refused("phrase over an array", "lancedb", LISTS + "run: search in signals top 3 query text \"graph data\" text-query phrase fields [tags] output [id]", "a phrase would match across two items", "Write text-query match"),
			refused("full-text index over numbers", "lancedb", LISTS.replace("element-type varchar", "element-type int"), "a full_text index on array field tags"));

	@TestFactory
	public Stream<DynamicTest> listsOfValues() {
		return tests(LISTS_OF_VALUES);
	}

	private static final String INDEXED = signals("field body type varchar full-text\n\tpayload-index byBody on body kind full_text lowercase prefix-match");

	static final List<Case> INDEXES = List.of(
			accepted("prefixes of a full-text index", "elasticsearch", INDEXED + "run: count in signals", "\"index_prefixes\": {}", "Ignored on Elasticsearch: lowercase on PayloadIndex, which every analyzer of a text field applies"),
			accepted("prefixes of a keyword index", "elasticsearch", signals("payload-index byGrp on grp kind keyword prefix-match"), "Ignored on Elasticsearch: prefixMatch on PayloadIndex"),
			refused("lowercase keyword index", "elasticsearch", signals("payload-index byGrp on grp kind keyword lowercase"), "make eq, in and every other comparison of the field ignore letter case", "Write the values in one case"),
			refused("prefixes of an existing field", "elasticsearch", signals("field body type varchar full-text") + "create payload-index byBody on body kind full_text prefix-match", "takes index_prefixes only when it maps the field", "Declare the index inside the collection"),
			accepted("prefixes of a full-text index", "opensearch", INDEXED + "run: count in signals", "\"index_prefixes\": {}", "Ignored on OpenSearch: lowercase on PayloadIndex, which every analyzer of a text field applies"),
			accepted("prefixes of a keyword index", "opensearch", signals("payload-index byGrp on grp kind keyword prefix-match"), "Ignored on OpenSearch: prefixMatch on PayloadIndex"),
			refused("lowercase keyword index", "opensearch", signals("payload-index byGrp on grp kind keyword lowercase"), "make eq, in and every other comparison of the field ignore letter case", "Write the values in one case"),
			refused("prefixes of an existing field", "opensearch", signals("field body type varchar full-text") + "create payload-index byBody on body kind full_text prefix-match", "takes index_prefixes only when it maps the field", "Declare the index inside the collection"));

	@TestFactory
	public Stream<DynamicTest> indexOptions() {
		return tests(INDEXES);
	}

	private static final String NOTES = signals("field body type varchar full-text\n\tvector-field unit type float_vector dim 2 metric cosine");

	private static String notes(String query) {
		return NOTES + "run: search in signals top 3 query text " + query + " output [id]";
	}

	static final List<Case> TEXTS = List.of(
			accepted("prefix", "vespa", notes("\"vec sto\" text-query prefix fields [body] operator and"), "where {vecdsl_terms q vecdsl_exact_body} order by id asc",
					"terms={\"q\": {\"text\": \"vec sto\", \"mode\": \"prefix\", \"any\": False}}", "constant=True", "\"profile\": \"unranked\""),
			accepted("phrase_prefix", "vespa", notes("\"vector sto\" text-query phrase_prefix"), "\"mode\": \"phrase_prefix\""),
			accepted("term", "vespa", notes("\"vector\" text-query term with-total"), "\"mode\": \"term\", \"any\": True"),
			accepted("wildcard", "vespa", notes("\"v*r\" text-query wildcard"), "\"mode\": \"wildcard\""),
			accepted("prefix leg", "vespa", NOTES + "run: hybrid-search in signals top 3 fusion rrf { vector { query vector [1.0, 0.0] using unit } keyword { query text \"vec\" text-query prefix fields [body] } } output [id]",
					"where {vecdsl_terms leg1 vecdsl_exact_body} order by id asc", "\"terms\": {\"leg1\": "),
			accepted("like anywhere", "vespa", NOTES + "run: count in signals where grp like \"%a.b_\"", "grp matches @p0", "(?s)^.*a\\\\.b.$"),
			accepted("prefix", "oracledb", notes("\"vec sto\" text-query prefix fields [body] operator and"), "rt.text_query(", "mode=\"all\", prefix=True"),
			accepted("prefix of any word", "oracledb", notes("\"vec sto\" text-query prefix"), "mode=\"any\", prefix=True"),
			accepted("term", "oracledb", notes("\"vector\" text-query term"), "mode=\"any\")"),
			accepted("wildcard", "oracledb", notes("\"v*r\" text-query wildcard highlight [body]"), "mode=\"wildcard\")", "CTX_DOC.SNIPPET"),
			refused("phrase_prefix", "oracledb", notes("\"vector sto\" text-query phrase_prefix"), "a wildcard inside a phrase", "Write text-query phrase"),
			refused("fuzzy term", "oracledb", notes("\"vector\" text-query term fuzziness \"AUTO\""), "fuzziness with text-query term", "omit the fuzziness"),
			refused("boost of a prefix", "vespa", notes("\"vec\" text-query prefix fields [body boost 2.0]"), "a field boost with text-query prefix", "Omit the boost"),
			refused("highlight of a prefix", "vespa", notes("\"vec\" text-query prefix highlight [body]"), "the 'highlight' clause with text-query prefix", "use text-query match"),
			refused("slop of a prefix", "vespa", notes("\"vec\" text-query prefix slop 2"), "slop with text-query prefix", "omit the slop"));

	@TestFactory
	public Stream<DynamicTest> textQueries() {
		return tests(TEXTS);
	}

	@TestFactory
	public Stream<DynamicTest> vectorKinds() {
		return tests(VECTORS);
	}
}
