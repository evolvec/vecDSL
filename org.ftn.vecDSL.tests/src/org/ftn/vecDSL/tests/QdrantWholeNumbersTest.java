package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;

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

/**
 * Qdrant stores whole numbers of 64 bits and finds them by equality, but compares ranges as 64-bit floating point numbers. A range
 * whose bound such a number would round is refused: at generation when the bound is written, by the runtime when it is a parameter.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class QdrantWholeNumbersTest {

	private static final List<String> HOSTS = List.of("python", "typescript", "java");
	private static final String ITEMS = "script s\nparam big : int\nc: create collection items { primary id field id type int field n type bigint"
			+ " field price type double vector-field v type float_vector dim 2 metric cosine }\nprobe: count in items where ";

	@Inject
	private ParseHelper<Script> parseHelper;

	private StatementCode.Code generate(String host, String condition) throws Exception {
		XtextResource resource = (XtextResource) parseHelper.parse(ITEMS + condition).eResource();
		assertEquals(List.of(), resource.getErrors(), condition);
		return StatementCode.generate(resource, null, "qdrant", host, CancelIndicator.NullImpl);
	}

	@Test
	public void aWrittenBoundThatWouldBeRoundedIsRefused() throws Exception {
		for (String host : HOSTS) {
			for (String condition : List.of("n gt 9007199254740993", "n lte -9007199254740993", "n between 1 to 9007199254740993")) {
				StatementCode.Code code = generate(host, condition);
				assertEquals(1, code.refusals().size(), condition);
				assertTrue(code.refusals().get(0).feature().endsWith("compare with eq or in, or keep such numbers in a varchar field"), condition);
			}
			for (String condition : List.of("n gt 9007199254740991", "n eq 9007199254740993", "price gt 9007199254740993")) {
				assertEquals(List.of(), generate(host, condition).refusals(), condition);
			}
		}
	}

	@Test
	public void aBoundParameterIsMarkedForTheRuntime() throws Exception {
		for (String host : HOSTS) {
			String mark = host.equals("typescript") ? "whole: true" : host.equals("java") ? "\"whole\", true" : "\"whole\": True";
			assertTrue(program(host, "n gt $big").contains(mark), host);
			for (String condition : List.of("n eq $big", "price gt $big", "n gt 5")) {
				assertFalse(program(host, condition).contains(mark), host + " " + condition);
			}
		}
	}

	/** The program file, without the runtime library. */
	private String program(String host, String condition) throws Exception {
		return String.join("\n", generate(host, condition).files().entrySet().stream().filter(file -> !file.getKey().contains("untime"))
				.map(java.util.Map.Entry::getValue).toList());
	}
}
