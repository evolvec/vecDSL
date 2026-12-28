/*
 * vecdsl-driver-weaviate for Java (io.github.evolvec.vecdsl:vecdsl-driver-weaviate 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.weaviate;

import java.lang.invoke.MethodHandle;
import java.lang.reflect.Field;
import java.lang.reflect.Modifier;
import java.net.URI;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import io.grpc.Status;
import io.grpc.StatusException;
import io.grpc.StatusRuntimeException;
import io.weaviate.client6.v1.api.Authentication;
import io.weaviate.client6.v1.api.Config;
import io.weaviate.client6.v1.api.InstanceMetadata;
import io.weaviate.client6.v1.api.WeaviateApiException;
import io.weaviate.client6.v1.api.WeaviateClient;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.driver.weaviate.runtime.WeaviateRuntime;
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
 * The VDBC 0.1 vendor driver for Weaviate in Java: a Weaviate server over REST and gRPC through
 * {@code io.weaviate:client6} 6.3.1 (grpc-netty-shaded 1.79.0, protobuf-java 4.33.5; io.grpc and protobuf are not
 * relocated in the jar the generated pom.xml names), exactly as the generated Java program does.
 *
 * <p>
 * The driver implements the SPI of SPEC 9.1. It runs the generated statement methods the core hands it in each plan
 * and holds no mapping from vecDSL to Weaviate requests. It ships the generated Java runtime library byte for byte, in
 * the package {@code org.ftn.vecdsl.vdbc.driver.weaviate.runtime} instead of the program's, and the same source as the
 * resource {@code META-INF/vecdsl/runtime/WeaviateRuntime.java} (SPEC 9.1, D22).
 *
 * <p>
 * Where the driver adds code, and why (everything else is the generated code and its runtime):
 * <ul>
 * <li>URL {@code vecdsl:weaviate:<http or https URL>} and the options {@code grpcPort} (default 50051, on the URL's
 * host), {@code apiKeyEnv} (default VECDSL_WEAVIATE_API_KEY) and {@code timeoutSeconds}, the Python and TypeScript
 * drivers'. The generated Java program reads VECDSL_WEAVIATE_URI and VECDSL_WEAVIATE_GRPC_PORT. An
 * unset variable means no key.</li>
 * <li>{@code connect} with one attempt: the runtime's {@code connect} retries for up to 120 s
 * (VECDSL_CONNECT_TIMEOUT) to wait for a server that is still starting, which is not a connection's behaviour; the
 * driver builds the same client once (the SDK's constructor checks liveness and the server's meta).</li>
 * <li>The REST endpoint of every generated module: the Java generator copies the runtime into each program's package,
 * so every prepared module has its own WeaviateRuntime class with its own private endpoint table, which its REST calls
 * (schema changes, backups, aliases, RBAC) read. The client the driver gives the runtime is a subclass of
 * {@code WeaviateClient} that records its endpoint in the table of each runtime class that asks it for the server's
 * meta: every generated program's constructor calls {@code checkServer(client)} before any statement of the module runs
 * (as for Milvus). The runtime is unchanged.</li>
 * <li>{@code wrap}: the application's {@code WeaviateClient}. The runtime gets a second {@code WeaviateClient} object
 * of the driver's subclass that shares the application client's transports (its fields copied, no constructor run, so
 * no new connection), which records the endpoint as above; unwrap() is the application's client, never changed and
 * never closed. The REST key: the variable the wrap option {@code apiKeyEnv} names (default
 * VECDSL_WEAVIATE_API_KEY), read from the process environment (the SPI's wrap has no resolver), only when the
 * client authenticates at all.</li>
 * <li>Hits: {@code id} and {@code score} taken out of each scored row, the key field out of each record (SPEC 9.3).</li>
 * <li>{@code translate}: the SDK's {@code WeaviateApiException} (HTTP status or gRPC status), a gRPC status in the cause
 * chain and the runtime's REST failures ({@code <method> <path> failed with <status>: <body>}) to VDBC codes with the
 * vendor codes {@code HTTP <status>} and {@code gRPC <status>}, as the TypeScript driver; the message and the
 * exception stay the vendor's (SPEC 8.3).</li>
 * </ul>
 * Not offered: cancellation and a vendor-enforced statement timeout ({@code features().cancel} false, timeout CORE, as
 * Python and TypeScript). The runtime calls the SDK's blocking methods; Weaviate has no operation that
 * stops a running query or batch; an abandoned batch leaves on the
 * server. {@code timeoutSeconds} is the SDK's per-request timeout, which bounds each request, not the statement. Not
 * offered either: the connection's environment resolver for {@code env("V")} in program text.
 */
