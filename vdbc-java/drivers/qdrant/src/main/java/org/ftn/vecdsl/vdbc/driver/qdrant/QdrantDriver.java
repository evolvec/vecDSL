/*
 * vecdsl-driver-qdrant for Java (io.github.evolvec.vecdsl:vecdsl-driver-qdrant 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.qdrant;

import java.lang.invoke.MethodHandle;
import java.net.URI;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import io.grpc.Status;
import io.grpc.StatusException;
import io.grpc.StatusRuntimeException;
import io.qdrant.client.QdrantClient;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.driver.qdrant.runtime.QdrantRuntime;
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
 * The VDBC 0.1 vendor driver for Qdrant in Java: a Qdrant server over gRPC (io.qdrant:client with grpc-netty-shaded),
 * and over REST for the calls the gRPC API lacks, exactly as the generated Java program does.
 *
 * <p>
 * The driver implements the SPI of SPEC 9.1. It runs the generated statement methods the core hands it in each plan
 * and holds no mapping from vecDSL to Qdrant requests. It ships the generated Java runtime library byte for byte, in
 * the package {@code org.ftn.vecdsl.vdbc.driver.qdrant.runtime} instead of the program's, and the same source as the
 * resource {@code META-INF/vecdsl/runtime/QdrantRuntime.java} (SPEC 9.1, D22).
 *
 * <p>
 * Where the driver adds code, and why (everything else is the generated code and its runtime):
 * <ul>
 * <li>URL {@code vecdsl:qdrant:<http or https URL>}, the REST endpoint as in the Python and TypeScript drivers, and the
 * options {@code apiKeyEnv}, {@code timeoutSeconds} and {@code grpcPort}. The generated Java program reads
 * VECDSL_QDRANT_URI (REST), VECDSL_QDRANT_GRPC_PORT (default 6334) and VECDSL_QDRANT_API_KEY; its runtime's
 * {@code connect} opens gRPC on the REST URL's host and the gRPC port, TLS when the scheme is https. A VDBC connection
 * takes the endpoint from the URL, the port from {@code grpcPort} (default 6334, the port of the generated
 * docker-compose.yml) and the key from the variable {@code apiKeyEnv} names (default VECDSL_QDRANT_API_KEY), through the
 * connection's resolver. An unset variable means no key, as in the generated programs.</li>
 * <li>No local mode: qdrant-client's {@code :memory:} and {@code local:<folder>} exist only in Python. The two URL forms
 * are recognised and refused with VC007 (a driver feature not supported), so the message names the server form
 * instead of a generic "no driver accepts the URL".</li>
 * <li>One gRPC client per VDBC connection, opened by the shipped runtime's own {@code connect}; every generated
 * module's runtime {@code Client} is adopted over the same {@code QdrantClient}, REST endpoint and key.</li>
 * <li>{@code wrap}: the application's {@code io.qdrant.client.QdrantClient} as the runtime's gRPC client. The REST
 * endpoint is the option {@code restUrl}, else http on the gRPC channel's host and port 6333; the REST key comes from
 * the process variable {@code apiKeyEnv} names, because the SPI's wrap has no resolver. Nothing is changed on
 * the client (no session settings).</li>
 * <li>Hits: {@code id} and {@code score} taken out of each scored row, the key field out of each record of get,
 * scroll and sample (SPEC 9.3), as the Python driver.</li>
 * <li>{@code translate}: the gRPC status (or the HTTP status of a REST call) to a VDBC code; the message, the status and
 * the exception stay the vendor's (SPEC 8.3).</li>
 * </ul>
 * Not offered: cancellation and a vendor-enforced statement timeout. The generated runtime waits on each
 * ListenableFuture with {@code Future.get()} inside the statement's own method, so the driver holds no future to cancel;
 * interrupting the waiting thread leaves the gRPC call running; and Qdrant has no server-side cancel operation
 * (features().cancel false, timeout CORE: the core stops waiting at the deadline, as for the Python driver). {@code timeoutSeconds} is the gRPC client's per-call deadline ({@code withTimeout}), which bounds each request,
 * not the statement. Not offered either: the connection's environment resolver for {@code env("V")} in program text
 */
public final class QdrantDriver implements VendorDriver {

