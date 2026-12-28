/*
 * VDBC 0.1 core for Java (io.github.evolvec.vecdsl:vecdsl-driver). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.core;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.ServiceConfigurationError;
import java.util.ServiceLoader;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.Listener;
import org.ftn.vecdsl.vdbc.PreparedProgram;
import org.ftn.vecdsl.vdbc.Registry;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.spi.Session;
import org.ftn.vecdsl.vdbc.spi.VendorDriver;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

/**
 * The registry of vendor drivers (SPEC 6.1), the core's one implementation of {@link Registry}, found by
 * {@code Registry.get()} through ServiceLoader. Vendor drivers are found through ServiceLoader on
 * {@link VendorDriver} and by explicit registration ({@link #register}, D11); a driver is loaded once per JVM and
 * shared by every connection. The state is process-wide: every instance of this class is a view of it.
 *
 * <p>
 * Beyond the API: {@link #prepareIr(Map, String)}, the detached preparation of an IR document (for the
 * builders), and {@link #coreConnection(String, Function)}, a connection at level VDBC Core whether or not a driver is
 * installed (the TCK's "core" connection, the Python core's {@code _core_connection}).
 */
public final class CoreRegistry implements Registry {

	static {
		// the host check of SPEC 5, item 7 runs when the registry is loaded (Core's class initialization)
		Core.init();
	}

	private static final Map<String, VendorDriver> LOADED = new LinkedHashMap<>();
	private static final List<VendorDriver> REGISTERED = new ArrayList<>();

	/** The ServiceLoader constructor; every instance shares the process-wide state. */
	public CoreRegistry() {
		// state is static
	}

	/** The registry (the same as Registry.get() when this core is on the class path). */
	public static CoreRegistry instance() {
		return new CoreRegistry();
	}

	@Override
	public void configure(CoreOptions options) {
		Core.configure(options);
	}

	/** Registers a driver explicitly (D11), in addition to the drivers ServiceLoader finds. */
	public static synchronized void register(VendorDriver driver) {
		if (!REGISTERED.contains(driver)) {
			REGISTERED.add(driver);
		}
	}

	/** Removes an explicitly registered driver (tests). */
	public static synchronized void unregister(VendorDriver driver) {
		REGISTERED.remove(driver);
	}

	static synchronized List<VendorDriver> implementations() {
		List<VendorDriver> found = new ArrayList<>(REGISTERED);
		try {
			for (VendorDriver driver : ServiceLoader.load(VendorDriver.class, CoreRegistry.class.getClassLoader())) {
				VendorDriver known = LOADED.computeIfAbsent(driver.getClass().getName(), k -> driver);
				if (!found.contains(known)) {
					found.add(known);
				}
			}
		} catch (ServiceConfigurationError error) {
			throw Errors.internal("a vendor driver could not be loaded: " + error.getMessage(), "vecdsl.core.driver",
					error);
		}
		return found;
	}

	@Override
	public List<Driver> drivers() {
		List<Driver> views = new ArrayList<>();
		for (VendorDriver driver : implementations()) {
			views.add(new DriverView(driver));
		}
		return views;
	}

	static DriverView driverFor(String vendor) {
		for (VendorDriver driver : implementations()) {
			try {
				if (vendor.equals(driver.descriptor().vendor())) {
					return new DriverView(driver);
				}
			} catch (RuntimeException e) {
				// a broken driver is not the driver of this vendor
			}
		}
		return null;
	}

	@Override
	public Driver driver(String vendor) {
		DriverView found = driverFor(vendor);
		if (found == null) {
			throw Errors.capability("VC005",
					"no driver for the vendor " + Core.repr(vendor) + " is installed (level VDBC Core)");
		}
		return found;
	}

	private static final Pattern URL = Pattern.compile("^vecdsl:([a-z][a-z0-9_-]*):(.*)$", Pattern.DOTALL);
	private static final Pattern SECRET_OPTION = Pattern
			.compile("(?i)^(api[-_]?key|password|token|secret|credential)s?$");
	private static final Pattern USERINFO_SECRET = Pattern.compile("^[a-z][a-z0-9+.-]*://[^/@:]*:[^/@]+@",
			Pattern.CASE_INSENSITIVE);

