/*
 * vecdsl-driver-elasticsearch for Java (io.github.evolvec.vecdsl:vecdsl-driver-elasticsearch 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.elasticsearch;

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
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.apache.hc.core5.http.Header;
import org.apache.hc.core5.http.io.entity.EntityUtils;
import org.apache.hc.core5.http.message.BasicHeader;
import org.apache.hc.core5.util.Timeout;

import co.elastic.clients.elasticsearch.ElasticsearchClient;
import co.elastic.clients.json.jackson.Jackson3JsonpMapper;
import co.elastic.clients.transport.rest5_client.Rest5ClientTransport;
import co.elastic.clients.transport.rest5_client.low_level.Request;
import co.elastic.clients.transport.rest5_client.low_level.RequestOptions;
import co.elastic.clients.transport.rest5_client.low_level.Response;
import co.elastic.clients.transport.rest5_client.low_level.Rest5Client;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.driver.elasticsearch.runtime.ElasticsearchRuntime;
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
 * The VDBC 0.1 vendor driver for Elasticsearch in Java, through co.elastic.clients:elasticsearch-java: the generated
 * runtime sends every request with the SDK's low-level Rest5Client (httpclient5), and the application sees the SDK's
 * ElasticsearchClient over the same Rest5Client.
 *
 * <p>
 * The driver implements the SPI of SPEC 9.1. It runs the generated statement methods the core hands it in each plan
 * and holds no mapping from vecDSL to Elasticsearch requests (the generator builds every request body). It ships the
 * generated Java runtime library byte for byte, in the package {@code org.ftn.vecdsl.vdbc.driver.elasticsearch.runtime}
 * instead of the program's, and the same source as the resource
 * {@code META-INF/vecdsl/runtime/ElasticsearchRuntime.java} (SPEC 9.1, D22).
 *
 * <p>
 * Where the driver adds code, and why (everything else is the generated code and its runtime):
 * <ul>
 * <li>URL {@code vecdsl:elasticsearch:<http or https URL>} and the options {@code user}, {@code passwordEnv},
 * {@code apiKeyEnv}, {@code timeoutSeconds}, as the Python driver. The generated program reads
 * VECDSL_ELASTICSEARCH_URL and the password of user {@code elastic} from VECDSL_ELASTICSEARCH_PASSWORD; a VDBC connection
 * takes the server from the URL and the credential from the variables the options name, through the connection's
 * resolver: the API key first (default VECDSL_ELASTICSEARCH_API_KEY), else user and password; an unset variable means
 * no credential, where the runtime would refuse to start.</li>
 * <li>The runtime's {@code Client} built without its constructor: the constructor reads the environment itself and
 * refuses an unset password. The driver builds the Rest5Client exactly as that constructor does (an Authorization
 * default header, the connection-request, response and connect timeouts of {@code timeoutSeconds}, 30 s by default) and
 * adopts a runtime {@code Client} over it for each generated module.</li>
 * <li>{@code wrap}: the application's {@code co.elastic.clients.elasticsearch.ElasticsearchClient} over a Rest5Client
 * transport (its {@code restClient()} becomes the runtime's), or the application's Rest5Client itself;
 * no options and nothing changed on it (no session settings).</li>
 * <li>Hits: the key field, {@code score}, {@code highlight} and {@code explanation} taken out of each record (SPEC 9.3),
 * as the Python driver.</li>
 * <li>{@code translate}: the runtime's {@code ElasticsearchFailure} carries the HTTP status and the error type in its
 * message (the runtime keeps no response object), which become the vendor code {@code HTTP <status> <error type>}; a
 * request that cannot reach the server by its cause (connect refused, timeouts). The message and the exception stay the
 * vendor's (SPEC 8.3).</li>
 * </ul>
 * Not offered: cancellation and a vendor-enforced statement timeout (features().cancel false, timeout CORE, as the
 * Python driver). The generated runtime sends each request with the blocking {@code performRequest} inside the
 * statement's own method, so the driver holds no request to cancel; whether Elasticsearch stops a search whose
 * request the client cancelled may still finish on the server. {@code timeoutSeconds}
 * bounds each request, not the statement. Not offered either: the connection's environment resolver for
 * {@code env("V")} in program text.
 */
public final class ElasticsearchDriver implements VendorDriver {

