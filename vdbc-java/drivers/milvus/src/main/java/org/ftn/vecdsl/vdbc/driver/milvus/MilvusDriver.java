/*
 * vecdsl-driver-milvus for Java (io.github.evolvec.vecdsl:vecdsl-driver-milvus 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.milvus;

import java.lang.invoke.MethodHandle;
import java.net.URI;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.function.Function;

import io.milvus.v2.client.ConnectConfig;
import io.milvus.v2.client.MilvusClientV2;
import io.milvus.v2.exception.MilvusClientException;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime;
import org.ftn.vecdsl.vdbc.spi.Descriptor;
import org.ftn.vecdsl.vdbc.spi.ExecutionContext;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.RuntimeRefusal;
import org.ftn.vecdsl.vdbc.spi.Session;
import org.ftn.vecdsl.vdbc.spi.Spi;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorDriver;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

/**
 * The VDBC 0.1 vendor driver for Milvus in Java: a Milvus server over gRPC through io.milvus:milvus-sdk-java
 * (MilvusClientV2; gRPC and Netty are shaded inside the SDK jar), and over REST for the server-side bulk import, exactly
 * as the generated Java program does.
 *
 * <p>
 * The driver implements the SPI of SPEC 9.1. It runs the generated statement methods the core hands it in each plan
 * and holds no mapping from vecDSL to Milvus requests. It ships the generated Java runtime library byte for byte, in
 * the package {@code org.ftn.vecdsl.vdbc.driver.milvus.runtime} instead of the program's, and the same source as the
 * resource {@code META-INF/vecdsl/runtime/MilvusRuntime.java} (SPEC 9.1, D22).
 *
 * <p>
 * Where the driver adds code, and why (everything else is the generated code and its runtime):
 * <ul>
 * <li>URL {@code vecdsl:milvus:<http or https URL>} and the options {@code tokenEnv}, {@code database} and
 * {@code timeoutSeconds}, as the Python driver. The generated program reads VECDSL_MILVUS_URI; a VDBC connection
 * takes the endpoint from the URL, the token from the variable {@code tokenEnv} names (default VECDSL_MILVUS_TOKEN,
 * through the connection's resolver; unset means no token), the logical database from {@code database}
 * ({@code ConnectConfig.dbName}) and the per-call gRPC deadline from {@code timeoutSeconds}
 * ({@code ConnectConfig.rpcDeadlineMs}, the counterpart of pymilvus's {@code timeout}).</li>
 * <li>No Milvus Lite: {@code vecdsl:milvus:lite:<file.db>} exists in pymilvus only (it starts Milvus Lite for a
 * {@code .db} URI). The form is recognised and refused with VC007, the message naming the server form.</li>
 * <li>One connect attempt: the runtime's {@code connect} waits up to VECDSL_CONNECT_TIMEOUT (120 s) for a server that is
 * still starting, which is the generated program's behaviour, not a connection's. The driver builds the client
 * itself with the runtime's own construction ({@code new MilvusClientV2(config)}, then {@code getServerVersion()}) and
 * records the endpoint in the shipped runtime's endpoint table, as the runtime's {@code connect} does.</li>
 * <li>The endpoint of every generated module: the Java generator copies the runtime into each program's package, so
 * every prepared module has its own MilvusRuntime class with its own endpoint table, which its REST calls (bulk import,
 * the flush of a server import) read. The client the driver opens is a subclass that records its endpoint in the table
 * of the module whose runtime first asks it for the server version (each program's constructor does, through
 * {@code checkServer}); see {@link Client}.</li>
 * <li>{@code wrap}: the application's {@code io.milvus.v2.client.MilvusClientV2} as the runtime's client; no options and
 * nothing changed on it (no session settings). A wrapped client was not opened by the runtime's {@code connect}, so a
 * server-side bulk import on it raises the runtime's own error, as in Python.</li>
 * <li>Hits: {@code id} and {@code score} taken out of each scored row, the key field out of each record of get, query
 * and sample (SPEC 9.3), as the Python driver.</li>
 * <li>{@code translate}: the SDK's MilvusClientException (the server's Milvus error code, else the SDK's error code)
 * and a gRPC status the SDK lets through, to a VDBC code; the message and the exception stay the vendor's (SPEC 8.3).</li>
 * <li>{@code close} forgets the client in every runtime table it was recorded in, so a closed client is not kept.</li>
 * </ul>
 * Not offered: cancellation and a vendor-enforced statement timeout (features().cancel false, timeout CORE, as the
 * Python driver). The generated runtime calls the SDK's blocking methods inside the statement's own method; the
 * driver holds no call to cancel (nothing documents that cancelling a gRPC call stops the server's
 * work). {@code timeoutSeconds} bounds each call, not the statement. Not offered either: the
 * connection's environment resolver for {@code env("V")} in program text.
 */
