/*
 * vecdsl-driver-opensearch for Java (io.github.evolvec.vecdsl:vecdsl-driver-opensearch 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.opensearch;

import java.io.IOException;
import java.lang.invoke.MethodHandle;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.apache.hc.core5.http.Header;
import org.apache.hc.core5.http.HttpHost;
import org.apache.hc.core5.http.message.BasicHeader;
import org.apache.hc.core5.util.Timeout;

import org.opensearch.client.json.jackson.JacksonJsonpMapper;
import org.opensearch.client.opensearch.OpenSearchClient;
import org.opensearch.client.opensearch.generic.Body;
import org.opensearch.client.opensearch.generic.OpenSearchGenericClient;
import org.opensearch.client.opensearch.generic.Requests;
import org.opensearch.client.opensearch.generic.Response;
import org.opensearch.client.transport.httpclient5.ApacheHttpClient5Transport;
import org.opensearch.client.transport.httpclient5.ApacheHttpClient5TransportBuilder;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.driver.opensearch.runtime.OpenSearchRuntime;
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
 * The VDBC 0.1 vendor driver for OpenSearch in Java, through org.opensearch.client:opensearch-java: the generated
 * runtime sends every request with the SDK's generic client over its Apache HttpClient 5 transport, and the application
 * sees the SDK's OpenSearchClient over the same transport.
 *
 * <p>
 * The driver implements the SPI of SPEC 9.1. It runs the generated statement methods the core hands it in each plan
 * and holds no mapping from vecDSL to OpenSearch requests (the generator builds every request body). It ships the
 * generated Java runtime library byte for byte, in the package {@code org.ftn.vecdsl.vdbc.driver.opensearch.runtime}
 * instead of the program's, with the shared result-shape module {@code Shapes} the runtime calls for the result-shape
 * clauses of a hybrid search, and the runtime's source as the resource
 * {@code META-INF/vecdsl/runtime/OpenSearchRuntime.java} (SPEC 9.1, D22). OpenSearch is a fork of
 * Elasticsearch 7.10: the driver follows the design of the Java Elasticsearch driver and shares no code
 * with it.
 *
 * <p>
 * Where the driver adds code, and why (everything else is the generated code and its runtime):
 * <ul>
 * <li>URL {@code vecdsl:opensearch:<http or https URL>} and the options {@code user}, {@code passwordEnv},
 * {@code timeoutSeconds}, as the Python driver (no {@code apiKeyEnv}: the compose server's security plugin has no
 * API keys). The generated program reads VECDSL_OPENSEARCH_URL, the user from VECDSL_OPENSEARCH_USER (else
 * {@code admin}) and the password from VECDSL_OPENSEARCH_PASSWORD; a VDBC connection takes the server from the URL and
 * the credential from the variables the options name, through the connection's resolver; an unset password variable
 * means no credential, where the runtime would refuse to start.</li>
 * <li>The runtime's {@code Client} built without its constructor: the constructor reads the environment itself and
 * refuses an unset password. The driver builds the transport exactly as that constructor does (Jackson mapper, an
 * Authorization default header, the connection-request, response and connect timeouts of {@code timeoutSeconds}, 30 s
 * by default, automatic retries off) and adopts a runtime {@code Client} over it for each generated module.</li>
 * <li>{@code wrap}: the application's {@code org.opensearch.client.opensearch.OpenSearchClient} over an
 * {@code ApacheHttpClient5Transport} (its {@code _transport()} becomes the runtime's), or that transport itself;
 * no options and nothing changed on it (no session settings).</li>
 * <li>Hits: the key field, {@code score}, {@code highlight} and {@code explanation} taken out of each record (SPEC 9.3),
 * as the Python driver.</li>
 * <li>{@code translate}: the runtime's {@code OpenSearchFailure} carries the HTTP status and the error type in its
 * message, which become the vendor code {@code HTTP <status> <error type>}; a request that cannot reach the
 * server by its cause (connect refused, timeouts). The message and the exception stay the vendor's (SPEC 8.3).</li>
 * </ul>
 * Not offered: cancellation and a vendor-enforced statement timeout (features().cancel false, timeout CORE, as the
 * Python driver). The generated runtime sends each request with the blocking {@code execute} of the generic client
 * inside the statement's own method, so the driver holds no request to cancel; whether OpenSearch stops a search whose
 * request the client abandoned may still finish on the server.
 * {@code timeoutSeconds} bounds each request, not the statement. Not offered either: the connection's environment
 * resolver for {@code env("V")} in program text.
 */
