package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;

import org.eclipse.emf.common.util.URI;
import org.eclipse.xtext.diagnostics.Severity;
import org.eclipse.xtext.resource.XtextResource;
import org.eclipse.xtext.resource.XtextResourceSet;
import org.eclipse.xtext.testing.InjectWith;
import org.eclipse.xtext.testing.extensions.InjectionExtension;
import org.eclipse.xtext.util.CancelIndicator;
import org.eclipse.xtext.validation.CheckMode;
import org.eclipse.xtext.validation.IResourceValidator;
import org.eclipse.xtext.validation.Issue;
import org.ftn.vecDSL.editor.CoverageCheck;
import org.ftn.vecDSL.editor.TargetStatus;
import org.ftn.vecDSL.validation.VecDSLValidator;
import org.ftn.vecDSL.vecDSL.Script;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;
import com.google.inject.Provider;

/**
 * A word in the 'targets' list that is not a vendor id of the grammar (faiss, for example) is one validation
 * error at that word, naming it, through the resource validator the editor and the language server use (the language
 * server's injector, which binds the editor's resource validator with the coverage warnings); the coverage check of
 * the remaining targets still runs.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLIdeInjectorProvider.class)
public class TargetsLineTest {

	private static final String BODY = "\ncreate collection docs { primary id field id type int vector-field v type "
			+ "float_vector dim 2 metric cosine }\n";

	@Inject
	private Provider<XtextResourceSet> resourceSets;

	@Inject
	private IResourceValidator validator;

	private XtextResource load(String text) throws IOException {
		XtextResource resource = (XtextResource) resourceSets.get().createResource(URI.createURI("synthetic:/t.vecDSL"));
		resource.load(new ByteArrayInputStream(text.getBytes(StandardCharsets.UTF_8)),
				Map.of(XtextResource.OPTION_ENCODING, StandardCharsets.UTF_8.name()));
		return resource;
	}

	private List<Issue> errors(XtextResource resource) {
		return validator.validate(resource, CheckMode.ALL, CancelIndicator.NullImpl).stream()
				.filter(issue -> issue.getSeverity() == Severity.ERROR).toList();
	}

	@Test
	public void aWordThatIsNoVendorIdIsOneValidationErrorNamingIt() throws IOException {
		XtextResource resource = load("script s\ntargets [faiss]" + BODY);
		assertTrue(resource.getErrors().isEmpty(), resource.getErrors().toString());
		List<Issue> errors = errors(resource);
		assertEquals(1, errors.size(), errors.toString());
		Issue error = errors.get(0);
		assertEquals(VecDSLValidator.TARGETS_UNKNOWN, error.getCode());
		assertEquals(2, error.getLineNumber());
		assertEquals(10, error.getColumn());
		assertEquals("faiss".length(), error.getLength());
		assertTrue(error.getMessage().startsWith("unknown target 'faiss': not a vendor id (milvus, "),
				error.getMessage());
		assertEquals(List.of("faiss"), List.of(error.getData()));
		assertEquals(List.of(), TargetStatus.targets((Script) resource.getContents().get(0)));
	}

	@Test
	public void theOtherTargetsKeepTheirCoverageWarnings() throws IOException {
		XtextResource resource = load("script s\ntargets [lancedb, faiss]\ncreate collection docs { primary id "
				+ "field id type int field tags type array element-type varchar field-limit tagLimit array_len = 8 "
				+ "vector-field v type float_vector dim 2 metric cosine }\n");
		List<Issue> issues = validator.validate(resource, CheckMode.ALL, CancelIndicator.NullImpl);
		List<Issue> errors = issues.stream().filter(issue -> issue.getSeverity() == Severity.ERROR).toList();
		assertEquals(1, errors.size(), errors.toString());
		assertEquals(VecDSLValidator.TARGETS_UNKNOWN, errors.get(0).getCode());
		assertEquals(19, errors.get(0).getColumn());
		assertTrue(issues.stream().anyMatch(issue -> CoverageCheck.UNSUPPORTED.equals(issue.getCode())
				&& issue.getMessage().startsWith("unsupported on lancedb")), issues.toString());
	}

	@Test
	public void aDamagedListKeepsItsSyntaxError() throws IOException {
		XtextResource resource = load("script s\ntargets [lancedb faiss]" + BODY);
		List<Issue> errors = errors(resource);
		assertEquals(1, resource.getErrors().size(), resource.getErrors().toString());
		assertTrue(errors.stream().noneMatch(issue -> VecDSLValidator.TARGETS_UNKNOWN.equals(issue.getCode())),
				errors.toString());
		assertEquals(1, errors.size(), errors.toString());
	}

	@Test
	public void everyVendorIdIsAccepted() throws IOException {
		for (String vendor : List.of("milvus", "pinecone", "weaviate", "qdrant", "chroma", "pgvector", "redis",
				"mongodb", "oracledb", "elasticsearch", "opensearch", "vespa", "lancedb", "duckdb")) {
			XtextResource resource = load("script s\ntargets [" + vendor + "]" + BODY);
			assertEquals(List.of(), errors(resource), vendor);
		}
	}
}