	public static final String VERSION = "0.1.0";
	public static final String VENDOR = "qdrant";
	public static final String ARTIFACT = "io.qdrant:client";
	/** The version the generated pom.xml pins (sdk.java.version of qdrant.properties), as a Maven range. */
	public static final String SUPPORTED = "[1.20.0]";
	public static final String DEFAULT_API_KEY_ENV = "VECDSL_QDRANT_API_KEY";
	/** The gRPC port of the generated docker-compose.yml and of VECDSL_QDRANT_GRPC_PORT's default. */
	public static final int DEFAULT_GRPC_PORT = 6334;
	public static final int DEFAULT_REST_PORT = 6333;
	static final String PREFIX = "vecdsl:qdrant:";
	static final String LOCAL = "local:";
	static final List<String> OPTIONS = List.of("apiKeyEnv", "timeoutSeconds", "grpcPort");
	static final List<String> WRAP_OPTIONS = List.of("restUrl", "apiKeyEnv");
	/** The message of the refused local-mode URLs (VC007). */
	static final String NO_LOCAL_MODE = "Qdrant's local mode (vecdsl:qdrant::memory:, vecdsl:qdrant:local:<folder>) exists "
			+ "only in qdrant-client for Python; the Java driver connects to a Qdrant server: vecdsl:qdrant:http://<host>:6333 "
			+ "(gRPC on port 6334, option grpcPort)";
	private static final Pattern HTTP_STATUS = Pattern.compile(": HTTP (\\d{3}) ");

	@Override
	public Descriptor descriptor() {
		return new Descriptor(VENDOR, VERSION, "0.1", ">=1.0,<2.0", sdk(), Driver.Conformance.EXECUTE, null);
	}

	/**
	 * io.qdrant:client 1.20.0 carries no pom.properties and its manifest has no Implementation-Title, so the core's
	 * lookup finds nothing; the installed version is the Implementation-Version of the jar that holds QdrantClient
	 */
	static Driver.SdkInfo sdk() {
		Driver.SdkInfo declared = Spi.sdkInfo(ARTIFACT, SUPPORTED);
		if (declared.installed() != null) {
			return declared;
		}
		return new Driver.SdkInfo(ARTIFACT, Versions.installed("io.qdrant.client.QdrantClient", QdrantDriver.class),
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
		return part.equals(":memory:") || part.startsWith("http://") || part.startsWith("https://")
				|| (part.startsWith(LOCAL) && part.length() > LOCAL.length());
	}

	static boolean isLocal(String url) {
		String part = url.substring(PREFIX.length());
		return part.equals(":memory:") || part.startsWith(LOCAL);
	}

	/** VN003 when the Qdrant Java client is missing or outside the pinned range (SPEC 5, item 3). */
	static void checkSdk() {
		Driver.SdkInfo sdk = sdk();
		if (sdk.installed() == null) {
			throw Spi.driverError("VN003", "the Qdrant Java client (" + ARTIFACT + ") is not installed (the driver supports "
					+ SUPPORTED + ")", null);
		}
		if (!Versions.inRange(sdk.installed(), SUPPORTED)) {
			throw Spi.driverError("VN003", "the Qdrant Java client " + sdk.installed() + " is not supported (the driver "
					+ "supports " + ARTIFACT + " " + SUPPORTED + ")", null);
		}
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		if (!accepts(url)) {
			throw Spi.driverError("VN000", "not a Qdrant URL: " + url + " (vecdsl:qdrant:http://<host>:6333)", null);
		}
		if (isLocal(url)) {
			throw Spi.driverError("VC007", NO_LOCAL_MODE, null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "unknown Qdrant connection options " + unknown + "; known: " + OPTIONS, null);
		}
		checkSdk();
		String part = url.substring(PREFIX.length());
		URI endpoint;
		try {
			endpoint = URI.create(part);
		} catch (IllegalArgumentException e) {
			throw Spi.driverError("VN000", "not a Qdrant URL: " + url + " (" + e.getMessage() + ")", e);
		}
		if (endpoint.getHost() == null) {
			throw Spi.driverError("VN000", "the Qdrant URL names no host: " + url, null);
		}
		int port = port(given.get("grpcPort"));
		Object named = given.get("apiKeyEnv");
		String variable = named == null || String.valueOf(named).isEmpty() ? DEFAULT_API_KEY_ENV : String.valueOf(named);
		String key = env.apply(variable);
		Map<String, Object> args = new LinkedHashMap<>();
		args.put("uri", part);
		args.put("api_key", key == null || key.isEmpty() ? null : key);
		args.put("grpc_port", port);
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
			args.put("timeout", seconds);
		}
		QdrantRuntime.Client own;
		try {
			own = QdrantRuntime.connect(args);
		} catch (RuntimeException e) {
			throw Spi.driverError("VN000", "cannot connect to Qdrant at " + part + " (gRPC port " + port + "): "
					+ e.getMessage(), e);
		}
		return new QdrantSession(true, (QdrantClient) Adopt.get(own, "qdrant"), own, List.of());
	}

