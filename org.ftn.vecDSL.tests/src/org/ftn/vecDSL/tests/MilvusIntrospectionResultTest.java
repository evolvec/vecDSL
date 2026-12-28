package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import java.util.TreeMap;
import java.util.regex.Pattern;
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
import org.ftn.vecDSL.generator.milvus.MilvusGenerator;
import org.ftn.vecDSL.vecDSL.Script;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;

/**
 * D32: the Milvus runtime the generator writes for each host returns `await index` and `describe` as the
 * canonical keys of SPEC 9.3 plus the SDK's answer converted to JSON in "vendor", never an SDK object (which the Java
 * host wrote as its toString, "DescribeCollectionResp{...}"), and rounds result values once, at the end. The behaviour
 * itself is tested in each driver (D32Checks, d32.test.ts, test_driver.py); this test pins what the generator emits.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class MilvusIntrospectionResultTest {

	private static final Path SAMPLE = Path.of("samples", "milvus_demo.vecDSL");
	private static final String PYTHON = "python/vecdsl_milvus_runtime.py";
	private static final String TYPESCRIPT = "typescript/src/vecdslMilvusRuntime.ts";
	private static final String JAVA = "java/src/main/java/vecdsl/productcatalog/MilvusRuntime.java";

	@Inject
	private ParseHelper<Script> parseHelper;

	@Inject
	private ValidationTestHelper validation;

	@Inject
	private GeneratorDelegate generator;

	@Inject
	private IOutputConfigurationProvider outputConfigurations;

	@Test
	public void pythonRuntimeReturnsCanonicalKeysAndVendorJson() throws Exception {
		String runtime = generate().get(PYTHON);
		assertTrue(runtime.contains("def index_view(info: dict[str, Any]) -> dict[str, Any]:"), PYTHON);
		assertTrue(runtime.contains("def describe_view(vendor: dict[str, Any]) -> dict[str, Any]:"), PYTHON);
		assertTrue(runtime.contains("return {**index_view(info), \"vendor\": info}"), PYTHON);
		assertTrue(runtime.contains("vendor: dict[str, Any] = {\"collection\": _json(client.describe_collection(collection_name))}"), PYTHON);
		assertFalse(runtime.contains("result: dict[str, Any] = {\"collection\": client.describe_collection(collection_name)}"), PYTHON);
		assertTrue(runtime.contains("rounded = round(value, _DIGITS)"), PYTHON);
		assertTrue(runtime.contains("current_rows = _get_rows(client, collection_name, ids, [\"*\"], partition_names=scope)"),
				"update writes back unrounded rows");
	}

	@Test
	public void typescriptRuntimeReturnsCanonicalKeysAndVendorJson() throws Exception {
		String runtime = generate().get(TYPESCRIPT);
		assertTrue(runtime.contains("export function indexView(info: Row): Row {"), TYPESCRIPT);
		assertTrue(runtime.contains("export function describeView(vendor: Row): Row {"), TYPESCRIPT);
		assertTrue(runtime.contains("return { ...indexView(info), vendor: info };"), TYPESCRIPT);
		assertTrue(runtime.contains("const vendor: Row = { collection: toJson(ok(await client.describeCollection("), TYPESCRIPT);
		assertTrue(runtime.contains("export function round<T>(item: T): T {"), TYPESCRIPT);
		assertTrue(runtime.contains("? await fetchRows(client, { collection_name: args.collection_name, ids, output_fields: [\"*\"]"),
				"update writes back unrounded rows");
	}

	@Test
	public void javaRuntimeNeverReturnsAnSdkObject() throws Exception {
		String runtime = generate().get(JAVA);
		assertTrue(runtime.contains("public static Map<String, Object> indexView(Map<?, ?> info) {"), JAVA);
		assertTrue(runtime.contains("public static Map<String, Object> describeView(Map<String, Object> vendor) {"), JAVA);
		assertTrue(runtime.contains("public static Object jsonOf(Object item) {"), JAVA);
		assertTrue(runtime.contains("jsonOf(client.describeCollection(DescribeCollectionReq.builder().collectionName(collection).build()))"), JAVA);
		// the SDK objects that reached the host before D32: never put into a result as they are
		assertFalse(Pattern.compile("args\\(\"collection\",\\s*client\\.describeCollection").matcher(runtime).find(), JAVA);
		assertFalse(Pattern.compile("put\\(\"stats\", client\\.getCollectionStats").matcher(runtime).find(), JAVA);
		assertFalse(Pattern.compile("indexes\\.put\\(name, client\\.describeIndex").matcher(runtime).find(), JAVA);
		assertTrue(runtime.contains("setScale(DIGITS, RoundingMode.HALF_EVEN)"), JAVA);
	}

	private Map<String, String> generate() throws Exception {
		Script script = parseHelper.parse(Files.readString(SAMPLE, StandardCharsets.UTF_8));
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
