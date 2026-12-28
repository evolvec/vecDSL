/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc.spi;

import java.util.List;

/** A vendor client adopted or opened by the driver (SPEC 9.1). */
public interface Session {

	boolean owned();

	/** The vendor's own client: what Connection.unwrap() returns. */
	Object client();

	/** The client object of the generated runtime library, which the generated methods take (StatementPlan.compiled). */
	Object runtimeClient();

	/** The session settings the driver changed on a wrapped client (a subset of features().sessionSettings()). */
	List<String> settings();
}
