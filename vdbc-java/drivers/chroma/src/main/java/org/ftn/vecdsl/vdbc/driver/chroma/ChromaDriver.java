/*
 * vecdsl-driver-chroma for Java (io.github.evolvec.vecdsl:vecdsl-driver-chroma 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.chroma;

import java.io.IOException;
import java.lang.invoke.MethodHandle;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.WeakHashMap;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.driver.chroma.runtime.ChromaRuntime;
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
 * The VDBC 0.1 vendor driver for Chroma in Java: a Chroma server over its HTTP API (/api/v2), exactly as the generated
 * Java program speaks it. The generated Java code has no Chroma SDK: its runtime sends the requests itself with
 * {@code java.net.http} and reads them with Gson 2.13.2, the one library the generated pom.xml pins.
 *
 * <p>
 * The driver implements the SPI of SPEC 9.1. It runs the generated statement methods the core hands it in each plan
 * and holds no mapping from vecDSL to Chroma requests. It ships the generated Java runtime library byte for byte, in
 * the package {@code org.ftn.vecdsl.vdbc.driver.chroma.runtime} instead of the program's, and the same source as the
 * resource {@code META-INF/vecdsl/runtime/ChromaRuntime.java} (SPEC 9.1, D22).
 *
 * <p>
 * Where the driver adds code, and why (everything else is the generated code and its runtime):
 * <ul>
 * <li>URL {@code vecdsl:chroma:<http or https URL>} and the options {@code tenant}, {@code database}, {@code tokenEnv},
 * {@code tokenHeader}, the Python and TypeScript drivers'. The generated Java program reads
 * VECDSL_CHROMA_URI and VECDSL_CHROMA_DATABASE (tenant default_tenant); a VDBC connection takes the server from the URL
 * and the tenant and database from the options.</li>
 * <li>A token: the generated Java runtime sends every request with one header (Content-Type) from its own private
 * HttpClient and has no place for another, so the driver cannot send {@code Authorization} or {@code X-Chroma-Token}.
 * An unset variable means no token, as in the other drivers; a set one is refused with VC007 at connect, with a message
 * that says why, instead of connecting without the credential the application named.</li>
 * <li>{@code open} asks the server once for the tenant and database ({@code GET /api/v2/tenants/<t>/databases/<d>}),
 * as chromadb-client's HttpClient does when it is built: a refused or unreachable server, or a missing database, fails
 * at connect (VN000), from one attempt (the runtime's {@code connect} sends nothing).</li>
 * <li>The runtime client of every generated module: the Java generator copies the runtime into each program's package,
 * so the connection gives each prepared module its own runtime {@code Client} over the same base URL, tenant and
 * database.</li>
 * <li>{@code wrap}: the application's runtime {@code Client} (the {@code ChromaRuntime.Client} of a generated program, of
 * any package), the only client object generated Java code holds; it is never changed.</li>
 * <li>{@code close} of an owned connection marks its client closed (the runtime's {@code Client.close()} does nothing),
 * so {@code isValid} and the TCK's probe see it closed; a wrapped client is left alone.</li>
 * <li>Hits: {@code id} and {@code score} taken out of each scored row, the key field out of each record of get, scroll
 * and sample (SPEC 9.3), as the Python driver.</li>
 * <li>{@code translate}: the runtime's failures ({@code Chroma <method> <path> returned <status>: <body>}, whose body is
 * Chroma's {@code {"error": <class>, "message": ...}}) to VDBC codes with the vendor code {@code HTTP <status>
 * <class>}, as the Python and TypeScript drivers; the message and the exception stay the vendor's (SPEC 8.3). The Java
 * runtime keeps the server's text, which chromadb for JavaScript drops.</li>
 * </ul>
 * Not offered: cancellation and a vendor-enforced statement timeout ({@code features().cancel} false, timeout CORE, as
 * Python and TypeScript). The runtime sends each request with the blocking {@code HttpClient.send} of
 * its own private client and a fixed 120 s request timeout, so the driver holds no request to cancel, and Chroma has no
 * operation that stops a running request; an abandoned request
 * leaves on the server. Not offered either: the connection's environment resolver for {@code env("V")} in program text
 */
public final class ChromaDriver implements VendorDriver {