public final class OpenSearchDriver implements VendorDriver {

	public static final String VERSION = "0.1.0";
	public static final String VENDOR = "opensearch";
	public static final String ARTIFACT = "org.opensearch.client:opensearch-java";
	/** The version the generated pom.xml pins (opensearch.properties, sdk.java.version), as a Maven range. */
	public static final String SUPPORTED = "[3.10.0]";
	public static final String DEFAULT_USER = "admin";
	public static final String DEFAULT_USER_ENV = "VECDSL_OPENSEARCH_USER";
	public static final String DEFAULT_PASSWORD_ENV = "VECDSL_OPENSEARCH_PASSWORD";
	/** The request timeout of the generated programs ({@code timeout_seconds} of their connect). */
	public static final double DEFAULT_TIMEOUT_SECONDS = 30;
	static final String PREFIX = "vecdsl:opensearch:";
	static final List<String> OPTIONS = List.of("user", "passwordEnv", "timeoutSeconds");
	static final Set<String> CONFLICT_TYPES = Set.of("resource_already_exists_exception",
			"version_conflict_engine_exception");
	static final Set<String> MISSING_TYPES = Set.of("index_not_found_exception", "resource_not_found_exception",
			"alias_not_found_exception");
	/** The runtime's failure text: "<METHOD> <path> failed with status <NNN>: <type>: <reason>". */
	private static final Pattern FAILED = Pattern.compile("failed with status (\\d{3}): ([A-Za-z0-9_.]+)?");
	private static final Pattern UNREADABLE = Pattern.compile("answered with status (\\d{3})");

	@Override
	public Descriptor descriptor() {
		return new Descriptor(VENDOR, VERSION, "0.1", ">=1.0,<2.0", sdk(), Driver.Conformance.EXECUTE, null);
	}

	/**
	 * opensearch-java 3.10.0 carries no pom.properties and no Implementation-Version (its manifest has the title, the
	 * build date and the git revision), so the core's lookup finds nothing. The installed version is
	 * the SDK's own constant {@code org.opensearch.client.transport.Version.VERSION}, else the jar's file name.
	 */
	static Driver.SdkInfo sdk() {
		Driver.SdkInfo declared = Spi.sdkInfo(ARTIFACT, SUPPORTED);
		if (declared.installed() != null) {
			return declared;
		}
		String version = null;
		try {
			Class<?> info = Class.forName("org.opensearch.client.transport.Version", false,
					OpenSearchDriver.class.getClassLoader());
			Object value = info.getField("VERSION").get(null);
			version = value == null ? null : String.valueOf(value);
		} catch (ReflectiveOperationException | RuntimeException | LinkageError e) {
			version = null;
		}
		if (version != null && !version.matches("\\d+\\.\\d+\\.\\d+.*")) {
			version = null;
		}
		if (version == null || version.isBlank()) {
			version = Versions.installed("org.opensearch.client.opensearch.OpenSearchClient", OpenSearchDriver.class);
		}
		return new Driver.SdkInfo(ARTIFACT, version, SUPPORTED);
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
		return (part.startsWith("http://") || part.startsWith("https://")) && part.split("//", 2)[1].length() > 0;
	}

