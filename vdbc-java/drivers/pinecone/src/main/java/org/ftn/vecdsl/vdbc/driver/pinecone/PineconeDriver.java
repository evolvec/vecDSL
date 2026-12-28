/*
 * vecdsl-driver-pinecone for Java (io.github.evolvec.vecdsl:vecdsl-driver-pinecone 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.pinecone;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.lang.invoke.MethodHandle;
import java.net.ConnectException;
import java.net.InetAddress;
import java.net.URI;
import java.net.URISyntaxException;
import java.net.UnknownHostException;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.HttpTimeoutException;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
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

import com.google.gson.JsonElement;
import com.google.gson.JsonParser;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.driver.pinecone.runtime.PineconeRuntime;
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
 * The VDBC 0.1 vendor driver for Pinecone serverless (API 2026-07) in Java, over Pinecone's REST API with the JDK's
 * java.net.http: the generated Java runtime sends the documented requests itself, because the Java SDK
 * (io.pinecone:pinecone-client 6.2.0, API 2025-10) has no Documents API, so the generated pom.xml pins no vendor SDK,
 * only Gson, as Vespa.
 *
 * <p>
 * The driver implements the SPI of SPEC 9.1. It runs the generated statement methods the core hands it in each plan
 * and holds no mapping from vecDSL to Pinecone requests (the generator builds every index schema, filter, scoring
 * clause and write layout). It ships the generated Java runtime library byte for byte, in the package
 * {@code org.ftn.vecdsl.vdbc.driver.pinecone.runtime} instead of the program's, and the same source as the resource
 * {@code META-INF/vecdsl/runtime/PineconeRuntime.java} (SPEC 9.1, D22).
 *
 * <p>
 * Where the driver adds code, and why (everything else is the generated code and its runtime), as the Python driver:
 * <ul>
 * <li>URL {@code vecdsl:pinecone:https://<control host>} and the options {@code apiKeyEnv}, {@code timeoutSeconds},
 * {@code indexHost}: the generated program reads VECDSL_PINECONE_URI, the key from VECDSL_PINECONE_API_KEY and an
 * optional index host from VECDSL_PINECONE_INDEX_HOST; a VDBC connection takes the control plane from the URL and the
 * key from the variable the option names, through the connection's resolver. {@code indexHost} sends every data-plane
 * request to one host (the API mock, test servers).</li>
 * <li>Refusals of the URL: user information, a path, a query, {@code http://} to a host that is not the loopback (the
 * API key travels in a header).</li>
 * <li>The runtime's {@code Client} built through the runtime's own {@code connect}, and one listing of the project's
 * indexes at {@code connect} through the runtime's {@code listObjects} (free of read units, with the runtime's retries of a
 * repeatable request), so a wrong key or an unreachable control plane is a connect error (VN000, VT001 for a
 * timeout).</li>
 * <li>{@code wrap}: the runtime's own {@code Client} (the driver's copy, or the {@code PineconeRuntime.Client} of a
 * generated module the application holds); anything else is VN004. There is no Java SDK client to wrap.</li>
 * <li>Hits: {@code id} (or the key field of scroll and get rows) and {@code score} taken out of each record
 * (SPEC 9.3).</li>
 * <li>{@code translate}: the runtime's {@code PineconeException} (the HTTP status and the error body's code) to VDBC
 * codes; a request that does not reach the endpoint by its cause; a runtime wait that passes its limit (an index that
 * is not ready or not gone, a write the reads do not show yet) is VT000 with the vendor code {@code vecdsl.visibility}
 * (SPEC 6.4, D26).</li>
 * <li>{@code close()} of an owned connection closes the runtime Client's HttpClient too (the runtime's own close only
 * clears its host caches), so the client is closed with the connection; a wrapped client is left as it is.</li>
 * </ul>
 * Not offered: cancellation and a vendor-enforced statement timeout (features().cancel false, timeout CORE, as the
 * Python driver): the runtime sends each request with the blocking {@code HttpClient.send}, and Pinecone has no
 * operation that stops a running request. {@code timeoutSeconds} (30 s) bounds each HTTP request, not a statement; the
 * runtime's own waits keep their limits (VECDSL_PINECONE_WAIT_SECONDS, VECDSL_PINECONE_INDEX_TIMEOUT, read from the
 * process environment). Not offered either: the connection's environment resolver for {@code env("V")} in program text
 *
 * <p>
 * Visibility (D26): the generated runtime waits after every write until searches reach the write's log position and
 * filtered fetches show it, and until a created index is ready and a dropped one is gone; the driver adds no wait
 * (SPEC 9.4, rule 6). Index statistics stay eventually consistent.
 */
