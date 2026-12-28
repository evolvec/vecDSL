/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc.spi;

import java.util.function.Function;

/** Per-call context from the core (SPEC 9.1). */
public interface ExecutionContext {

	/** 0 for no limit. */
	long timeoutMillis();

	boolean nativeScore();

	boolean cancelled();

	Function<String, String> env();
}