	/** VN003 when opensearch-java is missing or outside the pinned range (SPEC 5, item 3). */
	static void checkSdk() {
		Driver.SdkInfo sdk = sdk();
		if (sdk.installed() == null) {
			throw Spi.driverError("VN003", "the OpenSearch Java client (" + ARTIFACT + ") is not installed (the driver "
					+ "supports " + SUPPORTED + ")", null);
		}
		if (!Versions.inRange(sdk.installed(), SUPPORTED)) {
			throw Spi.driverError("VN003", "the OpenSearch Java client " + sdk.installed() + " is not supported (the "
					+ "driver supports " + ARTIFACT + " " + SUPPORTED + ")", null);
		}
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		if (!accepts(url)) {
			throw Spi.driverError("VN000", "not an OpenSearch URL: " + url + " (vecdsl:opensearch:http://<host>:9201)", null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "unknown OpenSearch connection options " + unknown + "; known: " + OPTIONS, null);
		}
		String part = url.substring(PREFIX.length());
		URI endpoint;
		try {
			endpoint = URI.create(part);
		} catch (IllegalArgumentException e) {
			throw Spi.driverError("VN000", "not an OpenSearch URL: " + url + " (" + e.getMessage() + ")", e);
		}
		if (endpoint.getRawUserInfo() != null) {
			throw Spi.driverError("VN000", "the server URL must not contain user information; name the user in the option "
					+ "user and the password's variable in passwordEnv", null);
		}
		if (endpoint.getHost() == null) {
			throw Spi.driverError("VN000", "the OpenSearch URL names no host: " + url, null);
		}
		checkSdk();
		double seconds = DEFAULT_TIMEOUT_SECONDS;
		Object timeout = given.get("timeoutSeconds");
		if (timeout != null) {
			try {
				seconds = timeout instanceof Number n ? n.doubleValue() : Double.parseDouble(String.valueOf(timeout));
			} catch (NumberFormatException e) {
				throw Spi.driverError("VN000", "timeoutSeconds is not a number: " + timeout, e);
			}
			if (!(seconds > 0)) {
				throw Spi.driverError("VN000", "timeoutSeconds must be positive, got " + timeout, null);
			}
		}
		// The user from the option, else the variable the generated programs read, else admin; the password from the
		// variable passwordEnv names. An unset password variable means no credential.
		String user = name(given.get("user"), null);
		if (user == null) {
			String fromEnv = env.apply(DEFAULT_USER_ENV);
			user = fromEnv == null || fromEnv.isEmpty() ? DEFAULT_USER : fromEnv;
		}
		String password = env.apply(name(given.get("passwordEnv"), DEFAULT_PASSWORD_ENV));
		String authorization = password == null ? null
				: "Basic " + Base64.getEncoder().encodeToString((user + ":" + password).getBytes(StandardCharsets.UTF_8));
		ApacheHttpClient5Transport transport;
		try {
			transport = transport(endpoint, authorization, seconds);
		} catch (RuntimeException | java.net.URISyntaxException e) {
			throw Spi.driverError("VN000", "cannot build an OpenSearch client for " + part + ": " + e.getMessage(), e);
		}
		return new OsSession(true, new OpenSearchClient(transport), transport, part);
	}

	/** The transport as the runtime's Client constructor builds it, with the driver's credential and timeout. */
	static ApacheHttpClient5Transport transport(URI endpoint, String authorization, double seconds)
			throws java.net.URISyntaxException {
		Timeout limit = Timeout.ofMilliseconds(Math.round(seconds * 1000));
		ApacheHttpClient5TransportBuilder builder = ApacheHttpClient5TransportBuilder.builder(HttpHost.create(endpoint))
				.setMapper(new JacksonJsonpMapper());
		if (authorization != null) {
			builder.setDefaultHeaders(new Header[] {new BasicHeader("Authorization", authorization)});
		}
		return builder.setRequestConfigCallback(config -> config.setConnectionRequestTimeout(limit).setResponseTimeout(limit))
				.setConnectionConfigCallback(config -> config.setConnectTimeout(limit)).setAutomaticRetriesDisabled(true)
				.build();
	}

