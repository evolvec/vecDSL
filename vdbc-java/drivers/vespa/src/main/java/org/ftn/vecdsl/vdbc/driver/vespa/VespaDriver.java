/*
 * vecdsl-driver-vespa for Java (io.github.evolvec.vecdsl:vecdsl-driver-vespa 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.vespa;

import java.io.IOException;
import java.lang.invoke.MethodHandle;
import java.lang.reflect.Constructor;
import java.net.URI;
import java.net.URISyntaxException;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Function;
import java.util.regex.Pattern;

import com.google.gson.JsonElement;
import com.google.gson.JsonParseException;
import com.google.gson.JsonParser;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.driver.vespa.runtime.VespaRuntime;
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
 * The VDBC 0.1 vendor driver for Vespa in Java, over Vespa's HTTP APIs with the JDK's java.net.http: the generated
 * runtime speaks the deploy API of the config server, document/v1 and the query API itself, with Gson for JSON. There
 * is no vendor SDK.
 *
 * <p>
 * The driver implements the SPI of SPEC 9.1. It runs the generated statement methods the core hands it in each plan
 * and holds no mapping from vecDSL to Vespa requests (the generator builds the application package files, the YQL texts
 * and the query bodies). It ships the generated Java runtime library byte for byte, in the package
 * {@code org.ftn.vecdsl.vdbc.driver.vespa.runtime} instead of the program's, and the same source as the resource
 * {@code META-INF/vecdsl/runtime/VespaRuntime.java} (SPEC 9.1, D22).
 *
 * <p>
 * Two endpoints serve one application: the query and document API (the URL) and the config server's deploy API
 * ({@code configUrl}, by default the URL's scheme and host with port 19071). Every DDL statement of a program deploys
 * the whole application package it builds, which replaces the application the node runs; so the driver refuses, at
 * {@code connect}, a node whose active application is not a vecDSL package (no content cluster {@code vecdsl} in its
 * services.xml) unless {@code allowReplace} is true (as the Python driver).
 *
 * <p>
 * Where the driver adds code, and why (everything else is the generated code and its runtime):
 * <ul>
 * <li>URL {@code vecdsl:vespa:http://<host>:<port>} and the options {@code configUrl}, {@code tokenEnv},
 * {@code timeoutSeconds}, {@code allowReplace}, as the Python driver. The generated program reads VECDSL_VESPA_URL,
 * VECDSL_VESPA_CONFIG_URL and the bearer token from VECDSL_VESPA_TOKEN; a VDBC connection takes the query endpoint from
 * the URL, the config server from the option and the token from the variable the option names, through the
 * connection's resolver.</li>
 * <li>The runtime's {@code Client} built with its own constructor (it reads no environment; its {@code connect} does)
 * for the driver's runtime copy, and adopted over the same HttpClient, URLs, token and timeout for each generated module
 *.</li>
 * <li>Checks at {@code connect} and in {@code isValid}: before the first deployment only the config server answers, so
 * both check its health ({@code /state/v1/health}), and the query endpoint ({@code /status.html}) only while an
 * application is active; {@code connect} also reads the active application's services.xml (the refusal above).</li>
 * <li>{@code wrap}: the runtime's own {@code Client} (the driver's copy, or the {@code VespaRuntime.Client} of a
 * generated module the application already holds); anything else is VN004. Unlike the Python runtime's, the Java
 * runtime's Client holds an HttpClient that its {@code close()} shuts down, so a closed Client is not valid.</li>
 * <li>Hits: {@code id}, {@code score}, {@code highlight} and {@code explanation} taken out of each record (SPEC 9.3).</li>
 * <li>{@code translate}: the runtime's {@code VespaException} (the HTTP status in its message, "... failed with HTTP
 * NNN: ...") and {@code ConflictException} to VDBC codes; a request that does not reach the endpoint ("METHOD URL
 * failed: java.net...") by its cause; a runtime wait that passes its limit ("... within N s", a deployment that does not
 * converge or serve, a reindexing run) is VT000 with the vendor code {@code vecdsl.visibility} (SPEC 6.4, D26).</li>
 * </ul>
 * Not offered: cancellation and a vendor-enforced statement timeout (features().cancel false, timeout CORE, as the
 * Python driver). The runtime sends each request with the blocking {@code HttpClient.send} inside the statement's own
 * method; a feed request that timed out on the client may still be applied by Vespa.
 * {@code timeoutSeconds} (30 s, as in the generated programs) bounds each HTTP request, not the
 * statement; deployments keep the runtime's limits of 600 s and 300 s. mTLS is not offered in 0.1. Not offered either:
 * the connection's environment resolver for {@code env("V")} in program text.
 */
