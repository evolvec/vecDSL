/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc.spi;

/**
 * Thrown by VendorDriver.execute for a refusal the runtime raised at run time; the core reports VC003 with the
 * runtime's message (SPEC 9.4, rule 2).
 */
public class RuntimeRefusal extends RuntimeException {

	private static final long serialVersionUID = 1L;

	public RuntimeRefusal(String message, Throwable cause) {
		super(message, cause);
	}
}
