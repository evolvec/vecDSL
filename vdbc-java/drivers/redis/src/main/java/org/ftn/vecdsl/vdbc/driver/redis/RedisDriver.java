/*
 * vecdsl-driver-redis for Java (io.github.evolvec.vecdsl:vecdsl-driver-redis 0.1.0). Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.redis;

import java.lang.invoke.MethodHandle;
import java.net.URI;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Function;

import redis.clients.jedis.Connection;
import redis.clients.jedis.DefaultJedisClientConfig;
import redis.clients.jedis.HostAndPort;
import redis.clients.jedis.Jedis;
import redis.clients.jedis.RedisProtocol;
import redis.clients.jedis.SslOptions;
import redis.clients.jedis.exceptions.JedisAccessControlException;
import redis.clients.jedis.exceptions.JedisBusyException;
import redis.clients.jedis.exceptions.JedisConnectionException;
import redis.clients.jedis.exceptions.JedisDataException;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.driver.redis.runtime.RedisRuntime;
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
 * The VDBC 0.1 vendor driver for Redis Open Source with the Query Engine in Java, through redis.clients:jedis: the
 * generated runtime sends every command as raw arguments over one Jedis connection in RESP2
 * ({@code Jedis.sendCommand}) and reads the replies as bytes.
 *
 * <p>
 * The driver implements the SPI of SPEC 9.1. It runs the generated statement methods the core hands it in each plan
 * and holds no mapping from vecDSL to Redis commands (the generator builds every command's arguments). It ships the
 * generated Java runtime library byte for byte, in the package {@code org.ftn.vecdsl.vdbc.driver.redis.runtime} instead
 * of the program's, and the same source as the resource {@code META-INF/vecdsl/runtime/RedisRuntime.java} (SPEC 9.1,
 * D22). The Query Engine (RediSearch) and RedisJSON are part of Redis Open Source 8.
 *
 * <p>
 * Where the driver adds code, and why (everything else is the generated code and its runtime):
 * <ul>
 * <li>URL {@code vecdsl:redis:redis://<host>:<port>[/0]} and {@code vecdsl:redis:rediss://...}, and the options
 * {@code username}, {@code passwordEnv}, {@code timeoutSeconds}, as the Python driver. The generated program reads
 * VECDSL_REDIS_URL, the user from VECDSL_REDIS_USER and the password from VECDSL_REDIS_PASSWORD; a VDBC connection takes
 * the server from the URL and the credential from the variables the options name, through the connection's resolver;
 * an unset variable means no credential.</li>
 * <li>The runtime's {@code Client} built without its {@code connect}: {@code connect} reads the environment itself. The
 * driver opens one Jedis connection as {@code connect} does (RESP2, TLS for rediss) with the driver's credential, a
 * connect timeout of at most 10 s and a socket timeout of {@code timeoutSeconds} (30 s by default, as the Python
 * driver; the runtime's own is 30 s too), connects once, and adopts a runtime {@code Client} over that Jedis for each
 * generated module.</li>
 * <li>Logical databases: the Query Engine indexes database 0 only, so a URL that names another numbered database is
 * refused at {@code open} (VN000), as the runtime refuses it.</li>
 * <li>{@code wrap}: the application's {@code redis.clients.jedis.Jedis} (one connection) in RESP2, used as it is, or a
 * RESP3 Jedis refused with VN004 (the runtime reads RESP2 replies); a Jedis on another database than 0 is VN000.
 * Nothing is changed on it and it is not closed by the driver (the Python driver opens a connection of
 * its own with the application's settings, which a Jedis does not expose).</li>
 * <li>Hits: the key (the runtime's records carry it under {@code id}) and {@code score} taken out of each record (SPEC
 * 9.3), as the Python driver.</li>
 * <li>{@code translate}: the reply's error prefix (ERR, WRONGTYPE, NOPERM, SEARCH_INDEX_NOT_FOUND, ...) is the vendor
 * code, the Query Engine's message decides missing or existing objects; Jedis's connection and access-control errors
 * by class; the runtime's WATCH conflict is VE002. The message and the exception stay the vendor's (SPEC 8.3).</li>
 * </ul>
 * Not offered: cancellation (features().cancel false: a command that runs on the server cannot be stopped from the
 * client, CLIENT KILL would end the connection the statement runs on; what the server
 * does with such a statement is not checked) and a vendor-enforced statement timeout (timeout CORE).
 * {@code timeoutSeconds} bounds each reply, not the statement. Not offered either: the connection's environment
 * resolver for {@code env("V")} in program text.
 */
public final class RedisDriver implements VendorDriver {