	private static String name(Object value, String fallback) {
		return value == null || String.valueOf(value).isEmpty() ? fallback : String.valueOf(value);
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		ApacheHttpClient5Transport transport;
		if (client instanceof OpenSearchClient os && os._transport() instanceof ApacheHttpClient5Transport t) {
			transport = t;
		} else if (client instanceof ApacheHttpClient5Transport t) {
			transport = t;
		} else {
			throw Spi.driverError("VN004", "an OpenSearch connection wraps an org.opensearch.client.opensearch."
					+ "OpenSearchClient over an ApacheHttpClient5Transport (or that transport), not "
					+ (client == null ? "null" : client.getClass().getName()
							+ (client instanceof OpenSearchClient o ? " over " + o._transport().getClass().getName() : "")),
					null);
		}
		if (options != null && !options.isEmpty()) {
			throw Spi.driverError("VN000", "a wrapped OpenSearch connection takes no options, got "
					+ new TreeSet<>(options.keySet()), null);
		}
		checkSdk();
		String url;
		try {
			url = transport.getNodes().keySet().iterator().next().getHost().toURI();
		} catch (RuntimeException e) {
			url = "the application's OpenSearch client";
		}
		return new OsSession(false, client, transport, url);
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		OsSession s = (OsSession) session;
		Object raw;
		try {
			MethodHandle compiled = plan.compiled();
			raw = compiled.invoke(s.runtimeClient(), bindings);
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
		return Raw.adapt(plan, raw);
	}

	@Override
	public VendorFailure translate(Throwable error) {
		String message = String.valueOf(error.getMessage());
		String lowered = message.toLowerCase(Locale.ROOT);
		for (Throwable t = error; t != null; t = t.getCause()) {
			String text = String.valueOf(t.getMessage());
			Matcher failed = FAILED.matcher(text);
			Matcher unreadable = UNREADABLE.matcher(text);
			Integer status = null;
			String kind = null;
			if (failed.find()) {
				status = Integer.parseInt(failed.group(1));
				kind = failed.group(2);
			} else if (unreadable.find()) {
				status = Integer.parseInt(unreadable.group(1));
			}
			if (status != null) {
				String code = "HTTP " + status + (kind == null || kind.isEmpty() ? "" : " " + kind);
				if (status == 404 || (kind != null && MISSING_TYPES.contains(kind))) {
					return new VendorFailure("VE003", false, code, message);
				}
				if (status == 409 || (kind != null && CONFLICT_TYPES.contains(kind))) {
					return new VendorFailure("VE002", false, code, message);
				}
				if (status == 429 || status == 502 || status == 503 || status == 504) {
					return new VendorFailure("VE001", true, code, message);
				}
				if (status == 408) {
					return new VendorFailure("VT000", true, code, message);
				}
				if (status == 401 || status == 403) {
					return new VendorFailure("VN000", true, code, message);
				}
				return new VendorFailure("VE000", false, code, message);
			}
			if (t.getCause() == t) {
				break;
			}
		}
		for (Throwable t = error; t != null; t = t.getCause()) {
			String name = t.getClass().getName();
			if (t instanceof java.net.SocketTimeoutException || name.endsWith(".ConnectionRequestTimeoutException")
					|| name.endsWith("ConnectTimeoutException")) {
				String simple = t.getClass().getSimpleName();
				return name.endsWith("ConnectTimeoutException") || name.endsWith(".ConnectionRequestTimeoutException")
						? new VendorFailure("VT001", true, simple, message)
						: new VendorFailure("VT000", true, simple, message);
			}
			if (t instanceof java.net.ConnectException || t instanceof java.net.UnknownHostException
					|| t instanceof java.net.NoRouteToHostException || t instanceof javax.net.ssl.SSLException) {
				return new VendorFailure("VN000", true, t.getClass().getSimpleName(), message);
			}
			if (t instanceof java.util.concurrent.CancellationException
					|| String.valueOf(t.getMessage()).contains("I/O reactor")
					|| String.valueOf(t.getMessage()).contains("Request execution cancelled")) {
				return new VendorFailure("VN001", true, t.getClass().getSimpleName(), message);
			}
			if (t.getCause() == t) {
				break;
			}
		}
		String name = error.getClass().getSimpleName();
		if (lowered.contains("already exist")) {
			return new VendorFailure("VE002", false, name, message);
		}
		if (lowered.contains("not found") || lowered.contains("no such index")) {
			return new VendorFailure("VE003", false, name, message);
		}
		return new VendorFailure("VE000", false, name, message);
	}

	/** GET / of the session's server within the timeout, or null when it does not answer with 200. */
	static JsonObject info(OsSession s, Integer timeoutMs) {
		if (s.closed) {
			return null;
		}
		OpenSearchGenericClient generic = new OpenSearchGenericClient(s.transport);
		CompletableFuture<String> answer = CompletableFuture.supplyAsync(() -> {
			try (Response response = generic.execute(Requests.create("GET", "/", List.of(), Map.of(), null))) {
				return response.getStatus() == 200 ? response.getBody().map(Body::bodyAsString).orElse(null) : null;
			} catch (IOException e) {
				return null;
			}
		});
		try {
			String text = timeoutMs != null && timeoutMs > 0 ? answer.get(timeoutMs, TimeUnit.MILLISECONDS) : answer.get();
			return text == null ? null : JsonParser.parseString(text).getAsJsonObject();
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			return null;
		} catch (ExecutionException | TimeoutException | RuntimeException e) {
			answer.cancel(true);
			return null;
		}
	}

	/**
	 * A positive check of the client (SPEC 6.3, item 4): not closed by the driver, and the server answers {@code GET /}
	 * within the timeout (the closed mark first, as the Python driver; unlike opensearch-py, the Java transport's
	 * close is terminal).
	 */
	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		OsSession s = (OsSession) session;
		return !s.closed && info(s, timeoutMs) != null;
	}

