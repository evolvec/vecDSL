package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.stream.Collectors;
import java.util.stream.Stream;

import org.eclipse.xtext.generator.GeneratorContext;
import org.eclipse.xtext.generator.GeneratorDelegate;
import org.eclipse.xtext.generator.IOutputConfigurationProvider;
import org.eclipse.xtext.generator.InMemoryFileSystemAccess;
import org.eclipse.xtext.generator.OutputConfiguration;
import org.eclipse.xtext.testing.InjectWith;
import org.eclipse.xtext.testing.extensions.InjectionExtension;
import org.eclipse.xtext.testing.util.ParseHelper;
import org.eclipse.xtext.testing.validation.ValidationTestHelper;
import org.ftn.vecDSL.generator.common.FieldLimits;
import org.ftn.vecDSL.generator.elasticsearch.ElasticsearchIndex;
import org.ftn.vecDSL.generator.opensearch.OpenSearchIndex;
import org.ftn.vecDSL.vecDSL.Script;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.TestFactory;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;

/**
 * Field limits: (Weaviate, Chroma, Pinecone: max_size and max_items checked by the
 * runtime with Qdrant's messages, vector_dim equal to the dimension or refused, a write the runtime does not see refused),
 * (Elasticsearch, OpenSearch: max-length checked by the runtime, no ignore_above in the mapping),
 * (MongoDB: max_size checked by the runtime in UTF-8 bytes). Each case is a statement after the limited collection; a
 * generated case lists fragments of the Python program, a refused case the message of its refusal. Fragments are taken
 * from the printed output. Without the runtime check the limit would be dropped, changed or
 * written as ignore_above, or the statement was generated.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class FieldLimitsTest {

	private static final String CASES = "python/limit_cases.py";

	/** A collection with every limit kind the runtimes check. */
	private static final String LIMITED = String.join("\n",
			"createLimited: create collection limited {",
			"    primary id",
			"    field id type int",
			"    field body type varchar max-length 40 field-limit bodySize max_size = 20",
			"    field tags type array element-type varchar field-limit tagLimit array_len = 2",
			"    vector-field v type float_vector dim 2 field-limit dimLimit vector_dim = 2",
			"}", "");

	/** The connection of each vendor's coverage test (a program generates through its connection). */
	private static final Map<String, String> CONNECTIONS = Map.of(
			"weaviate", "connectLocal: create connection local uri \"http://localhost:8080\" grpc-port 50051",
			"chroma", "connectLocal: create connection local uri \"http://localhost:8000\"",
			"pinecone", "connectCloud: create connection cloudProject uri \"https://api.pinecone.io\" api-key env(\"VECDSL_PINECONE_API_KEY\")",
			"elasticsearch", "connectLocal: create connection local uri \"http://127.0.0.1:9200\" username \"elastic\" password env(\"VECDSL_ELASTICSEARCH_PASSWORD\")",
			"opensearch", "connectLocal: create connection local uri \"http://127.0.0.1:9201\" username \"admin\" password env(\"VECDSL_OPENSEARCH_PASSWORD\")",
			"mongodb", "connectLocal: create connection local uri \"mongodb://127.0.0.1:27017/?directConnection=true\" password env(\"VECDSL_MONGODB_PASSWORD\")");

	private static final String WRITES = String.join("\n",
			"ins: insert into limited values [ { id: 1, body: \"b\", tags: [\"a\"], v: [1.0, 0.0] } ]",
			"ups: upsert into limited values [ { id: 2, body: \"c\", tags: [\"a\", \"b\"], v: [0.0, 1.0] } ]",
			"setBody: update limited set { body: \"d\" } ids [1]",
			"fromRecords: update limited values [ { id: 2, body: \"e\" } ] ids [2]", "");

	@Inject
	private ParseHelper<Script> parseHelper;

	@Inject
	private ValidationTestHelper validation;

	@Inject
	private GeneratorDelegate generator;

	@Inject
	private IOutputConfigurationProvider outputConfigurations;

	@TestFactory
	public Stream<DynamicTest> weaviate() {
		return runtimeChecked("weaviate", "the runtime's dimension check",
				List.of("\"limits\": {\"body\": {\"max_length\": 40, \"max_size\": 20}, \"tags\": {\"max_items\": 2}, \"v\": {\"dim\": 2}},"));
	}

	@TestFactory
	public Stream<DynamicTest> chroma() {
		return runtimeChecked("chroma", "the collection's embedding dimension",
				List.of("\"limits\": {\"body\": {\"max_length\": 40, \"max_size\": 20}, \"tags\": {\"max_items\": 2}},"));
	}

	@TestFactory
	public Stream<DynamicTest> pinecone() {
		Map<String, String> refused = new TreeMap<>();
		refused.put("probe: bulk-import into limited from \"s3://vecdsl-public/limited/\" format json",
				"import from object storage into a collection whose fields carry limits (body, tags); Pinecone reads the files on the "
						+ "server, so the runtime cannot check the limits before the write. Import a local file (file://), which the runtime "
						+ "checks record by record");
		return Stream.concat(runtimeChecked("pinecone", "the index dimension",
				List.of("\"limits\": {\"body\": {\"max_length\": 40, \"max_size\": 20}, \"tags\": {\"max_items\": 2}, \"v\": {\"dim\": 2}},")),
				refusals("pinecone", refused));
	}

	@TestFactory
	public Stream<DynamicTest> elasticsearch() {
		return lengthChecked("elasticsearch");
	}

	@TestFactory
	public Stream<DynamicTest> opensearch() {
		return lengthChecked("opensearch");
	}

	@TestFactory
	public Stream<DynamicTest> mongodb() {
		Map<String, List<String>> generated = new TreeMap<>();
		generated.put("all writes", List.of("limits={\"body\": {\"max_size\": 20}}", "\"maxLength\": 20"));
		Map<String, String> refused = new TreeMap<>();
		refused.put("probe: create collection l1 { primary id field id type int field n type int field-limit l1 max_size = 4 vector-field v type float_vector dim 2 }",
				"max_size on int field n; the runtime measures the UTF-8 bytes of text values (varchar, text) only");
		refused.put("probe: create collection l6 { primary id field id type int field meta type json { field inner type varchar field-limit l6 max_size = 3 } vector-field v type float_vector dim 2 }",
				"field limits on sub-field inner; the runtime checks the limits of top-level fields before each write");
		return Stream.concat(generatedCases("mongodb", generated, 4, false), refusals("mongodb", refused));
	}

	/** Weaviate, Chroma, Pinecone: the layout of every write carries the limits; the helper's refusals with Qdrant's messages. */
	private Stream<DynamicTest> runtimeChecked(String vendor, String fixes, List<String> layout) {
		Map<String, List<String>> generated = new TreeMap<>();
		generated.put("all writes", layout);
		Map<String, String> refused = new TreeMap<>();
		refused.put("probe: create collection l1 { primary id field id type int field n type int field-limit l1 max_size = 4 vector-field v type float_vector dim 2 }",
				"max_size on int field n; the runtime measures the UTF-8 bytes of text values (varchar, text) only");
		refused.put("probe: create collection l2 { primary id field id type int field s type varchar field-limit l2 array_len = 4 vector-field v type float_vector dim 2 }",
				"array_len on s, which is not an array");
		refused.put("probe: create collection l3 { primary id field id type int field s type varchar field-limit l3 vector_dim = 4 vector-field v type float_vector dim 2 }",
				"vector_dim on payload field s");
		refused.put("probe: create collection l4 { primary id field id type int vector-field v type float_vector dim 2 field-limit l4 vector_dim = 8 }",
				"vector_dim 8 on vector field v of dim 2; " + fixes + " fixes the dimension, so a vector_dim limit must equal it");
		refused.put("probe: create collection l5 { primary id field id type int vector-field v type float_vector dim 2 field-limit l5 array_len = 2 }",
				"array_len on vector field v");
		refused.put("probe: alter limited { add-field field note type varchar field-limit noteSize max_size = 4 }", FieldLimits.ADDED_FIELD);
		return Stream.concat(generatedCases(vendor, generated, 4, false), refusals(vendor, refused));
	}

	/** Elasticsearch, OpenSearch: max-length is the runtime's max_length and the mapping has no ignore_above for it. */
	private Stream<DynamicTest> lengthChecked(String vendor) {
		// IGNORE_ABOVE keeps ignore_above beside the runtime check
		boolean kept = "elasticsearch".equals(vendor) ? ElasticsearchIndex.IGNORE_ABOVE : OpenSearchIndex.IGNORE_ABOVE;
		Map<String, List<String>> generated = new TreeMap<>();
		generated.put("all writes", List.of(kept ? "\"body\": {\"type\": \"keyword\", \"ignore_above\": 40}," : "\"body\": {\"type\": \"keyword\"},",
				"\"body\": {\"max_length\": 40, \"max_size\": 20}", "rt.check_limits(", "record={\"body\": \"d\"},"));
		Map<String, String> refused = new TreeMap<>();
		if (!kept) refused.put("probe: create collection l6 { primary id field id type int field meta type json { field inner type varchar max-length 3 } vector-field v type float_vector dim 2 }",
				"max-length on sub-field inner; the runtime checks the max-length of top-level fields before each write. Declare the limit on a top-level field, or drop it");
		return Stream.concat(generatedCases(vendor, generated, 0, kept), refusals(vendor, refused));
	}

	private Stream<DynamicTest> generatedCases(String vendor, Map<String, List<String>> generated, int expectedLimits,
			boolean ignoreAboveKept) {
		return generated.entrySet().stream().map(entry -> DynamicTest.dynamicTest(vendor + ": " + entry.getKey(), () -> {
			String python = program(vendor, LIMITED + WRITES);
			assertFalse(python.contains("rt.unsupported("), python);
			if (!ignoreAboveKept) assertFalse(python.contains("ignore_above"), python);
			for (String fragment : entry.getValue()) {
				assertTrue(python.contains(fragment), fragment + "\n" + python);
			}
			if (expectedLimits > 0) {
				long count = python.split(java.util.regex.Pattern.quote(entry.getValue().get(0)), -1).length - 1;
				assertTrue(count >= expectedLimits, count + " writes carry the limits\n" + python);
			}
		}));
	}

	private Stream<DynamicTest> refusals(String vendor, Map<String, String> cases) {
		return cases.entrySet().stream().map(entry -> DynamicTest.dynamicTest(vendor + ": " + entry.getValue(), () -> {
			String python = program(vendor, LIMITED + entry.getKey() + "\n");
			String call = "rt.unsupported(\"" + vendor + "\", \"" + entry.getValue() + "\")";
			assertTrue(python.contains(call), call + "\n" + python);
		}));
	}

	private String program(String vendor, String statements) throws Exception {
		Map<String, String> files = generate(vendor, statements);
		String python = files.get(CASES);
		if (python == null) {
			throw new AssertionError("no " + CASES + " among " + files.keySet());
		}
		return python;
	}

	private Map<String, String> generate(String vendor, String statements) throws Exception {
		Script script = parseHelper.parse("script limitCases\ntargets [ " + vendor + " ]\n" + CONNECTIONS.get(vendor) + "\n" + statements);
		validation.assertNoErrors(script);
		InMemoryFileSystemAccess fsa = new InMemoryFileSystemAccess();
		fsa.setOutputConfigurations(outputConfigurations.getOutputConfigurations().stream()
				.collect(Collectors.toMap(OutputConfiguration::getName, configuration -> configuration)));
		GeneratorContext context = new GeneratorContext();
		context.setCancelIndicator(() -> false);
		generator.generate(script.eResource(), fsa, context);
		Map<String, String> files = new TreeMap<>();
		fsa.getTextFiles().forEach((key, content) -> {
			if (key.startsWith(vendor)) {
				files.put(key.substring(vendor.length()), content.toString());
			}
		});
		return files;
	}
}