	public static final String VERSION = "0.1.0";
	public static final String VENDOR = "redis";
	public static final String ARTIFACT = "redis.clients:jedis";
	/** The version the generated pom.xml pins (redis.properties), as a Maven range. */
	public static final String SUPPORTED = "[8.0.2]";
	public static final String DEFAULT_USER_ENV = "VECDSL_REDIS_USER";
	public static final String DEFAULT_PASSWORD_ENV = "VECDSL_REDIS_PASSWORD";
	/** The socket timeout of a reply (the Python driver's; the generated runtime's own is 30 s as well). */
	public static final double DEFAULT_TIMEOUT_SECONDS = 30;
	/** The connect timeout at most (the Python driver's CONNECT_TIMEOUT_SECONDS and the runtime's TIMEOUT). */
	public static final double CONNECT_TIMEOUT_SECONDS = 10;
	static final String PREFIX = "vecdsl:redis:";
	static final List<String> OPTIONS = List.of("username", "passwordEnv", "timeoutSeconds");
	static final List<String> MISSING = List.of("unknown index name", "no such index", "unknown index", "not found",
			"unknown alias", "alias does not exist", "no such user", "user does not exist");
	static final List<String> EXISTS = List.of("index already exists", "alias already exists", "already exists");
	static final Set<String> TRANSIENT = Set.of("LOADING", "BUSY", "TRYAGAIN", "OOM", "MASTERDOWN", "CLUSTERDOWN");

	@Override
	public Descriptor descriptor() {
		return new Descriptor(VENDOR, VERSION, "0.1", ">=1.0,<2.0", sdk(), Driver.Conformance.EXECUTE, null);
	}

	/** jedis 8.0.2 carries META-INF/maven/redis.clients/jedis/pom.properties, which the core's lookup reads. */
	static Driver.SdkInfo sdk() {
		Driver.SdkInfo declared = Spi.sdkInfo(ARTIFACT, SUPPORTED);
		if (declared.installed() != null) {
			return declared;
		}
		return new Driver.SdkInfo(ARTIFACT, Versions.installed("redis.clients.jedis.Jedis", RedisDriver.class), SUPPORTED);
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
		return (part.startsWith("redis://") || part.startsWith("rediss://")) && part.split("//", 2)[1].length() > 0;
	}

	/** VN003 when jedis is missing or outside the pinned range (SPEC 5, item 3). */
	static void checkSdk() {
		Driver.SdkInfo sdk = sdk();
		if (sdk.installed() == null) {
			throw Spi.driverError("VN003", "the Redis Java client (" + ARTIFACT + ") is not installed (the driver supports "
					+ SUPPORTED + ")", null);
		}
		if (!Versions.inRange(sdk.installed(), SUPPORTED)) {
			throw Spi.driverError("VN003", "the Redis Java client " + sdk.installed() + " is not supported (the driver "
					+ "supports " + ARTIFACT + " " + SUPPORTED + ")", null);
		}
	}

	/** The scheme, host and port of a redis:// or rediss:// URL; refuses what the runtime refuses, and user information. */
	static URI endpoint(String part) {
		URI uri;
		try {
			uri = URI.create(part);
		} catch (IllegalArgumentException e) {
			throw Spi.driverError("VN000", "not a Redis URL: " + part + " (" + e.getMessage() + ")", e);
		}
		if (!("redis".equals(uri.getScheme()) || "rediss".equals(uri.getScheme())) || uri.getHost() == null) {
			throw Spi.driverError("VN000", "not a Redis URL: " + part + " (vecdsl:redis:redis://<host>:6379 or "
					+ "vecdsl:redis:rediss://<host>:<port>)", null);
		}
		if (uri.getRawUserInfo() != null) {
			throw Spi.driverError("VN000", "the server URL must not contain user information; name the user in the option "
					+ "username and the password's variable in passwordEnv", null);
		}
		if (uri.getRawQuery() != null || uri.getRawFragment() != null) {
			throw Spi.driverError("VN000", "a Redis URL takes no query or fragment: " + part, null);
		}
		String database = uri.getRawPath() == null ? "" : URLDecoder.decode(uri.getRawPath(), StandardCharsets.UTF_8)
				.replaceFirst("^/", "");
		if (!database.isEmpty() && !database.equals("0")) {
			throw Spi.driverError("VN000", "the URL names database " + database + ": the Query Engine indexes only "
					+ "database 0 (FT.CREATE answers 'Cannot create index on db != 0'); a vecDSL logical database is a name "
					+ "prefix in database 0", null);
		}
		return uri;
	}

