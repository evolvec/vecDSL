/*
 * vecdsl-driver-lancedb for Java (io.github.evolvec.vecdsl:vecdsl-driver-lancedb 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.lancedb;

import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.net.URISyntaxException;
import java.nio.file.Path;
import java.security.CodeSource;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.apache.arrow.memory.BufferAllocator;
import org.apache.arrow.memory.RootAllocator;
import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.spi.Descriptor;
import org.ftn.vecdsl.vdbc.spi.ExecutionContext;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.RuntimeRefusal;
import org.ftn.vecdsl.vdbc.spi.Session;
import org.ftn.vecdsl.vdbc.spi.Spi;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorDriver;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;
import org.lance.namespace.DirectoryNamespace;
import org.lance.namespace.model.ListTablesRequest;

/**
 * The VDBC 0.1 vendor driver for LanceDB OSS in Java (embedded, a database folder or an object-store URI, through the
 * Lance Java SDK lance-core, the format the lancedb Python and TypeScript SDKs write).
 *
 * <p>
 * The driver implements the SPI of SPEC 9.1. It runs the generated statement methods the core hands it in each plan
 * and holds no mapping from vecDSL to Lance calls. It ships the generated Java runtime library byte for byte, in the
 * package {@code org.ftn.vecdsl.vdbc.driver.lancedb.runtime} instead of the program's
 * (vdbc-java/drivers/tools/sync_runtime.py), and the same source as the resource
 * {@code META-INF/vecdsl/runtime/LancedbRuntime.java} for the runtime identity check (SPEC 9.1, D22).
 *
 * <p>
 * Where the driver adds code, and why:
 * <ul>
 * <li>URL {@code vecdsl:lancedb:<folder or URI>} and the option {@code readConsistencySeconds}: the generated program
 * reads VECDSL_LANCEDB_URI and passes {@code interval} 0; the Java runtime opens every dataset anew at each call, so the
 * option is accepted for the Python driver's sake and has no effect in Java.</li>
 * <li>The vendor client is the Lance SDK's {@link DirectoryNamespace} over the database root, the Java counterpart of
 * lancedb's {@code DBConnection} (a folder of {@code <name>.lance} tables, logical databases as sub-folders): the
 * Lance Java SDK has no connection object of its own, it opens datasets by path. {@code wrap} takes the
 * application's namespace; its root is read from {@code namespaceId()}, and nothing is changed on it.</li>
 * <li>A runtime {@code Client} per generated module over the root, by the module's own {@code connect} (the runtime
 * is copied into each program's package); each holds its own Arrow allocator, closed with the connection.</li>
 * <li>Hits: {@code id} and {@code score} taken out of each row (the runtime puts the key under {@code id} whatever
 * the key field is called; SPEC 9.3).</li>
 * <li>{@code translate}: Lance errors to VDBC codes by message, the message and the exception unchanged (SPEC 8.3).</li>
 * </ul>
 * Not offered: cancellation ({@code features().cancel} false: the Lance Java SDK has no call that stops a running
 * operation, and a JNI call ignores Thread.interrupt) and a vendor timeout ({@code features().timeout} CORE: the core
 * stops waiting at the deadline and lets the call finish on its daemon thread), nor the connection's
 * environment resolver for {@code env("V")} (the generated runtime reads System.getenv).
 */
public final class LancedbDriver implements VendorDriver {

	public static final String VERSION = "0.1.0";
	public static final String VENDOR = "lancedb";
	public static final String ARTIFACT = "org.lance:lance-core";
	/** The version the generated pom.xml pins (lance.version of lancedb.properties), as a Maven range. */
	public static final String SUPPORTED = "[14.0.2]";
	static final String PREFIX = "vecdsl:lancedb:";
	static final List<String> OPTIONS = List.of("readConsistencySeconds");
	private static final Pattern JAR_VERSION = Pattern.compile("lance-core-(\\d[\\w.\\-]*?)\\.jar$");
	private static final Pattern ROOT = Pattern.compile("root:\\s*\"((?:[^\"\\\\]|\\\\.)*)\"");

	@Override
	public Descriptor descriptor() {
		return new Descriptor(VENDOR, VERSION, "0.1", ">=1.0,<2.0", sdk(), Driver.Conformance.EXECUTE, null);
	}

	/**
	 * lance-core 14.0.2 carries neither a MANIFEST.MF nor a pom.properties, so the installed version is
	 * read from its jar's file name, the Maven layout's {@code lance-core-<version>.jar}; null when the classes come
	 * from a jar of another name (a shaded application jar).
	 */
	static Driver.SdkInfo sdk() {
		Driver.SdkInfo declared = Spi.sdkInfo(ARTIFACT, SUPPORTED);
		if (declared.installed() != null) {
			return declared;
		}
		return new Driver.SdkInfo(ARTIFACT, installedFromJar(), SUPPORTED);
	}