public final class WeaviateDriver implements VendorDriver {

	public static final String VERSION = "0.1.0";
	public static final String VENDOR = "weaviate";
	public static final String ARTIFACT = "io.weaviate:client6";
	/** The version the generated pom.xml pins (sdk.java.version of weaviate.properties), as a Maven range. */
	public static final String SUPPORTED = "[6.3.1]";
	public static final String DEFAULT_API_KEY_ENV = "VECDSL_WEAVIATE_API_KEY";
	/** The gRPC port of the generated docker-compose.yml and of VECDSL_WEAVIATE_GRPC_PORT's default. */
	public static final int DEFAULT_GRPC_PORT = 50051;
	static final String PREFIX = "vecdsl:weaviate:";
	static final List<String> OPTIONS = List.of("grpcPort", "apiKeyEnv", "timeoutSeconds");
	static final List<String> WRAP_OPTIONS = List.of("apiKeyEnv");
	/** The class the validity check asks for over gRPC: "could not find class" means the server answered. */
	static final String PROBE_CLASS = "VecdslVdbcValidityProbe";
	/** The runtime's REST failure: {@code PUT /schema/Books failed with 422: {...}}. */
	private static final Pattern REST_FAILURE = Pattern.compile("^[A-Z]+ \\S+ failed with (\\d{3}):");

	@Override
	public Descriptor descriptor() {
		return new Descriptor(VENDOR, VERSION, "0.1", ">=1.0,<2.0", sdk(), Driver.Conformance.EXECUTE, null);
	}

	/** client6's version from its pom.properties (the core's lookup), else from the jar that holds WeaviateClient. */
	static Driver.SdkInfo sdk() {
		Driver.SdkInfo declared = Spi.sdkInfo(ARTIFACT, SUPPORTED);
		if (declared.installed() != null) {
			return declared;
		}
		return new Driver.SdkInfo(ARTIFACT, Versions.installed("io.weaviate.client6.v1.api.WeaviateClient",
				WeaviateDriver.class), SUPPORTED);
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
		for (String scheme : List.of("http://", "https://")) {
			if (part.startsWith(scheme) && part.length() > scheme.length()) {
				return true;
			}
		}
		return false;
	}

	/** VN003 when the Weaviate Java client is missing or outside the pinned version (SPEC 5, item 3). */
	static void checkSdk() {
		Driver.SdkInfo sdk = sdk();
		if (sdk.installed() == null) {
			throw Spi.driverError("VN003", "the Weaviate Java client (" + ARTIFACT + ") is not installed (the driver supports "
					+ SUPPORTED + ")", null);
		}
		if (!Versions.inRange(sdk.installed(), SUPPORTED)) {
			throw Spi.driverError("VN003", "the Weaviate Java client " + sdk.installed() + " is not supported (the driver "
					+ "supports " + ARTIFACT + " " + SUPPORTED + ")", null);
		}
	}

