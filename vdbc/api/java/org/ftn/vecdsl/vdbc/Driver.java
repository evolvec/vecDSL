/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

/** The application-facing view of a vendor driver (SPEC 6.2). */
public interface Driver {

	/** SPEC 4. */
	enum Conformance {
		CORE, EXECUTE, CONFORMANT
	}

	/** The vendor SDK: package, installed version, supported range. */
	record SdkInfo(String packageName, String installed, String supported) {
	}

	String vendor();

	String version();

	String vdbcVersion();

	String vecdslRange();

	SdkInfo sdk();

	Conformance conformance();

	Capabilities.DriverFeatures features();

	boolean accepts(String url);
}
