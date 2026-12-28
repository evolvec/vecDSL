package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import java.util.Map;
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
 * Whole numbers beyond 2^53 - 1 on Milvus: every digit reaches the program as a key, in a bigint field or array and in a filter
 * on them, in every host; in any other place the number is refused. The keys of an auto-id collection are such numbers.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class MilvusWholeNumbersTest {

	private static final List<String> HOSTS = List.of("python", "typescript", "java");
	/** The first number a double rounds, a key a Milvus server generated, the bounds of 64 bits, and one equal to a double's shortest decimal. */
	private static final List<String> NUMBERS = List.of("9007199254740993", "-9007199254740993", "471396613845947751",
			"9223372036854775807", "-9223372036854775808", "1152921504606847000");
	private static final String ITEMS = "script s\nparam big : int = 9007199254740993\nc: create collection items { primary id field id type bigint"
			+ " field n type bigint nullable field ns type array element-type bigint field-limit few array_len = 4 field j type json nullable"
			+ " field t type int8 field price type double vector-field v type float_vector dim 2 metric cosine }\n";
	private static final String REFUSED = "in this place, where a 64-bit floating point number would round it";

	@Inject
	private ParseHelper<Script> parseHelper;

	private String code(String host, String text) throws Exception {
		XtextResource resource = (XtextResource) parseHelper.parse(text).eResource();
		assertEquals(List.of(), resource.getErrors(), text);
		Map<String, String> files = StatementCode.generate(resource, null, "milvus", host, CancelIndicator.NullImpl).files();
		return String.join("\n", files.values());
	}

	@TestFactory
	public Stream<DynamicTest> everyDigitReachesTheProgram() {
		return NUMBERS.stream().flatMap(number -> Stream.of("probe: get from items ids [%s] output [n]", "probe: update items set { n: 1 } ids [%s]",
				"probe: update items set { n: %s } ids [1]", "probe: update items set { ns: [%s] } ids [1] array-append [ns]",
				"probe: delete from items ids [%s]", "probe: recommend in items top 2 positive [%s] using v output [n]",
				"probe: vector-search in items top 2 query id %s using v output [n]",
				"probe: insert into items values [ { id: %s, n: 1, ns: [1], t: 1, price: 1.0, v: [1.0, 0.0] } ]",
				"probe: upsert into items values [ { id: 1, n: 1, ns: [2, %s], t: 1, price: 1.0, v: [1.0, 0.0] } ]",
				"probe: count in items where id eq %s", "probe: count in items where n in [1, %s]", "probe: count in items where n not_in [%s]",
				"probe: count in items where n between %1$s to %1$s", "probe: count in items where ns contains %s",
				"probe: delete from items limit 2 where n gt %s")
				.map(statement -> String.format(statement, number)).map(statement -> DynamicTest.dynamicTest(statement, () -> {
					for (String host : HOSTS) {
						String code = code(host, ITEMS + statement);
						assertTrue(code.contains(number), host + "\n" + code);
						assertFalse(code.contains(REFUSED), host + "\n" + code);
					}
				})));
	}

	@TestFactory
	public Stream<DynamicTest> aPlaceThatRoundsRefusesTheNumber() {
		return Stream.of("probe: insert into items values [ { id: 1, n: 1, ns: [1], j: 9007199254740993, t: 1, price: 1.0, v: [1.0, 0.0] } ]",
				"probe: update items set { j: [1, 9007199254740993] } ids [1]", "probe: update items set { t: 9007199254740993 } ids [1]",
				"probe: count in items where path \"j.a\" eq 9007199254740993", "probe: count in items where n eq $big",
				"probe: vector-search in items top 2 query vector [1.0, 0.0] using v boost { boost-fn kind decay field n decay gauss"
						+ " origin 9007199254740993 scale 20 } output [n]")
				.map(statement -> DynamicTest.dynamicTest(statement, () -> {
					for (String host : HOSTS) {
						String code = code(host, ITEMS + statement);
						assertTrue(code.contains("the whole number 9007199254740993 " + REFUSED), host + "\n" + code);
					}
				}));
	}

	@Test
	public void aNumberOutsideSixtyFourBitsIsRefused() throws Exception {
		for (String number : List.of("9223372036854775808", "-9223372036854775809", "9223372036854776000")) {
			for (String host : HOSTS) {
				String code = code(host, ITEMS + "probe: get from items ids [" + number + "] output [n]");
				assertTrue(code.contains("which does not fit 64 bits"), host + " " + number + "\n" + code);
			}
		}
	}

	@Test
	public void aFloatingPointFieldTakesTheNumberAsBefore() throws Exception {
		for (String host : HOSTS) {
			String code = code(host, ITEMS + "probe: count in items where price gt 9007199254740993");
			assertFalse(code.contains("the whole number 9007199254740993"), host + "\n" + code);
		}
	}

	/** Each host writes a 64-bit literal of its own; the Node SDK takes the default of a field as text. */
	@Test
	public void eachHostWritesItsLiteral() throws Exception {
		String get = ITEMS + "probe: get from items ids [471396613845947751] output [n]";
		assertTrue(code("python", get).contains("ids=[471396613845947751]"), code("python", get));
		assertTrue(code("typescript", get).contains("ids: [471396613845947751n]"), code("typescript", get));
		assertTrue(code("java", get).contains("List.of(471396613845947751L)"), code("java", get));
		String table = ITEMS + "c2: create collection more { primary id field id type int field n type bigint default 9007199254740993"
				+ " vector-field v type float_vector dim 2 metric cosine }";
		assertTrue(code("python", table).contains("default_value=9007199254740993"), code("python", table));
		assertTrue(code("typescript", table).contains("default_value: \"9007199254740993\""), code("typescript", table));
		assertTrue(code("java", table).contains("9007199254740993L"), code("java", table));
	}
}