	static int port(Object value) {
		if (value == null) {
			return DEFAULT_GRPC_PORT;
		}
		int port;
		try {
			port = value instanceof Number n ? n.intValue() : Integer.parseInt(String.valueOf(value).strip());
		} catch (NumberFormatException e) {
			throw Spi.driverError("VN000", "grpcPort must be a TCP port, got " + value, e);
		}
		if (port < 1 || port > 65535) {
			throw Spi.driverError("VN000", "grpcPort must be a TCP port, got " + value, null);
		}
		return port;
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		if (!accepts(url)) {
			throw Spi.driverError("VN000", "not a Weaviate URL: " + url + " (vecdsl:weaviate:http://<host>:8080, gRPC port in "
					+ "the option grpcPort, default " + DEFAULT_GRPC_PORT + ")", null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "unknown Weaviate connection options " + unknown + "; known: " + OPTIONS, null);
		}
		String part = url.substring(PREFIX.length());
		URI endpoint;
		try {
			endpoint = URI.create(part);
		} catch (IllegalArgumentException e) {
			throw Spi.driverError("VN000", "not a Weaviate URL: " + url + " (" + e.getMessage() + ")", e);
		}
		if (endpoint.getRawUserInfo() != null) {
			throw Spi.driverError("VN000", "the server URL must not contain user information; name the API key's variable "
					+ "in the option apiKeyEnv", null);
		}
		int grpcPort = port(given.get("grpcPort"));
		Integer timeout = null;
		Object seconds = given.get("timeoutSeconds");
		if (seconds != null) {
			double value;
			try {
				value = seconds instanceof Number n ? n.doubleValue() : Double.parseDouble(String.valueOf(seconds));
			} catch (NumberFormatException e) {
				throw Spi.driverError("VN000", "timeoutSeconds is not a number: " + seconds, e);
			}
			if (!(value > 0)) {
				throw Spi.driverError("VN000", "timeoutSeconds must be positive, got " + seconds, null);
			}
			timeout = (int) Math.ceil(value);
		}
		Object named = given.get("apiKeyEnv");
		String variable = named == null || String.valueOf(named).isEmpty() ? DEFAULT_API_KEY_ENV : String.valueOf(named);
		String key = env.apply(variable);
		String apiKey = key == null || key.isEmpty() ? null : key;
		checkSdk();
		boolean secure = "https".equals(endpoint.getScheme());
		String host = endpoint.getHost() == null ? "localhost" : endpoint.getHost();
		int httpPort = endpoint.getPort() > 0 ? endpoint.getPort() : secure ? 443 : 80;
		Integer requestTimeout = timeout;
		// the runtime's connect without its wait loop: the same configuration, one attempt
		Config config = Config.of(custom -> {
			custom.scheme(secure ? "https" : "http").httpHost(host).httpPort(httpPort).grpcHost(host).grpcPort(grpcPort);
			if (apiKey != null) {
				custom.authentication(Authentication.apiKey(apiKey));
			}
			if (requestTimeout != null) {
				custom.timeout(requestTimeout);
			}
			return custom;
		});
		Client client;
		try {
			client = new Client(config, part.replaceAll("/+$", ""), apiKey);
		} catch (RuntimeException e) {
			throw Spi.driverError("VN000", "cannot connect to Weaviate at " + part + " (gRPC port " + grpcPort + "): "
					+ e.getMessage(), e);
		}
		client.record(WeaviateRuntime.class);
		return new WeaviateSession(true, client, client);
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		if (!(client instanceof WeaviateClient weaviate)) {
			throw Spi.driverError("VN004", "a Weaviate connection wraps an io.weaviate.client6.v1.api.WeaviateClient, not "
					+ (client == null ? "null" : client.getClass().getName()), null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(WRAP_OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "a wrapped Weaviate connection takes only " + WRAP_OPTIONS + ", got " + unknown,
					null);
		}
		checkSdk();
		Config config = weaviate.getConfig();
		String base = config.scheme() + "://" + config.httpHost() + ":" + config.httpPort();
		String apiKey = null;
		if (config.authentication() != null) {
			Object named = given.get("apiKeyEnv");
			String variable = named == null || String.valueOf(named).isEmpty() ? DEFAULT_API_KEY_ENV : String.valueOf(named);
			String key = System.getenv(variable);
			apiKey = key == null || key.isEmpty() ? null : key;
		}
		Client adopted = Client.adopt(weaviate, base, apiKey);
		adopted.record(WeaviateRuntime.class);
		return new WeaviateSession(false, weaviate, adopted);
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		WeaviateSession w = (WeaviateSession) session;
		if (w.closed) {
			throw new IllegalStateException("the Weaviate session is closed");
		}
		Object raw;
		try {
			MethodHandle compiled = plan.compiled();
			raw = compiled.invoke(w.own, bindings);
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

	/** The gRPC status of the cause chain, or null. */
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

	/** The HTTP status of the cause chain: the SDK's exception, or the runtime's REST failure; null when none. */
	static Integer httpStatus(Throwable error) {
		for (Throwable t = error; t != null; t = t.getCause()) {
			if (t instanceof WeaviateApiException api && api.isHTTP() && api.httpStatusCode() != null) {
				return api.httpStatusCode();
			}
			Matcher m = REST_FAILURE.matcher(String.valueOf(t.getMessage()));
			if (m.find()) {
				return Integer.parseInt(m.group(1));
			}
			if (t.getCause() == t) {
				break;
			}
		}
		return null;
	}

	/** The SDK's gRPC failure of the cause chain (it keeps the status as text), or null. */
	static String grpcCode(Throwable error) {
		Status status = status(error);
		if (status != null) {
			return status.getCode().name();
		}
		for (Throwable t = error; t != null; t = t.getCause()) {
			if (t instanceof WeaviateApiException api && api.isGPRC() && api.grpcStatusCode() != null) {
				return api.grpcStatusCode();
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
		Integer http = httpStatus(error);
		if (http != null) {
			String code = "HTTP " + http;
			if (http == 404 || (http == 422 && lowered.contains("not found"))) {
				return new VendorFailure("VE003", false, code, message);
			}
			if (http == 409 || (http == 422 && lowered.contains("already exists"))) {
				return new VendorFailure("VE002", false, code, message);
			}
			if (http == 429 || http == 502 || http == 503 || http == 504) {
				return new VendorFailure("VE001", true, code, message);
			}
			if (http == 408) {
				return new VendorFailure("VT000", true, code, message);
			}
			if (http == 401 || http == 403) {
				return new VendorFailure("VN000", true, code, message);
			}
			return new VendorFailure("VE000", false, code, message);
		}
		String grpc = grpcCode(error);
		if (grpc != null) {
			String code = "gRPC " + grpc;
			switch (grpc) {
			case "DEADLINE_EXCEEDED":
				return new VendorFailure("VT000", true, code, message);
			case "UNAVAILABLE":
				if (lowered.contains("shutdown") || lowered.contains("shut down")) {
					return new VendorFailure("VN001", true, code, message);
				}
				return new VendorFailure("VN000", true, code, message);
			case "UNAUTHENTICATED":
			case "PERMISSION_DENIED":
				return new VendorFailure("VN000", true, code, message);
			case "RESOURCE_EXHAUSTED":
			case "ABORTED":
				return new VendorFailure("VE001", true, code, message);
			case "NOT_FOUND":
				return new VendorFailure("VE003", false, code, message);
			case "ALREADY_EXISTS":
				return new VendorFailure("VE002", false, code, message);
			default:
				if (lowered.contains("already exists")) {
					return new VendorFailure("VE002", false, code, message);
				}
				if (lowered.contains("not found") || lowered.contains("does not exist")
						|| lowered.contains("could not find class")) {
					return new VendorFailure("VE003", false, code, message);
				}
				return new VendorFailure("VE000", false, code, message);
			}
		}
		for (Throwable t = error; t != null; t = t.getCause()) {
			String name = t.getClass().getSimpleName();
			if (t instanceof java.net.http.HttpConnectTimeoutException) {
				return new VendorFailure("VT001", true, name, message);
			}
			if (t instanceof java.net.http.HttpTimeoutException || t instanceof java.net.SocketTimeoutException
					|| name.equals("ConnectionRequestTimeoutException")) {
				return new VendorFailure("VT000", true, name, message);
			}
			if (t instanceof java.net.ConnectException || t instanceof java.net.UnknownHostException
					|| t instanceof java.nio.channels.ClosedChannelException
					|| name.equals("WeaviateConnectException") || name.equals("HttpHostConnectException")) {
				return new VendorFailure("VN000", true, name, message);
			}
			if (t.getCause() == t) {
				break;
			}
		}
		String name = error.getClass().getSimpleName();
		if (lowered.contains("already exists")) {
			return new VendorFailure("VE002", false, name, message);
		}
		if (lowered.contains("not found") || lowered.contains("does not exist") || lowered.contains("could not find class")) {
			return new VendorFailure("VE003", false, name, message);
		}
		return new VendorFailure("VE000", false, name, message);
	}

	/**
	 * A positive check (SPEC 6.3, item 4): the session is open, and the server answers over REST (its meta) and over gRPC
	 * (the size of a class that does not exist, which it answers with "could not find class"): a closed client6 client
	 * still answers over REST (as with @weaviate/node; its REST transport stays usable).
	 */
	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		WeaviateSession w = (WeaviateSession) session;
		if (w.closed) {
			return false;
		}
		long wait = timeoutMs != null && timeoutMs > 0 ? timeoutMs : 10_000;
		CompletableFuture<Boolean> check = CompletableFuture.supplyAsync(() -> grpcAnswers(w.client) && restAnswers(w.client));
		try {
			return check.get(wait, TimeUnit.MILLISECONDS);
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			return false;
		} catch (Exception e) {
			check.cancel(true);
			return false;
		}
	}

	static boolean restAnswers(WeaviateClient client) {
		try {
			return client.meta().version() != null;
		} catch (Exception e) {
			return false;
		}
	}

	/** True when the server answers a gRPC request of the client (an answer that names the missing class counts). */
	public static boolean grpcAnswers(WeaviateClient client) {
		try {
			client.collections.use(PROBE_CLASS).size();
			return true;
		} catch (RuntimeException e) {
			String text = String.valueOf(e.getMessage()).toLowerCase(Locale.ROOT);
			for (Throwable t = e.getCause(); t != null && t != t.getCause(); t = t.getCause()) {
				text += " " + String.valueOf(t.getMessage()).toLowerCase(Locale.ROOT);
			}
			return text.contains("could not find class") || text.contains("no such class") || text.contains("not found");
		}
	}

	/** The server's version ({@code GET /v1/meta}), for example "1.40.4". */
	@Override
	public String serverVersion(Session session) {
		WeaviateSession w = (WeaviateSession) session;
		try {
			String version = w.client.meta().version();
			return version == null || version.isEmpty() ? null : version;
		} catch (Exception e) {
			return null;
		}
	}

	@Override
	public void close(Session session) {
		WeaviateSession w = (WeaviateSession) session;
		if (w.closed) {
			return;
		}
		w.closed = true;
		try {
			if (w.owned) {
				w.own.close();
			}
		} finally {
			w.own.forget();
		}
	}

	// ------------------------------------------------------------------------------------------------ the client

	/**
	 * The client the runtime gets: the SDK's WeaviateClient, which records its REST endpoint in the endpoint table of
	 * each generated module's runtime when that runtime asks it for the server's meta ({@code checkServer}, which every
	 * generated program's constructor calls before any statement of the module runs). The runtime
	 * itself is unchanged.
	 */
	static final class Client extends WeaviateClient {
		private static final StackWalker WALKER = StackWalker.getInstance(StackWalker.Option.RETAIN_CLASS_REFERENCE);
		private String base;
		private String apiKey;
		private Set<Class<?>> recorded;

		Client(Config config, String base, String apiKey) {
			super(config);
			this.base = base;
			this.apiKey = apiKey;
			this.recorded = ConcurrentHashMap.newKeySet();
		}

		/**
		 * A Client over the application's client: its fields (transports, configuration, the namespace clients) copied
		 * into an instance whose constructor did not run, so it opens nothing and closing the application's client closes
		 * both.
		 */
		static Client adopt(WeaviateClient application, String base, String apiKey) {
			Client adopted = (Client) Adopt.allocate(Client.class);
			for (Field f : WeaviateClient.class.getDeclaredFields()) {
				if (Modifier.isStatic(f.getModifiers())) {
					continue;
				}
				Adopt.set(adopted, f.getName(), Adopt.get(application, f.getName()));
			}
			adopted.base = base;
			adopted.apiKey = apiKey;
			adopted.recorded = ConcurrentHashMap.newKeySet();
			return adopted;
		}

		@Override
		public InstanceMetadata meta() throws java.io.IOException {
			Class<?> runtime = WALKER.walk(frames -> frames.map(StackWalker.StackFrame::getDeclaringClass)
					.filter(type -> type.getSimpleName().equals("WeaviateRuntime")).findFirst().orElse(null));
			if (runtime != null) {
				record(runtime);
			}
			return super.meta();
		}

		/** Records this client's endpoint in the runtime class's endpoint table, as its connect would. */
		void record(Class<?> runtime) {
			if (recorded.add(runtime)) {
				Object endpoint = Adopt.construct(Adopt.nested(runtime, "Endpoint"), new Class<?>[] {String.class,
						String.class}, base, apiKey);
				Adopt.<WeaviateClient, Object>table(runtime, "ENDPOINTS").putIfAbsent(this, endpoint);
			}
		}

		/** The runtime classes whose endpoint table holds this client. */
		Set<Class<?>> recorded() {
			return Set.copyOf(recorded);
		}

		/** Removes this client from every runtime table it is in. */
		void forget() {
			for (Class<?> runtime : recorded) {
				Adopt.<WeaviateClient, Object>table(runtime, "ENDPOINTS").remove(this);
			}
			recorded.clear();
		}

		String base() {
			return base;
		}

		/**
		 * The SDK's close, whose InterruptedException (from the gRPC channel's shutdown wait) is kept as the thread's
		 * interrupt flag; other failures are rethrown unchecked.
		 */
		@Override
		public void close() {
			try {
				super.close();
			} catch (InterruptedException e) {
				Thread.currentThread().interrupt();
			} catch (RuntimeException e) {
				throw e;
			} catch (Exception e) {
				throw new IllegalStateException("closing the Weaviate client failed: " + e.getMessage(), e);
			}
		}
	}

	// ------------------------------------------------------------------------------------------------ the session

	/**
	 * The vendor client is the WeaviateClient the connection opened or wrapped (what unwrap() returns); the runtime
	 * client is the driver's Client, the same object for an owned connection.
	 */
	static final class WeaviateSession implements Session {
		final boolean owned;
		final WeaviateClient client;
		final Client own;
		volatile boolean closed;

		WeaviateSession(boolean owned, WeaviateClient client, Client own) {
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
			return own;
		}

		@Override
		public List<String> settings() {
			return List.of();
		}
	}
}
