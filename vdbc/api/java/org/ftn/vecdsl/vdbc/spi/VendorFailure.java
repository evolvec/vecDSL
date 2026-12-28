/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc.spi;

/** A vendor error mapped to a VDBC code (VE, VN or VT), with the vendor's data preserved (SPEC 8.3). */
public record VendorFailure(String code, boolean transientFailure, String vendorCode, String vendorMessage) {
}
