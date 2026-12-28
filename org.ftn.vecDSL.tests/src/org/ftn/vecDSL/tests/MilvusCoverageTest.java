package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

import java.io.IOException;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.stream.Collectors;
import java.util.stream.Stream;

import org.eclipse.emf.ecore.EClass;
import org.eclipse.emf.ecore.EObject;
import org.eclipse.emf.ecore.EStructuralFeature;
import org.eclipse.xtext.generator.GeneratorContext;
import org.eclipse.xtext.generator.GeneratorDelegate;
import org.eclipse.xtext.generator.IOutputConfigurationProvider;
import org.eclipse.xtext.generator.InMemoryFileSystemAccess;
import org.eclipse.xtext.generator.OutputConfiguration;
import org.eclipse.xtext.testing.InjectWith;
import org.eclipse.xtext.testing.extensions.InjectionExtension;
import org.eclipse.xtext.testing.util.ParseHelper;
import org.eclipse.xtext.testing.validation.ValidationTestHelper;
import org.ftn.vecDSL.generator.code.Code;
import org.ftn.vecDSL.generator.code.Program;
import org.ftn.vecDSL.generator.milvus.MilvusGenerator;
import org.ftn.vecDSL.generator.milvus.MilvusJava;
import org.ftn.vecDSL.generator.milvus.MilvusStatements;
import org.ftn.vecDSL.vecDSL.Alter;
import org.ftn.vecDSL.vecDSL.AlterOperation;
import org.ftn.vecDSL.vecDSL.Concept;
import org.ftn.vecDSL.vecDSL.Create;
import org.ftn.vecDSL.vecDSL.Script;
import org.ftn.vecDSL.vecDSL.VecDSLFactory;
import org.ftn.vecDSL.vecDSL.VecDSLPackage;
import org.ftn.vecDSL.vecDSL.VectorCollection;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestFactory;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;