public final class PineconeDriver implements VendorDriver {

	public static final String VERSION = "0.1.0";
	public static final String VENDOR = "pinecone";
	/** No vendor SDK: the SDK the descriptor names is the JDK module the runtime sends its requests with. */
	public static final String SDK_PACKAGE = "java.net.http";
	public static final String SUPPORTED = "the JDK's java.net.http (Java 21 or later); the generated pom.xml pins no vendor "
			+ "SDK (only com.google.code.gson:gson)";
	public static final String DEFAULT_API_KEY_ENV = "VECDSL_PINECONE_API_KEY";
	public static final double DEFAULT_TIMEOUT_SECONDS = 30;
	public static final String VISIBILITY = "vecdsl.visibility";
	static final String PREFIX = "vecdsl:pinecone:";
	static final List<String> OPTIONS = List.of("apiKeyEnv", "timeoutSeconds", "indexHost");
	private static final Pattern STATUS = Pattern.compile(" returned (\\d{3}): ");
	/** The runtime's bounded waits (D26): poll limits, log positions, filtered reads that do not see a write yet. */
	private static final Pattern WAIT = Pattern.compile("( after \\d+(\\.\\d+)? s$| did not reach log position |"
			+ "do not see the last write yet)");

	@Override
	public Descriptor descriptor() {
		return new Descriptor(VENDOR, VERSION, "0.1", ">=1.0,<2.0", sdk(), Driver.Conformance.EXECUTE, null);
	}

	/** The JDK's java.net.http at the running JVM's version: nothing a range could exclude (T-VER-2 n/a). */
	static Driver.SdkInfo sdk() {
		return new Driver.SdkInfo(SDK_PACKAGE, Runtime.version().toString(), SUPPORTED);
	}

	/** windowedTotals false: with-total and aggregate are unsupported on Pinecone (MAPPING.md row 92). */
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

	static boolean loopback(String host) {
		String h = host.startsWith("[") && host.endsWith("]") ? host.substring(1, host.length() - 1) : host;
		if (h.equalsIgnoreCase("localhost")) {
			return true;
		}
		if (!h.matches("[0-9.]+") && !h.contains(":")) {
			return false; // a name other than localhost is never resolved here
		}
		try {
			return InetAddress.getByName(h).isLoopbackAddress();
		} catch (UnknownHostException e) {
			return false;
		}
	}

