/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.lang.invoke.MethodHandle;
import java.util.List;
import java.util.Map;

import org.ftn.vecdsl.vdbc.ProvenanceEntry;
import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;

/** spi.StatementPlan: produced by the core for one statement (SPEC 9.3). */
record Plan(int index, String label, String construct, StatementResult.Kind kind, Map<String, Object> ir,
		Map<String, StatementPlan.CollectionInfo> collections, List<String> parameters,
		List<ProvenanceEntry> provenance, MethodHandle compiled) implements StatementPlan {

	/** The statement's own collection (the collection of its IR node), else the first it refers to. */
	CollectionInfo collection() {
		Object own = ir.get("collection");
		if (own instanceof String name && collections.containsKey(name)) {
			return collections.get(name);
		}
		return collections.isEmpty() ? null : collections.values().iterator().next();
	}
}