public final class VespaDriver implements VendorDriver {

	public static final String VERSION = "0.1.0";
	public static final String VENDOR = "vespa";
	/** No vendor SDK: the SDK the descriptor names is the JDK module the runtime sends its requests with. */
	public static final String SDK_PACKAGE = "java.net.http";
	public static final String SUPPORTED = "the JDK's java.net.http (Java 21 or later); the generated pom.xml pins no vendor "
			+ "SDK (only com.google.code.gson:gson)";
	public static final String DEFAULT_TOKEN_ENV = "VECDSL_VESPA_TOKEN";
	public static final double DEFAULT_TIMEOUT_SECONDS = 30;
	/** The config server's port (vespa.properties {@code config.port}). */
	public static final int CONFIG_PORT = 19071;
	public static final String CLUSTER = "vecdsl";
	public static final String VISIBILITY = "vecdsl.visibility";
	static final String PREFIX = "vecdsl:vespa:";
	static final List<String> OPTIONS = List.of("configUrl", "tokenEnv", "timeoutSeconds", "allowReplace");
	static final String INSTANCE = "/application/v2/tenant/default/application/default/environment/prod/region/default"
			+ "/instance/default";
	private static final Pattern SERVICES = Pattern.compile("<content\\b[^>]*\\bid\\s*=\\s*[\"']" + CLUSTER + "[\"']");
	private static final Pattern TRANSPORT = Pattern.compile("^(GET|POST|PUT|DELETE) \\S+ (failed: |was interrupted)");
	private static final Pattern STATUS = Pattern.compile("failed with HTTP (\\d{3})");
	private static final Pattern WAIT = Pattern.compile(" within \\d+(\\.\\d+)? (s\\b|seconds)");
	private static final List<String> MISSING = List.of("does not exist", "not found", "unknown document type",
			"could not find", "no such");

	@Override
	public Descriptor descriptor() {
		return new Descriptor(VENDOR, VERSION, "0.1", ">=1.0,<2.0", sdk(), Driver.Conformance.EXECUTE, null);
	}

	/** The JDK's java.net.http at the running JVM's version: nothing a range could exclude (T-VER-2 n/a). */
	static Driver.SdkInfo sdk() {
		return new Driver.SdkInfo(SDK_PACKAGE, Runtime.version().toString(), SUPPORTED);
	}

	/** windowedTotals false: with-total is the totalCount of a query of the filter, every match (MAPPING.md note 23). */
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

	/** Scheme, host and port of an http(s) URL without user information, path, query or fragment. */
	static String base(String text, String what) {
		URI parsed;
		try {
			parsed = new URI(text);
		} catch (URISyntaxException e) {
			throw Spi.driverError("VN000", "not a Vespa " + what + ": " + text + " (" + e.getMessage() + ")", e);
		}
		String scheme = parsed.getScheme();
		if (!"http".equals(scheme) && !"https".equals(scheme) || parsed.getHost() == null) {
			throw Spi.driverError("VN000", "not a Vespa " + what + ": " + text + " (vecdsl:vespa:http://<host>:8080)", null);
		}
		if (parsed.getRawUserInfo() != null) {
			throw Spi.driverError("VN000", "the " + what + " must not contain user information; name the token's variable "
					+ "in the option tokenEnv", null);
		}
		String path = parsed.getRawPath();
		if ((path != null && !path.isEmpty() && !path.equals("/")) || parsed.getRawQuery() != null
				|| parsed.getRawFragment() != null) {
			throw Spi.driverError("VN000", "a Vespa " + what + " takes no path, query or fragment: " + text, null);
		}
		int port = parsed.getPort() >= 0 ? parsed.getPort() : scheme.equals("https") ? 443 : 8080;
		return scheme + "://" + parsed.getHost() + ":" + port;
	}

	private static String host(String base) {
		return base.substring(0, base.lastIndexOf(':'));
	}