public final class MilvusDriver implements VendorDriver {

	public static final String VERSION = "0.1.0";
	public static final String VENDOR = "milvus";
	public static final String ARTIFACT = "io.milvus:milvus-sdk-java";
	/** The version the generated pom.xml pins (sdk.java.version of milvus.properties), as a Maven range. */
	public static final String SUPPORTED = "[3.0.12]";
	public static final String DEFAULT_TOKEN_ENV = "VECDSL_MILVUS_TOKEN";
	static final String PREFIX = "vecdsl:milvus:";
	static final String LITE = "lite:";
	static final List<String> OPTIONS = List.of("tokenEnv", "database", "timeoutSeconds");
	/** Milvus error codes (merr): collection, partition, index and database not found (as the Python driver). */
	static final Set<Integer> MISSING_CODES = Set.of(100, 200, 700, 800);
	/** Milvus error codes (merr): memory limit, request limit, rate limit and quota exceeded. */
	static final Set<Integer> TRANSIENT_CODES = Set.of(3, 4, 8, 9);
	/** The message of the refused Milvus Lite URL (VC007). */
	static final String NO_LITE = "Milvus Lite (vecdsl:milvus:lite:<file.db>) is started by pymilvus for Python only; the "
			+ "Java driver connects to a Milvus server: vecdsl:milvus:http://<host>:19530";

	@Override
	public Descriptor descriptor() {
		return new Descriptor(VENDOR, VERSION, "0.1", ">=1.0,<2.0", sdk(), Driver.Conformance.EXECUTE, null);
	}

	/**
	 * milvus-sdk-java carries META-INF/maven/io.milvus/milvus-sdk-java/pom.properties, which the core's lookup reads;
	 * the jar that holds MilvusClientV2 is the fallback.
	 */
	static Driver.SdkInfo sdk() {
		Driver.SdkInfo declared = Spi.sdkInfo(ARTIFACT, SUPPORTED);
		if (declared.installed() != null) {
			return declared;
		}
		return new Driver.SdkInfo(ARTIFACT, Versions.installed("io.milvus.v2.client.MilvusClientV2", MilvusDriver.class),
				SUPPORTED);
	}

	@Override
	public Capabilities.DriverFeatures features() {
		return Spi.driverFeatures(false, Capabilities.TimeoutEnforcement.CORE, false, List.of(), false);
	}

	@Override
	public boolean accepts(String url) {
		if (url == null || !url.startsWith(PREFIX)) {
			return false;
		}
		String part = url.substring(PREFIX.length());
		if (part.startsWith(LITE)) {
			return part.endsWith(".db") && part.length() > LITE.length() + ".db".length();
		}
		return (part.startsWith("http://") || part.startsWith("https://")) && part.split("//", 2)[1].length() > 0;
	}