	static String installedFromJar() {
		try {
			Class<?> dataset = Class.forName("org.lance.Dataset", false, LancedbDriver.class.getClassLoader());
			CodeSource source = dataset.getProtectionDomain().getCodeSource();
			if (source == null || source.getLocation() == null) {
				return null;
			}
			String name = Path.of(source.getLocation().toURI()).getFileName().toString();
			Matcher m = JAR_VERSION.matcher(name);
			return m.find() ? m.group(1) : null;
		} catch (ClassNotFoundException | URISyntaxException | RuntimeException | LinkageError e) {
			return null;
		}
	}

	static boolean sdkPresent() {
		try {
			Class.forName("org.lance.Dataset", false, LancedbDriver.class.getClassLoader());
			return true;
		} catch (ClassNotFoundException | LinkageError e) {
			return false;
		}
	}

	@Override
	public Capabilities.DriverFeatures features() {
		return Spi.driverFeatures(false, Capabilities.TimeoutEnforcement.CORE, false, List.of(), false);
	}

	@Override
	public boolean accepts(String url) {
		return url != null && url.startsWith(PREFIX) && url.length() > PREFIX.length();
	}

	/** VN003 when lance-core is missing or outside the pinned version (SPEC 5, item 3). */
	static void checkSdk() {
		if (!sdkPresent()) {
			throw Spi.driverError("VN003", "the Lance Java SDK (" + ARTIFACT + ") is not installed (the driver supports "
					+ SUPPORTED + ")", null);
		}
		Driver.SdkInfo sdk = sdk();
		if (sdk.installed() != null && !Versions.inRange(sdk.installed(), SUPPORTED)) {
			throw Spi.driverError("VN003", "the Lance Java SDK " + sdk.installed() + " is not supported (the driver "
					+ "supports " + ARTIFACT + " " + SUPPORTED + ")", null);
		}
	}

