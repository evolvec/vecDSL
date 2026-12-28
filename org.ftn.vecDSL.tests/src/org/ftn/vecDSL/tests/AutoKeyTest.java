package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;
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
 * The keys of an auto-id collection: how each target generates them, the key types a target refuses, and the writes that
 * cannot leave the key to the target.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class AutoKeyTest {

	private static final List<String> HOSTS = List.of("python", "typescript", "java");
	/** Targets with sequences, and what the draw of a whole-number key and of a UUID contains. */
	private static final Map<String, List<String>> SEQUENCES = Map.of("pgvector", List.of("nextval(pg_get_serial_sequence(", "gen_random_uuid()"),
			"duckdb", List.of("nextval(", "uuid()"), "oracledb", List.of(".NEXTVAL", "SYS_GUID()"));
	/** Targets whose generated programs make the keys. */
	private static final List<String> MADE = List.of("elasticsearch", "opensearch", "mongodb", "weaviate", "redis", "vespa");
	private static final List<String> WITHOUT = List.of("qdrant", "chroma", "pinecone", "lancedb");
	private static final String INSERT = "probe: insert into items values [ { title: \"a\", v: [1.0, 0.0] } ]";
	private static final String IMPORT = "probe: bulk-import into items from \"file://items.%s\" format %s";
	private static final String AUTO = "auto-id";

	@Inject
	private ParseHelper<Script> parseHelper;

	private static String items(String key) {
		return items(key, " auto-id");
	}

	private static String items(String key, String autoId) {
		return "script s\nmade: create collection items" + autoId + " { primary id field id type " + key
				+ " field title type varchar vector-field v type float_vector dim 2 metric cosine }\n";
	}

	/** The program, without the runtime and the files of the deployment. */
	private String code(String vendor, String host, String text) throws Exception {
		XtextResource resource = (XtextResource) parseHelper.parse(text).eResource();
		assertEquals(List.of(), resource.getErrors(), text);
		return StatementCode.generate(resource, null, vendor, host, CancelIndicator.NullImpl).files().entrySet().stream()
				.filter(file -> file.getKey().matches(".*(^|/)(s\\.py|s\\.ts|S\\.java)")).map(Map.Entry::getValue).collect(Collectors.joining("\n"));
	}

	private void refused(String vendor, String text, String message) throws Exception {
		for (String host : HOSTS) {
			String code = code(vendor, host, text);
			assertTrue(code.contains(message), vendor + " " + host + " does not refuse: " + message + "\n" + code);
		}
	}

	private static Stream<String> generating() {
		return Stream.concat(Stream.concat(SEQUENCES.keySet().stream(), MADE.stream()), Stream.of("milvus")).sorted();
	}

	private interface Check {
		void on(String vendor) throws Exception;
	}

	private static Stream<DynamicTest> on(Stream<String> vendors, Check check) {
		return vendors.map(vendor -> DynamicTest.dynamicTest(vendor, () -> check.on(vendor)));
	}

	/** The argument that asks a runtime for keys, in the form of the host. */
	private static String autoId(String vendor, String host) {
		if (vendor.equals("vespa")) {
			return host.equals("python") ? "rt.write_keyed(" : "writeKeyed(";
		}
		return switch (host) {
			case "python" -> "auto_id=True";
			case "typescript" -> "auto_id: true";
			default -> "\"auto_id\", true";
		};
	}

	@TestFactory
	public Stream<DynamicTest> anInsertDrawsUuidsForTextKeys() {
		return on(generating().filter(vendor -> !vendor.equals("milvus")), vendor -> {
			for (String key : List.of("varchar", "varchar max-length 36", "text", "uuid")) {
				if (vendor.equals("vespa") && key.equals("text")) {
					continue; // no text key on Vespa, with or without auto-id
				}
				for (String host : HOSTS) {
					String code = code(vendor, host, items(key) + INSERT);
					assertFalse(code.contains("unsupported"), code);
					assertTrue(code.contains(SEQUENCES.containsKey(vendor) ? SEQUENCES.get(vendor).get(1) : autoId(vendor, host)), key + "\n" + code);
				}
			}
		});
	}

	@TestFactory
	public Stream<DynamicTest> aSequenceGivesWholeNumberKeys() {
		return on(SEQUENCES.keySet().stream(), vendor -> {
			for (String key : List.of("int", "bigint")) {
				for (String host : HOSTS) {
					String code = code(vendor, host, items(key) + INSERT);
					assertFalse(code.contains("unsupported"), code);
					assertTrue(code.contains(SEQUENCES.get(vendor).get(0)), code);
				}
			}
		});
	}

	@TestFactory
	public Stream<DynamicTest> withoutASequenceAWholeNumberKeyIsRefused() {
		return on(MADE.stream(), vendor -> {
			String message = "auto-id with the bigint key id; ";
			refused(vendor, items("bigint") + INSERT, message);
			refused(vendor, items("bigint"), message);
			refused(vendor, items("bigint"), "Declare the key varchar or uuid, or leave auto-id out and write the key in every record");
		});
	}

	@TestFactory
	public Stream<DynamicTest> aKeyThatCannotHoldAUuidIsRefused() {
		return on(generating().filter(vendor -> !vendor.equals("milvus")), vendor -> {
			refused(vendor, items("varchar max-length 35"), "auto-id with the key id, which is shorter than the 36 characters of a generated UUID");
		});
	}

	@TestFactory
	public Stream<DynamicTest> aWriteThatNeedsTheKeyOfTheWriterIsRefused() {
		return on(generating(), vendor -> {
			String records = "[ { title: \"a\", v: [1.0, 0.0] } ]";
			String own = "[ { id: \"k\", title: \"a\", v: [1.0, 0.0] } ]";
			refused(vendor, items("varchar") + "probe: upsert into items values " + records, "an upsert into the auto-id collection items");
			for (String policy : List.of("ignore", "update", "replace")) {
				refused(vendor, items("varchar") + "probe: insert into items values " + records + " on-conflict " + policy,
						"on-conflict " + policy + " for the auto-id collection items");
				refused(vendor, items("varchar") + IMPORT.formatted("json", "json") + " on-conflict " + policy,
						"on-conflict " + policy + " for the auto-id collection items");
			}
			refused(vendor, items("varchar") + "probe: insert into items values " + own, "a record with the key id for the auto-id collection items");
		});
	}

	@TestFactory
	public Stream<DynamicTest> aCollectionWithoutAutoIdIsWrittenAsBefore() {
		return on(generating().filter(vendor -> !vendor.equals("milvus")), vendor -> {
			for (String host : HOSTS) {
				String code = code(vendor, host, items("bigint", "") + "probe: insert into items values [ { id: 1, title: \"a\", v: [1.0, 0.0] } ]");
				assertFalse(code.contains("unsupported") || code.contains("auto_id") || code.toLowerCase().contains("keyed(") || code.toLowerCase().contains("nextval"), code);
			}
		});
	}

	@TestFactory
	public Stream<DynamicTest> theOtherTargetsRefuseAutoId() {
		return on(WITHOUT.stream(), vendor -> refused(vendor, items("varchar"), AUTO));
	}

	@Test
	public void theDropOfACollectionTakesItsSequenceWithIt() throws Exception {
		String drop = "probe: drop items if-exists";
		for (String host : HOSTS) {
			for (String vendor : List.of("duckdb", "oracledb")) {
				assertTrue(code(vendor, host, items("bigint") + drop).contains("DROP SEQUENCE IF EXISTS"), vendor);
				assertFalse(code(vendor, host, items("bigint", "") + drop).contains("SEQUENCE"), vendor);
			}
		}
	}

	@Test
	public void aFileReaderOnTheServerGivesNoKeys() throws Exception {
		refused("duckdb", items("varchar") + IMPORT.formatted("csv", "csv"), AUTO);
		refused("duckdb", items("varchar") + IMPORT.formatted("parquet", "parquet"), AUTO);
	}

	@Test
	public void weaviateKeepsAUuidKeyAsTextItCanSortBy() throws Exception {
		for (String host : HOSTS) {
			for (String autoId : List.of(" auto-id", "")) {
				String code = code("weaviate", host, items("uuid", autoId));
				assertTrue(code.contains("\"text\"") && !code.contains("\"uuid\""), code);
			}
		}
	}
}