	static String[] parseUrl(String url) {
		Matcher m = URL.matcher(url == null ? "" : url);
		if (!m.matches()) {
			throw Errors.of("VN000", "not a VDBC URL (vecdsl:<vendor>:<vendor-part>): " + Core.repr(url), null, null,
					null);
		}
		return new String[] {m.group(1), m.group(2)};
	}

	static void checkSecrets(String urlPart, Map<String, Object> options) {
		if (urlPart != null && USERINFO_SECRET.matcher(urlPart).find()) {
			throw Errors.of("VN002", "the URL carries a secret in its user information; name an environment variable "
					+ "in the options instead", null, null, null);
		}
		if (options != null) {
			for (Map.Entry<String, Object> entry : options.entrySet()) {
				if (SECRET_OPTION.matcher(String.valueOf(entry.getKey())).matches() && entry.getValue() != null) {
					throw Errors.of("VN002", "the option " + entry.getKey() + " carries a secret value; options may "
							+ "only name environment variables (for example " + entry.getKey() + "Env)", null, null,
							null);
				}
			}
		}
	}

	private static ConnectionImpl open(String target, DriverView driver, Session session,
			Function<String, String> env, Deadline.Deadlines deadlines) {
		ConnectionImpl connection = new ConnectionImpl(target, driver, session, env, deadlines);
		Events.Builder b = new Events.Builder("connection.open", target);
		// the driver's distribution and version; never the URL or a host name (SPEC 13, item 5)
		b.driver = driver != null ? "vecdsl-driver-" + target : null;
		b.driverVersion = driver != null ? driver.version() : null;
		Events.emit(List.of(), b);
		return connection;
	}

	/**
	 * open or wrap of the SPI: a VDBC error propagates; any other exception is VN000 with the vendor's cause. Bounded
	 * by deadline.connectMs: on expiry VT001, and a session the driver opens later is closed by the core (D33).
	 */
	private static Session session(DriverView driver, java.util.function.Supplier<Session> action,
			Deadline.Deadlines deadlines) {
		Deadline.Call<Session> call = new Deadline.Call<>(action, "vecdsl-connect");
		if (call.waitUntil(Deadline.endAfter(deadlines.connectMs()), null) != Deadline.Outcome.DONE) {
			call.abandon(late -> {
				if (late != null) {
					driver.impl.close(late);
				}
			});
			Diagnostic diagnostic = new Diagnostic(Diagnostic.Severity.ERROR, "VT001", Deadline.DETAIL,
					Diagnostic.Source.DRIVER, "the driver did not open the connection within its deadline of "
							+ deadlines.connectMs() + " ms; a connection it opens later is closed",
					null, null, null, null, null, null, null);
			throw Errors.of("VT001", diagnostic.message(), List.of(diagnostic), null, null);
		}
		try {
			return call.result();
		} catch (VdbcException error) {
			throw error;
		} catch (RuntimeException failure) {
			String code;
			String message;
			String vendorCode;
			try {
				VendorFailure translated = driver.impl.translate(failure);
				code = translated.code() != null && (translated.code().startsWith("VN")
						|| translated.code().startsWith("VT")) ? translated.code() : "VN000";
				message = String.valueOf(translated.vendorMessage());
				vendorCode = translated.vendorCode();
			} catch (RuntimeException e) {
				code = "VN000";
				message = failure.getClass().getSimpleName() + ": " + failure.getMessage();
				vendorCode = null;
			}
			Diagnostic.VendorDetail vendor = new Diagnostic.VendorDetail(vendorCode, message,
					failure.getClass().getName());
			Diagnostic diagnostic = new Diagnostic(Diagnostic.Severity.ERROR, code,
					vendorCode != null ? vendorCode : code, Diagnostic.Source.VENDOR, message, null, null, null, null,
					null, null, vendor);
			throw Errors.of(code, message, List.of(diagnostic), null, failure);
		}
	}