	static boolean flag(Object value) {
		if (value instanceof Boolean b) {
			return b;
		}
		if (value instanceof String s && (s.equalsIgnoreCase("true") || s.equalsIgnoreCase("false"))) {
			return s.equalsIgnoreCase("true");
		}
		throw Spi.driverError("VN000", "the option allowReplace takes true or false, not " + value, null);
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		if (!accepts(url)) {
			throw Spi.driverError("VN000", "not a Vespa URL: " + url + " (vecdsl:vespa:http://<host>:8080)", null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "unknown Vespa connection options " + unknown + "; known: " + OPTIONS, null);
		}
		String query = base(url.substring(PREFIX.length()), "URL");
		Object configured = given.get("configUrl");
		String config = configured != null ? base(String.valueOf(configured), "config server URL")
				: host(query) + ":" + CONFIG_PORT;
		boolean replace = given.containsKey("allowReplace") && flag(given.get("allowReplace"));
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
		Object variable = given.get("tokenEnv");
		String token = env.apply(variable == null || String.valueOf(variable).isEmpty() ? DEFAULT_TOKEN_ENV
				: String.valueOf(variable));
		if (token != null && token.isEmpty()) {
			token = null;
		}
		VespaRuntime.Client client = newClient(query, config, token, seconds);
		VespaSession session = new VespaSession(true, client);
		try {
			String problem = health(session);
			if (problem != null) {
				throw Spi.driverError("VN000", "the Vespa config server at " + config + " is not up: " + problem, null);
			}
			Boolean ours;
			try {
				ours = vecdslApplication(session);
			} catch (IllegalStateException e) {
				throw Spi.driverError("VN000", "cannot read the active application from " + config + ": " + e.getMessage(), e);
			}
			if (Boolean.FALSE.equals(ours) && !replace) {
				throw Spi.driverError("VN000", "the Vespa node runs an application that is not a vecDSL package (no content "
						+ "cluster vecdsl in its services.xml); every DDL statement deploys the whole package and would "
						+ "replace it; connect with the option allowReplace true to allow that", null);
			}
			if (ours != null) {
				problem = serving(session);
				if (problem != null) {
					throw Spi.driverError("VN000", "the Vespa query endpoint " + query + " does not answer: " + problem, null);
				}
			}
		} catch (RuntimeException failure) {
			client.close();
			throw failure;
		}
		return session;
	}

	/** The runtime's own constructor (package-private: it reads no environment, its connect does). */
	static VespaRuntime.Client newClient(String url, String configUrl, String token, double timeout) {
		try {
			Constructor<VespaRuntime.Client> make = VespaRuntime.Client.class.getDeclaredConstructor(String.class,
					String.class, String.class, double.class);
			make.setAccessible(true);
			return make.newInstance(url, configUrl, token, timeout);
		} catch (java.lang.reflect.InvocationTargetException e) {
			throw Spi.driverError("VN000", "cannot build a Vespa client for " + url + ": " + e.getCause(), e.getCause());
		} catch (ReflectiveOperationException e) {
			throw new IllegalStateException("the runtime's VespaRuntime.Client has no (String, String, String, double) "
					+ "constructor", e);
		}
	}

