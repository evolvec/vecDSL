/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc.spi;

import java.util.List;
import java.util.Map;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.VdbcException;

/**
 * The helpers of the SPI that every driver uses (SPEC 9.1, D22): the counterparts of sdk_info, driver_features and
 * driver_error of the Python module vecdsl.spi, and kindOf, its kind_of. The bodies of this sketch only throw.
 */
public final class Spi {

	private Spi() {
	}

	/**
	 * SdkInfo of a Maven artifact ("groupId:artifactId") with its version on the class path, read from the artifact's
	 * pom.properties or its jar manifest, or null as installed when the artifact is absent.
	 */
	public static Driver.SdkInfo sdkInfo(String artifact, String supported) {
		throw new UnsupportedOperationException("interface sketch");
	}

	/**
	 * DriverFeatures of a 0.1 driver: transactions NONE (D6), streaming false (D7), async NONE in Java (D4).
	 */
	public static Capabilities.DriverFeatures driverFeatures(boolean cancel, Capabilities.TimeoutEnforcement timeout,
			boolean windowedTotals, List<String> sessionSettings, boolean nativeScore) {
		throw new UnsupportedOperationException("interface sketch");
	}

	/**
	 * The result kind of the IR node of a statement, by the table of SPEC 6.5: SKIPPED for a connection statement,
	 * otherwise the kind of its construct (DONE for a construct the table does not name). The core gives a plan this
	 * kind as {@code plan.kind()}; a driver asks it for each child of a BATCH plan (the {@code queries} of a BatchQuery,
	 * the {@code methods} of a Transaction, in {@code plan.ir()}) to find the ROWS items whose hits it adapts (D40).
	 */
	public static StatementResult.Kind kindOf(Map<String, Object> node) {
		throw new UnsupportedOperationException("interface sketch");
	}

	/**
	 * The raw result of a write from the map its runtime returned: the numbers as named counts in the runtime's order, and
	 * the list {@code generated_keys} of an insert into an auto-id collection, whose whole numbers become Long.
	 */
	public static RawResult.Counts counts(Map<?, ?> raw) {
		throw new UnsupportedOperationException("interface sketch");
	}

	/** A VDBC exception of the class of code (SPEC 8.3, 11), source driver, with cause as its cause. */
	public static VdbcException driverError(String code, String message, Throwable cause) {
		throw new UnsupportedOperationException("interface sketch");
	}
}