	public static final String VERSION = "0.1.0";
	public static final String VENDOR = "chroma";
	/** The library the generated runtime is built on (the generated pom.xml's only dependency besides slf4j). */
	public static final String ARTIFACT = "com.google.code.gson:gson";
	/** The version the generated pom.xml pins (gson.version of chroma.properties), as a Maven range. */
	public static final String SUPPORTED = "[2.13.2]";
	public static final String DEFAULT_TENANT = "default_tenant";
	public static final String DEFAULT_DATABASE = "default_database";
	public static final String DEFAULT_TOKEN_ENV = "VECDSL_CHROMA_TOKEN";
	static final List<String> TOKEN_HEADERS = List.of("Authorization", "X-Chroma-Token");
	static final String PREFIX = "vecdsl:chroma:";
	static final List<String> OPTIONS = List.of("tenant", "database", "tokenEnv", "tokenHeader");
	/** The message of a connection whose token variable is set (VC007). */
	static final String NO_HEADERS = "the generated Java Chroma runtime sends no authentication header (its requests "
			+ "carry Content-Type only), so the Java driver cannot send the token of %s; unset it for a server without "
			+ "authentication, or use the Python or TypeScript driver, which send it as %s";
	/** The runtime's failure of a request the server answered: {@code Chroma GET /tenants/... returned 404: {...}}. */
	private static final Pattern RETURNED = Pattern.compile("^Chroma ([A-Z]+) (\\S+) returned (\\d{3}): (.*)$",
			Pattern.DOTALL);
	private static final Pattern ERROR_CLASS = Pattern.compile("\"error\"\\s*:\\s*\"([^\"]+)\"");
	/** The driver's own requests (connect check, heartbeat, version), HTTP/1.1 as the runtime's. */
	private static final HttpClient HTTP = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1)
			.connectTimeout(Duration.ofSeconds(10)).build();
	/** Runtime clients of owned connections that were closed (the runtime's Client has no state of its own). */
	private static final Set<Object> CLOSED = Collections.newSetFromMap(Collections.synchronizedMap(new WeakHashMap<>()));

	@Override
	public Descriptor descriptor() {
		return new Descriptor(VENDOR, VERSION, "0.1", ">=1.0,<2.0", sdk(), Driver.Conformance.EXECUTE, null);
	}

	/** Gson's version, from its pom.properties (the core's lookup), else from the jar that holds Gson. */
	static Driver.SdkInfo sdk() {
		Driver.SdkInfo declared = Spi.sdkInfo(ARTIFACT, SUPPORTED);
		if (declared.installed() != null) {
			return declared;
		}
		return new Driver.SdkInfo(ARTIFACT, Versions.installed("com.google.gson.Gson", ChromaDriver.class), SUPPORTED);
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

	/** VN003 when Gson is missing or outside the pinned version (SPEC 5, item 3). */
	static void checkSdk() {
		Driver.SdkInfo sdk = sdk();
		if (sdk.installed() == null) {
			throw Spi.driverError("VN003", "Gson (" + ARTIFACT + "), which the generated Chroma runtime is built on, is not "
					+ "installed (the driver supports " + SUPPORTED + ")", null);
		}
		if (!Versions.inRange(sdk.installed(), SUPPORTED)) {
			throw Spi.driverError("VN003", "Gson " + sdk.installed() + " is not supported by the generated Chroma runtime "
					+ "(the driver supports " + ARTIFACT + " " + SUPPORTED + ")", null);
		}
	}

	static String text(Object value, String fallback) {
		return value == null || String.valueOf(value).isEmpty() ? fallback : String.valueOf(value);
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		if (!accepts(url)) {
			throw Spi.driverError("VN000", "not a Chroma URL: " + url + " (vecdsl:chroma:http://<host>:8000)", null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "unknown Chroma connection options " + unknown + "; known: " + OPTIONS, null);
		}
		String part = url.substring(PREFIX.length());
		URI endpoint;
		try {
			endpoint = URI.create(part);
		} catch (IllegalArgumentException e) {
			throw Spi.driverError("VN000", "not a Chroma URL: " + url + " (" + e.getMessage() + ")", e);
		}
		if (endpoint.getRawUserInfo() != null) {
			throw Spi.driverError("VN000", "the server URL must not contain user information; name the token's variable in "
					+ "the option tokenEnv", null);
		}
		if (endpoint.getHost() == null) {
			throw Spi.driverError("VN000", "the Chroma URL names no host: " + url, null);
		}
		String header = text(given.get("tokenHeader"), TOKEN_HEADERS.get(0));
		if (!TOKEN_HEADERS.contains(header)) {
			throw Spi.driverError("VN000", "tokenHeader must be one of " + TOKEN_HEADERS + ", got " + header, null);
		}
		String variable = text(given.get("tokenEnv"), DEFAULT_TOKEN_ENV);
		String token = env.apply(variable);
		if (token != null && !token.isEmpty()) {
			throw Spi.driverError("VC007", String.format(NO_HEADERS, variable, header), null);
		}
		checkSdk();
		Map<String, Object> args = new LinkedHashMap<>();
		args.put("uri", part);
		args.put("tenant", text(given.get("tenant"), DEFAULT_TENANT));
		args.put("database", text(given.get("database"), DEFAULT_DATABASE));
		ChromaRuntime.Client own = ChromaRuntime.connect(args);
		String base = (String) Adopt.get(own, "base");
		String tenant = (String) Adopt.get(own, "tenant");
		String database = (String) Adopt.get(own, "database");
		try {
			get(base, "/tenants/" + encode(tenant) + "/databases/" + encode(database), 30_000);
		} catch (IOException e) {
			throw Spi.driverError("VN000", "cannot connect to Chroma at " + part + " (tenant " + tenant + ", database "
					+ database + "): " + e.getMessage(), e);
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			throw Spi.driverError("VN000", "connecting to Chroma at " + part + " was interrupted", e);
		}
		return new ChromaSession(true, own, own);
	}

	static String encode(String segment) {
		return URLEncoder.encode(segment, StandardCharsets.UTF_8).replace("+", "%20");
	}

	/**
	 * One GET of the HTTP API by the driver itself; the body, or an IOException whose message has the runtime's form
	 * ({@code Chroma GET <path> returned <status>: <body>}) when the server answered with an error.
	 */
	static String get(String base, String path, long timeoutMs) throws IOException, InterruptedException {
		HttpRequest request = HttpRequest.newBuilder(URI.create(base + "/api/v2" + path))
				.timeout(Duration.ofMillis(Math.max(1, timeoutMs))).GET().build();
		HttpResponse<String> response = HTTP.send(request, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
		if (response.statusCode() >= 300) {
			throw new IOException("Chroma GET " + path + " returned " + response.statusCode() + ": " + response.body());
		}
		return response.body();
	}

	/** True for a generated runtime's Client, of the driver's copy or of any generated program's package. */
	static boolean isRuntimeClient(Object client) {
		return client != null && client.getClass().getSimpleName().equals("Client")
				&& client.getClass().getEnclosingClass() != null
				&& client.getClass().getEnclosingClass().getSimpleName().equals("ChromaRuntime");
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		if (!isRuntimeClient(client)) {
			throw Spi.driverError("VN004", "a Chroma connection wraps the ChromaRuntime.Client of a generated Java program "
					+ "(generated Java code has no Chroma SDK client), not "
					+ (client == null ? "null" : client.getClass().getName()), null);
		}
		if (options != null && !options.isEmpty()) {
			throw Spi.driverError("VN000", "a wrapped Chroma connection takes no options, got " + new TreeSet<>(options.keySet()),
					null);
		}
		checkSdk();
		ChromaRuntime.Client own;
		if (client instanceof ChromaRuntime.Client same) {
			own = same;
		} else {
			own = (ChromaRuntime.Client) Adopt.allocate(ChromaRuntime.Client.class);
			for (String field : List.of("base", "tenant", "database")) {
				Adopt.set(own, field, Adopt.get(client, field));
			}
		}
		return new ChromaSession(false, client, own);
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		ChromaSession c = (ChromaSession) session;
		Object raw;
		try {
			MethodHandle compiled = plan.compiled();
			raw = compiled.invoke(c.runtimeClient(), bindings);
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

	/** The status and Chroma's error class of a failed request in the cause chain, or null. */
	static Object[] returned(Throwable error) {
		for (Throwable t = error; t != null; t = t.getCause()) {
			Matcher m = RETURNED.matcher(String.valueOf(t.getMessage()));
			if (m.find()) {
				Matcher kind = ERROR_CLASS.matcher(m.group(4));
				return new Object[] {Integer.parseInt(m.group(3)), kind.find() ? kind.group(1) : null};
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
		Object[] answered = returned(error);
		if (answered != null) {
			int status = (Integer) answered[0];
			String kind = (String) answered[1];
			String code = kind == null ? "HTTP " + status : "HTTP " + status + " " + kind;
			if ("NotFoundError".equals(kind) || status == 404) {
				return new VendorFailure("VE003", false, code, message);
			}
			if ("UniqueConstraintError".equals(kind) || "IDAlreadyExists".equals(kind) || status == 409) {
				return new VendorFailure("VE002", false, code, message);
			}
			if ("RateLimitError".equals(kind) || status == 429 || status == 502 || status == 503 || status == 504) {
				return new VendorFailure("VE001", true, code, message);
			}
			if ("AuthorizationError".equals(kind) || "AuthError".equals(kind) || status == 401 || status == 403) {
				return new VendorFailure("VN000", true, code, message);
			}
			if (lowered.contains("does not exist") || lowered.contains("not found")) {
				return new VendorFailure("VE003", false, code, message);
			}
			if (lowered.contains("already exists")) {
				return new VendorFailure("VE002", false, code, message);
			}
			return new VendorFailure("VE000", false, code, message);
		}
		for (Throwable t = error; t != null; t = t.getCause()) {
			String name = t.getClass().getSimpleName();
			String text = t.getMessage() == null ? message : message + " (" + t.getMessage() + ")";
			if (t instanceof java.net.http.HttpConnectTimeoutException) {
				return new VendorFailure("VT001", true, name, text);
			}
			if (t instanceof java.net.http.HttpTimeoutException) {
				return new VendorFailure("VT000", true, name, text);
			}
			if (t instanceof java.net.ConnectException || t instanceof java.nio.channels.ClosedChannelException
					|| t instanceof java.net.UnknownHostException) {
				return new VendorFailure("VN000", true, name, t == error ? message : text);
			}
			if (t instanceof IOException && t != error) {
				return new VendorFailure("VN000", true, name, text);
			}
			if (t.getCause() == t) {
				break;
			}
		}
		String name = error.getClass().getSimpleName();
		if (lowered.contains("already exists")) {
			return new VendorFailure("VE002", false, name, message);
		}
		if (lowered.contains("does not exist") || lowered.contains("not found")) {
			return new VendorFailure("VE003", false, name, message);
		}
		return new VendorFailure("VE000", false, name, message);
	}

	/** A positive check: the connection's client is not closed and the server answers its heartbeat. */
	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		ChromaSession c = (ChromaSession) session;
		if (c.closed || CLOSED.contains(c.client)) {
			return false;
		}
		try {
			get((String) Adopt.get(c.own, "base"), "/heartbeat", timeoutMs != null && timeoutMs > 0 ? timeoutMs : 10_000);
			return true;
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			return false;
		} catch (IOException | RuntimeException e) {
			return false;
		}
	}

	/**
	 * The server's version, {@code GET /api/v2/version}, as the Python driver's {@code get_version()}: the version of the
	 * HTTP API Chroma 1.5.9 reports ("1.0.0"), not the release.
	 */
	@Override
	public String serverVersion(Session session) {
		ChromaSession c = (ChromaSession) session;
		try {
			String body = get((String) Adopt.get(c.own, "base"), "/version", 10_000).strip();
			if (body.startsWith("\"") && body.endsWith("\"") && body.length() >= 2) {
				body = body.substring(1, body.length() - 1);
			}
			return body.isEmpty() ? null : body;
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			return null;
		} catch (IOException | RuntimeException e) {
			return null;
		}
	}

	@Override
	public void close(Session session) {
		ChromaSession c = (ChromaSession) session;
		if (c.closed) {
			return;
		}
		c.closed = true;
		c.clients.clear();
		if (c.owned) {
			CLOSED.add(c.client);
			c.own.close();
		}
	}

	/** True when the client is the runtime client of an owned connection that was closed (for the TCK's probe). */
	public static boolean isClosed(Object client) {
		return CLOSED.contains(client);
	}

	// ------------------------------------------------------------------------------------------------ the session

	/**
	 * The vendor client is the runtime Client the connection was opened or wrapped with (what unwrap() returns); the
	 * runtime client is a function from each generated module's runtime class to that module's Client over the same base
	 * URL, tenant and database.
	 */
	static final class ChromaSession implements Session {
		final boolean owned;
		final Object client;
		final ChromaRuntime.Client own;
		final Map<Class<?>, Object> clients = new ConcurrentHashMap<>();
		final Function<Class<?>, Object> factory;
		volatile boolean closed;

		ChromaSession(boolean owned, Object client, ChromaRuntime.Client own) {
			this.owned = owned;
			this.client = client;
			this.own = own;
			this.factory = runtime -> clients.computeIfAbsent(runtime, this::adoptClient);
		}

		private Object adoptClient(Class<?> runtime) {
			if (closed) {
				throw new IllegalStateException("the Chroma session is closed");
			}
			if (runtime == ChromaRuntime.class) {
				return own;
			}
			if (client.getClass().getEnclosingClass() == runtime) {
				return client;
			}
			Object adopted = Adopt.allocate(Adopt.nested(runtime, "Client"));
			for (String field : List.of("base", "tenant", "database")) {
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
			return List.of();
		}
	}
}
