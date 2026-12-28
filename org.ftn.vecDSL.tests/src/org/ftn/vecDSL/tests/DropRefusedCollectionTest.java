package org.ftn.vecDSL.tests;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeSet;

import org.eclipse.xtext.resource.XtextResource;
import org.eclipse.xtext.testing.InjectWith;
import org.eclipse.xtext.testing.extensions.InjectionExtension;
import org.eclipse.xtext.testing.util.ParseHelper;
import org.eclipse.xtext.util.CancelIndicator;
import org.ftn.vecDSL.editor.StatementCode;
import org.ftn.vecDSL.generator.Refusals;
import org.ftn.vecDSL.generator.VecDSLOutputConfigurationProvider;
import org.ftn.vecDSL.vecDSL.Script;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;

import com.google.inject.Inject;

/**
 * Dropping a collection needs its name only. A target that refuses to create the declaration still drops the
 * collection, which another program or an earlier version of this one may have left on the server.
 */
@ExtendWith(InjectionExtension.class)
@InjectWith(VecDSLInjectorProvider.class)
public class DropRefusedCollectionTest {

	/** Members of a declaration that some target refuses. */
	private static final Map<String, String> DECLARATIONS = new LinkedHashMap<>();
	static {
		String vector = " vector-field v type float_vector dim 4 metric ";
		DECLARATIONS.put("dot", "field id type int" + vector + "dot");
		DECLARATIONS.put("floatKey", "field id type float" + vector + "cosine");
		DECLARATIONS.put("geo", "field id type int field place type geo_point" + vector + "cosine");
		DECLARATIONS.put("image", "field id type int field picture type image" + vector + "cosine");
		DECLARATIONS.put("unsigned", "field id type int vector-field v type uint8_vector dim 4 metric euclidean");
		DECLARATIONS.put("longKey", "field id type varchar max-length 70000" + vector + "cosine");
		DECLARATIONS.put("jaccard", "field id type int" + vector + "jaccard");
	}

	@Inject
	private ParseHelper<Script> parseHelper;

	@Test
	public void aRefusedCreateLeavesTheDropsAlone() throws Exception {
		List<String> problems = new ArrayList<>();
		TreeSet<String> refusing = new TreeSet<>();
		for (Map.Entry<String, String> declaration : DECLARATIONS.entrySet()) {
			XtextResource resource = (XtextResource) parseHelper.parse("script drops\nversion \"1.0\"\n\ndropOld: drop things if-exists\n\n"
					+ "makeThings: create collection things {\n primary id " + declaration.getValue() + "\n}\n\ndropThings: drop things\n").eResource();
			assertEquals(List.of(), resource.getErrors(), declaration.getKey());
			for (String vendor : VecDSLOutputConfigurationProvider.VENDORS) {
				for (Refusals.Refusal refusal : StatementCode.generate(resource, null, vendor, null, CancelIndicator.NullImpl).refusals()) {
					if (refusal.statement().getName().equals("makeThings")) {
						refusing.add(vendor);
					} else {
						problems.add(vendor + " " + refusal.host() + " " + refusal.statement().getName() + " of " + declaration.getKey() + ": "
								+ refusal.feature());
					}
				}
			}
		}
		assertEquals(List.of(), problems);
		assertTrue(refusing.containsAll(List.of("duckdb", "elasticsearch", "mongodb", "opensearch", "oracledb", "pgvector", "redis", "vespa")),
				"targets that refuse a declaration: " + refusing);
	}
}
