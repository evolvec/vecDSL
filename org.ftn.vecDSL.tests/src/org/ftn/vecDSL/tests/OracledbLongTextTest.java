package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.eclipse.xtext.resource.XtextResource;
import org.eclipse.xtext.testing.InjectWith;
import org.eclipse.xtext.testing.extensions.InjectionExtension;
import org.eclipse.xtext.testing.util.ParseHelper;
import org.eclipse.xtext.util.CancelIndicator;
import org.ftn.vecDSL.editor.StatementCode;
import org.ftn.vecDSL.generator.Refusals;
import org.ftn.vecDSL.vecDSL.Script;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;

/**
 * Text fields longer than the 4000 bytes of an Oracle VARCHAR2 column are stored as CLOB: created, written, filtered,
 * searched and returned; what a CLOB column cannot do (order, group, a list of values, a key or an ordinary index) is refused
 * for the statement that asks for it.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class OracledbLongTextTest {

	private static final String REASON = ", a field longer than 4000 characters; Oracle stores it as CLOB, which has no ordering or equality "
			+ "index. Use a max-length of at most 4000 or a full_text index";

	@Inject
	private ParseHelper<Script> parseHelper;

	private StatementCode.Code generate(String members, String statements) throws Exception {
		XtextResource resource = (XtextResource) parseHelper.parse("script longText\nversion \"1.0\"\nparam big : text\n\n"
				+ "makeDocs: create collection docs {\n    primary id\n    field id type int\n    field body type varchar max-length 9000 "
				+ "default \"none\" full-text\n    field title type varchar max-length 4000\n"
				+ "    field note type varchar max-length 5000\n    vector-field v type float_vector dim 2 metric cosine\n" + members + "}\n" + statements).eResource();
		assertEquals(List.of(), resource.getErrors());
		return StatementCode.generate(resource, null, "oracledb", "python", CancelIndicator.NullImpl);
	}

	private static String text(StatementCode.Code code) {
		return String.join("\n", code.files().values()).replace("\\\"", "\"");
	}

	@Test
	public void aLongFieldIsAClobColumnWithItsLengthChecked() throws Exception {
		StatementCode.Code code = generate("", "");
		String text = text(code);
		assertEquals(List.of(), code.refusals());
		assertTrue(text.contains("\"body\" CLOB"), text);
		assertTrue(text.contains("CHECK (LENGTH(\"body\") <= 9000)"), text);
		assertTrue(text.contains("\"title\" VARCHAR2(4000 CHAR)"), text);
	}

	@Test
	public void recordsAreReadAsClobAndAValueThatDoesNotFitIsAnError() throws Exception {
		String text = text(generate("", "fill: upsert into docs values [ { id: 1, body: $big, title: \"t\", v: [1.0, 0.0] } ]\n"));
		assertTrue(text.contains("CLOB PATH '$.\"body\"' ERROR ON ERROR NULL ON EMPTY"), text);
		assertTrue(text.contains("VARCHAR2(4000) PATH '$.\"title\"' ERROR ON ERROR NULL ON EMPTY"), text);
		assertTrue(text.contains("ELSE TO_CLOB('none') END"), text);
	}

	@Test
	public void filtersUseTheOperationsAClobColumnHas() throws Exception {
		StatementCode.Code code = generate("", """
				same: scroll in docs limit 5 output [id] where body eq $big
				differs: scroll in docs limit 5 output [id] where body neq $big
				starts: scroll in docs limit 5 output [id] where body prefix "ab"
				holds: scroll in docs limit 5 output [id] where body like "%b%"
				words: search in docs top 3 query text "storage" fields [body] output [id, body]
				""");
		String text = text(code);
		assertEquals(List.of(), code.refusals());
		assertTrue(text.contains("WHERE DBMS_LOB.COMPARE(t.\"body\", TO_CLOB(:1)) = 0 "), text);
		assertTrue(text.contains("WHERE CASE WHEN DBMS_LOB.COMPARE(t.\"body\", TO_CLOB(:1)) = 0 THEN 1 ELSE 0 END = 0 "), text);
		assertTrue(text.contains("WHERE INSTR(t.\"body\", :1) = 1 "), text);
		assertTrue(text.contains("WHERE t.\"body\" LIKE :1 "), text);
		assertTrue(text.contains("CONTAINS(t.\"body\", :1, 1) > 0"), text);
	}

	@Test
	public void whatAClobColumnCannotDoIsRefusedForItsStatement() throws Exception {
		StatementCode.Code code = generate("", """
				listed: scroll in docs limit 5 output [id] where body in ["a"]
				above: scroll in docs limit 5 output [id] where body gt "a"
				sorted: scroll in docs limit 5 sort { sort-by body asc } output [id]
				grouped: vector-search in docs top 3 query vector [1.0, 0.0] using v group-by body size 1 output [id]
				counted: vector-search in docs top 3 query vector [1.0, 0.0] using v aggregate { agg terms on body } output [id]
				plain: scroll in docs limit 5 output [id, body]
				""");
		Map<String, String> refused = new LinkedHashMap<>();
		for (Refusals.Refusal refusal : code.refusals()) {
			refused.put(refusal.statement().getName(), refusal.feature());
		}
		assertEquals(Map.of("listed", "in on body" + REASON, "above", "gt on body" + REASON, "sorted", "sort on body" + REASON, "grouped",
				"group-by on body" + REASON, "counted", "aggregations on body" + REASON), refused);
	}

	@Test
	public void aLongFieldWithAnOrdinaryIndexIsRefused() throws Exception {
		List<Refusals.Refusal> refusals = generate("    payload-index noteIndex on note kind keyword\n", "").refusals();
		assertEquals(List.of("a keyword index on note" + REASON), refusals.stream().map(Refusals.Refusal::feature).toList());
	}

	/** A text inside a json, struct or array value has no declared length, so it may be longer than the VARCHAR2 that JSON_VALUE returns by default. */
	@Test
	public void aLongTextInsideJsonIsReadWholeOrIsAnErrorButNeverNull() throws Exception {
		String members = "    field meta type struct { field note type text }\n    field tags type array element-type varchar\n";
		StatementCode.Code code = generate(members, """
				same: scroll in docs limit 5 output [id] where meta.note eq "a"
				listed: scroll in docs limit 5 output [id] where meta.note in ["a", "b"]
				above: scroll in docs limit 5 output [id] where meta.note gt "a"
				missing: scroll in docs limit 5 output [id] where meta.note is_null
				empty: scroll in docs limit 5 output [id] where meta.note is_empty
				holds: scroll in docs limit 5 output [id] where meta.note like "%b%"
				starts: scroll in docs limit 5 output [id] where meta.note prefix "ab"
				sized: scroll in docs limit 5 output [id] where meta.note length gt 5000
				sorted: scroll in docs limit 5 sort { sort-by meta.note asc } output [id]
				tagged: scroll in docs limit 5 output [id] where tags contains_any ["a"]
				every: scroll in docs limit 5 output [id] where tags contains_all ["a"]
				counted: vector-search in docs top 3 query vector [1.0, 0.0] using v aggregate { agg terms on tags } output [id]
				untag: update docs set { tags: ["a"] } ids [1] array-remove [tags]
				""");
		String text = text(code);
		assertEquals(List.of(), code.refusals());
		String varchar = "JSON_VALUE(t.\"meta\", '$.\"note\"' RETURNING VARCHAR2(4000)";
		String clob = "JSON_VALUE(t.\"meta\", '$.\"note\"' RETURNING CLOB)";
		String strict = " ERROR ON ERROR NULL ON EMPTY";
		assertTrue(text.contains("WHERE " + varchar + ") = :1"), text);
		assertTrue(text.contains("WHERE " + varchar + ") IN (SELECT v FROM JSON_TABLE(:1, '$[*]' COLUMNS (v VARCHAR2(4000) PATH '$'" + strict + ")))"), text);
		assertTrue(text.contains("WHERE " + varchar + strict + ") > :1"), text);
		assertTrue(text.contains("WHERE " + varchar + " DEFAULT 'long' ON ERROR NULL ON EMPTY) IS NULL"), text);
		assertTrue(text.contains("WHERE (" + clob + " IS NULL OR LENGTH(" + clob + ") = 0)"), text);
		assertTrue(text.contains("WHERE " + clob + " LIKE :1"), text);
		assertTrue(text.contains("WHERE INSTR(" + clob + ", :1) = 1"), text);
		assertTrue(text.contains("WHERE LENGTH(" + clob + ") > :1"), text);
		assertTrue(text.contains("ORDER BY " + varchar + strict + ")"), text);
		assertTrue(text.contains("COLUMNS (e VARCHAR2(4000) PATH '$'" + strict + ")) x WHERE"), text);
		assertTrue(text.contains("COLUMNS (e VARCHAR2(4000) PATH '$'" + strict + ")) x)"), text);
		assertTrue(text.contains("COLUMNS (v VARCHAR2(4000) PATH '$'" + strict + ")) e"), text);
		assertTrue(text.contains("COLUMNS (p FOR ORDINALITY, v VARCHAR2(4000) PATH '$'" + strict + "))"), text);
	}
}
