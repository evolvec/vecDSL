/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 *
 * The one class of vdbc/api/java that the core replaces: the sketch's bodies only throw. The public signatures are
 * those of vdbc/api/java/org/ftn/vecdsl/vdbc/spi/Spi.java unchanged (check.sh compares them with javap).
 */
package org.ftn.vecdsl.vdbc.spi;

import java.io.IOException;
import java.io.InputStream;
import java.net.URL;
import java.util.ArrayList;
import java.util.Enumeration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.jar.Attributes;
import java.util.jar.Manifest;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.VdbcException;

/**
 * The helpers of the SPI that every driver uses (SPEC 9.1, D22): the counterparts of sdk_info, driver_features and
 * driver_error of the Python module vecdsl.spi, and kindOf, its kind_of.
 */
public final class Spi {

	private Spi() {
	}

	/**
	 * SdkInfo of a Maven artifact ("groupId:artifactId") with its version on the class path, read from the artifact's
	 * pom.properties or its jar manifest, or null as installed when the artifact is absent.
	 */
	public static Driver.SdkInfo sdkInfo(String artifact, String supported) {
		return new Driver.SdkInfo(artifact, installed(artifact), supported);
	}

	private static String installed(String artifact) {
		int colon = artifact.indexOf(':');
		if (colon < 0) {
			return null;
		}
		String group = artifact.substring(0, colon);
		String id = artifact.substring(colon + 1);
		ClassLoader loader = Thread.currentThread().getContextClassLoader();
		if (loader == null) {
			loader = Spi.class.getClassLoader();
		}
		try (InputStream in = loader.getResourceAsStream("META-INF/maven/" + group + "/" + id + "/pom.properties")) {
			if (in != null) {
				Properties properties = new Properties();
				properties.load(in);
				String version = properties.getProperty("version");
				if (version != null) {
					return version;
				}
			}
		} catch (IOException e) {
			// fall back to the manifests
		}
		try {
			Enumeration<URL> manifests = loader.getResources("META-INF/MANIFEST.MF");
			while (manifests.hasMoreElements()) {
				try (InputStream in = manifests.nextElement().openStream()) {
					Attributes main = new Manifest(in).getMainAttributes();
					String name = main.getValue("Implementation-Title");
					String bundle = main.getValue("Bundle-SymbolicName");
					if (id.equals(name) || (group + "." + id).equals(bundle) || id.equals(bundle)) {
						String version = main.getValue("Implementation-Version");
						return version != null ? version : main.getValue("Bundle-Version");
					}
				}
			}
		} catch (IOException e) {
			return null;
		}
		return null;
	}

	/**
	 * DriverFeatures of a 0.1 driver: transactions NONE (D6), streaming false (D7), async NONE in Java (D4).
	 */
	public static Capabilities.DriverFeatures driverFeatures(boolean cancel, Capabilities.TimeoutEnforcement timeout,
			boolean windowedTotals, List<String> sessionSettings, boolean nativeScore) {
		return new Capabilities.DriverFeatures(Capabilities.Transactions.NONE, nativeScore, false, cancel, timeout,
				Capabilities.AsyncStyle.NONE, windowedTotals, List.copyOf(sessionSettings));
	}

	/**
	 * The result kind of the IR node of a statement, by the table of SPEC 6.5: SKIPPED for a connection statement,
	 * otherwise the kind of its construct (DONE for a construct the table does not name). The core gives a plan this
	 * kind as {@code plan.kind()}; a driver asks it for each child of a BATCH plan (the {@code queries} of a BatchQuery,
	 * the {@code methods} of a Transaction, in {@code plan.ir()}) to find the ROWS items whose hits it adapts (D40).
	 */
	public static StatementResult.Kind kindOf(Map<String, Object> node) {
		return org.ftn.vecdsl.vdbc.core.Core.kindOf(node);
	}

	/**
	 * The raw result of a write from the map its runtime returned: the numbers as named counts in the runtime's order, and
	 * the list {@code generated_keys} of an insert into an auto-id collection, whose whole numbers become Long.
	 */
	public static RawResult.Counts counts(Map<?, ?> raw) {
		Map<String, Long> counts = new LinkedHashMap<>();
		raw.forEach((name, value) -> {
			if (value instanceof Number number) {
				counts.put(String.valueOf(name), number.longValue());
			}
		});
		List<Object> keys = new ArrayList<>();
		if (raw.get("generated_keys") instanceof List<?> generated) {
			generated.forEach(key -> keys.add(key instanceof Number number ? (Object) number.longValue() : key));
		}
		return new RawResult.Counts(counts, keys);
	}

	/** A VDBC exception of the class of code (SPEC 8.3, 11), source driver, with cause as its cause. */
	public static VdbcException driverError(String code, String message, Throwable cause) {
		Diagnostic diagnostic = new Diagnostic(Diagnostic.Severity.ERROR, code, code, Diagnostic.Source.DRIVER, message,
				null, null, null, null, null, null, null);
		return org.ftn.vecdsl.vdbc.core.Errors.of(code, message, List.of(diagnostic), null, cause);
	}
}