/**
 * Full coverage of the vecDSL grammar for Milvus (generator/milvus/COVERAGE.md): every native and concealed construct
 * generates in all three host languages, every unsupported construct raises its documented message, and no Method,
 * Concept or AlterOperation class reaches the "not mapped" guard of MilvusStatements.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class MilvusCoverageTest {

	private static final Path SAMPLE = Path.of("samples", "milvus_full.vecDSL");
	private static final String PYTHON = "python/milvus_coverage.py";
	private static final String TYPESCRIPT = "typescript/src/milvusCoverage.ts";
	private static final String JAVA = "java/src/main/java/vecdsl/milvuscoverage/MilvusCoverage.java";
	private static final String CASES = "python/coverage_cases.py";

	/** Concepts whose bare instance legitimately emits no call: the endpoint and the containers of other concepts, and
	 *  authentication of type none without roles (MAPPING.md note 17). */
	private static final Set<String> EMPTY_BY_DESIGN = Set.of("Connection", "VectorDatabase", "Cluster", "AuthConfig");

	private static final String BASE = String.join("\n",
			"script coverageCases",
			"targets [ milvus ]",
			"param queryVector : vector = [0.9, 0.1, 0.0, 0.1]",
			"connectLocal: create connection local uri \"http://localhost:19530\"",
			"createItems: create collection items {",
			"    primary id",
			"    analyzer english tokenizer standard",
			"    field id type int",
			"    field title type varchar max-length 128 analyzer english",
			"    field price type float",
			"    field tags type array element-type varchar field-limit tagLimit array_len = 8",
			"    vector-field embedding type float_vector dim 4 metric cosine {",
			"        vector-index embeddingIndex family hnsw max-degree 16 build-candidates 200",
			"    }",
			"    vector-field titleSparse type sparse_float_vector",
			"    payload-index priceIndex on price kind float",
			"    function titleBm25 type bm25 input [title] output [titleSparse]",
			"}",
			"createOrders: create collection orders {",
			"    primary id",
			"    field id type int",
			"    field region type varchar max-length 32 partition-key",
			"    vector-field orderVector type float_vector dim 2 metric cosine",
			"    tenant north",
			"}",
			"");

	@Inject
	private ParseHelper<Script> parseHelper;

	@Inject
	private ValidationTestHelper validation;

	@Inject
	private GeneratorDelegate generator;

	@Inject
	private IOutputConfigurationProvider outputConfigurations;

	@Test
	public void generatesTheFullSampleInEveryLanguage() throws Exception {
		Map<String, String> files = generate(Files.readString(SAMPLE, StandardCharsets.UTF_8));
		write(files, Path.of("generated", "milvus-full"));
		String python = files.get(PYTHON);
		String typescript = files.get(TYPESCRIPT);
		String java = files.get(JAVA);

		assertFalse(python.contains("rt.unsupported("), python);
		assertFalse(typescript.contains("rt.unsupported("), typescript);
		assertFalse(java.contains("throw unsupported("), java);
		for (String fragment : List.of(
				"return rt.check_analyzer(self.client, analyzer_params={\"tokenizer\": \"standard\"})",
				"return rt.bulk_import(self.client, collection_name=\"books\", files=[[\"vecdsl/books.jsonl\"]], wait=True)",
				"rt.drop_field(self.client, collection_name=\"books\", field_name=\"meta\")",
				"data_type=DataType.FLOAT_VECTOR,",
				"properties={\"dynamicfield.enabled\": \"true\"},",
				"properties={\"consistency_level\": \"Strong\"},",
				"return rt.list_objects(self.client, kind=\"tenants\", only=[\"north\", \"beta\", \"gamma\"], scope=\"notes\")",
				"return rt.delete_matching(self.client, collection_name=\"notes\", primary_key=\"id\", partition_name=\"north\")",
				"return rt.list_objects(self.client, kind=\"snapshots\", scope=\"books\")",
				"return rt.clone_collection(self.client, collection_name=\"books\", target_name=\"booksCopy\")",
				"rt.drop_snapshot(self.client, snapshot_name=\"nightly\", collection_name=\"books\")",
				"return rt.delete_matching(self.client, collection_name=\"notes\", primary_key=\"id\", partition_name=\"team-a\")")) {
			assertTrue(python.contains(fragment), fragment);
		}
		for (String fragment : List.of(
				"return await rt.bulkImport(this.client, { collection_name: \"books\", files: [[\"vecdsl/books.jsonl\"]], wait: true });",
				"await rt.dropField(this.client, { collection_name: \"books\", field_name: \"meta\" });",
				"return await rt.sampleRows(this.client, { collection_name: \"books\", primary_key: \"id\", size: 2, first: true, output_fields: [\"title\"] });",
				"return await rt.deleteMatching(this.client, { collection_name: \"notes\", primary_key: \"id\", partition_name: \"north\" });",
				"await rt.createSnapshot(this.client, { collection_name: \"books\", snapshot_name: \"nightly\", description: \"before cleanup\" });",
				"return await rt.cloneCollection(this.client, { collection_name: \"books\", target_name: \"booksCopy\" });",
				"properties: { \"dynamicfield.enabled\": \"true\" }")) {
			assertTrue(typescript.contains(fragment), fragment);
		}
		for (String fragment : List.of(
				"return checkAnalyzer(client, args(\"analyzer_params\", args(\"tokenizer\", \"standard\")));",
				"dropField(client, args(\"collection_name\", \"books\", \"field_name\", \"meta\"));",
				"return cloneCollection(client, args(\"collection_name\", \"books\", \"target_name\", \"booksCopy\"));",
				".dimension(2)",
				"public Map<String, Object> serverImport() {")) {
			assertTrue(java.contains(fragment), fragment);
		}
		assertTrue(files.get("docker-compose.yml").contains("import-files:"));
		for (String fragment : List.of(
				"limit=2, output_fields=[\"id\", \"title\"], offset=1, consistency_level=\"Strong\", )",
				"output_fields=[\"id\", \"title\", \"category\"], group_by_field=\"category\", group_size=1, )",
				"rt.get_rows( self.client, collection_name=\"books\", ids=[2], output_fields=[\"title\"], consistency_level=\"Strong\", )",
				"rt.scroll(self.client, collection_name=\"books\", output_fields=[\"title\"], limit=3, offset=2)",
				"filter=\"category == \\\"kitchen\\\"\", consistency_level=\"Strong\", )")) {
			assertTrue(squash(python).contains(fragment), fragment);
		}
		for (String fragment : List.of(
				"limit: 2, output_fields: [\"id\", \"title\"], offset: 1, consistency_level: ConsistencyLevelEnum.Strong, })",
				"group_by_field: \"category\", group_size: 1, })",
				"ids: [2], output_fields: [\"title\"], consistency_level: ConsistencyLevelEnum.Strong, })",
				"rt.scroll(this.client, { collection_name: \"books\", output_fields: [\"title\"], limit: 3, offset: 2 })",
				"filter: \"category == \\\"kitchen\\\"\", consistency_level: ConsistencyLevelEnum.Strong, })")) {
			assertTrue(squash(typescript).contains(fragment), fragment);
		}
		for (String fragment : List.of(
				".limit(2) .outFields(List.of(\"id\", \"title\")) .offset(1) .consistencyLevel(ConsistencyLevel.STRONG) .build());",
				".groupByFieldName(\"category\") .groupSize(1) .build());",
				"\"ids\", List.of(2), \"output_fields\", List.of(\"title\"), \"consistency_level\", ConsistencyLevel.STRONG));",
				"\"output_fields\", List.of(\"title\"), \"limit\", 3, \"offset\", 2)",
				"\"filter\", \"category == \\\"kitchen\\\"\", \"consistency_level\", ConsistencyLevel.STRONG));")) {
			assertTrue(squash(java).contains(fragment), fragment);
		}
	}

	/**
	 * Rows mapped after the full-coverage pass: each clause on its statement class, with the call or arguments the printers emit
	 * in Python, TypeScript and Java (whitespace collapsed). A Java entry that is a message is the reason the Java SDK
	 * cannot send the clause.
	 */
	@TestFactory
	public Stream<DynamicTest> closedRowsPrintTheirCalls() {
		Map<String, List<String>> cases = new TreeMap<>();
		cases.put("probe: get from items ids [1] consistency strong output [title]", List.of(
				"rt.get_rows( self.client, collection_name=\"items\", ids=[1], output_fields=[\"title\"], consistency_level=\"Strong\", )",
				"rt.getRows(this.client, { collection_name: \"items\", ids: [1], output_fields: [\"title\"], consistency_level: ConsistencyLevelEnum.Strong, })",
				"\"ids\", List.of(1), \"output_fields\", List.of(\"title\"), \"consistency_level\", ConsistencyLevel.STRONG));"));
		cases.put("probe: scroll in items limit 3 offset 2 output [title]", List.of(
				"rt.scroll(self.client, collection_name=\"items\", output_fields=[\"title\"], limit=3, offset=2)",
				"rt.scroll(this.client, { collection_name: \"items\", output_fields: [\"title\"], limit: 3, offset: 2 })",
				"args(\"collection_name\", \"items\", \"output_fields\", List.of(\"title\"), \"limit\", 3, \"offset\", 2)"));
		cases.put("probe: scroll in items limit 10 consistency strong output [title]", List.of(
				"output_fields=[\"title\"], limit=10, consistency_level=\"Strong\", )",
				"output_fields: [\"title\"], limit: 10, consistency_level: ConsistencyLevelEnum.Strong, })",
				"throw unsupported(\"milvus\", \"" + MilvusJava.SCROLL_CONSISTENCY + "\");"));
		cases.put("probe: distance-matrix in items using embedding sample 3 consistency strong", List.of(
				"primary_key=\"id\", sample=3, consistency_level=\"Strong\", )",
				"primary_key: \"id\", sample: 3, consistency_level: ConsistencyLevelEnum.Strong, })",
				"\"primary_key\", \"id\", \"sample\", 3, \"consistency_level\", ConsistencyLevel.STRONG));"));
		cases.put("probe: hybrid-search in items top 2 fusion rrf offset 1 group-by title size 2 {\n"
				+ "    vector { query vector $queryVector using embedding }\n"
				+ "    keyword { query text \"vector\" fields [title] }\n"
				+ "} output [title]", List.of(
				"limit=2, output_fields=[\"id\", \"title\"], offset=1, group_by_field=\"title\", group_size=2, )",
				"limit: 2, output_fields: [\"id\", \"title\"], offset: 1, group_by_field: \"title\", group_size: 2, })",
				".limit(2) .outFields(List.of(\"id\", \"title\")) .offset(1) .groupByFieldName(\"title\") .groupSize(2) .build());"));
		return cases.entrySet().stream().map(entry -> DynamicTest.dynamicTest(entry.getKey().lines().findFirst().orElseThrow(), () -> {
			Map<String, String> files = generate(BASE + entry.getKey() + "\n");
			String python = files.get(CASES);
			assertFalse(python.contains("rt.unsupported("), python);
			List<String> printed = List.of(squash(python), squash(files.get("typescript/src/coverageCases.ts")),
					squash(files.get("java/src/main/java/vecdsl/coveragecases/CoverageCases.java")));
			for (int i = 0; i < printed.size(); i++) {
				assertTrue(printed.get(i).contains(entry.getValue().get(i)), entry.getValue().get(i) + "\n" + printed.get(i));
			}
		}));
	}

	private static String squash(String code) {
		return code.replaceAll("\\s+", " ");
	}

	/**
	 * Mmr, sort, aggregate and the boosts Milvus's function score does not express go
	 * through the shared result-shape module (the search fetches the window, the fields the module reads and the diversity
	 * vector, unrounded; rt.shape applies the clauses); a scroll that sorts reads every match; array-append and array-remove
	 * are read, merge, upsert; a storage clause sets mmap.enabled. A single decay function keeps its native function score.
	 */
	@TestFactory
	public Stream<DynamicTest> cv1RowsPrintTheirCalls() {
		Map<String, List<String>> cases = new TreeMap<>();
		cases.put("probe: vector-search in items top 2 query vector $queryVector using embedding mmr lambda 0.5 candidates 4 output [title]", List.of(
				"limit=4, output_fields=[\"id\", \"title\", \"embedding\"], search_params={\"metric_type\": \"COSINE\"}, ) return rt.shape( candidates=rt.hits(results=results, metric=\"COSINE\", primary_key=\"id\", exact=True),",
				"return await rt.shape({ candidates: await rt.hits({ results: results, metric: \"COSINE\", primary_key: \"id\", exact: true }),",
				"\"mmr\", args(\"lambda\", 0.5, \"candidates\", 4, \"vectorField\", \"embedding\", \"metric\", \"cosine\"),"));
		cases.put("probe: scroll in items limit 3 sort { sort-by price desc } output [title, price]", List.of(
				"return rt.shape( candidates=rt.scroll(self.client, collection_name=\"items\", output_fields=[\"title\", \"price\"]), spec={",
				"sort: [{ field: [\"price\"], direction: \"desc\" }]",
				"\"candidates\", scroll(client, args(\"collection_name\", \"items\", \"output_fields\", List.of(\"title\", \"price\"))),"));
		cases.put("probe: recommend in items top 2 positive [1] using embedding boost { boost-fn kind field_value field price weight 0.5 } output [title]", List.of(
				"limit=20, filter=rt.expr(",
				"limit: 20, filter: rt.expr(",
				".limit(20) .filter(expr("));
		cases.put("probe: update items set { tags: [\"x\"] } ids [1] array-append [tags] array-remove [tags]", List.of(
				"values={\"tags\": [\"x\"]}, append=[\"tags\"], pull=[\"tags\"], lengths={",
				"values: { tags: [\"x\"] }, append: [\"tags\"], pull: [\"tags\"], lengths: {",
				"\"values\", args(\"tags\", List.of(\"x\")), \"append\", List.of(\"tags\"), \"pull\", List.of(\"tags\"), \"lengths\", args("));
		cases.put("probe: create collection disks { primary id field id type int vector-field dv type float_vector dim 2 metric cosine storage s1 type disk mmap }", List.of(
				"consistency_level=\"Strong\", properties={\"mmap.enabled\": \"true\"}, )",
				"consistency_level: \"Strong\", properties: { \"mmap.enabled\": \"true\" }, }));",
				".properties(strings(args(\"mmap.enabled\", \"true\")))"));
		cases.put("probe: vector-search in items top 2 query vector $queryVector using embedding boost { boost-fn kind decay field price decay gauss origin 40 scale 20 } output [title]", List.of(
				"params={\"reranker\": \"decay\", \"function\": \"gauss\", \"origin\": 40, \"scale\": 20}, ), ) return rt.hits(results=results, metric=\"COSINE\", primary_key=\"id\")",
				"return await rt.hits({ results: results, metric: \"COSINE\", primary_key: \"id\" });",
				".scale(20) .build()) .build()); return hits(args(\"results\", results, \"metric\", \"COSINE\", \"primary_key\", \"id\"));"));
		// the INT64 fields and arrays of INT64 are named in the module spec (the Node SDK returns them as text)
		cases.put("createCounts: create collection counts { primary id field id type int field stock type int field ranks type array "
				+ "element-type int field-limit rankLimit array_len = 4 field title type varchar max-length 64 "
				+ "vector-field embedding type float_vector dim 4 metric cosine }\n"
				+ "probe: vector-search in counts top 2 query vector $queryVector using embedding sort { sort-by stock desc } output [title, stock]", List.of(
				"\"integers\": [\"id\", \"stock\", \"ranks\"]",
				"integers: [\"id\", \"stock\", \"ranks\"]",
				"\"integers\", List.of(\"id\", \"stock\", \"ranks\")"));
		return cases.entrySet().stream().map(entry -> DynamicTest.dynamicTest(entry.getKey(), () -> {
			Map<String, String> files = generate(BASE + entry.getKey() + "\n");
			String python = files.get(CASES);
			assertFalse(python.contains("rt.unsupported("), python);
			List<String> printed = List.of(squash(python), squash(files.get("typescript/src/coverageCases.ts")),
					squash(files.get("java/src/main/java/vecdsl/coveragecases/CoverageCases.java")));
			for (int i = 0; i < printed.size(); i++) {
				assertTrue(printed.get(i).contains(entry.getValue().get(i)), entry.getValue().get(i) + "\n" + printed.get(i));
			}
			assertTrue(files.containsKey("python/vecdsl_shapes.py") && files.containsKey("typescript/src/vecdslShapes.ts")
					&& files.containsKey("java/src/main/java/vecdsl/coveragecases/Shapes.java"), files.keySet().toString());
		}));
	}

	/** A collection with an array of structs, for the 'within' clause and the 'any' predicate (MAPPING.md note 14). */
	private static final String SHELF = "createShelf: create collection shelf { primary id field id type int field passages type array "
			+ "element-type struct nested { field tag type varchar max-length 32 field pages type int } "
			+ "vector-field shelfVector type float_vector dim 2 metric cosine }\n";

	/**
	 * The last Milvus rows (MAPPING.md notes 11 to 14): keyword highlight, the highlight pass of a hybrid search,
	 * the export of a snapshot to a location, the 'within' clause and the 'any' predicate on an array of structs, and the INT64
	 * fields on the native path in TypeScript only. Fragments taken from the printed output.
	 */
	@TestFactory
	public Stream<DynamicTest> mv2RowsPrintTheirCalls() {
		Map<String, List<String>> cases = new TreeMap<>();
		cases.put("probe: search in items top 2 query text \"a\" fields [title] highlight [title] output [price]", List.of("highlighter=rt.lexical_highlighter(fields=[\"title\"], texts=[\"a\"]), search_params={\"metric_type\": \"BM25\"}, ) return rt.hits(results=results, metric=\"BM25\", primary_key=\"id\", highlight=[\"title\"], hidden=[\"title\"])", "highlighter: await rt.lexicalHighlighter({ fields: [\"title\"], texts: [\"a\"] }), metric_type: \"BM25\", }); return await rt.hits({ results: results, metric: \"BM25\", primary_key: \"id\", highlight: [\"title\"], hidden: [\"title\"] });", ".highlighter(lexicalHighlighter(args(\"fields\", List.of(\"title\"), \"texts\", List.of(\"a\")))) .metricType(IndexParam.MetricType.BM25) .build()); return hits( args( \"results\", results, \"metric\", \"BM25\", \"primary_key\", \"id\", \"highlight\", List.of(\"title\"), \"hidden\", List.of(\"title\")));"));
		cases.put("probe: hybrid-search in items top 2 fusion rrf highlight [title] {\n    vector { query vector $queryVector using embedding }\n"
				+ "    keyword { query text \"a\" fields [title] }\n} output [title]", List.of("return rt.highlight_hits( self.client, collection_name=\"items\", rows=rt.hits(results=results, metric=\"FUSED\", native=True, primary_key=\"id\"), primary_key=\"id\", field=\"embedding\", vector=query_vector, metric=\"COSINE\", fields=[\"title\"], texts=[\"a\"], )", "return await rt.highlightHits(this.client, { collection_name: \"items\", rows: await rt.hits({ results: results, metric: \"FUSED\", native: true, primary_key: \"id\" }), primary_key: \"id\", field: \"embedding\", vector: queryVector, metric: \"COSINE\", fields: [\"title\"], texts: [\"a\"], });", "return highlightHits( client, args( \"collection_name\", \"items\", \"rows\", hits(args(\"results\", results, \"metric\", \"FUSED\", \"native\", true, \"primary_key\", \"id\")), \"primary_key\", \"id\", \"field\", \"embedding\", \"vector\", queryVector, \"metric\", \"COSINE\", \"fields\", List.of(\"title\"), \"texts\", List.of(\"a\")));"));
		cases.put("probe: snapshot items as \"weekly\" location \"s3://a-bucket/exports/weekly\"", List.of("rt.create_snapshot(self.client, collection_name=\"items\", snapshot_name=\"weekly\") rt.export_snapshot( self.client, collection_name=\"items\", snapshot_name=\"weekly\", location=\"s3://a-bucket/exports/weekly\", )", "await rt.createSnapshot(this.client, { collection_name: \"items\", snapshot_name: \"weekly\" }); await rt.exportSnapshot(this.client, { collection_name: \"items\", snapshot_name: \"weekly\", location: \"s3://a-bucket/exports/weekly\" });", "createSnapshot(client, args(\"collection_name\", \"items\", \"snapshot_name\", \"weekly\")); exportSnapshot( client, args( \"collection_name\", \"items\", \"snapshot_name\", \"weekly\", \"location\", \"s3://a-bucket/exports/weekly\"));"));
		cases.put(SHELF + "probe: vector-search in shelf top 2 query vector [1.0, 0.0] using shelfVector within passages ( tag eq \"intro\" and pages gt 1 ) output [id]",
				List.of("filter=\"MATCH_ANY(passages, $[tag] == \\\"intro\\\" and $[pages] > 1)\"", "filter: \"MATCH_ANY(passages, $[tag] == \\\"intro\\\" and $[pages] > 1)\", output_fields: [\"id\"], metric_type: \"COSINE\", }); return await rt.hits({ results: results, metric: \"COSINE\", primary_key: \"id\" });", ".filter(\"MATCH_ANY(passages, $[tag] == \\\"intro\\\" and $[pages] > 1)\")"));
		cases.put(SHELF + "probe: count in shelf where any passages ( pages between 1 to 4 or not tag eq \"body\" )", List.of("struct_passages = StructFieldSchema() struct_passages.add_field(field_name=\"tag\", datatype=DataType.VARCHAR, max_length=128) struct_passages.add_field(field_name=\"pages\", datatype=DataType.INT64) schema.add_field( field_name=\"passages\", datatype=DataType.ARRAY, element_type=DataType.STRUCT, max_capacity=4096, struct_schema=struct_passages, )", "{ name: \"passages\", data_type: DataType.Array, element_type: DataType.Struct, max_capacity: 4096, fields: [ { name: \"tag\", data_type: DataType.VarChar, max_length: 128 }, { name: \"pages\", data_type: DataType.Int64 }, ], }", ".fieldName(\"passages\") .dataType(DataType.Array) .elementType(DataType.Struct) .maxCapacity(4096) .addStructField(AddFieldReq.builder().fieldName(\"tag\").dataType(DataType.VarChar).maxLength(128).build()) .addStructField(AddFieldReq.builder().fieldName(\"pages\").dataType(DataType.Int64).build()) .build())"));
		cases.put("createCounts: create collection counts { primary id field id type int field stock type int field title type varchar max-length 64 "
				+ "vector-field embedding type float_vector dim 4 metric cosine }\nprobe: get from counts ids [1] output [title, stock]", List.of("return rt.get_rows(self.client, collection_name=\"counts\", ids=[1], output_fields=[\"title\", \"stock\"])", "return await rt.getRows(this.client, { collection_name: \"counts\", ids: [1], output_fields: [\"title\", \"stock\"], integers: [\"stock\"] });", "return getRows( client, args(\"collection_name\", \"counts\", \"ids\", List.of(1), \"output_fields\", List.of(\"title\", \"stock\")));"));
		return cases.entrySet().stream().map(entry -> DynamicTest.dynamicTest(entry.getKey(), () -> {
			Map<String, String> files = generate(BASE + entry.getKey() + "\n");
			String python = files.get(CASES);
			assertFalse(python.contains("rt.unsupported("), python);
			List<String> printed = List.of(squash(python), squash(files.get("typescript/src/coverageCases.ts")),
					squash(files.get("java/src/main/java/vecdsl/coveragecases/CoverageCases.java")));
			for (int i = 0; i < printed.size(); i++) {
				assertTrue(printed.get(i).contains(entry.getValue().get(i)), entry.getValue().get(i) + "\n" + printed.get(i));
			}
		}));
	}

	/** The refusals of the rows above (MAPPING.md notes 12 and 14). */
	@TestFactory
	public Stream<DynamicTest> mv2RefusalsRaiseTheirReason() {
		Map<String, String> cases = new TreeMap<>();
		cases.put("probe: hybrid-search in items top 2 fusion rrf highlight [title] {\n    keyword { query text \"a\" fields [title] }\n"
				+ "    keyword { query text \"b\" fields [title] }\n} output [title]", MilvusStatements.HIGHLIGHT_WITHOUT_VECTOR_LEG);
		cases.put("probe: hybrid-search in items top 2 fusion rrf highlight [title] {\n    vector { query vector $queryVector using embedding }\n} output [title]",
				MilvusStatements.HIGHLIGHT_WITHOUT_TEXT);
		cases.put("probe: search in items top 2 query text \"a\" fields [title] highlight [price] output [title]", MilvusStatements.HIGHLIGHT_NOT_TEXT);
		cases.put(SHELF + "probe: vector-search in shelf top 2 query vector [1.0, 0.0] using shelfVector within passages collapse max output [id]",
				MilvusStatements.NO_ELEMENT_SCORES);
		return cases.entrySet().stream().map(entry -> DynamicTest.dynamicTest(entry.getValue(), () -> {
			String python = generate(BASE + entry.getKey() + "\n").get(CASES);
			String call = "rt.unsupported(\"milvus\", \"" + entry.getValue() + "\")";
			assertTrue(python.contains(call), call + "\n" + python);
		}));
	}

	/** A collection derived from a Parquet source in object storage (MAPPING.md note 15). */
	private static final String LAKE = "createLake: create collection lake derived-from \"s3://lake-bucket/docs\" { primary id field id type int "
			+ "field body type varchar max-length 64 field stock type int vector-field lakeVector type float_vector dim 2 metric cosine }\n";

	/** The deployment of the role and user cases (MAPPING.md note 17). */
	private static final String PROD = "prod: create database prod { connection main uri \"http://localhost:19530\" username \"reader\" password "
			+ "env(\"READER_PASSWORD\") auth a1 type username_password { role viewers \"vecdsl_viewers\" privileges [\"read\"] collection items } }\n";

	/**
	 * The last Milvus rows (MAPPING.md notes 15 to 17): external collections and their refresh, roles with
	 * collection privileges, and users of a deployment. Fragments taken from the printed output in the three languages.
	 */
	@TestFactory
	public Stream<DynamicTest> mv3RowsPrintTheirCalls() {
		Map<String, List<String>> cases = new TreeMap<>();
		cases.put("probe: create collection lake derived-from \"minio://minio:9000/a-bucket/lake\" format parquet { primary id field id type int "
				+ "field body type varchar max-length 64 vector-field lakeVector type float_vector dim 2 metric cosine }", List.of(
				"schema = MilvusClient.create_schema( external_source=\"minio://minio:9000/a-bucket/lake\", external_spec=rt.external_spec(source=\"minio://minio:9000/a-bucket/lake\", format=\"parquet\"), ) schema.add_field(field_name=\"id\", datatype=DataType.INT64, external_field=\"id\")",
				"external_source: \"minio://minio:9000/a-bucket/lake\", external_spec: await rt.externalSpec({ source: \"minio://minio:9000/a-bucket/lake\", format: \"parquet\" }), fields: [ { name: \"id\", data_type: DataType.Int64, external_field: \"id\" },",
				".collectionSchema(externalSchema(client.createSchema() .addField(AddFieldReq.builder().fieldName(\"id\").dataType(DataType.Int64).externalField(\"id\").build())"));
		cases.put(LAKE + "probe: refresh lake", List.of("rt.refresh_external(self.client, collection_name=\"lake\", wait=True)",
				"await rt.refreshExternal(this.client, { collection_name: \"lake\", wait: true });",
				"refreshExternal(client, args(\"collection_name\", \"lake\", \"wait\", true));"));
		cases.put(LAKE + "probe: refresh lake async", List.of("rt.refresh_external(self.client, collection_name=\"lake\", wait=False)",
				"await rt.refreshExternal(this.client, { collection_name: \"lake\", wait: false });",
				"refreshExternal(client, args(\"collection_name\", \"lake\", \"wait\", false));"));
		cases.put(LAKE + "probe: vector-search in lake top 2 query vector [1.0, 0.0] using lakeVector output [body]", List.of(
				"output_fields=[\"id\", \"body\"], search_params={\"metric_type\": \"COSINE\"}, ) return rt.hits(results=results, metric=\"COSINE\", primary_key=\"id\", key_field=\"id\")",
				"return await rt.hits({ results: results, metric: \"COSINE\", primary_key: \"id\", key_field: \"id\", integers: [\"stock\"] });",
				"return hits(args(\"results\", results, \"metric\", \"COSINE\", \"primary_key\", \"id\", \"key_field\", \"id\"));"));
		cases.put(LAKE + "probe: get from lake ids [3, 1] output [body]", List.of(
				"return rt.get_rows( self.client, collection_name=\"lake\", ids=[3, 1], output_fields=[\"id\", \"body\"], key_field=\"id\", )",
				"return await rt.getRows(this.client, { collection_name: \"lake\", ids: [3, 1], output_fields: [\"id\", \"body\"], integers: [\"id\", \"stock\"], key_field: \"id\", });",
				"\"output_fields\", List.of(\"id\", \"body\"), \"key_field\", \"id\"));"));
		cases.put(LAKE + "probe: scroll in lake limit 2 output [stock]", List.of(
				"return rt.scroll( self.client, collection_name=\"lake\", output_fields=[\"id\", \"stock\"], limit=2, key_field=\"id\", )",
				"return await rt.scroll(this.client, { collection_name: \"lake\", output_fields: [\"id\", \"stock\"], limit: 2, key_field: \"id\", integers: [\"id\", \"stock\"], });",
				"\"output_fields\", List.of(\"id\", \"stock\"), \"limit\", 2, \"key_field\", \"id\"));"));
		cases.put("probe: create auth access type none { role readers \"vecdsl_readers\" privileges [\"read\", \"Search\"] collection items }", List.of(
				"rt.create_role( self.client, role_name=\"vecdsl_readers\", grants=[ {\"privilege\": \"CollectionReadOnly\", \"collection_name\": \"items\", \"db_name\": \"default\"}, {\"privilege\": \"Search\", \"collection_name\": \"items\", \"db_name\": \"default\"}, ], if_not_exists=False, )",
				"await rt.createRole(this.client, { role_name: \"vecdsl_readers\", grants: [ { privilege: \"CollectionReadOnly\", collection_name: \"items\", db_name: \"default\" }, { privilege: \"Search\", collection_name: \"items\", db_name: \"default\" }, ], if_not_exists: false, });",
				"createRole( client, args( \"role_name\", \"vecdsl_readers\", \"grants\", List.of( args(\"privilege\", \"CollectionReadOnly\", \"collection_name\", \"items\", \"db_name\", \"default\"), args(\"privilege\", \"Search\", \"collection_name\", \"items\", \"db_name\", \"default\")), \"if_not_exists\", false));"));
		cases.put("probe: create auth access type token { role writers \"vecdsl_writers\" privileges [\"write\", \"insert\"] }", List.of(
				"grants=[ {\"privilege\": \"Insert\", \"collection_name\": \"*\", \"db_name\": \"default\"}, {\"privilege\": \"Upsert\", \"collection_name\": \"*\", \"db_name\": \"default\"}, {\"privilege\": \"Delete\", \"collection_name\": \"*\", \"db_name\": \"default\"}, {\"privilege\": \"Query\", \"collection_name\": \"*\", \"db_name\": \"default\"}, ],",
				"{ privilege: \"Query\", collection_name: \"*\", db_name: \"default\" }, ],",
				"args(\"privilege\", \"Query\", \"collection_name\", \"*\", \"db_name\", \"default\")),"));
		cases.put("access: create auth access type none { role readers \"vecdsl_readers\" privileges [\"write\"] }\nprobe: drop readers if-exists", List.of(
				"rt.drop_role(self.client, role_name=\"vecdsl_readers\", if_exists=True)",
				"await rt.dropRole(this.client, { role_name: \"vecdsl_readers\", if_exists: true });",
				"dropRole(client, args(\"role_name\", \"vecdsl_readers\", \"if_exists\", true));"));
		cases.put(PROD.replace("prod: ", "probe: "), List.of(
				"rt.create_user( self.client, user_name=\"reader\", password=rt.env(\"READER_PASSWORD\"), roles=[\"vecdsl_viewers\"], if_not_exists=False, )",
				"await rt.createUser(this.client, { user_name: \"reader\", password: rt.env(\"READER_PASSWORD\"), roles: [\"vecdsl_viewers\"], if_not_exists: false, });",
				"createUser( client, args( \"user_name\", \"reader\", \"password\", env(\"READER_PASSWORD\"), \"roles\", List.of(\"vecdsl_viewers\"), \"if_not_exists\", false));"));
		cases.put(PROD + "probe: drop a1", List.of(
				"rt.drop_user(self.client, user_name=\"reader\", if_exists=False) rt.drop_role(self.client, role_name=\"vecdsl_viewers\", if_exists=False)",
				"await rt.dropUser(this.client, { user_name: \"reader\", if_exists: false }); await rt.dropRole(this.client, { role_name: \"vecdsl_viewers\", if_exists: false });",
				"dropUser(client, args(\"user_name\", \"reader\", \"if_exists\", false)); dropRole(client, args(\"role_name\", \"vecdsl_viewers\", \"if_exists\", false));"));
		return cases.entrySet().stream().map(entry -> DynamicTest.dynamicTest(entry.getKey(), () -> {
			Map<String, String> files = generate(BASE + entry.getKey() + "\n");
			String python = files.get(CASES);
			assertFalse(python.contains("rt.unsupported("), python);
			List<String> printed = List.of(squash(python), squash(files.get("typescript/src/coverageCases.ts")),
					squash(files.get("java/src/main/java/vecdsl/coveragecases/CoverageCases.java")));
			for (int i = 0; i < printed.size(); i++) {
				assertTrue(printed.get(i).contains(entry.getValue().get(i)), entry.getValue().get(i) + "\n" + printed.get(i));
			}
		}));
	}

	/** The refusals of the rows above (MAPPING.md notes 15 to 17); each names the way out. */
	@TestFactory
	public Stream<DynamicTest> mv3RefusalsRaiseTheirReason() {
		Map<String, String> cases = new TreeMap<>();
		cases.put(LAKE + "probe: insert into lake values [ { id: 1, body: \"a\", stock: 1, lakeVector: [1.0, 0.0] } ]",
				"inserts to collection lake" + MilvusStatements.READ_ONLY);
		cases.put(LAKE + "probe: delete from lake ids [1]", "deletes to collection lake" + MilvusStatements.READ_ONLY);
		cases.put(LAKE + "probe: compact lake", "compaction to collection lake" + MilvusStatements.READ_ONLY);
		cases.put(LAKE + "probe: recommend in lake top 2 positive [1] using lakeVector output [body]",
				"a recommend search (it reads its examples by key) on collection lake" + MilvusStatements.VIRTUAL_KEY);
		cases.put(LAKE + "probe: sample in lake size 2 output [body]", "a sample (it draws keys) on collection lake" + MilvusStatements.VIRTUAL_KEY);
		cases.put("probe: refresh items", "refreshing items, which is not derived from an external source");
		cases.put("probe: create collection local derived-from \"file:///data/docs\" { primary id field id type int vector-field lv type float_vector dim 2 }",
				"a collection derived from file:///data/docs; Milvus external collections read object storage URIs (s3://, s3a://, aws://, minio://, oss://, cos://, obs://, gs://, gcs://, azure://)");
		cases.put("probe: create collection keyed auto-id derived-from \"s3://lake-bucket/k\" { primary id field id type int vector-field kv type float_vector dim 2 }",
				"auto-id on a collection derived from an external source; Milvus external collections are read from the source files (external table schema validation, v3.0.4), keys come from the source");
		cases.put("probe: create auth access type none { role readers \"vecdsl_readers\" privileges [\"fly\"] collection items }",
				"privilege 'fly'; Milvus roles take admin, all, delete, insert, query, read, search, select, update, write or a Milvus collection privilege or privilege group (for example Search, Query, Insert, CollectionReadWrite)");
		cases.put("probe: create auth keys type api_key", "api_key authentication; a self-hosted Milvus authenticates users by name and password (a user:password token), and API keys are a Zilliz Cloud feature");
		cases.put("probe: create auth certs type mtls", "mtls authentication; Milvus configures mutual TLS for the whole server in milvus.yaml (common.security.tlsMode 2 with tls.serverPemPath, tls.serverKeyPath and tls.caPemPath), and a client needs three certificate files that the clause cannot name");
		cases.put("probe: create database prod { connection main uri \"http://localhost:19530\" username \"reader\" password \"secret\" auth a1 type username_password }",
				"a secret written in the script; read it from an environment variable with env(...)");
		return cases.entrySet().stream().map(entry -> DynamicTest.dynamicTest(entry.getValue(), () -> {
			String python = generate(BASE + entry.getKey() + "\n").get(CASES);
			String call = "rt.unsupported(\"milvus\", \"" + entry.getValue() + "\")";
			assertTrue(python.contains(call), call + "\n" + python);
		}));
	}

	/** The rows that became unsupported (bucket E and searches without text, MAPPING.md notes 7 and 10). */
	@TestFactory
	public Stream<DynamicTest> cv1RefusalsRaiseTheirReason() {
		Map<String, String> cases = new TreeMap<>();
		String judge = "judge: create reranker judge provider \"tei\" field title\n";
		cases.put("probe: vector-search in items top 2 query vector $queryVector using embedding highlight [title] output [title]",
				MilvusStatements.HIGHLIGHT_WITHOUT_TEXT);
		cases.put("probe: recommend in items top 2 positive [1] using embedding highlight [title] output [title]",
				MilvusStatements.HIGHLIGHT_WITHOUT_TEXT);
		cases.put(judge + "probe: vector-search in items top 2 query vector $queryVector using embedding rerank judge output [title]",
				MilvusStatements.RERANK_WITHOUT_TEXT);
		cases.put(judge + "probe: recommend in items top 2 positive [1] using embedding rerank judge output [title]",
				MilvusStatements.RERANK_WITHOUT_TEXT);
		cases.put(judge + "probe: search in items top 2 query text \"a\" fields [title] rerank judge output [title]",
				"the 'rerank' clause; " + MilvusStatements.NO_MODELS);
		cases.put(judge + "probe: hybrid-search in items top 2 fusion rrf rerank judge {\n    vector { query vector $queryVector using embedding }\n"
				+ "    keyword { query text \"a\" fields [title] }\n} output [title]", "the 'rerank' clause; " + MilvusStatements.NO_MODELS);
		cases.put("older: create embedding-model older provider \"openai\"\nnewer: create embedding-model newer provider \"openai\"\n"
				+ "probe: migrate-embeddings items from-model older to-model newer batch 100 strategy shadow", "embedding migration; " + MilvusStatements.NO_MODELS);
		cases.put("probe: restore orders from \"weekly\" location \"s3://a-bucket/snapshots\"", MilvusStatements.RESTORE_LOCATION);
		cases.put("probe: drop-snapshot \"weekly\" location \"s3://a-bucket/snapshots\"", MilvusStatements.DROP_LOCATION);
		cases.put("probe: create collection tiers { primary id field id type int vector-field tv type float_vector dim 2 storage s2 type disk tiered }",
				"tiered storage; Milvus sets tiered storage for the whole server (queryNode.segcore.tieredStorage in milvus.yaml)");
		return cases.entrySet().stream().map(entry -> DynamicTest.dynamicTest(entry.getValue(), () -> {
			String python = generate(BASE + entry.getKey() + "\n").get(CASES);
			String call = "rt.unsupported(\"milvus\", \"" + entry.getValue() + "\")";
			assertTrue(python.contains(call), call + "\n" + python);
		}));
	}

	/**
	 * A field that a filter or a keyword search matches gets enable_analyzer and enable_match whether or not it is
	 * declared full-text, since a Milvus server refuses TEXT_MATCH and PHRASE_MATCH on any other field (DECISIONS.md 28);
	 * a collection without a consistency clause is created Strong, so that later reads see the program's own writes, and
	 * a written level is kept (DECISIONS.md 27).
	 */
	@Test
	public void matchedFieldsEnableMatchAndCollectionsReadTheirWrites() throws Exception {
		Map<String, String> files = generate(BASE + String.join("\n",
				"createDocs: create collection docs {",
				"    primary id",
				"    field id type int",
				"    field body type varchar max-length 256 document-body",
				"    field label type varchar max-length 32",
				"    vector-field v type float_vector dim 2 metric cosine",
				"}",
				"createWeak: create collection weak consistency eventual {",
				"    primary id",
				"    field id type int",
				"    vector-field w type float_vector dim 2 metric cosine",
				"}",
				"findDocs: scroll in docs limit 5 output [body] where body contains_text \"database\" and label eq \"x\"",
				"phraseTitle: search in items top 2 query text \"vector database\" text-query phrase fields [title] output [title]",
				""));
		String python = squash(files.get(CASES));
		assertFalse(python.contains("rt.unsupported("), python);
		assertFalse(files.get("typescript/src/coverageCases.ts").contains("rt.unsupported("));
		assertFalse(files.get("java/src/main/java/vecdsl/coveragecases/CoverageCases.java").contains("throw unsupported("));
		assertTrue(call(python, "schema.add_field(", "field_name=\"body\"").contains("enable_analyzer=True"), python);
		assertTrue(call(python, "schema.add_field(", "field_name=\"body\"").contains("enable_match=True"), python);
		assertFalse(call(python, "schema.add_field(", "field_name=\"label\"").contains("enable_match"), python);
		assertTrue(call(python, "schema.add_field(", "field_name=\"title\"").contains("enable_match=True"), python);
		assertTrue(call(python, "create_collection(", "collection_name=\"docs\"").contains("consistency_level=\"Strong\""), python);
		assertTrue(call(python, "create_collection(", "collection_name=\"items\"").contains("consistency_level=\"Strong\""), python);
		assertTrue(call(python, "create_collection(", "collection_name=\"weak\"").contains("consistency_level=\"Eventually\""), python);
	}

	/**
	 * A statement whose filter matches text first waits for the text-match index of each collection it matches, in every
	 * host language (DECISIONS.md 29): a growing segment's TextMatchIndex commits at most every 200 ms, so a TEXT_MATCH
	 * or PHRASE_MATCH right after an insert could find no row on a server (chroma_demo's aboutDatabases). The runtimes
	 * wait only after their own insert or upsert into that collection. Statements without a text predicate do not wait.
	 */
	@Test
	public void textMatchReadsWaitForTheTextIndexAfterWrites() throws Exception {
		Map<String, String> files = generate(BASE + String.join("\n",
				"createDocs: create collection docs {",
				"    primary id",
				"    field id type int",
				"    field body type varchar max-length 256 document-body",
				"    field label type varchar max-length 32",
				"    vector-field v type float_vector dim 2 metric cosine",
				"}",
				"seedDocs: insert into docs values [ { id: 1, body: \"a vector database\", label: \"x\", v: [1.0, 0.0] } ] wait",
				"findDocs: scroll in docs limit 5 output [body] where body contains_text \"database\" and label eq \"x\"",
				"countDocs: count in docs where body match_all_terms \"vector database\"",
				"plainDocs: scroll in docs limit 5 output [body] where label eq \"x\"",
				"phraseTitle: search in items top 2 query text \"vector database\" text-query phrase fields [title] output [title]",
				""));
		String python = files.get(CASES);
		assertTrue(python.contains("    def find_docs(self):\n        rt.await_text_match(self.client, collection_name=\"docs\")\n"), python);
		assertTrue(python.contains("    def count_docs(self):\n        rt.await_text_match(self.client, collection_name=\"docs\")\n"), python);
		// a phrase is server-only, so the method checks for a server first and then waits
		assertTrue(python.contains("    def phrase_title(self):\n        rt.require_server(self.client, \"phrase matching\")\n"
				+ "        rt.await_text_match(self.client, collection_name=\"items\")\n"), python);
		assertFalse(python.substring(python.indexOf("    def plain_docs(self):"), python.indexOf("    def phrase_title(self):"))
				.contains("await_text_match"), python);
		assertFalse(python.substring(python.indexOf("    def seed_docs(self):"), python.indexOf("    def find_docs(self):"))
				.contains("await_text_match"), python);
		String typescript = files.get("typescript/src/coverageCases.ts");
		assertTrue(typescript.contains("await rt.awaitTextMatch(this.client, { collection_name: \"docs\" });"), typescript);
		assertTrue(typescript.contains("await rt.awaitTextMatch(this.client, { collection_name: \"items\" });"), typescript);
		String java = files.get("java/src/main/java/vecdsl/coveragecases/CoverageCases.java");
		assertTrue(java.contains("awaitTextMatch(client, args(\"collection_name\", \"docs\"));"), java);
		assertTrue(java.contains("awaitTextMatch(client, args(\"collection_name\", \"items\"));"), java);
		String pythonRuntime = files.get("python/vecdsl_milvus_runtime.py");
		assertTrue(pythonRuntime.contains("def await_text_match(client: Any, collection_name: str) -> None:"));
		assertTrue(pythonRuntime.contains("_TEXT_COMMIT_SECONDS = 0.2"));
		assertTrue(pythonRuntime.split("_wrote_rows\\(collection_name\\)", -1).length == 3, "insert and upsert mark the collection");
		String typescriptRuntime = files.get("typescript/src/vecdslMilvusRuntime.ts");
		assertTrue(typescriptRuntime.contains("export async function awaitTextMatch(client: MilvusClient, args: { collection_name: string }): Promise<void> {"));
		assertTrue(typescriptRuntime.split("textWritten\\.add\\(", -1).length == 3, "insert and upsert mark the collection");
		String javaRuntime = files.get("java/src/main/java/vecdsl/coveragecases/MilvusRuntime.java");
		assertTrue(javaRuntime.contains("public static void awaitTextMatch(MilvusClientV2 client, Map<String, Object> args) {"));
		assertTrue(javaRuntime.split("TEXT_WRITTEN\\.add\\(", -1).length == 3, "insert and upsert mark the collection");
	}

	/** The arguments of the squashed call that starts with the function and has the given first argument. */
	private static String call(String squashed, String function, String firstArgument) {
		for (String opening : List.of(function + firstArgument, function + " " + firstArgument)) {
			int start = squashed.indexOf(opening);
			if (start >= 0) {
				return squashed.substring(start, squashed.indexOf(')', start));
			}
		}
		throw new AssertionError(function + firstArgument + " not found in\n" + squashed);
	}

	@Test
	public void generatesConstructsOutsideTheRunnableSample() throws Exception {
		String python = generate(BASE + String.join("\n",
				"stopwordFile: create file-resource stopwordList type stopwords path \"vecdsl/stopwords.txt\"",
				"createExtra: create collection extra { primary id field id type int vector-field extraVector type float_vector dim 2 } with {",
				"    create partition gamma if-not-exists",
				"}",
				"dropNorth: drop north",
				"dropSparse: drop titleBm25",
				"dropVector: alter items { drop-field titleSparse }",
				"reindexPrice: rebuild-index priceIndex",
				"importLater: bulk-import into items from \"s3://a-bucket/vecdsl/items.json\" async",
				"restoreLater: restore orders from \"weekly\" async",
				"dropWeekly: drop-snapshot \"weekly\"",
				"")).get(CASES);
		for (String fragment : List.of(
				"rt.add_file_resource(self.client, name=\"stopwordList\", path=\"vecdsl/stopwords.txt\")",
				"if not rt.has_partition(self.client, collection_name=\"extra\", partition_name=\"gamma\"):",
				"rt.delete_rows(self.client, collection_name=\"orders\", filter=\"region == \\\"north\\\"\")",
				"self.client.drop_collection_function(collection_name=\"items\", function_name=\"titleBm25\")",
				"rt.drop_field(self.client, collection_name=\"items\", field_name=\"titleSparse\")",
				"self.client.drop_index(collection_name=\"items\", index_name=\"priceIndex\")",
				"wait=False",
				"rt.drop_snapshot(self.client, snapshot_name=\"weekly\")")) {
			assertTrue(python.contains(fragment), fragment + "\n" + python);
		}
		assertFalse(python.contains("rt.unsupported("), python);
	}

	@TestFactory
	public Stream<DynamicTest> unsupportedConstructsRaiseTheirReason() {
		Map<String, String> cases = new TreeMap<>();
		cases.put("probe: transaction { delete from items ids [1] }",
				"multi-statement transactions; Milvus has no transaction API (every write commits on its own)");
		cases.put("probe: alter items { rename-field title to heading }", "renaming a field; Milvus adds and drops fields but cannot rename them");
		cases.put("probe: alter items { set deletion-protection = true }",
				"deletion-protection; Milvus has no collection property that blocks dropping a collection");
		cases.put("probe: alter items { set tags = [\"a\"] }", "collection tags; Milvus collections have no tags");
		cases.put("probe: update items set { title: \"b\" } ids [1] if-version 3", "if-version; Milvus writes have no version condition");
		cases.put("probe: insert into items values [ { id: 1, title: \"a\", price: 1.0, tags: [\"x\"], embedding: [1.0, 0.0, 0.0, 0.0] } ] ttl 60",
				"per-statement ttl; Milvus expires records by the collection ttl or by a timestamptz ttl field");
		cases.put("probe: bulk-import into items from \"s3://a-bucket/items.json\" continuous",
				"continuous import; a Milvus import job reads a fixed set of files");
		cases.put("probe: bulk-import into items from \"kafka://broker/items\"",
				"import from kafka; Milvus imports files from its object storage bucket");
		cases.put("probe: bulk-import into items from \"s3://a-bucket/items.lance\" format lance",
				"import format lance; Milvus imports JSON, JSON Lines, Parquet, NumPy and CSV files");
		cases.put("probe: bulk-import into items from \"s3://a-bucket/items.json\" on-conflict update",
				"the 'on-conflict' clause with a server-side import; Milvus import jobs take no conflict policy");
		cases.put("probe: snapshot items incremental", "incremental snapshots; a Milvus snapshot always records the whole collection");
		cases.put("probe: snapshot items scope full", "full snapshots; Milvus snapshots one collection at a time");
		cases.put("probe: snapshot orders tenant north", "tenant snapshots; Milvus snapshots whole collections");
		cases.put("weekly: snapshot items as \"weekly\"\nprobe: restore items from \"weekly\"",
				"restoring a snapshot into the collection it was taken from; Milvus restores only into a collection that does not exist");
		cases.put("probe: clone items to \"itemsCopy\" mode shallow", "shallow clones; a Milvus restore copies the segment files");
		cases.put("probe: clone items to \"itemsCopy\" as-of \"2026-01-01\"", "the 'as-of' clause; Milvus snapshots record the current state only");
		cases.put("probe: create backup-schedule nightly for items interval \"0 2 * * *\"", "backup schedules; Milvus creates snapshots only on request");
		cases.put("probe: create embedding-model e1 provider \"openai\"",
				"embedding models; Milvus has no model objects: providers are configured in milvus.yaml and used through collection functions");
		cases.put("probe: create generative-model g1 provider \"openai\"",
				"generative models; Milvus has no generation API (its functions are BM25, text embedding, rerank, MinHash and molecular fingerprints)");
		cases.put("probe: generate in items top 2 query vector $queryVector using embedding single-prompt \"x {title}\" output [title]",
				"generative search; Milvus has no generation API (its functions are BM25, text embedding, rerank, MinHash and molecular fingerprints)");
		cases.put("probe: create cluster c1 { collection inner1 { primary id field id type int vector-field v1 type float_vector dim 2 } cluster-limit cl1 max_collections = 100 }",
				"cluster limits; Milvus sets them for the whole server in milvus.yaml (rootCoord.maxDatabaseNum, quotaAndLimits.limits.maxCollectionNum)");
		cases.put("probe: create database prod { connection main uri \"http://localhost:19530\" metrics m1 enabled }",
				"metrics configuration; Milvus exports Prometheus metrics on port 9091 and configures them in milvus.yaml");
		cases.put("probe: count in items as-of \"2026-01-01\"", "the 'as-of' clause; Milvus reads only the current state of a collection");
		cases.put("probe: vector-search in items top 3 query vector $queryVector using embedding exact output [title]",
				"the 'exact' clause; Milvus has no per-query exact search (a FLAT index is always exhaustive)");
		cases.put("probe: vector-search in items top 3 query vector $queryVector using embedding explain output [title]",
				"the 'explain' clause; Milvus returns no score explanation");
		cases.put("probe: search in items top 3 query text \"a\" fields [title] fuzziness \"AUTO\" output [title]",
				"the 'fuzziness' clause; Milvus BM25 has no fuzzy matching");
		cases.put("probe: scroll in items limit 10 slice 0 of 2 output [title]", "the 'slice' clause; Milvus has no parallel scroll slices");
		cases.put("probe: list tenants in orders",
				"listing the tenants or namespaces of a partition-key collection; Milvus does not enumerate partition key values");
		return cases.entrySet().stream().map(entry -> DynamicTest.dynamicTest(entry.getValue(), () -> {
			String python = generate(BASE + entry.getKey() + "\n").get(CASES);
			String call = "rt.unsupported(\"milvus\", \"" + entry.getValue() + "\")";
			assertTrue(python.contains(call), call + "\n" + python);
		}));
	}

	/** The machine-checked form of the coverage claim: no vecDSL statement, concept or alter operation is left unmapped. */
	@Test
	public void everyClassHasAMilvusMapping() {
		List<String> unmapped = new ArrayList<>();
		VecDSLPackage model = VecDSLPackage.eINSTANCE;
		List<String> dispatched = Arrays.stream(MilvusStatements.class.getDeclaredMethods())
				.filter(method -> method.getName().equals("_body")).map(Method::getParameterTypes)
				.filter(types -> types.length == 1).map(types -> types[0].getSimpleName()).toList();
		Script script = VecDSLFactory.eINSTANCE.createScript();
		for (EClass type : concrete(model.getMethod())) {
			if (!dispatched.contains(type.getName())) {
				unmapped.add(type.getName() + " has no dispatch case");
			}
		}
		for (EClass type : concrete(model.getConcept())) {
			Create create = VecDSLFactory.eINSTANCE.createCreate();
			create.setDefinition((Concept) named(type, "probe"));
			reached(new MilvusStatements(script), create, type, true, unmapped);
		}
		for (EClass type : concrete(model.getAlterOperation())) {
			Alter alter = VecDSLFactory.eINSTANCE.createAlter();
			alter.setTarget((VectorCollection) named(model.getVectorCollection(), "probe"));
			alter.getOperations().add((AlterOperation) VecDSLFactory.eINSTANCE.create(type));
			reached(new MilvusStatements(script), alter, type, false, unmapped);
		}
		if (!unmapped.isEmpty()) {
			fail(String.join("\n", unmapped));
		}
	}

	private static void reached(MilvusStatements statements, org.ftn.vecDSL.vecDSL.Method statement, EClass type, boolean concept,
			List<String> unmapped) {
		List<Program.Method> methods;
		try {
			methods = statements.methods(statement, "probe");
		} catch (RuntimeException e) {
			return;
		}
		boolean empty = true;
		for (Program.Method method : methods) {
			empty &= method.body().isEmpty();
			for (Code.Stmt stmt : method.body()) {
				if (stmt instanceof Code.Fail failure && failure.feature().startsWith(MilvusStatements.NOT_MAPPED)) {
					unmapped.add(type.getName() + ": " + failure.feature());
				}
			}
		}
		if (concept && empty && !EMPTY_BY_DESIGN.contains(type.getName())) {
			unmapped.add(type.getName() + " generates nothing");
		}
	}

	private static List<EClass> concrete(EClass root) {
		return VecDSLPackage.eINSTANCE.getEClassifiers().stream().filter(EClass.class::isInstance).map(EClass.class::cast)
				.filter(type -> !type.isAbstract() && !type.isInterface() && root.isSuperTypeOf(type) && type != root
						&& VecDSLPackage.eINSTANCE.getEClassifiers().stream().filter(EClass.class::isInstance).map(EClass.class::cast)
								.noneMatch(sub -> sub != type && type.isSuperTypeOf(sub)))
				.collect(Collectors.toList());
	}

	private static EObject named(EClass type, String name) {
		EObject instance = VecDSLFactory.eINSTANCE.create(type);
		EStructuralFeature feature = type.getEStructuralFeature("name");
		if (feature != null) {
			instance.eSet(feature, name);
		}
		return instance;
	}

	private void write(Map<String, String> files, Path output) throws IOException {
		for (Map.Entry<String, String> file : files.entrySet()) {
			Path path = output.resolve(file.getKey());
			Files.createDirectories(path.getParent());
			Files.writeString(path, file.getValue(), StandardCharsets.UTF_8);
		}
	}

	private Map<String, String> generate(String source) throws Exception {
		Script script = parseHelper.parse(source);
		validation.assertNoErrors(script);
		InMemoryFileSystemAccess fsa = new InMemoryFileSystemAccess();
		fsa.setOutputConfigurations(outputConfigurations.getOutputConfigurations().stream()
				.collect(Collectors.toMap(OutputConfiguration::getName, configuration -> configuration)));
		GeneratorContext context = new GeneratorContext();
		context.setCancelIndicator(() -> false);
		generator.generate(script.eResource(), fsa, context);
		Map<String, String> files = new TreeMap<>();
		fsa.getTextFiles().forEach((key, content) -> {
			if (key.startsWith(MilvusGenerator.VENDOR)) {
				files.put(key.substring(MilvusGenerator.VENDOR.length()), content.toString());
			}
		});
		return files;
	}
}