	/** An https URL without user information, path, query or fragment (http only to the loopback), without a trailing /. */
	static String base(String text, String what) {
		URI parsed;
		try {
			parsed = new URI(text);
		} catch (URISyntaxException e) {
			throw Spi.driverError("VN000", "not a Pinecone " + what + ": " + text + " (" + e.getMessage() + ")", e);
		}
		String scheme = parsed.getScheme();
		if (!"http".equals(scheme) && !"https".equals(scheme) || parsed.getHost() == null) {
			throw Spi.driverError("VN000", "not a Pinecone " + what + ": " + text
					+ " (vecdsl:pinecone:https://api.pinecone.io)", null);
		}
		if (parsed.getRawUserInfo() != null) {
			throw Spi.driverError("VN000", "the " + what + " must not contain user information; name the API key's variable "
					+ "in the option apiKeyEnv", null);
		}
		String path = parsed.getRawPath();
		if ((path != null && !path.isEmpty() && !path.equals("/")) || parsed.getRawQuery() != null
				|| parsed.getRawFragment() != null) {
			throw Spi.driverError("VN000", "a Pinecone " + what + " takes no path, query or fragment: " + text, null);
		}
		if (scheme.equals("http") && !loopback(parsed.getHost())) {
			throw Spi.driverError("VN000", "the " + what + " " + text + " is plain http to a host that is not the loopback; "
					+ "the API key travels in a header, so use https (http is for a mock or test server on this machine)",
					null);
		}
		return text.replaceAll("/+$", "");
	}

	static double timeout(Object value) {
		if (value == null) {
			return DEFAULT_TIMEOUT_SECONDS;
		}
		double seconds;
		try {
			seconds = value instanceof Number n ? n.doubleValue() : Double.parseDouble(String.valueOf(value));
		} catch (NumberFormatException e) {
			throw Spi.driverError("VN000", "the option timeoutSeconds takes a number of seconds, not " + value, e);
		}
		if (!(seconds > 0)) {
			throw Spi.driverError("VN000", "the option timeoutSeconds must be positive, not " + value, null);
		}
		return seconds;
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		if (!accepts(url)) {
			throw Spi.driverError("VN000", "not a Pinecone URL: " + url + " (vecdsl:pinecone:https://api.pinecone.io)", null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "unknown Pinecone connection options " + unknown + "; known: " + OPTIONS, null);
		}
		String uri = base(url.substring(PREFIX.length()), "URL");
		Object indexHost = given.get("indexHost");
		String host = indexHost != null && !String.valueOf(indexHost).isEmpty()
				? base(String.valueOf(indexHost), "index host (option indexHost)") : null;
		double seconds = timeout(given.get("timeoutSeconds"));
		Object named = given.get("apiKeyEnv");
		String variable = named == null || String.valueOf(named).isEmpty() ? DEFAULT_API_KEY_ENV : String.valueOf(named);
		String apiKey = env.apply(variable);
		if (apiKey == null || apiKey.isEmpty()) {
			throw Spi.driverError("VN000", "the environment variable " + variable + " is not set (the Pinecone API key)", null);
		}
		Map<String, Object> args = new LinkedHashMap<>();
		args.put("uri", uri);
		args.put("api_key", apiKey);
		args.put("index_host", host);
		args.put("timeout", seconds);
		PineconeRuntime.Client client = PineconeRuntime.connect(args);
		try {
			// the generated code's own listing of the project's indexes, with the runtime's retries of a repeatable
			// request (as the Python driver's runtime._control)
			PineconeRuntime.listObjects(client, Map.of("kind", "collections"));
		} catch (RuntimeException e) {
			VendorFailure failure = translate(e);
			client.close();
			((HttpClient) Adopt.get(client, "http")).close();
			String code = failure.code().equals("VT000") || failure.code().equals("VT001") ? "VT001" : "VN000";
			throw Spi.driverError(code, "cannot reach the Pinecone control plane at " + uri + ": " + failure.vendorCode()
					+ ": " + failure.vendorMessage(), e);
		}
		PineconeSession session = new PineconeSession(true, client);
		return session;
	}