	/** VN003 when the Milvus Java SDK is missing or outside the pinned range (SPEC 5, item 3). */
	static void checkSdk() {
		Driver.SdkInfo sdk = sdk();
		if (sdk.installed() == null) {
			throw Spi.driverError("VN003", "the Milvus Java SDK (" + ARTIFACT + ") is not installed (the driver supports "
					+ SUPPORTED + ")", null);
		}
		if (!Versions.inRange(sdk.installed(), SUPPORTED)) {
			throw Spi.driverError("VN003", "the Milvus Java SDK " + sdk.installed() + " is not supported (the driver "
					+ "supports " + ARTIFACT + " " + SUPPORTED + ")", null);
		}
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		if (!accepts(url)) {
			throw Spi.driverError("VN000", "not a Milvus URL: " + url + " (vecdsl:milvus:http://<host>:19530)", null);
		}
		String part = url.substring(PREFIX.length());
		if (part.startsWith(LITE)) {
			throw Spi.driverError("VC007", NO_LITE, null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "unknown Milvus connection options " + unknown + "; known: " + OPTIONS, null);
		}
		checkSdk();
		URI endpoint;
		try {
			endpoint = URI.create(part);
		} catch (IllegalArgumentException e) {
			throw Spi.driverError("VN000", "not a Milvus URL: " + url + " (" + e.getMessage() + ")", e);
		}
		if (endpoint.getHost() == null) {
			throw Spi.driverError("VN000", "the Milvus URL names no host: " + url, null);
		}
		ConnectConfig.ConnectConfigBuilder config = ConnectConfig.builder().uri(part);
		Object named = given.get("tokenEnv");
		String variable = named == null || String.valueOf(named).isEmpty() ? DEFAULT_TOKEN_ENV : String.valueOf(named);
		// An unset variable means no token, as for the other drivers.
		String token = env.apply(variable);
		if (token != null && !token.isEmpty()) {
			config.token(token);
		}
		Object database = given.get("database");
		if (database != null && !String.valueOf(database).isEmpty()) {
			config.dbName(String.valueOf(database));
		}
		Object timeout = given.get("timeoutSeconds");
		if (timeout != null) {
			double seconds;
			try {
				seconds = timeout instanceof Number n ? n.doubleValue() : Double.parseDouble(String.valueOf(timeout));
			} catch (NumberFormatException e) {
				throw Spi.driverError("VN000", "timeoutSeconds is not a number: " + timeout, e);
			}
			if (!(seconds > 0)) {
				throw Spi.driverError("VN000", "timeoutSeconds must be positive, got " + timeout, null);
			}
			config.rpcDeadlineMs(Math.max(1, Math.round(seconds * 1000)));
		}
		ConnectConfig built = config.build();
		Client client;
		try {
			// One attempt: the runtime's connect without its wait for a starting server.
			client = new Client(built);
			client.checked = client.getServerVersion();
		} catch (RuntimeException e) {
			throw Spi.driverError("VN000", "cannot connect to Milvus at " + part + ": " + e.getMessage(), e);
		}
		client.record(MilvusRuntime.class);
		return new MilvusSession(true, client, client);
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		if (!(client instanceof MilvusClientV2 milvus)) {
			throw Spi.driverError("VN004", "a Milvus connection wraps an io.milvus.v2.client.MilvusClientV2, not "
					+ (client == null ? "null" : client.getClass().getName()), null);
		}
		if (options != null && !options.isEmpty()) {
			throw Spi.driverError("VN000", "a wrapped Milvus connection takes no options, got " + new TreeSet<>(options.keySet()),
					null);
		}
		checkSdk();
		return new MilvusSession(false, milvus, null);
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		MilvusSession m = (MilvusSession) session;
		Object raw;
		try {
			MethodHandle compiled = plan.compiled();
			raw = compiled.invoke(m.client, bindings);
		} catch (UnsupportedOperationException refusal) {
			if (Adopt.isRuntimeRefusal(refusal)) {
				throw new RuntimeRefusal(refusal.getMessage(), refusal);
			}
			throw refusal;
		} catch (RuntimeException | Error failure) {
			throw failure;
		} catch (Throwable other) {
			throw new IllegalStateException(other.getMessage(), other);
		}
		return Raw.adapt(plan, raw, false);
	}

	/** The SDK's exception in the cause chain (the SDK wraps every server and gRPC failure in it), or null. */
	static MilvusClientException milvusCause(Throwable error) {
		for (Throwable t = error; t != null; t = t.getCause()) {
			if (t instanceof MilvusClientException m) {
				return m;
			}
			if (t.getCause() == t) {
				break;
			}
		}
		return null;
	}

