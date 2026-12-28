package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.stream.Collectors;

import org.eclipse.emf.ecore.EClass;
import org.eclipse.xtext.generator.GeneratorContext;
import org.eclipse.xtext.generator.GeneratorDelegate;
import org.eclipse.xtext.generator.IOutputConfigurationProvider;
import org.eclipse.xtext.generator.InMemoryFileSystemAccess;
import org.eclipse.xtext.generator.OutputConfiguration;
import org.eclipse.xtext.testing.InjectWith;
import org.eclipse.xtext.testing.extensions.InjectionExtension;
import org.eclipse.xtext.testing.util.ParseHelper;
import org.eclipse.xtext.testing.validation.ValidationTestHelper;
import org.ftn.vecDSL.generator.lancedb.LancedbGenerator;
import org.ftn.vecDSL.validation.VecDSLValidator;
import org.ftn.vecDSL.vecDSL.Script;
import org.ftn.vecDSL.vecDSL.VecDSLPackage;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;

/**
 * The target-independent rules WF-Null and WF-Candidates, and the
 * generator fixes of the null rule (Definition 7.20, SEMANTICS.md section 5). Each test fails without it.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class SemanticFixesTest {

	private static final String DOCS = "script t\ncreate collection docs { primary id field id type int field status type varchar nullable"
			+ " field level type int nullable vector-field type float_vector dim 3 }\n";
	private static final String VECTOR = "vector-search in docs top 100 query vector [0.1, 0.2, 0.3] ";
	private static final VecDSLPackage P = VecDSLPackage.eINSTANCE;

	@Inject
	private ParseHelper<Script> parseHelper;

	@Inject
	private ValidationTestHelper validation;

	@Inject
	private GeneratorDelegate generator;

	@Inject
	private IOutputConfigurationProvider outputConfigurations;

	private void error(String statements, EClass type, String code) throws Exception {
		validation.assertError(parseHelper.parse(DOCS + statements), type, code);
	}

	private void valid(String statements) throws Exception {
		validation.assertNoErrors(parseHelper.parse(DOCS + statements));
	}

	// WF-Null

	@Test
	public void eqNullIsRefused() throws Exception {
		error("count in docs where status eq null", P.getPredicate(), VecDSLValidator.CMP_NULL_LITERAL);
	}

	@Test
	public void neqNullIsRefused() throws Exception {
		error("count in docs where status neq null", P.getPredicate(), VecDSLValidator.CMP_NULL_LITERAL);
	}

	@Test
	public void orderedNullIsRefused() throws Exception {
		error("count in docs where level gt null", P.getPredicate(), VecDSLValidator.CMP_NULL_LITERAL);
	}

	@Test
	public void nullTestsStayValid() throws Exception {
		valid("count in docs where status is_null or level is_not_null");
	}

	@Test
	public void nullMessageNamesTheWayOut() throws Exception {
		Script script = parseHelper.parse(DOCS + "count in docs where status neq null");
		assertTrue(validation.validate(script).stream().anyMatch(issue -> VecDSLValidator.NULL_LITERAL_MESSAGE.equals(issue.getMessage())
				&& issue.getMessage().contains("use is_null or is_not_null")));
	}

	// WF-Candidates

	@Test
	public void candidatesBelowTopAreRefused() throws Exception {
		error(VECTOR + "params { candidates 40 } output *", P.getSearchParams(), VecDSLValidator.CANDIDATES_BELOW_TOP);
	}

	@Test
	public void candidatesBelowTopPlusOffsetAreRefused() throws Exception {
		error(VECTOR + "offset 10 params { candidates 100 } output *", P.getSearchParams(), VecDSLValidator.CANDIDATES_BELOW_TOP);
	}

	@Test
	public void candidatesEqualToTopAreValid() throws Exception {
		valid(VECTOR + "params { candidates 100 } output *");
		valid(VECTOR + "offset 10 params { candidates 110 } output *");
	}

	@Test
	public void unwrittenCandidatesAreValid() throws Exception {
		valid(VECTOR + "params { probes 4 } output *");
	}

	@Test
	public void candidatesMessageNamesTheNumbers() throws Exception {
		Script script = parseHelper.parse(DOCS + VECTOR + "params { candidates 40 } output *");
		assertTrue(validation.validate(script).stream().anyMatch(issue -> issue.getMessage().equals(
				"candidates 40 is below top 100 (plus offset 0); a search cannot return more records than its candidate pool. Raise candidates or omit it.")),
				validation.validate(script).toString());
	}

	@Test
	public void mmrCandidatesBelowTopAreRefused() throws Exception {
		error("vector-search in docs top 10 query vector [0.1, 0.2, 0.3] mmr lambda 0.5 candidates 5 output *", P.getMmrConfig(),
				VecDSLValidator.CANDIDATES_BELOW_TOP);
	}

	@Test
	public void mmrCandidatesAtTopAreValid() throws Exception {
		valid("vector-search in docs top 10 query vector [0.1, 0.2, 0.3] mmr lambda 0.5 candidates 10 output *");
	}

	@Test
	public void stageCandidatesBelowTheStageLimitAreRefused() throws Exception {
		error("vector-search in docs top 10 query vector [0.1, 0.2, 0.3] prefetch { stage query vector [0.1, 0.2, 0.3] limit 50"
				+ " params { candidates 20 } } output *", P.getSearchParams(), VecDSLValidator.CANDIDATES_BELOW_TOP);
	}

	// The null rule in the LanceDB generator

	@Test
	public void lancedbNegativeFormsAreTrueOnNull() throws Exception {
		String source = "script t\ntargets [ lancedb ]\ncreate connection local path \"d\"\n" + DOCS.substring("script t\n".length())
				+ "a: count in docs where status neq \"x\"\n"
				+ "b: count in docs where status not_in [\"x\", \"y\"]\n"
				+ "c: count in docs where not level gt 1\n";
		String text = lancedb(source);
		assertTrue(text.contains("`status` IS DISTINCT FROM 'x'"), text);
		assertTrue(text.contains("(`status` IN ('x', 'y')) IS NOT TRUE"), text);
		assertTrue(text.contains("(`level` > 1) IS NOT TRUE"), text);
		assertFalse(text.contains("NOT IN"), text);
		assertFalse(text.contains("`status` <> "), text);
	}

	// The null rule in the Milvus generator: explicit null tests on nullable fields, negation pushed to the leaves

	@Test
	public void milvusNegativeFormsAreTrueOnNull() throws Exception {
		String source = "script t\ntargets [ milvus ]\n" + DOCS.substring("script t\n".length())
				+ "a: count in docs where status neq \"x\"\n"
				+ "b: count in docs where status not_in [\"x\", \"y\"]\n"
				+ "c: count in docs where not level gt 1\n"
				+ "d: count in docs where not (status eq \"x\" and level neq 2)\n";
		String text = generated("milvus", source);
		assertTrue(text.contains("(status != \\\"x\\\" or status is null)") || text.contains("(status != \"x\" or status is null)"), text);
		assertTrue(text.contains("status not in [") && text.contains("] or status is null)"), text);
		assertTrue(text.contains("(not (level > 1) or level is null)"), text);
		assertTrue(text.contains("or level == 2)"), text);
		assertFalse(text.contains("filter=\"not ("), text);
	}

	// Pgvector never ignores the pool and never truncates top when it cannot see the index

	@Test
	public void pgvectorSetsThePoolWithoutAVisibleIndex() throws Exception {
		String source = "script t\ntargets [ pgvector ]\n" + DOCS.substring("script t\n".length())
				+ "a: vector-search in docs top 100 query vector [0.1, 0.2, 0.3] params { candidates 200 } output *\n"
				+ "b: vector-search in docs top 100 query vector [0.1, 0.2, 0.3] output *\n"
				+ "c: vector-search in docs top 1500 query vector [0.1, 0.2, 0.3] output *\n"
				+ "d: vector-search in docs top 10 query vector [0.1, 0.2, 0.3] params { candidates 1200 } output *\n";
		String text = generated("pgvector", source);
		assertFalse(text.contains("Ignored on pgvector: candidatePool"), text);
		assertTrue(text.contains("\"hnsw.ef_search\": \"200\""), text);
		assertTrue(text.contains("\"hnsw.ef_search\": \"100\""), text);
		assertTrue(text.contains("\"hnsw.ef_search\": \"1000\""), text);
		assertTrue(text.contains("candidates 1200 above 1000"), text);
	}

	private String lancedb(String source) throws Exception {
		return generated(LancedbGenerator.VENDOR, source);
	}

	private String generated(String vendor, String source) throws Exception {
		Script script = parseHelper.parse(source);
		validation.assertNoErrors(script);
		InMemoryFileSystemAccess fsa = new InMemoryFileSystemAccess();
		fsa.setOutputConfigurations(outputConfigurations.getOutputConfigurations().stream()
				.collect(Collectors.toMap(OutputConfiguration::getName, configuration -> configuration)));
		GeneratorContext context = new GeneratorContext();
		context.setCancelIndicator(() -> false);
		generator.generate(script.eResource(), fsa, context);
		return fsa.getTextFiles().entrySet().stream().filter(entry -> entry.getKey().startsWith(vendor) && entry.getKey().endsWith(".py"))
				.map(entry -> entry.getValue().toString()).collect(Collectors.joining("\n"));
	}
}