	public static final String VERSION = "0.1.0";
	public static final String VENDOR = "elasticsearch";
	public static final String ARTIFACT = "co.elastic.clients:elasticsearch-java";
	/** The version the generated pom.xml pins (elasticsearch.properties), as a Maven range. */
	public static final String SUPPORTED = "[9.5.6]";
	public static final String DEFAULT_USER = "elastic";
	public static final String DEFAULT_PASSWORD_ENV = "VECDSL_ELASTICSEARCH_PASSWORD";
	public static final String DEFAULT_API_KEY_ENV = "VECDSL_ELASTICSEARCH_API_KEY";
	/** The request timeout of the generated programs ({@code timeout_seconds} of their connect). */
	public static final double DEFAULT_TIMEOUT_SECONDS = 30;
	static final String PREFIX = "vecdsl:elasticsearch:";
	static final List<String> OPTIONS = List.of("user", "passwordEnv", "apiKeyEnv", "timeoutSeconds");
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
	 * elasticsearch-java 9.5.6 carries no pom.properties and no Implementation-Version (its manifest has only the title),
	 * so the core's lookup finds nothing. The installed version is the SDK's own constant
	 * {@code co.elastic.clients.transport.VersionInfo.VERSION}, else the jar's file name.
	 */
	static Driver.SdkInfo sdk() {
		Driver.SdkInfo declared = Spi.sdkInfo(ARTIFACT, SUPPORTED);
		if (declared.installed() != null) {
			return declared;
		}
		String version = null;
		try {
			Class<?> info = Class.forName("co.elastic.clients.transport.VersionInfo", false,
					ElasticsearchDriver.class.getClassLoader());
			java.lang.reflect.Field field = info.getDeclaredField("VERSION");
			field.setAccessible(true);
			Object value = field.get(null);
			version = value == null ? null : String.valueOf(value);
		} catch (ReflectiveOperationException | RuntimeException | LinkageError e) {
			version = null;
		}
		if (version == null || version.isBlank()) {
			version = Versions.installed("co.elastic.clients.elasticsearch.ElasticsearchClient", ElasticsearchDriver.class);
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

	/** VN003 when elasticsearch-java is missing or outside the pinned range (SPEC 5, item 3). */
	static void checkSdk() {
		Driver.SdkInfo sdk = sdk();
		if (sdk.installed() == null) {
			throw Spi.driverError("VN003", "the Elasticsearch Java client (" + ARTIFACT + ") is not installed (the driver "
					+ "supports " + SUPPORTED + ")", null);
		}
		if (!Versions.inRange(sdk.installed(), SUPPORTED)) {
			throw Spi.driverError("VN003", "the Elasticsearch Java client " + sdk.installed() + " is not supported (the "
					+ "driver supports " + ARTIFACT + " " + SUPPORTED + ")", null);
		}
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		if (!accepts(url)) {
			throw Spi.driverError("VN000", "not an Elasticsearch URL: " + url + " (vecdsl:elasticsearch:http://<host>:9200)",
					null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "unknown Elasticsearch connection options " + unknown + "; known: " + OPTIONS,
					null);
		}
		String part = url.substring(PREFIX.length());
		URI endpoint;
		try {
			endpoint = URI.create(part);
		} catch (IllegalArgumentException e) {
			throw Spi.driverError("VN000", "not an Elasticsearch URL: " + url + " (" + e.getMessage() + ")", e);
		}
		if (endpoint.getRawUserInfo() != null) {
			throw Spi.driverError("VN000", "the server URL must not contain user information; name the user in the option "
					+ "user and the password's variable in passwordEnv", null);
		}
		if (endpoint.getHost() == null) {
			throw Spi.driverError("VN000", "the Elasticsearch URL names no host: " + url, null);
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
		// The API key first, then user and password, as the runtime's Client does; an unset variable means no
		// credential, where the runtime would refuse to start.
		String authorization = null;
		String apiKey = env.apply(name(given.get("apiKeyEnv"), DEFAULT_API_KEY_ENV));
		if (apiKey != null && !apiKey.isEmpty()) {
			authorization = "ApiKey " + apiKey;
		} else {
			String password = env.apply(name(given.get("passwordEnv"), DEFAULT_PASSWORD_ENV));
			if (password != null) {
				String user = name(given.get("user"), DEFAULT_USER);
				authorization = "Basic " + Base64.getEncoder().encodeToString((user + ":" + password)
						.getBytes(StandardCharsets.UTF_8));
			}
		}
		Timeout limit = Timeout.ofMilliseconds(Math.round(seconds * 1000));
		Rest5Client rest;
		try {
			var builder = Rest5Client.builder(endpoint);
			if (authorization != null) {
				builder.setDefaultHeaders(new Header[] {new BasicHeader("Authorization", authorization)});
			}
			rest = builder.setRequestConfigCallback(config -> config.setConnectionRequestTimeout(limit).setResponseTimeout(limit))
					.setConnectionConfigCallback(config -> config.setConnectTimeout(limit)).build();
		} catch (RuntimeException e) {
			throw Spi.driverError("VN000", "cannot build an Elasticsearch client for " + part + ": " + e.getMessage(), e);
		}
		ElasticsearchClient es = new ElasticsearchClient(new Rest5ClientTransport(rest, new Jackson3JsonpMapper()));
		return new EsSession(true, es, rest, part);
	}

	private static String name(Object value, String fallback) {
		return value == null || String.valueOf(value).isEmpty() ? fallback : String.valueOf(value);
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		Rest5Client rest;
		if (client instanceof ElasticsearchClient es && es._transport() instanceof Rest5ClientTransport transport) {
			rest = transport.restClient();
		} else if (client instanceof Rest5Client low) {
			rest = low;
		} else {
			throw Spi.driverError("VN004", "an Elasticsearch connection wraps a co.elastic.clients.elasticsearch."
					+ "ElasticsearchClient over a Rest5ClientTransport (or its Rest5Client), not "
					+ (client == null ? "null" : client.getClass().getName()
							+ (client instanceof ElasticsearchClient e ? " over " + e._transport().getClass().getName() : "")),
					null);
		}
		if (options != null && !options.isEmpty()) {
			throw Spi.driverError("VN000", "a wrapped Elasticsearch connection takes no options, got "
					+ new TreeSet<>(options.keySet()), null);
		}
		checkSdk();
		String url;
		try {
			url = rest.getNodes().get(0).getHost().toURI();
		} catch (RuntimeException e) {
			url = "the application's Elasticsearch client";
		}
		return new EsSession(false, client, rest, url);
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		EsSession e = (EsSession) session;
		Object raw;
		try {
			MethodHandle compiled = plan.compiled();
			raw = compiled.invoke(e.runtimeClient(), bindings);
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
			if (t instanceof IllegalStateException && String.valueOf(t.getMessage()).contains("I/O reactor")) {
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
	static JsonObject info(EsSession e, Integer timeoutMs) {
		Request request = new Request("GET", "/");
		if (timeoutMs != null && timeoutMs > 0) {
			Timeout limit = Timeout.ofMilliseconds(timeoutMs);
			request.setOptions(RequestOptions.DEFAULT.toBuilder().setRequestConfig(
					org.apache.hc.client5.http.config.RequestConfig.custom().setConnectionRequestTimeout(limit)
							.setResponseTimeout(limit).build()));
		}
		try {
			Response response = e.rest.performRequest(request);
			if (response.getStatusCode() != 200) {
				return null;
			}
			return JsonParser.parseString(EntityUtils.toString(response.getEntity(), StandardCharsets.UTF_8))
					.getAsJsonObject();
		} catch (IOException | RuntimeException | org.apache.hc.core5.http.ParseException failure) {
			return null;
		}
	}

	/** A positive check of the client (SPEC 6.3, item 4): the server answers {@code GET /} within the timeout. */
	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		EsSession e = (EsSession) session;
		return !e.closed && info(e, timeoutMs == null ? null : timeoutMs) != null;
	}

	/** The server's version ({@code GET /}, {@code version.number}), for example "9.5.6". */
	@Override
	public String serverVersion(Session session) {
		JsonObject answer = info((EsSession) session, 10_000);
		try {
			return answer == null ? null : answer.getAsJsonObject("version").get("number").getAsString();
		} catch (RuntimeException e) {
			return null;
		}
	}

	@Override
	public void close(Session session) {
		EsSession e = (EsSession) session;
		if (e.closed) {
			return;
		}
		e.closed = true;
		e.clients.clear();
		if (e.owned) {
			try {
				e.rest.close();
			} catch (IOException failure) {
				throw new IllegalStateException("cannot close the Elasticsearch client: " + failure.getMessage(), failure);
			}
		}
	}

	// ------------------------------------------------------------------------------------------------ the session

	/**
	 * The vendor client is the ElasticsearchClient (or the wrapped Rest5Client, what unwrap() returns); the runtime
	 * client is a function from each generated module's runtime class to that module's runtime Client over the same
	 * Rest5Client and URL.
	 */
	static final class EsSession implements Session {
		final boolean owned;
		final Object client;
		final Rest5Client rest;
		final String url;
		final Map<Class<?>, Object> clients = new ConcurrentHashMap<>();
		final Function<Class<?>, Object> factory;
		volatile boolean closed;

		EsSession(boolean owned, Object client, Rest5Client rest, String url) {
			this.owned = owned;
			this.client = client;
			this.rest = rest;
			this.url = url;
			this.factory = runtime -> clients.computeIfAbsent(runtime, this::adoptClient);
		}

		private Object adoptClient(Class<?> runtime) {
			if (closed) {
				throw new IllegalStateException("the Elasticsearch session is closed");
			}
			Class<?> type = runtime == ElasticsearchRuntime.class ? ElasticsearchRuntime.Client.class
					: Adopt.nested(runtime, "Client");
			Object adopted = Adopt.allocate(type);
			Adopt.set(adopted, "url", url);
			Adopt.set(adopted, "rest", rest);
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