	/**
	 * The gRPC status code name of the cause chain (the SDK shades grpc-java as io.milvus.shaded.io.grpc, so the
	 * status is read by name: getStatus().getCode().name()), or null.
	 */
	static String grpcStatus(Throwable error) {
		for (Throwable t = error; t != null; t = t.getCause()) {
			String name = t.getClass().getName();
			if (name.endsWith(".StatusRuntimeException") || name.endsWith(".StatusException")) {
				try {
					Object status = t.getClass().getMethod("getStatus").invoke(t);
					Object code = status.getClass().getMethod("getCode").invoke(status);
					return ((Enum<?>) code).name();
				} catch (ReflectiveOperationException | RuntimeException e) {
					return null;
				}
			}
			if (t.getCause() == t) {
				break;
			}
		}
		return null;
	}

	static boolean saysMissing(String lowered) {
		return lowered.contains("not found") || lowered.contains("does not exist") || lowered.contains("doesn't exist")
				|| lowered.contains("not exist");
	}

	@Override
	public VendorFailure translate(Throwable error) {
		String message = String.valueOf(error.getMessage());
		String lowered = message.toLowerCase(Locale.ROOT);
		String status = grpcStatus(error);
		MilvusClientException milvus = milvusCause(error);
		if (milvus != null && (status == null || milvus.getServerErrCode() != 0)) {
			int server = milvus.getServerErrCode();
			String vendor = server != 0 ? String.valueOf(server) : milvus.getErrorCode().name();
			if (lowered.contains("should create connection first") || lowered.contains("closed channel")
					|| lowered.contains("channel shutdown")) {
				return new VendorFailure("VN001", true, vendor, message);
			}
			if (lowered.contains("fail connecting") || lowered.contains("unavailable")) {
				return new VendorFailure("VN000", true, vendor, message);
			}
			if (milvus.getErrorCode() == io.milvus.v2.exception.ErrorCode.TIMEOUT || lowered.contains("deadline exceeded")
					|| lowered.contains("timed out")) {
				return new VendorFailure("VT000", true, vendor, message);
			}
			if (MISSING_CODES.contains(server) || milvus.getErrorCode() == io.milvus.v2.exception.ErrorCode.COLLECTION_NOT_FOUND
					|| saysMissing(lowered)) {
				return new VendorFailure("VE003", false, vendor, message);
			}
			if (lowered.contains("already exist") || lowered.contains("duplicate")) {
				return new VendorFailure("VE002", false, vendor, message);
			}
			if (TRANSIENT_CODES.contains(server)) {
				return new VendorFailure("VE001", true, vendor, message);
			}
			return new VendorFailure("VE000", false, vendor, message);
		}
		if (status != null) {
			// the SDK lets some gRPC failures through with their status (Milvus Lite answers UNIMPLEMENTED for the APIs
			// it lacks)
			String vendor = "gRPC " + status;
			switch (status) {
			case "UNAVAILABLE", "CANCELLED":
				if (lowered.contains("shutdown")) {
					return new VendorFailure("VN001", true, vendor, message);
				}
				return new VendorFailure("VN000", true, vendor, message);
			case "DEADLINE_EXCEEDED":
				return new VendorFailure("VT000", true, vendor, message);
			case "NOT_FOUND":
				return new VendorFailure("VE003", false, vendor, message);
			case "ALREADY_EXISTS":
				return new VendorFailure("VE002", false, vendor, message);
			case "RESOURCE_EXHAUSTED", "ABORTED":
				return new VendorFailure("VE001", true, vendor, message);
			default:
				return new VendorFailure("VE000", false, vendor, message);
			}
		}
		for (Throwable t = error; t != null; t = t.getCause()) {
			if (t instanceof java.net.http.HttpConnectTimeoutException) {
				return new VendorFailure("VT001", true, t.getClass().getSimpleName(), message);
			}
			if (t instanceof java.net.http.HttpTimeoutException) {
				return new VendorFailure("VT000", true, t.getClass().getSimpleName(), message);
			}
			if (t instanceof java.net.ConnectException) {
				return new VendorFailure("VN000", true, t.getClass().getSimpleName(), message);
			}
			if (t.getCause() == t) {
				break;
			}
		}
		String name = error.getClass().getSimpleName();
		if (lowered.contains("already exist")) {
			return new VendorFailure("VE002", false, name, message);
		}
		if (saysMissing(lowered)) {
			return new VendorFailure("VE003", false, name, message);
		}
		return new VendorFailure("VE000", false, name, message);
	}