	@Override
	public Connection connect(String url, Map<String, Object> options, Function<String, String> env) {
		String[] parts = parseUrl(url);
		String vendor = parts[0];
		Deadline.Deadlines deadlines = Deadline.Deadlines.of(options);
		Map<String, Object> vendorOptions = Deadline.vendorOptions(options);
		checkSecrets(parts[1], vendorOptions);
		Core.fixOptions();
		DriverView driver = driverFor(vendor);
		if (driver == null && CoverageIndex.find(vendor) == null) {
			throw Errors.capability("VC005",
					"no driver and no coverage index for the vendor " + Core.repr(vendor) + " of " + Core.repr(url));
		}
		Function<String, String> resolver = env != null ? env : System::getenv;
		if (driver == null) {
			return open(vendor, null, null, resolver, deadlines);
		}
		driver.check();
		Session session = session(driver, () -> driver.impl.open(url, vendorOptions, resolver), deadlines);
		return open(vendor, driver, session, resolver, deadlines);
	}

	@Override
	public Connection wrap(Object client, String target, Map<String, Object> options, Function<String, String> env) {
		Deadline.Deadlines deadlines = Deadline.Deadlines.of(options);
		Map<String, Object> vendorOptions = Deadline.vendorOptions(options);
		checkSecrets(null, vendorOptions);
		Core.fixOptions();
		DriverView driver = driverFor(target);
		if (driver == null && CoverageIndex.find(target) == null) {
			throw Errors.capability("VC005", "no driver and no coverage index for the vendor " + Core.repr(target));
		}
		Function<String, String> resolver = env != null ? env : System::getenv;
		if (driver == null) {
			return open(target, null, new CoreSession(client), resolver, deadlines);
		}
		driver.check();
		Session session = session(driver, () -> driver.impl.wrap(client, vendorOptions), deadlines);
		return open(target, driver, session, resolver, deadlines);
	}

	/** The client of a level-Core wrap: kept for unwrap(), never used and never closed. */
	private record CoreSession(Object client) implements Session {
		@Override
		public boolean owned() {
			return false;
		}

		@Override
		public Object runtimeClient() {
			return null;
		}

		@Override
		public List<String> settings() {
			return List.of();
		}
	}

	/**
	 * A connection at level VDBC Core for a vendor with a coverage index, whether or not a driver is installed: the
	 * TCK's "core" connection and tools that only prepare and inspect. Not part of the API.
	 */
	public ConnectionImpl coreConnection(String target, Function<String, String> env) {
		Pipeline.index(target);
		Core.fixOptions();
		return open(target, null, null, env, Deadline.Deadlines.DEFAULT);
	}

	static PreparedImpl detached(String text, Map<String, Object> document, String target) {
		Core.fixOptions();
		return new PreparedImpl(Pipeline.run(target, text, document, Connection.ConcealedPolicy.ALLOW, false, null,
				List.of()));
	}

	@Override
	public PreparedProgram prepare(String text, String target) {
		return detached(text, null, target);
	}

	/**
	 * Detached preparation of an IR document (SPEC 6.4, "Preparing IR"), for tools that produce IR such as the
	 * generated builders: the same result as {@link #prepare(String, String)} for the text of the same program, but
	 * for the source positions (the toolchain prints the IR as text, and the positions are those of that text).
	 */
	public PreparedProgram prepareIr(Map<String, Object> document, String target) {
		return detached(null, document, target);
	}

	@Override
	public Capabilities capabilities(String target) {
		return new CapabilitiesImpl(target, driverFor(target), null);
	}

	@Override
	public void addListener(Listener listener) {
		Events.GLOBAL.add(listener);
	}

	/** Removes a listener registered with addListener (tests). */
	public void removeListener(Listener listener) {
		Events.GLOBAL.remove(listener);
	}
}