	/** The server's version ({@code GET /}, {@code version.number}), for example "3.9.0". */
	@Override
	public String serverVersion(Session session) {
		JsonObject answer = info((OsSession) session, 10_000);
		try {
			return answer == null ? null : answer.getAsJsonObject("version").get("number").getAsString();
		} catch (RuntimeException e) {
			return null;
		}
	}

	@Override
	public void close(Session session) {
		OsSession s = (OsSession) session;
		if (s.closed) {
			return;
		}
		s.closed = true;
		s.clients.clear();
		if (s.owned) {
			try {
				s.transport.close();
			} catch (IOException failure) {
				throw new IllegalStateException("cannot close the OpenSearch client: " + failure.getMessage(), failure);
			}
		}
	}

	// ------------------------------------------------------------------------------------------------ the session

	/**
	 * The vendor client is the OpenSearchClient (or the wrapped transport, what unwrap() returns); the runtime client is
	 * a function from each generated module's runtime class to that module's runtime Client over the same transport and
	 * URL.
	 */
	static final class OsSession implements Session {
		final boolean owned;
		final Object client;
		final ApacheHttpClient5Transport transport;
		final String url;
		final Map<Class<?>, Object> clients = new ConcurrentHashMap<>();
		final Function<Class<?>, Object> factory;
		volatile boolean closed;

		OsSession(boolean owned, Object client, ApacheHttpClient5Transport transport, String url) {
			this.owned = owned;
			this.client = client;
			this.transport = transport;
			this.url = url;
			this.factory = runtime -> clients.computeIfAbsent(runtime, this::adoptClient);
		}

		private Object adoptClient(Class<?> runtime) {
			if (closed) {
				throw new IllegalStateException("the OpenSearch session is closed");
			}
			Class<?> type = runtime == OpenSearchRuntime.class ? OpenSearchRuntime.Client.class
					: Adopt.nested(runtime, "Client");
			Object adopted = Adopt.allocate(type);
			Adopt.set(adopted, "url", url);
			Adopt.set(adopted, "transport", transport);
			Adopt.set(adopted, "generic", new OpenSearchGenericClient(transport));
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