	static int port(Object value) {
		if (value == null) {
			return DEFAULT_GRPC_PORT;
		}
		int port;
		try {
			port = value instanceof Number n ? n.intValue() : Integer.parseInt(String.valueOf(value).strip());
		} catch (NumberFormatException e) {
			throw Spi.driverError("VN000", "grpcPort is not a port number: " + value, e);
		}
		if (port < 1 || port > 65535) {
			throw Spi.driverError("VN000", "grpcPort is not a port number: " + value, null);
		}
		return port;
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		if (!(client instanceof QdrantClient qdrant)) {
			throw Spi.driverError("VN004", "a Qdrant connection wraps an io.qdrant.client.QdrantClient, not "
					+ (client == null ? "null" : client.getClass().getName()), null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(WRAP_OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "a wrapped Qdrant connection takes only " + WRAP_OPTIONS + ", got " + unknown,
					null);
		}
		checkSdk();
		String rest = given.get("restUrl") == null ? null : String.valueOf(given.get("restUrl"));
		if (rest == null) {
			String authority = qdrant.grpcClient().channel().authority();
			String host = authority.contains(":") ? authority.substring(0, authority.lastIndexOf(':')) : authority;
			rest = "http://" + host + ":" + DEFAULT_REST_PORT;
		}
		if (rest.endsWith("/")) {
			rest = rest.substring(0, rest.length() - 1);
		}
		Object named = given.get("apiKeyEnv");
		String variable = named == null || String.valueOf(named).isEmpty() ? DEFAULT_API_KEY_ENV : String.valueOf(named);
		String key = System.getenv(variable);
		Object adopted = Adopt.allocate(QdrantRuntime.Client.class);
		Adopt.set(adopted, "qdrant", qdrant);
		Adopt.set(adopted, "rest", rest);
		Adopt.set(adopted, "key", key == null || key.isEmpty() ? null : key);
		return new QdrantSession(false, qdrant, (QdrantRuntime.Client) adopted, List.of());
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		QdrantSession q = (QdrantSession) session;
		Object raw;
		try {
			MethodHandle compiled = plan.compiled();
			raw = compiled.invoke(q.runtimeClient(), bindings);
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

	/** The gRPC status of the cause chain (the runtime rethrows the future's StatusRuntimeException), or null. */
	static Status status(Throwable error) {
		for (Throwable t = error; t != null; t = t.getCause()) {
			if (t instanceof StatusRuntimeException s) {
				return s.getStatus();
			}
			if (t instanceof StatusException s) {
				return s.getStatus();
			}
			if (t.getCause() == t) {
				break;
			}
		}
		return null;
	}

	@Override
	public VendorFailure translate(Throwable error) {
		String message = String.valueOf(error.getMessage());
		String lowered = message.toLowerCase(Locale.ROOT);
		Status status = status(error);
		if (status != null) {
			String code = "gRPC " + status.getCode().name();
			String detail = String.valueOf(status.getDescription()).toLowerCase(Locale.ROOT);
			switch (status.getCode()) {
			case NOT_FOUND:
				return new VendorFailure("VE003", false, code, message);
			case ALREADY_EXISTS:
				return new VendorFailure("VE002", false, code, message);
			case INVALID_ARGUMENT:
			case FAILED_PRECONDITION:
				if (detail.contains("already exists")) {
					return new VendorFailure("VE002", false, code, message);
				}
				if (detail.contains("not found") || detail.contains("doesn't exist") || detail.contains("does not exist")) {
					return new VendorFailure("VE003", false, code, message);
				}
				return new VendorFailure("VE000", false, code, message);
			case RESOURCE_EXHAUSTED:
			case ABORTED:
				return new VendorFailure("VE001", true, code, message);
			case DEADLINE_EXCEEDED:
				return new VendorFailure("VT000", true, code, message);
			case UNAVAILABLE:
				if (lowered.contains("shutdown") || detail.contains("shutdown")) {
					return new VendorFailure("VN001", true, code, message);
				}
				return new VendorFailure("VN000", true, code, message);
			default:
				return new VendorFailure("VE000", false, code, message);
			}
		}
		Matcher http = HTTP_STATUS.matcher(message);
		if (http.find()) {
			int code = Integer.parseInt(http.group(1));
			String vendorCode = "HTTP " + code;
			if (code == 404) {
				return new VendorFailure("VE003", false, vendorCode, message);
			}
			if (code == 409 || (code == 400 && lowered.contains("already exists"))) {
				return new VendorFailure("VE002", false, vendorCode, message);
			}
			if (code == 429 || code == 502 || code == 503 || code == 504) {
				return new VendorFailure("VE001", true, vendorCode, message);
			}
			if (code == 408) {
				return new VendorFailure("VT000", true, vendorCode, message);
			}
			return new VendorFailure("VE000", false, vendorCode, message);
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
		if (lowered.contains("already exists")) {
			return new VendorFailure("VE002", false, name, message);
		}
		if (lowered.contains("not found") || lowered.contains("does not exist")) {
			return new VendorFailure("VE003", false, name, message);
		}
		return new VendorFailure("VE000", false, name, message);
	}

	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		QdrantSession q = (QdrantSession) session;
		if (q.closed) {
			return false;
		}
		try {
			long wait = timeoutMs != null && timeoutMs > 0 ? timeoutMs : 10_000;
			q.client.listCollectionsAsync().get(wait, TimeUnit.MILLISECONDS);
			return true;
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			return false;
		} catch (Exception e) {
			return false;
		}
	}

	/** The server's version (the gRPC health check), for example "1.20.0". */
	@Override
	public String serverVersion(Session session) {
		QdrantSession q = (QdrantSession) session;
		try {
			String version = q.client.healthCheckAsync().get(10, TimeUnit.SECONDS).getVersion();
			return version == null || version.isEmpty() ? null : version;
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			return null;
		} catch (Exception e) {
			return null;
		}
	}

	@Override
	public void close(Session session) {
		QdrantSession q = (QdrantSession) session;
		if (q.closed) {
			return;
		}
		q.closed = true;
		q.clients.clear();
		if (q.owned) {
			q.own.close();
		}
	}

	// ------------------------------------------------------------------------------------------------ the session

	/**
	 * The vendor client is the QdrantClient (what unwrap() returns); the runtime client is a function from each
	 * generated module's runtime class to that module's runtime Client over the same QdrantClient, REST endpoint and key
	 */
	static final class QdrantSession implements Session {
		final boolean owned;
		final QdrantClient client;
		final QdrantRuntime.Client own;
		final List<String> settings;
		final Map<Class<?>, Object> clients = new ConcurrentHashMap<>();
		final Function<Class<?>, Object> factory;
		volatile boolean closed;

		QdrantSession(boolean owned, QdrantClient client, QdrantRuntime.Client own, List<String> settings) {
			this.owned = owned;
			this.client = client;
			this.own = own;
			this.settings = List.copyOf(settings);
			this.factory = runtime -> clients.computeIfAbsent(runtime, this::adoptClient);
		}

		private Object adoptClient(Class<?> runtime) {
			if (closed) {
				throw new IllegalStateException("the Qdrant session is closed");
			}
			if (runtime == QdrantRuntime.class) {
				return own;
			}
			Object adopted = Adopt.allocate(Adopt.nested(runtime, "Client"));
			for (String field : List.of("qdrant", "rest", "key")) {
				Adopt.set(adopted, field, Adopt.get(own, field));
			}
			return adopted;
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
			return factory;
		}

		@Override
		public List<String> settings() {
			return settings;
		}
	}
}
