/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc.spi;

import org.ftn.vecdsl.vdbc.Driver;

/** SPEC 9.1. javaMin is a Java version above the minimum of SPEC 5, item 7, when the SDK requires one, else null. */
public record Descriptor(String vendor, String driverVersion, String vdbcVersion, String vecdslRange,
		Driver.SdkInfo sdk, Driver.Conformance conformance, String javaMin) {
}