	private static Map<String, Object> checkOptions(Map<String, Object> options) {
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "unknown LanceDB connection options " + unknown + "; known: " + OPTIONS, null);
		}
		return given;
	}

	private static double interval(Map<String, Object> options) {
		Object value = options.get("readConsistencySeconds");
		if (value == null) {
			return 0;
		}
		try {
			return value instanceof Number n ? n.doubleValue() : Double.parseDouble(String.valueOf(value));
		} catch (NumberFormatException e) {
			throw Spi.driverError("VN000", "readConsistencySeconds must be a number, got " + value, e);
		}
	}

	/** A root allocator, or VN000 naming the JVM flag Arrow needs when its memory module cannot start. */
	static BufferAllocator allocator() {
		try {
			// the class whose initialization needs the flag (it reads java.nio.Buffer.address by reflection)
			Class.forName("org.apache.arrow.memory.util.MemoryUtil", true, LancedbDriver.class.getClassLoader());
			return new RootAllocator(Long.MAX_VALUE);
		} catch (ClassNotFoundException | RuntimeException | LinkageError e) {
			throw Spi.driverError("VN000", "Apache Arrow's memory module cannot start (" + e + "): run the JVM with "
					+ "--add-opens=java.base/java.nio=ALL-UNNAMED (vdbc-java/drivers/lancedb/README.md)", e);
		}
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		if (!accepts(url)) {
			throw Spi.driverError("VN000", "not a LanceDB URL: " + url + " (vecdsl:lancedb:<folder or URI>)", null);
		}
		Map<String, Object> given = checkOptions(options);
		checkSdk();
		String root = url.substring(PREFIX.length());
		double interval = interval(given);
		BufferAllocator allocator = allocator();
		DirectoryNamespace namespace = new DirectoryNamespace();
		try {
			Map<String, String> properties = new LinkedHashMap<>();
			properties.put("root", root);
			namespace.initialize(properties, allocator);
		} catch (RuntimeException | LinkageError e) {
			allocator.close();
			throw e;
		}
		return new LancedbSession(true, namespace, allocator, root, interval);
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		if (!(client instanceof DirectoryNamespace namespace)) {
			throw Spi.driverError("VN004", "a LanceDB connection wraps an org.lance.namespace.DirectoryNamespace (the Lance "
					+ "SDK's handle on a database folder), not " + (client == null ? "null" : client.getClass().getName()),
					null);
		}
		Map<String, Object> given = checkOptions(options);
		checkSdk();
		String root = rootOf(namespace);
		if (root == null) {
			throw Spi.driverError("VN004", "the DirectoryNamespace names no root folder (namespaceId " + id(namespace)
					+ "); initialize it with the property root before wrap", null);
		}
		return new LancedbSession(false, namespace, null, root, interval(given));
	}

	private static String id(DirectoryNamespace namespace) {
		try {
			return namespace.namespaceId();
		} catch (RuntimeException e) {
			return null;
		}
	}

	/** The root of a directory namespace: lance-core 14.0.2's namespaceId() is {@code DirectoryNamespace { root: "..." }}. */
	static String rootOf(DirectoryNamespace namespace) {
		String id = id(namespace);
		if (id == null) {
			return null;
		}
		Matcher m = ROOT.matcher(id);
		return m.find() ? m.group(1).replace("\\\"", "\"").replace("\\\\", "\\") : null;
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		LancedbSession lance = (LancedbSession) session;
		Object raw;
		try {
			raw = plan.compiled().invoke(lance.runtimeClient(), bindings);
		} catch (UnsupportedOperationException refusal) {
			if (isRuntimeRefusal(refusal)) {
				throw new RuntimeRefusal(refusal.getMessage(), refusal);
			}
			throw refusal;
		} catch (RuntimeException | Error failure) {
			throw failure;
		} catch (Throwable other) {
			throw new IllegalStateException(other.getMessage(), other);
		}
		return Raw.adapt(plan, raw, true);
	}

	static boolean isRuntimeRefusal(Throwable error) {
		return error instanceof UnsupportedOperationException && error.getClass().getSimpleName().equals("UnsupportedFeature")
				&& error.getClass().getEnclosingClass() != null
				&& error.getClass().getEnclosingClass().getSimpleName().endsWith("Runtime");
	}

	@Override
	public VendorFailure translate(Throwable error) {
		String name = error.getClass().getSimpleName();
		String message = String.valueOf(error.getMessage());
		String lowered = message.toLowerCase(Locale.ROOT);
		if (lowered.contains("already exists") || lowered.contains("duplicate")) {
			return new VendorFailure("VE002", false, name, message);
		}
		if (error instanceof java.nio.file.NoSuchFileException || error instanceof java.io.FileNotFoundException
				|| lowered.contains("not found") || lowered.contains("does not exist")) {
			return new VendorFailure("VE003", false, name, message);
		}
		if (lowered.contains("connection is closed") || lowered.contains("allocator is closed")
				|| lowered.contains("not initialized")) {
			return new VendorFailure("VN001", true, name, message);
		}
		return new VendorFailure("VE000", false, name, message);
	}

	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		LancedbSession lance = (LancedbSession) session;
		if (lance.closed) {
			return false;
		}
		try {
			return lance.namespace.listTables(new ListTablesRequest()).getTables() != null;
		} catch (RuntimeException | LinkageError e) {
			return false;
		}
	}

	/** Null: LanceDB OSS is embedded, the SDK is the database (SPEC 7.1). */
	@Override
	public String serverVersion(Session session) {
		return null;
	}

	@Override
	public void close(Session session) {
		LancedbSession lance = (LancedbSession) session;
		if (lance.closed) {
			return;
		}
		lance.closed = true;
		for (Object client : lance.clients.values()) {
			if (client instanceof AutoCloseable closeable) {
				try {
					closeable.close();
				} catch (Exception e) {
					// an allocator that still holds buffers of a call the core abandoned
				}
			}
		}
		lance.clients.clear();
		if (lance.owned) {
			try {
				lance.namespace.close();
			} finally {
				lance.allocator.close();
			}
		}
	}

	// ------------------------------------------------------------------------------------------------ the session

	/**
	 * The vendor client is the DirectoryNamespace (what unwrap() returns); the runtime client is a function from each
	 * generated module's runtime class to that module's runtime Client over the root.
	 */
	static final class LancedbSession implements Session {
		final boolean owned;
		final DirectoryNamespace namespace;
		final BufferAllocator allocator;
		final String root;
		final double interval;
		final Map<Class<?>, Object> clients = new ConcurrentHashMap<>();
		final Function<Class<?>, Object> factory;
		volatile boolean closed;

		LancedbSession(boolean owned, DirectoryNamespace namespace, BufferAllocator allocator, String root,
				double interval) {
			this.owned = owned;
			this.namespace = namespace;
			this.allocator = allocator;
			this.root = root;
			this.interval = interval;
			this.factory = runtime -> clients.computeIfAbsent(runtime, this::connect);
		}

		private Object connect(Class<?> runtime) {
			if (closed) {
				throw new IllegalStateException("the LanceDB connection is closed");
			}
			Map<String, Object> args = new LinkedHashMap<>();
			args.put("uri", root);
			args.put("interval", interval);
			try {
				Method connect = runtime.getMethod("connect", Map.class);
				return connect.invoke(null, args);
			} catch (InvocationTargetException e) {
				Throwable cause = e.getCause();
				if (cause instanceof RuntimeException r) {
					throw r;
				}
				throw new IllegalStateException(String.valueOf(cause), cause);
			} catch (ReflectiveOperationException e) {
				throw new IllegalStateException("the generated runtime " + runtime.getName() + " has no connect(Map)", e);
			}
		}

		@Override
		public boolean owned() {
			return owned;
		}

		@Override
		public Object client() {
			return namespace;
		}

		@Override
		public Object runtimeClient() {
			return factory;
		}

		@Override
		public List<String> settings() {
			return List.of();
		}
	}
}