	@Override
	public Session open(String url, Map<String, Object> options, Function<String, String> env) {
		if (!accepts(url)) {
			throw Spi.driverError("VN000", "not a Redis URL: " + url + " (vecdsl:redis:redis://<host>:6379)", null);
		}
		Map<String, Object> given = options == null ? Map.of() : options;
		Set<String> unknown = new TreeSet<>(given.keySet());
		unknown.removeAll(OPTIONS);
		if (!unknown.isEmpty()) {
			throw Spi.driverError("VN000", "unknown Redis connection options " + unknown + "; known: " + OPTIONS, null);
		}
		String part = url.substring(PREFIX.length());
		URI uri = endpoint(part);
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
		// The user from the option, else the variable the generated programs read, else the default user; the password
		// from the variable passwordEnv names. An unset variable means no credential.
		String user = given.get("username") == null || String.valueOf(given.get("username")).isEmpty()
				? env.apply(DEFAULT_USER_ENV) : String.valueOf(given.get("username"));
		Object passwordEnv = given.get("passwordEnv");
		String password = env.apply(passwordEnv == null || String.valueOf(passwordEnv).isEmpty() ? DEFAULT_PASSWORD_ENV
				: String.valueOf(passwordEnv));
		int socket = (int) Math.max(1, Math.round(seconds * 1000));
		int connect = (int) Math.max(1, Math.round(Math.min(CONNECT_TIMEOUT_SECONDS, seconds) * 1000));
		DefaultJedisClientConfig.Builder config = DefaultJedisClientConfig.builder().connectionTimeoutMillis(connect)
				.socketTimeoutMillis(socket).protocol(RedisProtocol.RESP2).database(0);
		if ("rediss".equals(uri.getScheme())) {
			config.sslOptions(SslOptions.defaults());
		}
		if (user != null && !user.isEmpty()) {
			config.user(user);
		}
		if (password != null) {
			config.password(password);
		}
		Jedis jedis = new Jedis(new HostAndPort(uri.getHost(), uri.getPort() < 0 ? 6379 : uri.getPort()), config.build());
		try {
			jedis.connect();
		} catch (RuntimeException e) {
			try {
				jedis.close();
			} catch (RuntimeException ignored) {
				// the connection never opened
			}
			throw e;
		}
		return new RedisSession(true, jedis, part);
	}

	@Override
	public Session wrap(Object client, Map<String, Object> options) {
		if (!(client instanceof Jedis jedis)) {
			throw Spi.driverError("VN004", "a Redis connection wraps a redis.clients.jedis.Jedis (one connection, RESP2), "
					+ "not " + (client == null ? "null" : client.getClass().getName()), null);
		}
		if (options != null && !options.isEmpty()) {
			throw Spi.driverError("VN000", "a wrapped Redis connection takes no options, got "
					+ new TreeSet<>(options.keySet()), null);
		}
		checkSdk();
		Connection connection = jedis.getConnection();
		RedisProtocol protocol = connection == null ? null : connection.getRedisProtocol();
		if (protocol == RedisProtocol.RESP3) {
			throw Spi.driverError("VN004", "the wrapped Jedis speaks RESP3; the Redis runtime reads RESP2 replies (build it "
					+ "with DefaultJedisClientConfig.builder().protocol(RedisProtocol.RESP2))", null);
		}
		int database = database(jedis);
		if (database != 0) {
			throw Spi.driverError("VN000", "the wrapped Jedis uses database " + database + ": the Query Engine indexes only "
					+ "database 0", null);
		}
		String url;
		try {
			HostAndPort at = connection.getHostAndPort();
			url = "redis://" + at.getHost() + ":" + at.getPort();
		} catch (RuntimeException e) {
			url = "the application's Jedis";
		}
		return new RedisSession(false, jedis, url);
	}

	/**
	 * The database of a Jedis: {@code getDB()} follows only {@code select} calls, not the database of its client
	 * configuration, so the server's own {@code CLIENT INFO} decides when it is readable (Redis 6.2 and
	 * later); otherwise {@code getDB()}.
	 */
	static int database(Jedis jedis) {
		int known = jedis.getDB();
		if (known != 0) {
			return known;
		}
		try {
			java.util.regex.Matcher m = java.util.regex.Pattern.compile("(?:^| )db=(\\d+)").matcher(jedis.clientInfo());
			return m.find() ? Integer.parseInt(m.group(1)) : known;
		} catch (RuntimeException e) {
			return known;
		}
	}

