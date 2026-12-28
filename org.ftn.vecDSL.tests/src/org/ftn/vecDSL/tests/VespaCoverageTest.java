package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;
import static org.ftn.vecDSL.generator.vespa.VespaFilter.NO_ELEMENT_TEST;
import static org.ftn.vecDSL.generator.vespa.VespaQueries.NO_LONE_NEGATION;
import static org.ftn.vecDSL.generator.vespa.VespaStatements.NO_ELEMENT_SCORES;
import static org.ftn.vecDSL.generator.vespa.VespaStatements.NOT_WRITTEN;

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
import org.ftn.vecDSL.generator.code.Syntax;
import org.ftn.vecDSL.generator.vespa.VespaGenerator;
import org.ftn.vecDSL.generator.vespa.VespaJava;
import org.ftn.vecDSL.generator.vespa.VespaManifest;
import org.ftn.vecDSL.generator.vespa.VespaPrinter;
import org.ftn.vecDSL.generator.vespa.VespaPython;
import org.ftn.vecDSL.generator.vespa.VespaStatements;
import org.ftn.vecDSL.generator.vespa.VespaTypeScript;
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
 * Full coverage of the vecDSL grammar for Vespa (generator/vespa/COVERAGE.md): every native and concealed construct generates in
 * all three host languages, every unsupported construct raises its documented message, constructs Vespa could carry but the
 * generated programs do not write raise their reason and way out (no Vespa row is pending), no Method,
 * Concept or AlterOperation class reaches the "not mapped" guard of VespaStatements, and
 * every sample of the other vendors maps without an error other than Unsupported.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class VespaCoverageTest {

	private static final Path SAMPLE = Path.of("samples", "vespa_full.vecDSL");
	private static final Path SAMPLES = Path.of("samples");
	private static final String PYTHON = "python/vespa_coverage.py";
	private static final String TYPESCRIPT = "typescript/src/vespaCoverage.ts";
	private static final String JAVA = "java/src/main/java/vecdsl/vespacoverage/VespaCoverage.java";
	private static final String CASES = "python/coverage_cases.py";

	/** Concepts whose bare instance legitimately emits no call: the endpoint and containers of other concepts. */
	private static final Set<String> EMPTY_BY_DESIGN = Set.of("Connection", "VectorDatabase", "Cluster", "Database", "AuthConfig");

	private static final String NO_MODELS = "; generated programs deploy no models: an embedder is a component in services.xml whose model files must be in the application package";
	private static final String NO_SNAPSHOTS = "snapshots; open-source Vespa has no snapshot or restore request (backups and restores are a Vespa Cloud service),"
			+ " and a copy made by visiting the documents is a feed, not a point-in-time snapshot of a schema that is being written";
	private static final String NO_FILES = "file resources; the generated application package holds no component that reads a file (no linguistics"
			+ " component other than the default one, no models), so a file resource would be read by nothing";
	private static final String SINGLE_NODE = "the program deploys a single-node application (one node in services.xml); replication and distribution need a multi-node application with hosts.xml";
	private static final String NO_RESTART = "a content node restart (adding or removing an HNSW index, or fast-search, takes effect only after the searchnode restarts), which the HTTP APIs of a running application do not offer";
	private static final String NO_RERANKERS = "generated programs deploy no models: a cross-encoder reranks as an ONNX model in a global-phase rank expression, which needs the model file in the application package";

	private static final String BASE = String.join("\n",
			"script coverageCases",
			"targets [ vespa ]",
			"param queryVector : vector = [0.9, 0.1, 0.0, 0.1]",
			"connectLocal: create connection local uri \"http://127.0.0.1:8090\"",
			"createItems: create collection items {",
			"    primary id",
			"    analyzer english tokenizer standard language \"en\" {",
			"        filter lower type lowercase",
			"        filter stems type stemmer",
			"    }",
			"    field id type int",
			"    field title type varchar max-length 128 full-text analyzer english",
			"    field body type text full-text analyzer english",
			"    field price type float",
			"    field tags type array element-type varchar",
			"    field note type varchar",
			"    vector-field embedding type float_vector dim 4 metric cosine {",
			"        vector-index embeddingIndex family hnsw max-degree 16 build-candidates 200",
			"    }",
			"    vector-field plainVector type float_vector dim 4 metric euclidean",
			"    payload-index priceIndex on price kind float",
			"    partition p1",
			"    tenant east",
			"}",
			"createArchive: create collection archive { primary id field id type int vector-field embedding type float_vector dim 4 metric cosine }",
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
		Path output = Path.of("generated", "vespa-full");
		write(files, output);
		Files.writeString(output.resolve("books.jsonl"), VespaManifest.load().render("environment/books.jsonl"), StandardCharsets.UTF_8);
		String python = files.get(PYTHON);
		String typescript = files.get(TYPESCRIPT);
		String java = files.get(JAVA);

		assertFalse(python.contains("rt.unsupported("), python);
		assertFalse(typescript.contains("rt.unsupported("), typescript);
		assertFalse(java.contains("throw unsupported("), java);
		for (String fragment : List.of(
				"\"\"\"Ignored on Vespa: description on VectorCollection, maxLength on PayloadField.\"\"\"",
				"\"\"\"Ignored on Vespa: description on SetPropertyOp, which a Vespa schema does not store.\"\"\"",
				"\"\"\"Ignored on Vespa: state on AwaitIndex.\"\"\"",
				"rt.deploy(self.client, files={}, dropped=[\"books\"], ignore_missing=True)",
				"created=[\"catalog_notes\"],",
				"<documents garbage-collection=\\\"true\\\">",
				"<document type=\\\"logs\\\" mode=\\\"index\\\" selection=\\\"logs.vecdsl_expires &gt; now()\\\"/>",
				"rank-profile priced {\\n        inputs {\\n            query(vecdsl_q) tensor<float>(x[4])\\n        }\\n        function cheapness() {\\n            expression: 1.0 / (1.0 + attribute(price))\\n        }\\n        first-phase {\\n            expression: closeness(field, embedding) + cheapness\\n        }\\n        match-features: closeness(field,embedding) cheapness\\n    }",
				"field vecdsl_version type long {",
				"field vecdsl_tenant type string {",
				"field vecdsl_namespace type string {",
				"field brain type tensor<bfloat16>(x[2]) {",
				"field wide type tensor<double>(x[2]) {",
				"field small type tensor<int8>(x[2]) {",
				"distance-metric: dotproduct",
				"overrides=",
				"<allow until=\\\"{{until}}\\\">schema-removal</allow>",
				"location=\"file://../books.jsonl\",",
				"policy=\"ignore\",",
				"policy=\"replace\",\n            counter=\"upsert_count\",",
				"versioned=True,",
				"append={\"tags\": [\"classic\"]},",
				"remove={\"tags\": [\"graph\"]},",
				"version=4,",
				"clear=[\"tags\", \"meta\", \"pageCount\"],",
				"clear=[\"tags\"],",
				"limit=1,",
				"slices={\"vecdsl_tenant\": \"north\"},",
				"slices={\"vecdsl_namespace\": \"team-a\"},",
				"slices={\"vecdsl_partition\": \"hot\"},",
				"slices={\"vecdsl_partition\": \"_default\"},",
				"expiring=True,\n            ttl=86400,",
				"ttl=3600,",
				"return rt.expire(self.client, document_type=\"logs\", seconds=7200)",
				"vecdsl_partition contains @p0 and vecdsl_expires > @vecdsl_now",
				"clock=True,",
				"all(group(vecdsl_partition) max(1000) each(output(count())))",
				"rt.require_collection(self.client, document_type=\"books\")",
				"return rt.await_ready(self.client, document_type=\"books\", timeout=60)",
				"return rt.describe(",
				"progress=True,",
				"({targetHits: 3, hnsw.exploreAdditionalHits: 77}nearestNeighbor(embedding, vecdsl_q))",
				"({targetHits: 3, hnsw.exploreAdditionalHits: 77, distanceThreshold: 1.0471975511965979}nearestNeighbor(embedding, vecdsl_q))",
				"\"offset\": 1,",
				"vectors=[\"embedding\"],",
				"lookup={\"document_type\": \"books\", \"field\": \"embedding\", \"positive_ids\": [1]},",
				"native=True,",
				"approximate: false",
				"\"matching\": {\"postFilterThreshold\": 1},",
				"\"softtimeout\": {\"enable\": False},",
				"\"timeout\": \"5000ms\",",
				"hnsw.exploreAdditionalHits: 40",
				"\"matching\": {\"approximateThreshold\": 0.05}",
				"total={",
				"\"ranking\": {\"profile\": \"priced\"},",
				"grammar.composite: \\\"phrase\\\"",
				"grammar.composite: \\\"or\\\"",
				"fusion=\"weighted\",",
				"weights=[0.7, 0.3],",
				"fusion=\"relative_score\",",
				"weights=[0.6, 0.4],",
				"\"positive_ids\": [1], \"negative_ids\": [6]",
				"order by price desc, id asc",
				"every=True,",
				"\"ranking\": {\"profile\": \"vecdsl_random\"},",
				"return rt.distance_matrix(",
				"title contains ({prefix: true}@p0)",
				"(true and !((genre contains @p0 or tags contains @p1)))",
				"(price >= @p0 and price <= @p1)",
				"(genre contains @p0 or genre contains @p1)",
				"records=[{\"id\": 5, \"price\": 44}, {\"id\": 9, \"price\": 1}],",
				"return rt.names(self.client, kind=\"collections\")",
				"return rt.names(self.client, kind=\"collections\", database=\"catalog\")",
				"return rt.names(self.client, kind=\"databases\", prefix=\"catalog\")",
				"names=[\"genreIndex\", \"priceIndex\", \"tagIndex\", \"embeddingIndex\"]",
				"all=True",
				"rt.deploy(self.client, files={}, dropped=[\"catalog_notes\"])",
				"document-summary vecdsl_highlight {\\n        summary id {}\\n        summary title {}\\n",
				"summary vecdsl_hl_title {\\n            source: title\\n            bolding: on\\n        }",
				"\"ranking\": {\"profile\": \"vecdsl_nn_embedding\", \"listFeatures\": True},",
				"\"ranking\": {\"profile\": \"vecdsl_text\", \"listFeatures\": True},",
				"explain=True,",
				"order=[[\"price\", \"asc\"]],",
				"order=[[\"price\", \"desc\"]],",
				"({targetHits: 1000}nearestNeighbor(embedding, vecdsl_q))",
				"\"hits\": 1000,",
				"after=\"1\",\n            limit=2,",
				"after=\"1\",\n            limit=1,",
				"after=\"5\",",
				"after=\"2\",\n            limit=2,",
				"slice=[0, 2],",
				"slice=[1, 2],",
				" | all(group(genre) max(2) each(max(1) each(output(summary()))))",
				" | all(group(genre) max(2) each(max(2) each(output(summary()))))",
				" | all(group(genre) max(1) each(max(2) each(output(summary()))))",
				"groups={\"field\": \"genre\"},",
				"groups={\"field\": \"genre\", \"size\": 1},",
				"\"yql\": \"select * from books where (genre contains @p1 or ({defaultIndex: \\\"title\\\"",
				"grammar.composite: \\\"near\\\", grammar.tokenization: \\\"linguistics\\\", grammar.syntax: \\\"none\\\", distance: 2}",
				"grammar.composite: \\\"oNear\\\", grammar.tokenization: \\\"linguistics\\\", grammar.syntax: \\\"none\\\", distance: 2}",
				"\"presentation\": {\"format\": {\"tensors\": \"short-value\"}, \"summary\": \"vecdsl_highlight\"},",
				"highlight=[\"title\"],")) {
			assertTrue(python.contains(fragment), fragment);
		}
		for (String fragment : List.of(
				"async pricedNearest(queryVector: number[]) {",
				"async hybridWeighted(queryVector: number[], queryText: string) {",
				"return await rt.distanceMatrix(this.client, {",
				"return await rt.expire(this.client, { document_type: \"logs\", seconds: 7200 });",
				"ranking: { profile: \"vecdsl_text\", listFeatures: true },",
				"order: [[\"price\", \"asc\"]],",
				"slice: [0, 2],",
				"groups: { field: \"genre\", size: 1 },",
				"explain: true,")) {
			assertTrue(typescript.contains(fragment), fragment);
		}
		for (String fragment : List.of(
				"public Object pricedNearest(List<Float> queryVector) {",
				"return VespaRuntime.distanceMatrix(",
				"return VespaRuntime.expire(client, args(\"document_type\", \"logs\", \"seconds\", 7200));",
				"\"ranking\", args(\"profile\", \"vecdsl_nn_embedding\", \"listFeatures\", true),",
				"\"order\", list(list(\"price\", \"asc\"))",
				"\"slice\", list(0, 2)",
				"\"groups\", args(\"field\", \"genre\", \"size\", 1)",
				"\"explain\", true")) {
			assertTrue(java.contains(fragment), fragment);
		}
		assertTrue(files.get("docker-compose.yml").contains("vespa-var:/opt/vespa/var"), files.get("docker-compose.yml"));
		String everything = String.join("\n", files.values());
		assertFalse(everything.contains("Authorization: Bearer "), "no token in a generated file");
	}

	@Test
	public void generatesConstructsOutsideTheRunnableSample() throws Exception {
		String python = generate(BASE + String.join("\n",
				"rebuildPrice: rebuild-index priceIndex concurrently",
				"fromFile: insert into items from \"file://items.json\"",
				"importUpdate: bulk-import into items from \"file://items.jsonl\" batch 50 on-conflict update",
				"upsertBatch: upsert into items values [ { id: 7, title: \"seven\", price: 7.0, embedding: [1.0, 0.0, 0.0, 0.0], plainVector: [1.0, 0.0, 0.0, 0.0] } ] batch 20",
				"lookedUp: recommend in items top 2 positive [1] lookup-in archive using embedding output [title]",
				"ranged: count in items where price between 1 to 5",
				"inList: count in items where note in [\"a\", \"b\"]",
				"anyTags: count in items where tags contains_any [\"x\", \"y\"]",
				"allTags: count in items where tags contains_all [\"x\", \"y\"]",
				"notId: count in items where not id gt 3",
				"phrasedTitle: count in items where title phrase \"vector database\"",
				"prefixTitle: count in items where title like \"Vec%\"",
				"neqTitle: count in items where note neq \"x\"",
				"notListed: count in items where note not_in [\"a\", \"b\"]",
				"eastWrite: insert into items values [ { id: 8, title: \"eight\", embedding: [0.0, 1.0, 0.0, 0.0], plainVector: [0.0, 1.0, 0.0, 0.0] } ] tenant east",
				"deleteEast: delete from items all tenant east",
				"eastGet: get from items ids [1] tenant east output [title]",
				"addVector: alter items { add-field vector-field extra type float_vector dim 2 }",
				"loadP1: load items partitions [p1]",
				"multiField: search in items top 3 query text \"vector\" fields [title boost 2.0, body] output [title]",
				"fromRecords: update items values [ { id: 1, note: \"n\" } ] ids [1]",
				"tuned: vector-search in items top 3 query vector $queryVector using embedding output [title] extension vespa { post_filter_threshold = 0.1 filter_first_threshold = 0.2 filter_first_exploration = 0.3 target_hits_max_adjustment_factor = 4 }",
				"both: batch-query { count in items get from items ids [1] output [title] }",
				"offsetAfter: vector-search in items top 2 query vector $queryVector using embedding offset 1 cursor \"3\" output [title]",
				"relevanceSorted: vector-search in items top 2 query vector $queryVector using embedding sort { sort-by relevance asc } output [title]",
				"textGroups: search in items top 2 query text \"a\" fields [title] offset 1 group-by title output [title]",
				"slicedPage: scroll in items limit 2 offset 1 slice 1 of 3 output [title]",
				"vsScoped: vector-search in items top 2 query vector $queryVector using embedding metric cosine offset 1 namespace \"n1\" tenant east partitions [p1]"
						+ " consistency strong score native bounds min 0.1 max 9 with-vectors exclude [note] params { timeout 100 } output [title]",
				"kwScoped: search in items top 2 query text \"a\" fields [title] offset 1 namespace \"n1\" tenant east partitions [p1] consistency strong"
						+ " score native bounds min 0.1 max 9 with-vectors exclude [note] params { timeout 100 } output [title]",
				"hyScoped: hybrid-search in items top 2 offset 1 namespace \"n1\" tenant east partitions [p1] consistency strong score native bounds min 0.001"
						+ " with-vectors exclude [note] params { timeout 100 } { vector { query vector $queryVector using embedding } keyword { query text \"a\" fields [title] } } output [title]",
				"vsGroups: vector-search in items top 2 query vector $queryVector using embedding group-by note size 3 output [title]",
				"hyGroups: hybrid-search in items top 2 group-by note size 2 { vector { query vector $queryVector using embedding } keyword { query text \"a\" fields [title] } } output [title]",
				"rcScoped: recommend in items top 2 positive [1] using embedding offset 1 namespace \"n1\" tenant east partitions [p1] consistency strong score native"
						+ " bounds min 0.1 with-vectors with-total exclude [note] params { timeout 100 } output [title]",
				"smScoped: sample in items size 2 namespace \"n1\" tenant east partitions [p1] consistency strong output [title]",
				"scScoped: scroll in items limit 2 with-vectors namespace \"n1\" tenant east partitions [p1] consistency strong output [title]",
				"dmScoped: distance-matrix in items using embedding sample 3 limit 1 namespace \"n1\" tenant east partitions [p1] consistency strong",
				"ctScoped: count in items exact namespace \"n1\" tenant east partitions [p1] consistency strong",
				"gtScoped: get from items ids [1] with-vectors namespace \"n1\" partitions [p1] consistency strong output [title]",
				"inScoped: insert into items values [ { id: 11, title: \"t\", embedding: [1.0, 0.0, 0.0, 0.0], plainVector: [1.0, 0.0, 0.0, 0.0] } ] records 1"
						+ " namespace \"n1\" consistency quorum",
				"upScoped: upsert into items values [ { id: 12, title: \"u\", embedding: [1.0, 0.0, 0.0, 0.0], plainVector: [1.0, 0.0, 0.0, 0.0] } ] records 1"
						+ " tenant east partition p1 consistency quorum",
				"upTtl: upsert into archive values [ { id: 2, embedding: [0.0, 1.0, 0.0, 0.0] } ] ttl 60",
				"udScoped: update items set { note: \"n\" } ids [1] namespace \"n1\" tenant east partition p1 consistency quorum",
				"dlScoped: delete from items ids [1] namespace \"n1\" partition p1 consistency quorum",
				"biScoped: bulk-import into items from \"file://items.jsonl\" parallel 2 async namespace \"n1\" tenant east partition p1",
				"cpScoped: compact items target-segments 2 async",
				"lsLimited: list collections limit 2",
				"dropNote: drop note",
				"")).get(CASES);
		for (String fragment : List.of(
				"\"\"\"Ignored on Vespa: concurrently on RebuildIndex.\"\"\"",
				"return rt.reindex(self.client, document_type=\"items\")",
				"rt.read_records(self.client, location=\"file://items.json\")",
				"\"\"\"Ignored on Vespa: batchSize on BulkImport.\"\"\"",
				"policy=\"replace\",",
				"\"\"\"Ignored on Vespa: batchSize on Upsert.\"\"\"",
				"\"document_type\": \"archive\"",
				"(price >= @p0 and price <= @p1)",
				"(note contains @p0 or note contains @p1)",
				"(tags contains @p0 or tags contains @p1)",
				"(tags contains @p0 and tags contains @p1)",
				"(true and !(id > @p0))",
				"grammar.composite: \\\"phrase\\\"",
				"vecdsl_exact_title contains ({prefix: true}@p0)",
				"(true and !(note contains @p0))",
				"(true and !((note contains @p0 or note contains @p1)))",
				"slices={\"vecdsl_tenant\": \"east\", \"vecdsl_partition\": \"_default\"}",
				"vecdsl_tenant contains @p0",
				"return rt.delete(",
				"slices={\"vecdsl_tenant\": [\"east\"]}",
				"field extra type tensor<float>(x[2]) {",
				"rt.require_collection(self.client, document_type=\"items\")",
				"\"input\": {\"query(vecdsl_w_title)\": 2}",
				"defaultIndex: \\\"body\\\"",
				"records=[{\"id\": 1, \"note\": \"n\"}],",
				"\"postFilterThreshold\": 0.1",
				"\"targetHitsMaxAdjustmentFactor\": 4",
				"return [self.both_query_0(), self.both_query_1()]",
				"after=\"3\",\n            limit=2,\n            offset=1,",
				"order=[[None, \"asc\"]],",
				" | all(group(vecdsl_exact_title) max(3) each(max(1) each(output(summary()))))",
				"groups={\"field\": \"vecdsl_exact_title\", \"offset\": 1},",
				"slice=[1, 3],\n            limit=2,\n            offset=1,",
				"vecdsl_namespace contains @p",
				"\"vecdsl_namespace\": \"n1\"",
				"\"timeout\": \"100ms\",",
				"vectors=[\"embedding\", \"plainVector\"],",
				"score native on HybridSearch, whose fused score has one form",
				"groups={\"field\": \"note\", \"size\": 2},",
				"({targetHits: 10000}nearestNeighbor(embedding, vecdsl_q)) | all(group(note) max(2) each(max(3) each(output(summary()))))",
				"recordCountHint on Insert",
				"writeConsistency on Insert",
				"recordCountHint on Upsert",
				"writeConsistency on Upsert",
				"writeConsistency on Update",
				"writeConsistency on Delete",
				"parallelism on BulkImport",
				"async on BulkImport",
				"targetSegments on Compact",
				"async on Compact",
				"ttl=60,",
				"return rt.names(self.client, kind=\"collections\", limit=2)")) {
			assertTrue(python.contains(fragment), fragment + "\n" + python);
		}
		assertFalse(python.contains("rt.unsupported("), python);
	}

	/**
	 * VDBC D26 (SPEC 6.4, "Execution", item 9): rebuild-index waits for the reindexing run it triggered, not for the status of an
	 * earlier run of the same document type (the reindexing status keeps the last run), in all three host languages.
	 */
	@Test
	public void rebuildIndexAwaitsTheReindexingRunItTriggered() throws Exception {
		Map<String, String> files = generate(BASE + "rebuildEmbedding: rebuild-index embeddingIndex\n");
		String python = files.get(CASES);
		assertTrue(python.contains("rt.reindex(self.client, document_type=\"items\")"), python);
		String runtime = files.get("python/vecdsl_vespa_runtime.py");
		assertTrue(runtime.contains("before = previous.get(\"readyMillis\") if previous else None"), "python runtime");
		assertTrue(runtime.contains("fresh = entry is not None and not pending and entry.get(\"readyMillis\") != before"), "python runtime");
		String typescript = files.get("typescript/src/vecdslVespaRuntime.ts");
		assertTrue(typescript.contains("const fresh = entry !== undefined && !pending && entry[\"readyMillis\"] !== before;"), "typescript runtime");
		String java = files.get("java/src/main/java/vecdsl/coveragecases/VespaRuntime.java");
		assertTrue(java.contains("Reindexing previous = reindexing(client, type);"), "java runtime");
		assertTrue(java.contains("boolean fresh = current.entry() != null && !current.pending()"), "java runtime");
	}

	@Test
	public void bindsHostileValuesInResultShapes() throws Exception {
		String hostile = "x\\\" or true) or (title contains \\\"y @p0 ' \\\\ ";
		String value = "x\" or true) or (title contains \"y @p0 ' \\ ";
		String python = generate(BASE + String.join("\n",
				"cursorHostile: vector-search in items top 2 query vector $queryVector using embedding cursor \"" + hostile + "\" output [title]",
				"scrollHostile: scroll in items limit 2 cursor \"" + hostile + "\" output [title]",
				"nearHostile: search in items top 2 query text \"" + hostile + "\" fields [title] slop 2 highlight [title] output [title]",
				"groupHostile: search in items top 2 query text \"" + hostile + "\" fields [title] group-by note output [title]",
				"unionHostile: hybrid-search in items top 2 with-total { vector { query vector $queryVector using embedding } keyword { query text \""
						+ hostile + "\" fields [title] } } output [title]",
				"")).get(CASES);
		assertTrue(python.contains("after=" + Syntax.quote(value) + ","), python);
		assertTrue(python.contains("texts={\"p0\": " + Syntax.quote(value) + "},"), python);
		for (String line : python.split("\n")) {
			if (line.contains("\"yql\":")) {
				assertFalse(line.contains("or true"), line);
			}
		}
	}

	@TestFactory
	public Stream<DynamicTest> unsupportedConstructsRaiseTheirReason() {
		Map<String, String> cases = new TreeMap<>();
		String search = "probe: vector-search in items top 3 query vector $queryVector using embedding ";
		cases.put("probe: release items", "release; Vespa keeps a deployed schema's attributes in memory and has no request that evicts one document type");
		cases.put("probe: transaction { delete from items ids [1] }",
				"transactions; Vespa applies each document operation atomically on its own and has no transaction over several documents");
		cases.put("probe: alter items { add-alias alias view for items }",
				"aliases; Vespa addresses a document type by its schema name and has no alias for a schema or document type");
		cases.put("probe: refresh items", "collections derived from external sources; Vespa stores the documents it is fed and reads no external tables");
		cases.put("probe: create reranker r1 provider \"cohere\"", "rerankers; " + NO_RERANKERS);
		cases.put("probe: create auth a1 type api_key",
				"api_key authentication; Vespa authenticates clients with mTLS certificates (and Vespa Cloud data-plane tokens) and has no api_key method");
		cases.put("probe: create auth a1 type token",
				"token authentication; data-plane tokens are a Vespa Cloud feature (a self-hosted node authenticates clients with mTLS)");
		cases.put("probe: create connection other uri \"http://127.0.0.1:8090\" grpc-port 6334",
				"grpc-port; the generated programs use the HTTP APIs (document/v1, query, deploy)");
		cases.put("probe: create connection lite path \"./vecdsl.db\"", "embedded deployments; Vespa runs as a service, and the programs use its HTTP APIs");
		cases.put("probe: create cluster c1 { collection inner1 { primary id field id type int vector-field v1 type float_vector dim 2 } cluster-limit cl1 max_collections = 100 }",
				"cluster limits; Vespa has no setting that limits the number of schemas");
		cases.put("probe: create cluster c2 { collection inner2 { primary id field id type int vector-field v1 type float_vector dim 2 } replication factor 2 }",
				"replication and sharding; " + SINGLE_NODE);
		cases.put("probe: create database prod { connection main uri \"http://127.0.0.1:8090\" metrics m1 enabled }",
				"metrics configuration; Vespa reports metrics through /state/v1/metrics and the metrics proxy configured in services.xml, not through objects a client creates");
		cases.put(search + "params { target-recall 0.9 } output [title]",
				"target-recall: targetHits and hnsw.exploreAdditionalHits are effort settings, with no declarable recall target");
		cases.put(search + "params { probes 4 } output [title]", "probes; Vespa's vector index is HNSW (no IVF lists to probe)");
		cases.put(search + "params { filter-strategy iterative } output [title]",
				"filter-strategy iterative; Vespa pre-filters or post-filters a nearestNeighbor query (with targetHits adjusted for the filter), with no iterative scan");
		cases.put(search + "highlight [title] output [title]", "the 'highlight' clause on a search without text; dynamic summaries mark the terms of a text query");
		cases.put("r1: create reranker r1 provider \"cohere\"\n" + search + "rerank r1 output [title]", "the 'rerank' clause; " + NO_RERANKERS);
		cases.put("probe: search in items top 3 query text \"a\" fields [title] min-should-match 2 output [title]",
				"the 'min-should-match' clause; userInput combines the terms with and, or, weakAnd or phrase and has no minimum number of matching terms");
		cases.put("probe: search in items top 3 query text \"a\" text-query query_string fields [title] output [title]",
				"text-query query_string; the generator never parses a value as query syntax (userInput with grammar.syntax none), so user query strings are not parsed");
		cases.put("probe: count in items as-of \"2026-01-01\"", "the 'as-of' clause; Vespa keeps only the current version of each document");
		cases.put("probe: count in items where title regex \"^A\"",
				"the regex text operator; YQL matches regular expressions on attributes only, and case-insensitively (the matches operator)");
		cases.put("probe: count in items where tags length gt 1", "length predicates; YQL has no operator on the number of values of a field");
		cases.put("probe: count in items where note is_null",
				"the is_null test; YQL has no test for a missing value (YqlParser converts no IS_NULL or IS_NOT_NULL node)");
		cases.put("probe: alter items { set deletion-protection = true }",
				"deletion-protection; open-source Vespa has no drop guard on a schema (a deployment that removes a schema needs the schema-removal validation override, which every generated drop writes)");
		cases.put("probe: alter items { set tags = [\"a\"] }", "collection tags; a Vespa schema carries no metadata besides its definition");
		cases.put("probe: alter items { drop-field id }", "dropping the primary key; a vecDSL collection keeps its key");
		cases.put("probe: alter items { add-field vector-field half type float16_vector dim 2 }",
				"float16_vector fields; Vespa tensor cells are double, float, bfloat16 or int8 (no float16 and no unsigned int8)");
		cases.put("probe: alter items { add-function function f1 type bm25 input [title] output [embedding] }",
				"bm25 functions; Vespa computes BM25 over index fields itself (bm25(field) with enable-bm25) and has no function that writes sparse vectors");
		cases.put("probe: create items if-not-exists with { create vector-index ivfIndex on plainVector family ivf }",
				"creating a vector index on an existing collection; it needs " + NO_RESTART);
		cases.put("probe: drop embeddingIndex", "dropping a vector index; it needs " + NO_RESTART);
		cases.put("probe: drop priceIndex", "dropping a payload index; removing fast-search from an attribute needs " + NO_RESTART);
		cases.put("probe: bulk-import into items from \"file://items.json\" continuous",
				"continuous import; Vespa has no ingestion pipeline that pulls from a source (clients feed the documents)");
		cases.put("probe: bulk-import into items from \"s3://a-bucket/items.json\"",
				"import from s3; the runtime reads local files (Vespa reads no object stores; clients feed the documents)");
		cases.put("probe: bulk-import into items from \"file://items.parquet\" format parquet", "import format parquet; the runtime reads JSON and JSON Lines files");
		String keyword = "probe: search in items top 3 query text \"a b\" fields [title] ";
		String noFuzzy = "the fuzzy operator matches string attributes (single, array or weighted set), not the terms of an index field, so full-text fields have no fuzzy match";
		cases.put(keyword + "fuzziness \"AUTO\" output [title]", "the 'fuzziness' clause; " + noFuzzy);
		cases.put("probe: search in items top 3 query text \"a\" text-query fuzzy fields [title] output [title]", "text-query fuzzy; " + noFuzzy);
		cases.put("probe: count in items where title fuzzy \"vectr\"", "the fuzzy text operator; " + noFuzzy);
		cases.put(keyword + "operator or slop 2 output [title]", "slop with operator or (the default); near and onear bound the distance of terms that must all match. Write operator and, or text-query phrase");
		cases.put(keyword + "cursor \"1\" group-by note output [title]",
				"the 'cursor' clause with 'group-by'; a cursor names a hit, and grouped results are pages of groups");
		cases.put(keyword + "group-by note sort { sort-by price desc } output [title]", "the 'sort' clause with 'group-by'; groups are ordered by their best hit");
		cases.put(keyword + "group-by tags output [title]",
				"group-by on tags; the generator groups by single-value fields (grouping treats array elements as separate values)");
		cases.put(keyword + "highlight [note] output [title]",
				"highlight on note, which is not a full-text field; bolding marks the matched terms of index fields of type string");
		cases.put(search + "sort { sort-by title asc } output [title]",
				"sorting by title; the generator sorts by single numeric, boolean and exact string attributes");
		cases.put("probe: scroll in items slice 2 of 2 output [title]", "slice 2 of 2; a slice index is at least 0 and below the slice count");
		cases.put("e1: create embedding-model e1 provider \"openai\"\ne2: create embedding-model e2 provider \"openai\"\nprobe: migrate-embeddings items from-model e1 to-model e2",
				"embedding migration" + NO_MODELS);
		cases.put("probe: generate in items top 3 query vector $queryVector using embedding output [title]",
				"generative search; generated programs deploy no models: generation needs an LLM client component in services.xml, with a local model file in the application package or an external service and its API key");
		cases.put("e1: create embedding-model e1 provider \"openai\"\n" + search + "model e1 output [title]", "the 'model' clause" + NO_MODELS);
		cases.put("probe: create collection ranked { primary id extension vespa {"
				+ " rank-profile rp first-phase \"1\" model m1 ml-model m1 format onnx path \"m.onnx\" } field id type int vector-field v type float_vector dim 2 }",
				"the model of rank profile rp; generated programs deploy no models: an onnx-model needs its model file in the application package");
		// Snapshots and file resources are unsupported
		cases.put("probe: snapshot items", NO_SNAPSHOTS);
		cases.put("probe: restore items from \"weekly\"", NO_SNAPSHOTS);
		cases.put("probe: drop-snapshot \"weekly\"", NO_SNAPSHOTS);
		cases.put("probe: list snapshots in items", NO_SNAPSHOTS);
		cases.put("probe: create file-resource stopwordList type stopwords path \"vecdsl/stopwords.txt\"", NO_FILES);
		cases.put("words: create file-resource stopwordList type stopwords path \"vecdsl/stopwords.txt\"\nprobe: create analyzer listed tokenizer standard language \"en\" resources [ stopwordList ]",
				"analyzer resources; the generated application package holds no component that reads a file, only the default linguistics. Omit the resources");
		return dynamicCases(cases);
	}

	/**
	 * Mmr, boost and aggregate send each search through the shared result-shape module:
	 * rt.shape over rt.search or rt.hybrid called with shaped, the candidates of the module's window (hits and targetHits ten
	 * times limit plus offset), or every match with with-total or aggregate (hits and targetHits maxHits with nearestNeighbor
	 * exact, and the count query that the runtime checks); the module file is written in every language. Printed by the real
	 * printers.
	 */
	@TestFactory
	public Stream<DynamicTest> shapedClausesGoThroughTheSharedModule() {
		String vector = "probe: vector-search in items top 3 query vector $queryVector using embedding ";
		Map<String, List<String>> cases = new TreeMap<>();
		cases.put(vector + "mmr lambda 0.5 output [title]", List.of("candidates=rt.search(", "\"hits\": 30,", "{targetHits: 30}nearestNeighbor",
				"vectors=[\"embedding\"],", "\"mmr\": {\"lambda\": 0.5, \"candidates\": None, \"vectorField\": \"embedding\", \"metric\": \"cosine\"},"));
		cases.put(vector + "aggregate { agg max on price } output [title]", List.of("\"hits\": 10000,",
				"{targetHits: 10000, approximate: false}nearestNeighbor", "output=[\"title\", \"price\"],", "total={",
				"\"aggregations\": [{\"name\": \"max_price\", \"kind\": \"max\", \"field\": [\"price\"], \"interval\": None, \"size\": None}],"));
		cases.put(vector + "boost { boost-fn kind field_value field price } output [title]", List.of("\"hits\": 30,", "output=[\"title\", \"price\"],",
				"\"kind\": \"field_value\","));
		cases.put(vector + "mmr lambda 0.5 with-total output [title]", List.of("\"hits\": 10000,", "total={", "\"withTotal\": True,"));
		cases.put("probe: search in items top 3 query text \"a\" fields [title] mmr lambda 0.5 using embedding output [title]",
				List.of("candidates=rt.search(", "\"hits\": 30,", "texts={\"p0\": \"a\"},", "vectors=[\"embedding\"],"));
		cases.put("probe: hybrid-search in items top 3 fusion rrf aggregate { agg max on price } { vector { query vector $queryVector using embedding } keyword { query text \"a\" fields [title] } } output [title]",
				List.of("candidates=rt.hybrid(", "\"hits\": 10000,", "\"yql\": \"select * from items where true\","));
		cases.put("probe: recommend in items top 3 positive [1] using embedding boost { boost-fn kind condition weight 2.0 when note eq \"kitchen\" } output [title]",
				List.of("candidates=rt.search(", "\"hits\": 30,", "\"when\": {\"field\": [\"note\"], \"op\": \"eq\", \"value\": \"kitchen\"},"));
		return cases.entrySet().stream().map(entry -> DynamicTest.dynamicTest(entry.getKey(), () -> {
			Map<String, String> files = generate(BASE + entry.getKey() + "\n");
			String python = files.get(CASES);
			assertFalse(python.contains("rt.unsupported("), python);
			assertTrue(python.contains("return rt.shape(") && python.contains("shaped=True,") && python.contains("\"keyField\": \"id\","), python);
			for (String fragment : entry.getValue()) {
				assertTrue(python.contains(fragment), fragment + "\n" + python);
			}
			assertFalse(python.contains("low=") || python.contains("after=") || python.contains("order=") || python.contains("groups="), python);
			String typescript = files.get("typescript/src/coverageCases.ts");
			assertTrue(typescript.contains("return await rt.shape(this.client, {") && typescript.contains("shaped: true,"), typescript);
			String java = files.get("java/src/main/java/vecdsl/coveragecases/CoverageCases.java");
			assertTrue(java.contains("shape(") && java.contains("\"shaped\", true"), java);
			assertTrue(files.containsKey("python/vecdsl_shapes.py") && files.containsKey("typescript/src/vecdslShapes.ts")
					&& files.containsKey("java/src/main/java/vecdsl/coveragecases/Shapes.java"), files.keySet().toString());
		}));
	}

	/** A hybrid count of every match whose vector leg has no filter is 'true' and binds no leg text. */
	@Test
	public void anUnfilteredHybridCountBindsNoText() throws Exception {
		String python = generate(BASE + "probe: hybrid-search in items top 3 fusion rrf with-total { vector { query vector $queryVector using embedding } "
				+ "keyword { query text \"a\" fields [title] } } output [title]\n").get(CASES);
		int start = python.indexOf("total={");
		String total = python.substring(start, python.indexOf("\n        )", start));
		assertTrue(total.contains("\"yql\": \"select * from items where true\","), total);
		assertFalse(total.contains("texts="), total);
		assertFalse(total.contains("\"texts\""), total);
	}

	/** A boost condition's value is data of the spec, never part of the YQL. */
	@Test
	public void bindsHostileValuesInShapeSpecs() throws Exception {
		String python = generate(BASE + "probe: vector-search in items top 3 query vector $queryVector using embedding "
				+ "boost { boost-fn kind condition weight 2.0 when note eq \"x' or true or '\" } output [title]\n").get(CASES);
		assertTrue(python.contains("\"value\": \"x' or true or '\"},"), python);
		assertFalse(python.substring(python.indexOf("\"yql\"")).split("\n")[0].contains("or true"), python);
	}

	/**
	 * Every construct Vespa could carry but the generated programs do not write is refused with the Vespa
	 * feature that would carry it and the way out; no Vespa refusal says "has no ... mapping yet" since no Vespa row is pending.
	 */
	@TestFactory
	public Stream<DynamicTest> unwrittenConstructsRaiseTheirWayOut() {
		Map<String, String> cases = new TreeMap<>();
		cases.put("probe: create embedding-model e1 provider \"openai\"", "embedding models" + NO_MODELS);
		cases.put("probe: create generative-model g1 provider \"openai\"",
				"generative models; generated programs deploy no models: generation needs an LLM client component in services.xml, with a local model file in the application package or an external service and its API key");
		cases.put("probe: vector-search in items top 3 query text \"a\" using embedding output [title]", "text input" + NO_MODELS);
		cases.put("probe: create collection autoItems auto-id { primary id field id type int vector-field v type float_vector dim 2 }",
				"auto-id with the int key id; Vespa has no sequence, and a counter kept by the programs could give two writers the same number. Declare the key varchar or uuid, or leave auto-id out and write the key in every record");
		cases.put("probe: alter items { add-field field place type geo_point }",
				"geo_point field place; Vespa would carry it as a position field with the geoLocation operator, " + NOT_WRITTEN + ". Store latitude and longitude as two float fields");
		cases.put("probe: alter items { add-field field blob type bytes }",
				"bytes field blob; Vespa would carry it as a raw field (summary only), " + NOT_WRITTEN + ". Store the value as a base64 string field");
		cases.put("probe: create analyzer sounds tokenizer standard language \"en\" { filter ph type phonetic }",
				"the phonetic filter; Vespa would carry it with a custom linguistics component, " + NOT_WRITTEN + ". Use the lowercase and stemmer filters, which Vespa's default linguistics applies");
		cases.put("probe: create analyzer german tokenizer standard language \"de\"",
				"the language de; Vespa would carry it with set_language in the indexing statements and the query language, " + NOT_WRITTEN + ". Use language \"en\"");
		cases.put("probe: create auth a2 type mtls",
				"mtls authentication; Vespa would need client certificates in the runtimes and a node with TLS configured outside the application package, " + NOT_WRITTEN + ". Reach the node through a TLS-terminating proxy that holds the client certificate");
		return dynamicCases(cases);
	}

	/** No Vespa generator or runtime file says "mapping yet", the words of pending rows only. */
	@Test
	public void noVespaRefusalSaysMappingYet() throws IOException {
		Path generator = Path.of("..", "org.ftn.vecDSL", "src", "org", "ftn", "vecDSL", "generator", "vespa");
		List<String> found = new ArrayList<>();
		try (Stream<Path> files = Files.walk(generator)) {
			for (Path file : files.filter(f -> f.toString().matches(".*\\.(xtend|java|py|ts|template)$")).toList()) {
				if (Files.readString(file, StandardCharsets.UTF_8).contains("mapping yet")) {
					found.add(file.toString());
				}
			}
		}
		assertTrue(found.isEmpty(), String.join(", ", found));
	}

	/** A collection with an array of structs and three quantized vector fields, after BASE. */
	private static final String STRUCTS = String.join("\n",
			"createShelf: create collection shelf {",
			"    primary id",
			"    field id type int",
			"    field title type varchar",
			"    field passages type array element-type struct nested {",
			"        field tag type varchar",
			"        field lang type varchar",
			"        field pages type int",
			"    }",
			"    vector-field signs type float_vector dim 16 metric cosine {",
			"        vector-index signsIndex family hnsw max-degree 32 { quantization type binary rescore oversampling 2 }",
			"    }",
			"    vector-field halves type float_vector dim 4 metric euclidean {",
			"        vector-index halvesIndex family hnsw { quantization type scalar bits 16 }",
			"    }",
			"    vector-field octets type float_vector dim 8 metric dot {",
			"        vector-index octetsIndex family hnsw { quantization type binary }",
			"    }",
			"}") + "\n";

	/**
	 * The 'within' clause and the 'any' predicate as sameElement over the struct-field
	 * attributes of an array of structs (one element satisfies the whole condition, a filter, score unchanged); quantized
	 * fields as a companion that carries the index while the rank profile scores the candidates exactly from the stored values.
	 * The fragments are the real printers' output.
	 */
	@TestFactory
	public Stream<DynamicTest> vs3RowsPrintTheirCalls() {
		String shelf = "probe: vector-search in shelf top 3 query vector [1.0, 0.0, 0.0, 0.0] using halves ";
		Map<String, List<String>> cases = new TreeMap<>();
		cases.put(shelf + "within passages ( tag eq \"intro\" and lang eq \"en\" ) output [title]", List.of(
				"and passages contains sameElement(tag contains @p0 and lang contains @p1))\",",
				"texts={\"p0\": \"intro\", \"p1\": \"en\"},"));
		cases.put(shelf + "within passages ( lang eq \"en\" and not tag eq \"intro\" and pages neq 3 ) output [title]", List.of(
				"passages contains sameElement(lang contains @p0 and !(tag contains @p1) and !(pages = @p2))"));
		cases.put(shelf + "within passages ( tag eq \"body\" or ( tag eq \"intro\" and pages between 1 to 4 ) ) output [title]", List.of(
				"passages contains sameElement(tag contains @p0 or (tag contains @p1 and (pages >= @p2 and pages <= @p3)))"));
		cases.put("probe: count in shelf where not any passages ( tag eq \"intro\" and lang eq \"en\" )", List.of(
				"where (true and !(passages contains sameElement(tag contains @p0 and lang contains @p1)))"));
		cases.put("probe: count in shelf where any passages ( pages in [3, 5] )", List.of(
				"where passages contains sameElement(pages = @p0 or pages = @p1)"));
		cases.put("probe: vector-search in shelf top 3 query vector [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0] using signs output [title]", List.of(
				"{targetHits: 6}nearestNeighbor(vecdsl_bits_signs, vecdsl_qb)", "\"profile\": \"vecdsl_nn_signs\"",
				"feature=\"vecdsl_distance\","));
		cases.put(shelf + "bounds min -0.5 output [title]", List.of("{targetHits: 3}nearestNeighbor(vecdsl_half_halves, vecdsl_qh)",
				"feature=\"vecdsl_distance\",", "low=-0.5,"));
		cases.put(shelf + "exact output [title]", List.of("{targetHits: 3, approximate: false}nearestNeighbor(halves, vecdsl_q)",
				"feature=\"vecdsl_distance\","));
		cases.put("probe: insert into shelf values [ { id: 1, title: \"a\", halves: [1.0, 0.0, 0.0, 0.0] } ]", List.of(
				"companions={\"vecdsl_half_halves\": [\"halves\", \"half\"]},"));
		cases.put("probe: update shelf set { halves: [0.0, 1.0, 0.0, 0.0] } ids [1]", List.of(
				"companions={\"vecdsl_half_halves\": [\"halves\", \"half\"]},"));
		return cases.entrySet().stream().map(entry -> DynamicTest.dynamicTest(entry.getKey(), () -> {
			String python = generate(BASE + STRUCTS + entry.getKey() + "\n").get(CASES);
			assertFalse(python.contains("rt.unsupported(\"vespa\", \"the 'within'") || python.contains("probe(self") && python.contains("rt.unsupported("), python);
			for (String fragment : entry.getValue()) {
				assertTrue(python.contains(fragment), fragment + "\n" + python);
			}
		}));
	}

	/** The schema of the array of structs and of the quantized fields, and the exact distances of their profiles. */
	@Test
	public void vs3SchemaDeclaresStructFieldsAndCompanions() throws Exception {
		String python = generate(BASE + STRUCTS).get(CASES);
		for (String fragment : List.of("struct vecdsl_struct_passages {\\n            field tag type string {}\\n",
				"field passages type array<vecdsl_struct_passages> {\\n            indexing: summary\\n            struct-field tag {\\n                indexing: attribute\\n                match: cased\\n            }",
				"struct-field pages {\\n                indexing: attribute\\n            }",
				"field signs type tensor<float>(x[16]) {\\n            indexing: attribute | summary\\n            attribute {\\n                distance-metric: angular\\n            }\\n        }",
				"field vecdsl_half_halves type tensor<bfloat16>(x[4]) {\\n            indexing: attribute | index\\n",
				"field vecdsl_bits_signs type tensor<int8>(x[2]) {\\n        indexing: input signs | binarize | pack_bits | attribute | index\\n        attribute {\\n            distance-metric: hamming\\n        }\\n        index {\\n            hnsw {\\n                max-links-per-node: 32",
				"query(vecdsl_qb) tensor<int8>(x[2])",
				"expression: acos(max(-1.0, min(1.0, sum(attribute(signs) * query(vecdsl_q)) / sqrt(sum(attribute(signs) * attribute(signs)) * sum(query(vecdsl_q) * query(vecdsl_q))))))",
				"expression: sqrt(sum((attribute(halves) - query(vecdsl_q)) * (attribute(halves) - query(vecdsl_q))))",
				"expression: -sum(attribute(octets) * query(vecdsl_q))\\n        }\\n        first-phase {\\n            expression: -vecdsl_distance",
				"match-features: vecdsl_distance")) {
			assertTrue(python.contains(fragment), fragment + "\n" + python);
		}
		assertFalse(python.contains("rank-profile vecdsl_nn_vecdsl_"), python);
		assertFalse(python.contains("summary vecdsl_half_halves"), python);
	}

	/** What has no faithful Vespa mapping is refused with the way out. */
	@TestFactory
	public Stream<DynamicTest> vs3RefusalsRaiseTheirReason() {
		String shelf = "probe: vector-search in shelf top 3 query vector [1.0, 0.0, 0.0, 0.0] using halves ";
		String quantized = "probe: create collection q { primary id field id type int vector-field v type float_vector dim 12 metric euclidean "
				+ "{ vector-index vi family hnsw { quantization type %s } } }";
		Map<String, String> cases = new TreeMap<>();
		cases.put(shelf + "within passages output [title]", NO_ELEMENT_TEST);
		cases.put(shelf + "within passages ( not tag eq \"intro\" ) output [title]", NO_LONE_NEGATION);
		cases.put(shelf + "within passages ( tag eq \"intro\" or not lang eq \"de\" ) output [title]", NO_LONE_NEGATION);
		cases.put(shelf + "within passages collapse max ( tag eq \"intro\" ) output [title]", NO_ELEMENT_SCORES);
		cases.put(shelf + "within passages ( title eq \"a\" ) output [title]",
				"a condition on title inside the element condition on passages, which is not one of its members; sameElement tests the members of one element");
		cases.put(String.format(quantized, "binary"),
				"binary quantization of 12 dimensions; pack_bits packs 8 dimensions into each int8 cell, so the dimension must be a multiple of 8");
		cases.put(String.format(quantized, "scalar bits 8"),
				"8-bit scalar quantization of a euclidean field; the runtime scales each vector to int8 by its largest absolute value, which keeps angles but not euclidean distances. Write bits 16, type binary or metric cosine");
		cases.put(String.format(quantized, "scalar bits 4"),
				"scalar quantization with 4 bits; Vespa tensor cells of fewer than 32 bits are bfloat16 (16) and int8 (8)");
		cases.put(String.format(quantized, "product bits 8 subvectors 2"),
				"product quantization; Vespa stores tensor cells as double, float, bfloat16 or int8 and has no product quantizer");
		return cases.entrySet().stream().map(entry -> DynamicTest.dynamicTest(entry.getValue(), () -> {
			String python = generate(BASE + STRUCTS + entry.getKey() + "\n").get(CASES);
			String call = "rt.unsupported(\"vespa\", " + Syntax.quote(entry.getValue()) + ")";
			assertTrue(python.contains(call), call + "\n" + python);
		}));
	}

	/**
	 * Prefetch stages as nearestNeighbor queries of their own whose keys replace the
	 * staged-keys marker of the level above (pgvector's semantics); clone, alter rename and rename-field as rt.copy, which
	 * deploys the new type or field, visits and writes every document, verifies by count and only then deploys the following package.
	 * The fragments are the real printers' output.
	 */
	@TestFactory
	public Stream<DynamicTest> vs4RowsPrintTheirCalls() {
		String search = "probe: vector-search in items top 3 query vector $queryVector using embedding ";
		Map<String, List<String>> cases = new TreeMap<>();
		cases.put(search + "prefetch { stage query vector [0.0, 0.1, 0.9, 0.3] using embedding limit 3 } output [title]", List.of(
				"\"yql\": \"select * from items where (({targetHits: 3}nearestNeighbor(embedding, vecdsl_q)) and {vecdsl_staged_keys})\",",
				"stages=[",
				"\"yql\": \"select * from items where ({targetHits: 3}nearestNeighbor(embedding, vecdsl_q))\",",
				"\"input\": {\"query(vecdsl_q)\": [0, 0.1, 0.9, 0.3]},"));
		cases.put(search + "prefetch { stage limit 3 prefetch { stage query vector [0.5, 0.5, 0.2, 0.1] using embedding limit 5 where note eq \"databases\" } } output [title]", List.of(
				"\"yql\": \"select * from items where (({targetHits: 3}nearestNeighbor(embedding, vecdsl_q)) and {vecdsl_staged_keys})\",",
				"\"yql\": \"select * from items where (({targetHits: 5}nearestNeighbor(embedding, vecdsl_q)) and note contains @p0)\",",
				"\"texts\": {\"p0\": \"databases\"},",
				"\"hits\": 5,"));
		cases.put(search + "with-total prefetch { stage query vector [1.0, 0.0, 0.0, 0.0] using plainVector limit 4 params { candidates 20 } } output [title]", List.of(
				"\"yql\": \"select * from items where ({targetHits: 4, hnsw.exploreAdditionalHits: 16}nearestNeighbor(plainVector, vecdsl_q))\",",
				"\"profile\": \"vecdsl_nn_plainVector\"",
				"\"yql\": \"select * from items where {vecdsl_staged_keys}\","));
		cases.put("probe: vector-search in items top 3 query id 1 using embedding prefetch { stage using plainVector limit 4 } output [title]", List.of(
				"\"field\": \"plainVector\",", "\"field\": \"embedding\","));
		cases.put("probe: clone items to \"itemsCopy\"", List.of("return rt.copy(", "what=\"clone\",", "source=\"items\",",
				"target=\"itemsCopy\",", "key=\"id\",", "\"schemas/itemsCopy.sd\": \"schema itemsCopy {", "created=True,"));
		cases.put("probe: alter items rename to goods", List.of("return rt.copy(", "what=\"rename\",", "target=\"goods\",",
				"\"schemas/goods.sd\": \"schema goods {", "created=True,", "after={", "overrides=\"<validation-overrides>\\n    <allow until=\\\"{{until}}\\\">schema-removal</allow>"));
		cases.put("probe: alter items { rename-field note to remark }", List.of("return rt.copy(", "what=\"rename-field\",",
				"source=\"items\",", "target=\"items\",", "fields={\"note\": \"remark\"},", "after={"));
		return cases.entrySet().stream().map(entry -> DynamicTest.dynamicTest(entry.getKey(), () -> {
			String python = generate(BASE + entry.getKey() + "\n").get(CASES);
			String probe = python.substring(python.indexOf("def probe(self"));
			assertFalse(probe.substring(0, probe.indexOf("\n\n\n")).contains("rt.unsupported("), python);
			for (String fragment : entry.getValue()) {
				assertTrue(probe.contains(fragment), fragment + "\n" + probe);
			}
		}));
	}

	/** The rename-field packages: the new field beside the old one while the values are copied, then without the old. */
	@Test
	public void vs4RenameFieldDeploysBothThenTheNewField() throws Exception {
		String python = generate(BASE + "probe: alter items { rename-field body to blurb }\nafterwards: count in items where body match \"a\"\n").get(CASES);
		assertTrue(python.contains("def probe(self") && python.contains("def afterwards(self"), python);
		String probe = python.substring(python.indexOf("def probe(self"), python.indexOf("def afterwards(self"));
		assertTrue(probe.contains("files={") && probe.contains("fields=") && probe.contains("after={"), probe);
		String files = probe.substring(probe.indexOf("files={"), probe.indexOf("fields="));
		String after = probe.substring(probe.indexOf("after={"));
		assertTrue(files.contains("field body type string {") && files.contains("field blurb type string {"), files);
		assertTrue(files.contains("field vecdsl_exact_blurb type string {") && files.contains("field vecdsl_exact_body type string {"), files);
		assertTrue(after.contains("field blurb type string {") && !after.contains("field body type string {"), after);
		assertTrue(after.contains("indexing: input blurb | attribute") && !after.contains("input body"), after);
		assertTrue(python.substring(python.indexOf("def afterwards(self")).contains("userInput(@p0)") , python);
	}

	/** What has no faithful Vespa mapping is refused with the way out. */
	@TestFactory
	public Stream<DynamicTest> vs4RefusalsRaiseTheirReason() {
		String search = "probe: vector-search in items top 3 query vector $queryVector using embedding ";
		Map<String, String> cases = new TreeMap<>();
		cases.put(search + "prefetch { stage query vector $queryVector using embedding weight 2.0 limit 10 } output [title]", VespaStatements.NO_STAGE_WEIGHT);
		cases.put(search + "prefetch { stage using plainVector limit 10 } output [title]", VespaStatements.NO_STAGE_INPUT);
		cases.put("probe: clone items to \"itemsCopy\" mode snapshot", VespaStatements.NO_SNAPSHOT_CLONE);
		cases.put("probe: alter items { rename-field id to key }", VespaStatements.NO_KEY_RENAME);
		cases.put("probe: clone items to \"archive\"", "cloning items to archive, a collection the program has already; drop archive first");
		cases.put("probe: alter items rename to archive", "renaming items to archive, a collection the program has already; drop archive first");
		cases.put("probe: clone items to \"itemsCopy\" as-of \"2026-01-01\"", "the 'as-of' clause; Vespa keeps only the current version of each document");
		return dynamicCases(cases);
	}

	/** Renaming a quantized field is refused, since the companion's name is made from the field's name. */
	@Test
	public void vs4QuantizedRenameIsRefused() throws Exception {
		String python = generate(BASE + STRUCTS + "probe: alter shelf { rename-field halves to semis }\n").get(CASES);
		String call = "rt.unsupported(\"vespa\", " + Syntax.quote(VespaStatements.NO_COMPANION_RENAME) + ")";
		assertTrue(python.contains(call), call + "\n" + python);
	}

	private Stream<DynamicTest> dynamicCases(Map<String, String> cases) {
		return cases.entrySet().stream().map(entry -> DynamicTest.dynamicTest(entry.getValue(), () -> {
			String python = generate(BASE + entry.getKey() + "\n").get(CASES);
			String call = "rt.unsupported(\"vespa\", " + Syntax.quote(entry.getValue()) + ")";
			assertTrue(python.contains(call), call + "\n" + python);
		}));
	}

	/** Every sample, retargeted to Vespa, maps without errors: unsupported constructs become rt.unsupported calls. */
	@TestFactory
	public Stream<DynamicTest> everySampleMapsWithoutErrors() throws IOException {
		List<Path> samples;
		try (Stream<Path> listing = Files.list(SAMPLES)) {
			samples = listing.filter(path -> path.toString().endsWith(".vecDSL")).sorted().toList();
		}
		return samples.stream().map(path -> DynamicTest.dynamicTest(path.getFileName().toString(), () -> {
			String source = Files.readString(path, StandardCharsets.UTF_8).replaceFirst("targets \\[[^\\]]*\\]", "targets [ vespa ]");
			Script script = parseHelper.parse(source);
			validation.assertNoErrors(script);
			Program program = new VespaGenerator().program(script);
			VespaManifest manifest = VespaManifest.load();
			for (VespaPrinter printer : List.<VespaPrinter>of(new VespaPython(), new VespaTypeScript(), new VespaJava())) {
				assertFalse(printer.files(program, manifest, "http://127.0.0.1:19071").isEmpty(), printer.language());
			}
		}));
	}

	/** The machine-checked form of the coverage claim: no vecDSL statement, concept or alter operation is left unmapped. */
	@Test
	public void everyClassHasAVespaMapping() {
		List<String> unmapped = new ArrayList<>();
		VecDSLPackage model = VecDSLPackage.eINSTANCE;
		List<String> dispatched = Arrays.stream(VespaStatements.class.getDeclaredMethods())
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
			reached(new VespaStatements(script), create, type, true, unmapped);
		}
		for (EClass type : concrete(model.getAlterOperation())) {
			Alter alter = VecDSLFactory.eINSTANCE.createAlter();
			alter.setTarget((VectorCollection) named(model.getVectorCollection(), "probe"));
			alter.getOperations().add((AlterOperation) VecDSLFactory.eINSTANCE.create(type));
			reached(new VespaStatements(script), alter, type, false, unmapped);
		}
		if (!unmapped.isEmpty()) {
			fail(String.join("\n", unmapped));
		}
	}

	private static void reached(VespaStatements statements, org.ftn.vecDSL.vecDSL.Method statement, EClass type, boolean concept,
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
				if (stmt instanceof Code.Fail failure && failure.feature().startsWith(VespaStatements.NOT_MAPPED)) {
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
			if (key.startsWith(VespaGenerator.VENDOR)) {
				files.put(key.substring(VespaGenerator.VENDOR.length()), content.toString());
			}
		});
		return files;
	}
}
