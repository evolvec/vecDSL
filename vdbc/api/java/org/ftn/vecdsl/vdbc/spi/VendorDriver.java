/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc.spi;

import java.util.Map;
import java.util.function.Function;

import org.ftn.vecdsl.vdbc.Capabilities;

/**
 * What a vendor implements once per host (SPEC 9.1). A vendor driver is the artifact vecdsl-driver-&lt;vendor&gt;,
 * registered through META-INF/services/org.ftn.vecdsl.vdbc.spi.VendorDriver (D11). It never depends on the toolchain
 * (SPEC 9.4, rule 5): it receives the generated method of each statement through the plan. A VendorDriver is shared
 * by every connection of the process and must be safe to call from several threads; a Session is used from one thread
 * at a time (SPEC 6.3, item 12).
 */
public interface VendorDriver {

	Descriptor descriptor();

	Capabilities.DriverFeatures features();

	boolean accepts(String url);

	/** Builds an owned vendor client. Options may name environment variables, never carry secrets (SPEC 10). */
	Session open(String url, Map<String, Object> options, Function<String, String> env);

	/** Adopts an application's client and applies the session settings it reports in features(). */
	Session wrap(Object client, Map<String, Object> options);

	/**
	 * Calls the plan's generated method on the session's client with the bound arguments, with the semantics of
	 * SEMANTICS.md (SPEC 9.1, 9.4). A refusal the runtime raises at run time is translated to VC003.
	 */
	RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings, ExecutionContext context);

	/** Maps a vendor exception to a VDBC code, keeping the vendor's code and message (SPEC 8.3). */
	VendorFailure translate(Throwable error);

	/** A positive check of the client within the timeout, or without one when timeoutMs is null (SPEC 6.3, item 4, 9.1). */
	boolean isValid(Session session, Integer timeoutMs);

	/** The server version, or null. */
	String serverVersion(Session session);

	void close(Session session);
}
