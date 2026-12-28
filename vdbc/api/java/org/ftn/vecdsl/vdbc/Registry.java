/*
 * VDBC 0.1 for Java (io.github.evolvec.vecdsl:vecdsl-driver, Java 21): interface sketch, a direct rendering of SPEC.md.
 * Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. No implementation.
 */
package org.ftn.vecdsl.vdbc;

import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.ServiceLoader;
import java.util.function.Function;

/**
 * The registry of vendor drivers, the counterpart of JDBC's DriverManager (SPEC 6.1). The core provides the one
 * implementation, found through ServiceLoader; vendor drivers, each the artifact vecdsl-driver-&lt;vendor&gt;, are found
 * by the core through ServiceLoader on {@link org.ftn.vecdsl.vdbc.spi.VendorDriver} (D11). The registry is shared by
 * every thread of the process (SPEC 6.3, item 12).
 */
public interface Registry {

	/**
	 * Core options (SPEC 6.1, item 6). The toolchain runs in-process in Java (SPEC 3.3), so only the module cache and
	 * the ahead-of-time directory apply; null selects the default (the per-user cache directory; no ahead-of-time
	 * directory).
	 */
	record CoreOptions(Path cacheDir, Path aotDir) {
		public static final CoreOptions DEFAULT = new CoreOptions(null, null);
	}

	/** Applies core options to the process; a second call with different values is an error (VI000). */
	void configure(CoreOptions options);

	/** The core's registry. */
	static Registry get() {
		return ServiceLoader.load(Registry.class).findFirst()
				.orElseThrow(() -> new IllegalStateException("no VDBC core on the class path"));
	}

	List<Driver> drivers();

	/** @throws VdbcException.Capability VC005 when no driver is registered for the vendor */
	Driver driver(String vendor);

	/**
	 * Opens a connection that owns its vendor client, from {@code vecdsl:<vendor>:<vendor-part>} (SPEC 6.1, item 3).
	 * Options may name environment variables (for example {@code apiKeyEnv}) but never carry secrets (SPEC 10).
	 */
	Connection connect(String url, Map<String, Object> options, Function<String, String> env);

	default Connection connect(String url) {
		return connect(url, Map.of(), System::getenv);
	}

	/** Opens a connection over the application's vendor client, which the connection does not own (SPEC 6.3). */
	Connection wrap(Object client, String target, Map<String, Object> options, Function<String, String> env);

	/** Detached preparation (SPEC 6.1, item 7): inspect, never execute. */
	PreparedProgram prepare(String text, String target);

	/** Capabilities without a connection, at level VDBC Core (SPEC 7). */
	Capabilities capabilities(String target);

	/** SPEC 13, D13. */
	void addListener(Listener listener);
}