	/** True for the runtime's Client of the driver's copy or of any generated module (vecdsl.*.VespaRuntime.Client). */
	static boolean isRuntimeClient(Object client) {
		return client != null && client.getClass().getSimpleName().equals("Client")
				&& client.getClass().getEnclosingClass() != null
				&& client.getClass().getEnclosingClass().getSimpleName().equals("VespaRuntime");
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		if (!isRuntimeClient(client)) {
			throw Spi.driverError("VN004", "a Vespa connection wraps the runtime's VespaRuntime.Client (of the driver or of a "
					+ "generated module), not " + (client == null ? "null" : client.getClass().getName()), null);
		}
		if (options != null && !options.isEmpty()) {
			throw Spi.driverError("VN000", "a wrapped Vespa connection takes no options, got " + new TreeSet<>(options.keySet()),
					null);
		}
		return new VespaSession(false, client);
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		VespaSession s = (VespaSession) session;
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
		for (Throwable t = error; t != null; t = t.getCause()) {
			String name = t.getClass().getSimpleName();
			String text = String.valueOf(t.getMessage());
			String lowered = text.toLowerCase(Locale.ROOT);
			if (name.equals("ConflictException")) {
				return new VendorFailure("VE002", false, name, message);
			}
			if (name.equals("VespaException")) {
				if (TRANSPORT.matcher(text).find() && !STATUS.matcher(text).find()) {
					// java.net.http could not reach the endpoint (refused, reset, DNS, request timeout)
					if (lowered.contains("timed out") || lowered.contains("httptimeoutexception")) {
						return new VendorFailure("VT000", true, name, message);
					}
					return new VendorFailure("VN000", true, name, message);
				}
				var status = STATUS.matcher(text);
				if (status.find()) {
					int code = Integer.parseInt(status.group(1));
					String vendor = "HTTP " + code;
					if (code == 404 || MISSING.stream().anyMatch(lowered::contains)) {
						return new VendorFailure("VE003", false, vendor, message);
					}
					if (code == 409 || code == 412) {
						return new VendorFailure("VE002", false, vendor, message);
					}
					if (code == 429 || code == 502 || code == 503 || code == 504 || code == 507) {
						return new VendorFailure("VE001", true, vendor, message);
					}
					if (code == 408) {
						return new VendorFailure("VT000", true, vendor, message);
					}
					if (code == 401 || code == 403) {
						return new VendorFailure("VN000", true, vendor, message);
					}
					return new VendorFailure("VE000", false, vendor, message);
				}
				if (MISSING.stream().anyMatch(lowered::contains)) {
					return new VendorFailure("VE003", false, name, message);
				}
				return new VendorFailure("VE000", false, name, message);
			}
			if (t instanceof IllegalStateException && WAIT.matcher(text).find()) {
				// the runtime's bounded waits: convergence and serving after a deployment, a reindexing run (D26)
				return new VendorFailure("VT000", true, VISIBILITY, message);
			}
			if (t.getCause() == t) {
				break;
			}
		}
		String name = error.getClass().getSimpleName();
		String lowered = message.toLowerCase(Locale.ROOT);
		if (MISSING.stream().anyMatch(lowered::contains)) {
			return new VendorFailure("VE003", false, name, message);
		}
		return new VendorFailure("VE000", false, name, message);
	}

	// ------------------------------------------------------------------------------------------------ the checks

	/** The status and body of one GET with the session's HttpClient, token and timeout; null status when unreachable. */
	static Object[] get(VespaSession s, String base, String path, Integer timeoutMs) {
		HttpRequest.Builder request = HttpRequest.newBuilder(URI.create(base + path)).GET().timeout(Duration.ofMillis(
				timeoutMs != null && timeoutMs > 0 ? timeoutMs : Math.round(s.timeout() * 1000)));
		String token = s.token();
		if (token != null && !token.isEmpty()) {
			request.header("Authorization", "Bearer " + token);
		}
		try {
			HttpResponse<String> answer = s.http().send(request.build(), HttpResponse.BodyHandlers.ofString(
					StandardCharsets.UTF_8));
			return new Object[] {answer.statusCode(), answer.body()};
		} catch (IOException | RuntimeException e) {
			return new Object[] {null, String.valueOf(e)};
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			return new Object[] {null, "interrupted"};
		}
	}

	private static String shorten(Object body) {
		String text = String.valueOf(body);
		return text.length() > 200 ? text.substring(0, 200) : text;
	}

	/** Null when the config server reports itself up, else what it answered. */
	static String health(VespaSession s) {
		return health(s, null);
	}

	static String health(VespaSession s, Integer timeoutMs) {
		Object[] answer = get(s, s.configUrl(), "/state/v1/health", timeoutMs);
		if (answer[0] == null) {
			return String.valueOf(answer[1]);
		}
		String code = null;
		try {
			JsonElement json = JsonParser.parseString(String.valueOf(answer[1]));
			code = json.getAsJsonObject().getAsJsonObject("status").get("code").getAsString();
		} catch (RuntimeException e) {
			code = null;
		}
		return (int) answer[0] == 200 && "up".equals(code) ? null : "HTTP " + answer[0] + ": " + shorten(answer[1]);
	}

	/** Null when the query endpoint answers /status.html, else what it answered. */
	static String serving(VespaSession s) {
		return serving(s, null);
	}

	static String serving(VespaSession s, Integer timeoutMs) {
		Object[] answer = get(s, s.url(), "/status.html", timeoutMs);
		if (answer[0] == null) {
			return String.valueOf(answer[1]);
		}
		return (int) answer[0] == 200 ? null : "HTTP " + answer[0] + ": " + shorten(answer[1]);
	}

