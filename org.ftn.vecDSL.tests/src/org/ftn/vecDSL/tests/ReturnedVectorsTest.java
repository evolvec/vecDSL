package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import java.util.regex.Matcher;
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
import org.junit.jupiter.api.TestFactory;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;

/**
 * The vectors a statement returns: with-vectors adds the vector fields to the fields that output names, a vector field that
 * output names comes back without it, and exclude drops a vector field also under with-vectors (SEMANTICS.md section 4,
 * ResultShape).
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class ReturnedVectorsTest {

	private static final List<String> HOSTS = List.of("python", "typescript", "java");
	/** The targets whose collections hold two vector fields. */
	private static final List<String> VENDORS = List.of("duckdb", "elasticsearch", "lancedb", "milvus", "mongodb", "opensearch", "oracledb",
			"pgvector", "qdrant", "redis", "vespa", "weaviate");
	private static final String ITEMS = "script s\nc: create collection items { primary id field id type int field g type varchar max-length 9"
			+ " vector-field emba type float_vector dim 2 metric cosine vector-field embb type float_vector dim 2 metric cosine }\n";

	@Inject
	private ParseHelper<Script> parseHelper;

	private String probe(String vendor, String host, String statement) throws Exception {
		XtextResource resource = (XtextResource) parseHelper.parse(ITEMS + "probe: " + statement).eResource();
		assertEquals(List.of(), resource.getErrors(), statement);
		String code = String.join("\n", StatementCode.generate(resource, null, vendor, host, CancelIndicator.NullImpl).files().values());
		String pattern = switch (host) {
			case "python" -> "def probe\\([^\\n]*\\n(.*?)\\n\\ndef ";
			case "typescript" -> "async probe\\([^\\n]*\\n(.*?)\\n  \\}\\n";
			default -> "public [^\\n]* probe\\([^\\n]*\\n(.*?)\\n    \\}\\n";
		};
		Matcher method = Pattern.compile(pattern, Pattern.DOTALL).matcher(code);
		assertTrue(method.find(), code);
		return method.group(1);
	}

	private interface Check {
		void on(String vendor, String host) throws Exception;
	}

	private Stream<DynamicTest> each(Check check) {
		return VENDORS.stream().flatMap(vendor -> HOSTS.stream().map(host -> DynamicTest.dynamicTest(vendor + ", " + host,
				() -> check.on(vendor, host))));
	}

	/** Whether the code returns the field: LanceDB returns every vector field with vectors true. */
	private static boolean returns(String code, String vendor, String field) {
		if (vendor.equals("lancedb") && Pattern.compile("vectors\"?[=:,]? ?[Tt]rue").matcher(code).find()) {
			return true;
		}
		String request = code.replaceAll("\"?excludes\"?[=:,] ?(List\\.of\\(|list\\(|\\[)[^\\])]*[\\])]", "").replaceAll("vectors\"?[=:,] ?(Map\\.of|args|\\{)[^)}]*[)}]", "");
		return Pattern.compile("\\b" + field + "\\b").matcher(request).find();
	}

	@TestFactory
	public Stream<DynamicTest> withVectorsAddsTheVectorFieldsToTheOutput() {
		return each((vendor, host) -> {
			String code = probe(vendor, host, "get from items ids [1] with-vectors output [g]");
			assertTrue(returns(code, vendor, "emba") && returns(code, vendor, "embb"), code);
			String without = probe(vendor, host, "get from items ids [1] output [g]");
			assertFalse(returns(without, vendor, "emba") || returns(without, vendor, "embb"), without);
		});
	}

	@TestFactory
	public Stream<DynamicTest> excludeDropsAVectorFieldUnderWithVectors() {
		return each((vendor, host) -> {
			String code = probe(vendor, host, "vector-search in items top 3 query vector [1.0, 0.0] using emba with-vectors exclude [embb] output [g]");
			assertTrue(returns(code, vendor, "emba"), code);
			assertFalse(returns(code, vendor, "embb"), code);
		});
	}

	@TestFactory
	public Stream<DynamicTest> aNamedVectorFieldComesBackWithoutTheClause() {
		return HOSTS.stream().map(host -> DynamicTest.dynamicTest(host, () -> {
			String code = probe("elasticsearch", host, "get from items ids [1] output [g, embb]");
			assertTrue(Pattern.compile("vectors\"?[=:,] ?[Tt]rue").matcher(code).find() && returns(code, "elasticsearch", "embb")
					&& !returns(code, "elasticsearch", "emba"), code);
		}));
	}
}