	@Override
	public RawResult execute(Session session, StatementPlan plan, Map<String, Object> bindings,
			ExecutionContext context) {
		RedisSession s = (RedisSession) session;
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

	/** The error prefix of a reply: the first word of the message when it is an upper-case code (ERR, WRONGTYPE, ...). */
	static String prefix(String message) {
		if (message == null) {
			return null;
		}
		String first = message.split(" ", 2)[0];
		return first.length() > 1 && first.matches("[A-Z][A-Z_]+") ? first : null;
	}

	@Override
	public VendorFailure translate(Throwable error) {
		String message = String.valueOf(error.getMessage());
		for (Throwable t = error; t != null; t = t.getCause()) {
			if (t instanceof JedisAccessControlException) {
				String code = prefix(t.getMessage());
				return new VendorFailure("VN000", true, code == null ? t.getClass().getSimpleName() : code, message);
			}
			if (t instanceof JedisBusyException) {
				return new VendorFailure("VE001", true, "BUSY", message);
			}
			if (t instanceof JedisDataException data) {
				String reply = String.valueOf(data.getMessage());
				String code = prefix(reply);
				String kind = code == null ? data.getClass().getSimpleName() : code;
				String lowered = reply.toLowerCase(Locale.ROOT);
				if ("NOAUTH".equals(code) || "WRONGPASS".equals(code) || "NOPERM".equals(code)) {
					return new VendorFailure("VN000", true, kind, message);
				}
				if (code != null && TRANSIENT.contains(code)) {
					return new VendorFailure("VE001", true, kind, message);
				}
				if (EXISTS.stream().anyMatch(lowered::contains)) {
					return new VendorFailure("VE002", false, kind, message);
				}
				if (MISSING.stream().anyMatch(lowered::contains)) {
					return new VendorFailure("VE003", false, kind, message);
				}
				return new VendorFailure("VE000", false, kind, message);
			}
			if (t instanceof JedisConnectionException) {
				for (Throwable c = t; c != null; c = c.getCause()) {
					if (c instanceof java.net.SocketTimeoutException) {
						return new VendorFailure("VT000", true, t.getClass().getSimpleName(), message);
					}
					if (c.getCause() == c) {
						break;
					}
				}
				String lowered = String.valueOf(t.getMessage()).toLowerCase(Locale.ROOT);
				return new VendorFailure(lowered.contains("closed") || lowered.contains("unexpected end of stream")
						? "VN001" : "VN000", true, t.getClass().getSimpleName(), message);
			}
			if (t.getCause() == t) {
				break;
			}
		}
		String name = error.getClass().getSimpleName();
		String lowered = message.toLowerCase(Locale.ROOT);
		if (name.equals("ConflictException")) {
			// the runtime's WATCH conflict: another client changed a written key, nothing was written
			return new VendorFailure("VE002", false, "WATCH", message);
		}
		if (EXISTS.stream().anyMatch(lowered::contains)) {
			return new VendorFailure("VE002", false, name, message);
		}
		if (lowered.contains("not found") || lowered.contains("no vector")) {
			return new VendorFailure("VE003", false, name, message);
		}
		return new VendorFailure("VE000", false, name, message);
	}

	/** A positive check of the connection (SPEC 6.3, item 4): the server answers PING on the session's connection. */
	@Override
	public boolean isValid(Session session, Integer timeoutMs) {
		RedisSession s = (RedisSession) session;
		if (s.closed || !s.jedis.isConnected() || s.jedis.isBroken()) {
			return false;
		}
		try {
			synchronized (s.jedis) {
				return "PONG".equals(s.jedis.ping());
			}
		} catch (RuntimeException e) {
			return false;
		}
	}

	/** The server's version ({@code INFO server}, {@code redis_version}), for example "8.10.3". */
	@Override
	public String serverVersion(Session session) {
		RedisSession s = (RedisSession) session;
		try {
			String info;
			synchronized (s.jedis) {
				info = s.jedis.info("server");
			}
			for (String line : info.split("\r?\n")) {
				if (line.startsWith("redis_version:")) {
					return line.substring("redis_version:".length()).strip();
				}
			}
			return null;
		} catch (RuntimeException e) {
			return null;
		}
	}

	@Override
	public void close(Session session) {
		RedisSession s = (RedisSession) session;
		if (s.closed) {
			return;
		}
		s.closed = true;
		s.clients.clear();
		if (s.owned) {
			s.jedis.close();
		}
	}

	// ------------------------------------------------------------------------------------------------ the session

	/**
	 * The vendor client is the Jedis (what unwrap() returns); the runtime client is a function from each generated
	 * module's runtime class to that module's runtime Client over the same Jedis.
	 */
	static final class RedisSession implements Session {
		final boolean owned;
		final Jedis jedis;
		final String url;
		final Map<Class<?>, Object> clients = new ConcurrentHashMap<>();
		final Function<Class<?>, Object> factory;
		volatile boolean closed;

		RedisSession(boolean owned, Jedis jedis, String url) {
			this.owned = owned;
			this.jedis = jedis;
			this.url = url;
			this.factory = runtime -> clients.computeIfAbsent(runtime, this::adoptClient);
		}

		private Object adoptClient(Class<?> runtime) {
			if (closed) {
				throw new IllegalStateException("the Redis session is closed");
			}
			Class<?> type = runtime == RedisRuntime.class ? RedisRuntime.Client.class : Adopt.nested(runtime, "Client");
			Object adopted = Adopt.allocate(type);
			Adopt.set(adopted, "jedis", jedis);
			return adopted;
		}

		@Override
		public boolean owned() {
			return owned;
		}

		@Override
		public Object client() {
			return jedis;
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