	/** A positive check of the client (SPEC 6.3, item 4): the instance lists its collections within the timeout. */
	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		MilvusSession m = (MilvusSession) session;
		if (m.closed) {
			return false;
		}
		CompletableFuture<Object> listed = CompletableFuture.supplyAsync(() -> m.client.listCollections());
		try {
			long wait = timeoutMs != null && timeoutMs > 0 ? timeoutMs : 10_000;
			listed.get(wait, TimeUnit.MILLISECONDS);
			return true;
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			return false;
		} catch (Exception e) {
			return false;
		}
	}

	/** The version the instance reports: {@code getServerVersion()}, for example "v3.0.4" (SPEC 7.1). */
	@Override
	public String serverVersion(Session session) {
		MilvusSession m = (MilvusSession) session;
		try {
			String version = m.client.getServerVersion();
			return version == null || version.isEmpty() ? null : version;
		} catch (RuntimeException e) {
			return null;
		}
	}

	@Override
	public void close(Session session) {
		MilvusSession m = (MilvusSession) session;
		if (m.closed) {
			return;
		}
		m.closed = true;
		try {
			if (m.owned) {
				m.client.close();
			}
		} finally {
			if (m.own != null) {
				m.own.forget();
			}
		}
	}

	// ------------------------------------------------------------------------------------------------ the client

	/**
	 * The client the driver opens: the SDK's MilvusClientV2, which records its endpoint in the endpoint table of each
	 * generated module's runtime when that runtime first asks it for the server version. Every generated program's
	 * constructor calls {@code checkServer(client)}, whose {@code serverVersion} caches the answer per client in its own
	 * runtime class; the first call per module therefore comes here, from inside that module's runtime, before any
	 * statement of the module runs. The runtime itself is unchanged.
	 */
	static final class Client extends MilvusClientV2 {
		private final ConnectConfig config;
		private final Set<Class<?>> recorded = java.util.concurrent.ConcurrentHashMap.newKeySet();
		private static final StackWalker WALKER = StackWalker.getInstance(StackWalker.Option.RETAIN_CLASS_REFERENCE);
		volatile String checked;

		Client(ConnectConfig config) {
			super(config);
			this.config = config;
		}

		@Override
		public String getServerVersion() {
			Class<?> runtime = WALKER.walk(frames -> frames.map(StackWalker.StackFrame::getDeclaringClass)
					.filter(type -> type.getSimpleName().equals("MilvusRuntime")).findFirst().orElse(null));
			if (runtime != null) {
				record(runtime);
			}
			return super.getServerVersion();
		}

		/** Records this client's endpoint in the runtime class's endpoint table, as its connect would. */
		void record(Class<?> runtime) {
			if (recorded.add(runtime)) {
				Adopt.<MilvusClientV2, ConnectConfig>table(runtime, "ENDPOINTS").putIfAbsent(this, config);
			}
		}

		/** The runtime classes whose endpoint table holds this client. */
		Set<Class<?>> recorded() {
			return Set.copyOf(recorded);
		}

		/** Removes this client from every runtime table it is in (the endpoint and the server-version caches). */
		void forget() {
			for (Class<?> runtime : recorded) {
				Adopt.<MilvusClientV2, Object>table(runtime, "ENDPOINTS").remove(this);
				Adopt.<MilvusClientV2, Object>table(runtime, "SERVER_VERSIONS").remove(this);
			}
			recorded.clear();
		}
	}

	// ------------------------------------------------------------------------------------------------ the session

	/** The vendor client and the runtime client are the same MilvusClientV2 (the generated programs take it). */
	static final class MilvusSession implements Session {
		final boolean owned;
		final MilvusClientV2 client;
		final Client own;
		volatile boolean closed;

		MilvusSession(boolean owned, MilvusClientV2 client, Client own) {
			this.owned = owned;
			this.client = client;
			this.own = own;
		}

		@Override
		public boolean owned() {
			return owned;
		}

		@Override
		public Object client() {
			return client;
		}

		@Override
		public Object runtimeClient() {
			return client;
		}

		@Override
		public List<String> settings() {
			return List.of();
		}
	}
}
