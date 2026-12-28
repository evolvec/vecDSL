package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import java.util.Map;

import org.eclipse.xtext.resource.XtextResource;
import org.eclipse.xtext.testing.InjectWith;
import org.eclipse.xtext.testing.extensions.InjectionExtension;
import org.eclipse.xtext.testing.util.ParseHelper;
import org.eclipse.xtext.util.CancelIndicator;
import org.ftn.vecDSL.editor.StatementCode;
import org.ftn.vecDSL.vecDSL.Script;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;

/** max-length counts characters and max_size counts UTF-8 bytes on the two targets whose text columns count bytes by themselves. */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class TextLimitsTest {

	private static final List<String> HOSTS = List.of("python", "typescript", "java");
	private static final String NOTES = "script s\nparam rows : records\nc: create collection notes { primary id field id type int field title type varchar max-length 6"
			+ " field body type varchar field-limit bodySize max_size = 8 field both type varchar max-length 6 field-limit bothSize max_size = 10"
			+ " field long type varchar max-length 20000 field tags type array max-length 5 element-type varchar field-limit few array_len = 2"
			+ " vector-field v type float_vector dim 2 metric cosine }\n";

	@Inject
	private ParseHelper<Script> parseHelper;

	private String code(String vendor, String host, String text) throws Exception {
		XtextResource resource = (XtextResource) parseHelper.parse(text).eResource();
		assertEquals(List.of(), resource.getErrors(), text);
		Map<String, String> files = StatementCode.generate(resource, null, vendor, host, CancelIndicator.NullImpl).files();
		return String.join("\n", files.values());
	}

	private void contains(String code, String... fragments) {
		for (String fragment : fragments) {
			assertTrue(code.contains(fragment), fragment + "\n" + code);
		}
	}

	@Test
	public void milvusColumnsTakeFourBytesForEachCharacter() throws Exception {
		String code = code("milvus", "python", NOTES);
		contains(code, "field_name=\"title\", datatype=DataType.VARCHAR, max_length=24", "field_name=\"body\", datatype=DataType.VARCHAR, max_length=8",
				"field_name=\"both\", datatype=DataType.VARCHAR, max_length=10", "field_name=\"long\", datatype=DataType.VARCHAR, max_length=65535",
				"max_length=20");
	}

	@Test
	public void everyMilvusWriteChecksTheCharacters() throws Exception {
		String record = "{ id: 1, title: \"a\", body: \"b\", both: \"c\", long: \"d\", tags: [\"e\"], v: [1.0, 0.0] }";
		for (String statement : List.of("insert into notes values [ " + record + " ]", "upsert into notes values [ " + record + " ]",
				"insert into notes from-param $rows", "update notes set { title: \"b\" } ids [1]", "bulk-import into notes from \"file://../notes.jsonl\" format json")) {
			String text = NOTES + "probe: " + statement;
			contains(code("milvus", "python", text), "lengths={\"title\": 6, \"both\": 6, \"long\": 20000, \"tags\": 5}");
			contains(code("milvus", "typescript", text), "lengths: { title: 6, both: 6, long: 20000, tags: 5 }");
			contains(code("milvus", "java", text), "\"lengths\", args(\"title\", 6, \"both\", 6, \"long\", 20000, \"tags\", 5)");
		}
		String plain = "script s\nc: create collection p { primary id field id type int vector-field v type float_vector dim 2 metric cosine }\n"
				+ "probe: insert into p values [ { id: 1, v: [1.0, 0.0] } ]";
		assertFalse(code("milvus", "python", plain).contains("lengths="), "a collection without max-length");
	}

	@Test
	public void oracleCountsCharactersAndMeasuresTheColumn() throws Exception {
		for (String host : HOSTS) {
			String code = code("oracledb", host, NOTES).replace("\\\"", "'");
			contains(code, "'title' VARCHAR2(6 CHAR)", "'body' VARCHAR2(4000) CONSTRAINT 'bodySize' CHECK (LENGTHB('body') <= 8)",
					"'both' VARCHAR2(6 CHAR) CONSTRAINT 'bothSize' CHECK (LENGTHB('both') <= 10)");
			assertFalse(code.contains("JSON_SERIALIZE(JSON_SCALAR"), code);
		}
	}

	@Test
	public void oracleRefusesASizeItCannotMeasure() throws Exception {
		String table = "script s\nc: create collection notes { primary id field id type int field body %s vector-field v type float_vector dim 2 metric cosine }";
		for (String host : HOSTS) {
			contains(code("oracledb", host, String.format(table, "type varchar max-length 5000 field-limit bodySize max_size = 8")),
					"max_size on body, a field longer than 4000 characters");
			contains(code("oracledb", host, String.format(table, "type json field-limit bodySize max_size = 8")), "max_size on json field body");
		}
	}

	@Test
	public void aLanceDbCloneOwnsItsRows() throws Exception {
		for (Map.Entry<String, String> mode : Map.of("", "False", " mode snapshot", "False", " mode shallow", "True").entrySet()) {
			contains(code("lancedb", "python", NOTES.replaceAll(" max-length \\d+| field-limit \\w+ \\w+ = \\d+", "")
					+ "probe: clone notes to \"copy\"" + mode.getKey()), "shallow=" + mode.getValue());
		}
	}

	/** DuckDB's cast of a text to BLOB refuses bytes beyond ASCII; strlen counts the UTF-8 bytes of any text. */
	@Test
	public void duckDbMeasuresTheBytesOfAnyText() throws Exception {
		for (String host : HOSTS) {
			String code = code("duckdb", host, NOTES.replaceAll(" max-length \\d+", "")).replace("\\\"", "'");
			contains(code, "CHECK (strlen(CAST('body' AS VARCHAR)) <= 8)");
			assertFalse(code.contains("::BLOB"), code);
		}
	}

	/** max-length of a sub-field of an array of structs counts characters too: four bytes for each in the column, counted before a write. */
	@Test
	public void milvusCountsTheCharactersOfStructFields() throws Exception {
		String text = "script s\nc: create collection shelf { primary id field id type int field parts type array element-type struct "
				+ "{ field tag type varchar max-length 8 field pages type int } vector-field v type float_vector dim 2 metric cosine }\n"
				+ "probe: insert into shelf from-param $rows";
		text = text.replace("script s\n", "script s\nparam rows : records\n");
		contains(code("milvus", "python", text), "field_name=\"tag\", datatype=DataType.VARCHAR, max_length=32", "lengths={\"parts\": {\"tag\": 8}}");
		contains(code("milvus", "typescript", text), "max_length: 32", "lengths: { parts: { tag: 8 } }");
		contains(code("milvus", "java", text), "maxLength(32)", "\"lengths\", args(\"parts\", args(\"tag\", 8))");
	}

	/** A CSV cell is text, which Milvus takes for text fields only: a local CSV file is refused before anything runs; the server reads its own. */
	@Test
	public void milvusRefusesALocalCsvFile() throws Exception {
		for (String host : HOSTS) {
			for (String statement : List.of("\"file://../notes.csv\"", "\"file://../notes.txt\" format csv")) {
				contains(code("milvus", host, NOTES + "probe: bulk-import into notes from " + statement), "Convert the file to JSON Lines");
			}
			assertFalse(code("milvus", host, NOTES + "probe: bulk-import into notes from \"minio://minio:9000/a-bucket/notes.csv\" format csv").contains("JSON Lines, or"), host);
		}
	}

	/** Every TypeScript runtime reads the numbers of a file so that a whole number JavaScript would round is refused or kept as a BigInt. */
	@Test
	public void typeScriptReadsTheNumbersOfAFileExactly() throws Exception {
		for (String vendor : org.ftn.vecDSL.generator.VecDSLOutputConfigurationProvider.VENDORS) {
			String code = code(vendor, "typescript", "script s\nc: create collection p { primary id field id type int vector-field v type float_vector dim 2 metric cosine }");
			int start = code.indexOf("function readRecords(");
			String reader = code.substring(start, code.indexOf("\n}", start));
			assertTrue(reader.contains("exactJson(") && !reader.contains("JSON.parse("), vendor + "\n" + reader);
		}
	}
}