	/** True for the runtime's Client of the driver's copy or of any generated module (vecdsl.*.PineconeRuntime.Client). */
	static boolean isRuntimeClient(Object client) {
		return client != null && client.getClass().getSimpleName().equals("Client")
				&& client.getClass().getEnclosingClass() != null
				&& client.getClass().getEnclosingClass().getSimpleName().equals("PineconeRuntime");
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		if (!isRuntimeClient(client)) {
			throw Spi.driverError("VN004", "a Pinecone connection wraps the runtime's PineconeRuntime.Client (of the driver "
					+ "or of a generated module; the Java SDK has no Documents API), not "
					+ (client == null ? "null" : client.getClass().getName()), null);
		}
		if (options != null && !options.isEmpty()) {
			throw Spi.driverError("VN000", "a wrapped Pinecone connection takes no options, got "
					+ new TreeSet<>(options.keySet()), null);
		}
		return new PineconeSession(false, client);
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		PineconeSession s = (PineconeSession) session;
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

	/** The error body's code (" NOT_FOUND"), or an empty string. */
	static String bodyCode(String body) {
		int brace = body.indexOf('{');
		if (brace < 0) {
			return "";
		}
		try {
			JsonElement json = JsonParser.parseString(body.substring(brace));
			if (!json.isJsonObject()) {
				return "";
			}
			JsonElement inner = json.getAsJsonObject().get("error");
			JsonElement code = inner != null && inner.isJsonObject() ? inner.getAsJsonObject().get("code")
					: json.getAsJsonObject().get("code");
			return code != null && code.isJsonPrimitive() && !code.getAsString().isEmpty() ? " " + code.getAsString() : "";
		} catch (RuntimeException e) {
			return "";
		}
	}

	@Override
	public VendorFailure translate(Throwable error) {
		String message = String.valueOf(error.getMessage());
		for (Throwable t = error; t != null; t = t.getCause()) {
			String name = t.getClass().getSimpleName();
			String text = String.valueOf(t.getMessage());
			if (name.equals("PineconeException")) {
				Matcher status = STATUS.matcher(text);
				int code = -1;
				try {
					code = (int) Adopt.get(t, "status");
				} catch (IllegalStateException e) {
					if (status.find()) {
						code = Integer.parseInt(status.group(1));
					}
				}
				String body = status.find(0) ? text.substring(status.end()) : text;
				String vendor = "HTTP " + code + bodyCode(body);
				if (code == 401 || code == 403) {
					return new VendorFailure("VN000", true, vendor, message);
				}
				if (code == 404) {
					return new VendorFailure("VE003", false, vendor, message);
				}
				if (code == 409) {
					return new VendorFailure("VE002", false, vendor, message);
				}
				if (code == 408) {
					return new VendorFailure("VT000", true, vendor, message);
				}
				if (code == 429 || code >= 500) {
					return new VendorFailure("VE001", true, vendor, message);
				}
				return new VendorFailure("VE000", false, vendor, message);
			}
			if (t instanceof HttpTimeoutException) {
				return new VendorFailure("VT000", true, name, message);
			}
			if (t instanceof ConnectException || t instanceof UnknownHostException
					|| (t instanceof IOException && !(t instanceof UncheckedIOException) && t.getCause() == null
							&& text.toLowerCase(Locale.ROOT).contains("connection"))) {
				return new VendorFailure("VN000", true, name, message);
			}
			if (t instanceof IllegalStateException && WAIT.matcher(text).find()) {
				// the runtime's bounded waits: an index that is not ready or not gone, a write reads do not show yet (D26)
				return new VendorFailure("VT000", true, VISIBILITY, message);
			}
			if (t.getCause() == t) {
				break;
			}
		}
		String name = error.getClass().getSimpleName();
		String lowered = message.toLowerCase(Locale.ROOT);
		if (error instanceof UncheckedIOException || error instanceof IOException) {
			return new VendorFailure("VN000", true, name, message);
		}
		if (lowered.contains("already exist")) {
			return new VendorFailure("VE002", false, name, message);
		}
		if (lowered.contains("not found") || lowered.contains("does not exist")) {
			return new VendorFailure("VE003", false, name, message);
		}
		return new VendorFailure("VE000", false, name, message);
	}

	// ------------------------------------------------------------------------------------------------ the checks

	/** The runtime's API version (PineconeRuntime.API_VERSION, package-private there), for example "2026-07". */
	static String apiVersion() {
		try {
			java.lang.reflect.Field f = PineconeRuntime.class.getDeclaredField("API_VERSION");
			f.setAccessible(true);
			return String.valueOf(f.get(null));
		} catch (ReflectiveOperationException e) {
			throw new IllegalStateException("the runtime's PineconeRuntime has no API_VERSION", e);
		}
	}

	/**
	 * The status and body of one GET of the control plane with the session's HttpClient, key and timeout; on a
	 * transport failure the status is null and the second element is the exception.
	 */
	static Object[] get(PineconeSession s, String path, Integer timeoutMs) {
		Duration timeout = timeoutMs != null && timeoutMs > 0 ? Duration.ofMillis(timeoutMs) : s.timeout();
		HttpRequest request = HttpRequest.newBuilder(URI.create(s.control() + path)).GET().timeout(timeout)
				.header("Api-Key", s.apiKey()).header("X-Pinecone-Api-Version", apiVersion())
				.header("Accept", "application/json").build();
		try {
			HttpResponse<String> answer = s.http().send(request, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
			return new Object[] {answer.statusCode(), answer.body()};
		} catch (IOException | RuntimeException e) {
			return new Object[] {null, e};
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			return new Object[] {null, new IllegalStateException("interrupted", e)};
		}
	}

	/** Pinecone serverless reports no server version: the API version the runtime speaks, for example "API 2026-07". */
	@Override
	public String serverVersion(Session session) {
		return "API " + apiVersion();
	}

	/** A positive check (SPEC 6.3, item 4): the session is open and the control plane lists the project's indexes. */
	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		PineconeSession s = (PineconeSession) session;
		if (s.closed) {
			return false;
		}
		Object[] answer = get(s, "/indexes", timeoutMs);
		return answer[0] != null && (int) answer[0] == 200;
	}

	@Override
	public void close(Session session) {
		PineconeSession s = (PineconeSession) session;
		if (s.closed) {
			return;
		}
		s.closed = true;
		s.clients.clear();
		if (s.owned) {
			// the runtime's Client.close() only clears its host caches; an owned connection also closes the HttpClient
			// (Java 21), so the client the connection made is closed with it (T-CONN-1)
			((PineconeRuntime.Client) s.client).close();
			s.http().close();
		}
	}

	// ------------------------------------------------------------------------------------------------ the session

	/**
	 * The vendor client is the runtime's Client (what unwrap() returns); the runtime client is a function from each
	 * generated module's runtime class to that module's Client over the same HttpClient, endpoints, key, timeout and
	 * host caches.
	 */
	static final class PineconeSession implements Session {
		final boolean owned;
		final Object client;
		final Map<Class<?>, Object> clients = new ConcurrentHashMap<>();
		final Function<Class<?>, Object> factory;
		volatile boolean closed;

		PineconeSession(boolean owned, Object client) {
			this.owned = owned;
			this.client = client;
			this.factory = runtime -> clients.computeIfAbsent(runtime, this::adoptClient);
		}

		String control() {
			return (String) Adopt.get(client, "control");
		}

		String apiKey() {
			return (String) Adopt.get(client, "apiKey");
		}

		Duration timeout() {
			return (Duration) Adopt.get(client, "timeout");
		}

		HttpClient http() {
			return (HttpClient) Adopt.get(client, "http");
		}

		private Object adoptClient(Class<?> runtime) {
			if (closed) {
				throw new IllegalStateException("the Pinecone session is closed");
			}
			Class<?> type = runtime == PineconeRuntime.class ? PineconeRuntime.Client.class : Adopt.nested(runtime, "Client");
			if (type.isInstance(client)) {
				return client;
			}
			Object adopted = Adopt.allocate(type);
			for (String field : List.of("http", "control", "apiKey", "indexHost", "timeout", "hosts", "schemas")) {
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