	/** Whether an application is active (the application listing is not empty), as the runtime's deployed(). */
	static boolean active(VespaSession s, Integer timeoutMs) {
		Object[] answer = get(s, s.configUrl(), "/application/v2/tenant/default/application/", timeoutMs);
		if (answer[0] == null || (int) answer[0] != 200) {
			throw new IllegalStateException("listing the applications failed with " + (answer[0] == null ? "" : "HTTP ")
					+ answer[0] + ": " + shorten(answer[1]));
		}
		try {
			JsonElement json = JsonParser.parseString(String.valueOf(answer[1]));
			return json.isJsonArray() ? !json.getAsJsonArray().isEmpty() : json.isJsonObject() && !json.getAsJsonObject().isEmpty();
		} catch (JsonParseException e) {
			throw new IllegalStateException("the application listing is not JSON: " + shorten(answer[1]), e);
		}
	}

	/** Null without an active application; whether the active one is a vecDSL package (content cluster vecdsl). */
	static Boolean vecdslApplication(VespaSession s) {
		if (!active(s, null)) {
			return null;
		}
		Object[] answer = get(s, s.configUrl(), INSTANCE + "/content/services.xml", null);
		return answer[0] != null && (int) answer[0] == 200 && SERVICES.matcher(String.valueOf(answer[1])).find();
	}

	/**
	 * Vespa's version from {@code /ApplicationStatus} (config server, else the query endpoint), for example "8.781.11".
	 */
	@Override
	public String serverVersion(Session session) {
		VespaSession s = (VespaSession) session;
		for (String base : List.of(s.configUrl(), s.url())) {
			Object[] answer = get(s, base, "/ApplicationStatus", 10_000);
			if (answer[0] == null || (int) answer[0] != 200) {
				continue;
			}
			try {
				String version = JsonParser.parseString(String.valueOf(answer[1])).getAsJsonObject()
						.getAsJsonObject("application").getAsJsonObject("vespa").get("version").getAsString();
				if (version != null && !version.isEmpty()) {
					return version;
				}
			} catch (RuntimeException e) {
				// the next endpoint
			}
		}
		return null;
	}

	/**
	 * A positive check (SPEC 6.3, item 4): the session is open, its HttpClient is not shut down, the config server is
	 * up, and the query endpoint answers while an application is active.
	 */
	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		VespaSession s = (VespaSession) session;
		if (s.closed || s.http().isTerminated()) {
			return false;
		}
		try {
			if (health(s, timeoutMs) != null) {
				return false;
			}
			return !active(s, timeoutMs) || serving(s, timeoutMs) == null;
		} catch (RuntimeException e) {
			return false;
		}
	}

	@Override
	public void close(Session session) {
		VespaSession s = (VespaSession) session;
		if (s.closed) {
			return;
		}
		s.closed = true;
		s.clients.clear();
		if (s.owned) {
			// the runtime's Client.close() stops the feeds of every Client adopted over it (they share halted and feeds), waits
			// for them, then shuts its HttpClient down (Java 21), which waits for requests in flight
			((VespaRuntime.Client) s.client).close();
		}
	}

	// ------------------------------------------------------------------------------------------------ the session

	/**
	 * The vendor client is the runtime's Client (what unwrap() returns); the runtime client is a function from each
	 * generated module's runtime class to that module's Client over the same HttpClient, URLs, token and timeout.
	 */
	static final class VespaSession implements Session {
		final boolean owned;
		final Object client;
		final Map<Class<?>, Object> clients = new ConcurrentHashMap<>();
		final Function<Class<?>, Object> factory;
		volatile boolean closed;

		VespaSession(boolean owned, Object client) {
			this.owned = owned;
			this.client = client;
			this.factory = runtime -> clients.computeIfAbsent(runtime, this::adoptClient);
		}

		String url() {
			return (String) Adopt.get(client, "url");
		}

		String configUrl() {
			return (String) Adopt.get(client, "configUrl");
		}

		String token() {
			return (String) Adopt.get(client, "token");
		}

		double timeout() {
			return (double) Adopt.get(client, "timeout");
		}

		HttpClient http() {
			return (HttpClient) Adopt.get(client, "http");
		}

		private Object adoptClient(Class<?> runtime) {
			if (closed) {
				throw new IllegalStateException("the Vespa session is closed");
			}
			Class<?> type = runtime == VespaRuntime.class ? VespaRuntime.Client.class : Adopt.nested(runtime, "Client");
			if (type.isInstance(client)) {
				return client;
			}
			Object adopted = Adopt.allocate(type);
			// halted and feeds: the module's feeds stop when the session's Client is closed
			for (String field : List.of("url", "configUrl", "token", "timeout", "http", "halted", "feeds")) {
				Adopt.set(adopted, field, Adopt.get(client, field));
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
