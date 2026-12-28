package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import java.util.regex.Pattern;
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
 * What every target refuses before execution, because the program would run and return wrong values without a message:
 * fields whose names a result already uses, whole numbers that a floating point number would round, and keyword searches
 * whose fields or typo tolerance the engine would drop.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class AdmissionTest {

	private static final List<String> HOSTS = List.of("python", "typescript", "java");
	private static final String ITEMS = "script s\nc: create collection items { primary sku field sku type varchar max-length 40"
			+ " field score type double field explanation type varchar max-length 40 field title type text full-text"
			+ " field body type varchar field stock type bigint field price type double"
			+ " vector-field v type float_vector dim 2 metric cosine }\n";
	private static final String VECTOR = "probe: vector-search in items top 3 query vector [1.0, 0.0] using v ";
	private static final String SCORE = "field score in the result";
	private static final String WIDE = "9007199254740993";

	@Inject
	private ParseHelper<Script> parseHelper;

	private String code(String vendor, String host, String text) throws Exception {
		XtextResource resource = (XtextResource) parseHelper.parse(text).eResource();
		assertEquals(List.of(), resource.getErrors(), text);
		return String.join("\n", StatementCode.generate(resource, null, vendor, host, CancelIndicator.NullImpl).files().values());
	}

	private void refused(String vendor, String text, String message) throws Exception {
		for (String host : HOSTS) {
			String code = code(vendor, host, text);
			assertTrue(code.contains(message), vendor + " " + host + " does not refuse: " + message + "\n" + code);
		}
	}

	private void admitted(String vendor, String text, String message) throws Exception {
		assertFalse(code(vendor, "python", text).contains(message), vendor + " refuses: " + text);
	}

	private static Stream<DynamicTest> everyVendor(Check check) {
		return Binary32Test.VENDORS.stream().map(vendor -> DynamicTest.dynamicTest(vendor, () -> check.on(vendor)));
	}

	private interface Check {
		void on(String vendor) throws Exception;
	}

	// names a result uses

	@TestFactory
	public Stream<DynamicTest> aFieldNamedScoreIsNotReturnedBesideTheSimilarity() {
		return everyVendor(vendor -> {
			for (String clauses : List.of("output [score]", "output *", "sort { sort-by score desc } output [title]",
					"group-by score size 1 output [title]")) {
				refused(vendor, ITEMS + VECTOR + clauses, SCORE);
			}
			for (String clauses : List.of("output [title]", "exclude [score] output *", "output [title] where score gt 1.0")) {
				admitted(vendor, ITEMS + VECTOR + clauses, SCORE);
			}
			admitted(vendor, ITEMS + "probe: get from items ids [\"a\"] output [score]", SCORE);
			admitted(vendor, ITEMS + "probe: scroll in items limit 5 sort { sort-by score asc } output [score]", SCORE);
		});
	}

	@TestFactory
	public Stream<DynamicTest> aNestedQueryIsChecked() {
		return everyVendor(vendor -> refused(vendor, ITEMS + "probe: batch-query { a: " + VECTOR.substring(7) + "output [score] }", SCORE));
	}

	@TestFactory
	public Stream<DynamicTest> anExplanationFieldIsReturnedByAPlainSearchOnly() {
		return everyVendor(vendor -> {
			admitted(vendor, ITEMS + VECTOR + "output [explanation]", "field explanation in the result");
			refused(vendor, ITEMS + VECTOR + "with-total output [explanation]", "field explanation in the result");
			refused(vendor, ITEMS + VECTOR + "explain output [explanation]", "field explanation in the result");
		});
	}

	@TestFactory
	public Stream<DynamicTest> aKeyNamedScoreIsNotReadAsTheSimilarity() {
		return everyVendor(vendor -> refused(vendor, "script s\nc: create collection items { primary score field score type varchar"
				+ " max-length 40 field title type varchar vector-field v type float_vector dim 2 metric cosine }\n" + VECTOR + "output [title]",
				SCORE));
	}

	@TestFactory
	public Stream<DynamicTest> aFieldNamedIdBesideAnotherKey() {
		String items = "script s\nc: create collection items { primary sku field sku type varchar max-length 40 field id type int"
				+ " vector-field v type float_vector dim 2 metric cosine }\n";
		String message = "field id in the result";
		return everyVendor(vendor -> {
			boolean ownName = List.of("elasticsearch", "opensearch", "mongodb").contains(vendor);
			boolean always = List.of("lancedb", "redis", "vespa").contains(vendor);
			String get = items + "probe: get from items ids [\"a\"] output [id]";
			if (ownName) {
				admitted(vendor, items + VECTOR + "output [id]", message);
			} else {
				refused(vendor, items + VECTOR + "output [id]", message);
			}
			if (always) {
				refused(vendor, get, message);
			} else {
				admitted(vendor, get, message);
			}
		});
	}

	// whole numbers

	@TestFactory
	public Stream<DynamicTest> aWholeNumberBeyondTheExactRangeIsWrittenExactlyOrRefused() {
		return everyVendor(vendor -> {
			for (String statement : List.of("probe: count in items where stock eq " + WIDE, "probe: count in items where stock in [1, " + WIDE + "]",
					"probe: insert into items values [ { sku: \"a\", stock: " + WIDE + ", v: [1.0, 0.0] } ]",
					"probe: update items set { stock: " + WIDE + " } ids [\"a\"]")) {
				for (String host : HOSTS) {
					String code = code(vendor, host, ITEMS + statement);
					assertFalse(code.contains("9007199254740992") || code.contains("9.007199254740992E15"), vendor + " " + host + "\n" + code);
					assertEquals(!List.of("qdrant", "milvus").contains(vendor), code.contains("the whole number " + WIDE), vendor + " " + host + "\n" + code);
				}
			}
			admitted(vendor, ITEMS + "probe: count in items where price gt " + WIDE, "the whole number " + WIDE);
			refused(vendor, ITEMS + "probe: count in items where stock eq 99999999999999999999", "which does not fit 64 bits");
		});
	}

	/** The shortest decimals of 2^60 and of its negative are other numbers than the doubles they stand for. */
	@TestFactory
	public Stream<DynamicTest> aWholeNumberEqualToTheShortestDecimalOfADoubleIsWrittenExactlyOrRefused() {
		return everyVendor(vendor -> {
			for (String number : List.of("1152921504606847000", "-1152921504606847000", "9007199254740993000")) {
				String neighbour = new java.math.BigDecimal(Double.parseDouble(number)).toPlainString();
				for (String statement : List.of("probe: count in items where stock eq " + number, "probe: count in items where stock in [1, " + number + "]",
						"probe: insert into items values [ { sku: \"a\", stock: " + number + ", v: [1.0, 0.0] } ]",
						"probe: update items set { stock: " + number + " } ids [\"a\"]")) {
					for (String host : HOSTS) {
						String code = code(vendor, host, ITEMS + statement);
						assertFalse(code.contains(neighbour), vendor + " " + host + "\n" + code);
						assertEquals(!List.of("qdrant", "milvus").contains(vendor), code.contains("the whole number " + number), vendor + " " + host + "\n" + code);
					}
				}
			}
			for (String exact : List.of("9007199254740992", "1000000000000000000", "4611686018427388000000")) {
				admitted(vendor, ITEMS + "probe: count in items where price gt " + exact, "the whole number " + exact);
			}
			admitted(vendor, ITEMS + "probe: count in items where stock eq 1000000000000000000", "the whole number 1000000000000000000");
		});
	}

	@Test
	public void eachHostWritesTheDigits() throws Exception {
		String text = ITEMS + "probe: count in items where stock eq " + WIDE;
		assertTrue(code("qdrant", "python", text).contains("\"value\": " + WIDE + "}"));
		assertTrue(code("qdrant", "typescript", text).contains("value: " + WIDE + "n"));
		assertTrue(code("qdrant", "java", text).contains("\"value\", " + WIDE + "L"));
	}

	@TestFactory
	public Stream<DynamicTest> aWholeNumberInTheExactRangeHasNoExponent() {
		return everyVendor(vendor -> {
			for (String host : HOSTS) {
				String code = code(vendor, host, ITEMS + VECTOR + "output [title] where stock eq 1500000000000001");
				assertTrue(code.contains("1500000000000001"), vendor + " " + host + "\n" + code);
			}
			String ids = code(vendor, "python", "script s\nc: create collection items { primary id field id type bigint"
					+ " vector-field v type float_vector dim 2 metric cosine }\nprobe: delete from items ids [1500000000000001]");
			assertTrue(ids.contains("1500000000000001"), vendor + " ids\n" + ids);
		});
	}

	@Test
	public void milvusJavaWritesALongLiteral() throws Exception {
		String code = code("milvus", "java", "script s\nc: create collection items { primary id field id type bigint"
				+ " vector-field v type float_vector dim 2 metric cosine }\nprobe: delete from items ids [3000000000]");
		assertTrue(code.contains("List.of(3000000000L)"), code);
	}

	// keyword searches

	@Test
	public void milvusSearchesOneTextField() throws Exception {
		String items = "script s\nc: create collection items { primary id field id type int field title type text field body type text"
				+ " vector-field v type float_vector dim 2 metric cosine vector-field ts type sparse_float_vector"
				+ " vector-field bs type sparse_float_vector function ft type bm25 input [title] output [ts]"
				+ " function fb type bm25 input [body] output [bs] }\n";
		String message = "a keyword search over several fields";
		String hybrid = "probe: hybrid-search in items top 3 fusion rrf { vector { query vector [1.0, 0.0] using v }"
				+ " keyword { query text \"red\" fields [%s] } } output [title]";
		refused("milvus", items + "probe: search in items top 3 query text \"red\" fields [title, body] output [title]", message);
		refused("milvus", items + String.format(hybrid, "title, body"), message);
		for (String field : List.of("title", "body")) {
			String search = code("milvus", "python", items + "probe: search in items top 3 query text \"red\" fields [" + field + "] output [title]");
			assertTrue(search.contains(field.equals("title") ? "\"ts\"" : "\"bs\""), search);
			admitted("milvus", items + String.format(hybrid, field), message);
		}
	}

	@Test
	public void lancedbChecksTheIndexBeforeAFuzzySearch() throws Exception {
		String search = ITEMS.replace("body type varchar", "body type text full-text")
				+ "probe: search in items top 3 query text \"rad\" fields [%s] fuzziness \"%s\" output [title]";
		Pattern index = Pattern.compile("index\"?[:,] \"title_fts\"");
		for (String host : HOSTS) {
			assertTrue(index.matcher(code("lancedb", host, String.format(search, "title", "1"))).find(), host);
			assertFalse(index.matcher(code("lancedb", host, String.format(search, "title", "0"))).find(), host);
		}
		refused("lancedb", String.format(search, "title, body", "1"), "fuzzy matching over several fields");
	}

	/** The field removal beside the refusals: a named vector is removed as one that the update sets to null. */
	@Test
	public void qdrantRemovesANamedVector() throws Exception {
		String code = code("qdrant", "python", ITEMS + "probe: update items ids [\"a\"] remove-fields [v, title]");
		assertTrue(code.contains("values={\"v\": None}") && code.contains("remove=[\"title\"]"), code);
	}
}
