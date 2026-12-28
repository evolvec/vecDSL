/*
 * vecdsl-driver-redis for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.redis;

import java.io.BufferedInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import redis.clients.jedis.DefaultJedisClientConfig;
import redis.clients.jedis.HostAndPort;
import redis.clients.jedis.Jedis;
import redis.clients.jedis.RedisProtocol;
import redis.clients.jedis.exceptions.JedisAccessControlException;
import redis.clients.jedis.exceptions.JedisConnectionException;
import redis.clients.jedis.exceptions.JedisDataException;

import org.ftn.vecdsl.vdbc.Capabilities;
import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.Diagnostic;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.ExecutionResult;
import org.ftn.vecdsl.vdbc.Hit;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.Registry;
import org.ftn.vecdsl.vdbc.StatementResult;
import org.ftn.vecdsl.vdbc.VdbcException;
import org.ftn.vecdsl.vdbc.core.Json;
import org.ftn.vecdsl.vdbc.spi.RawResult;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;
import org.ftn.vecdsl.vdbc.spi.VendorFailure;

/**
 * The unit tests of the Java Redis driver, a main-class runner (no test framework: the build is javac alone), in
 * the style. One line per case and a summary; exit status 1 when a case failed. The offline
 * cases run against a fake RESP2 server in this JVM (a ServerSocket: PING, INFO server, AUTH and HELLO recorded,
 * CLIENT SETINFO, an error reply on request; not an engine), as the Python driver's tests run against fakes. The cases
 * that need a server read its URL from VECDSL_TEST_REDIS_URL (redis://127.0.0.1:6379, the password in
 * VECDSL_REDIS_PASSWORD) and are skipped without it; each removes the indexes and keys it created (never FLUSHALL).
 */
public final class RedisDriverTests {

	private int passed;
	private int failed;
	private int skipped;
	private final Path root = Path.of("").toAbsolutePath();
	private final Registry registry = Registry.get();
	private final RedisDriver driver = new RedisDriver();
	private final String server = System.getenv("VECDSL_TEST_REDIS_URL");

	interface Body {
		void run() throws Exception;
	}

	private void check(String name, Body body) {
		try {
			body.run();
			passed++;
			System.out.println("ok   " + name);
		} catch (Throwable e) {
			failed++;
			System.out.println("FAIL " + name + ": " + e);
			e.printStackTrace(System.out);
		}
	}

	private void serverCheck(String name, Body body) {
		if (server == null || server.isEmpty()) {
			skipped++;
			System.out.println("skip " + name + ": needs a server (VECDSL_TEST_REDIS_URL)");
			return;
		}
		try (Jedis admin = admin()) {
			Set<String> indexes = new TreeSet<>(strings(admin.sendCommand(() -> "FT._LIST".getBytes(StandardCharsets.UTF_8))));
			Set<String> keys = new TreeSet<>(admin.keys("*"));
			check(name, body);
			for (String index : strings(admin.sendCommand(() -> "FT._LIST".getBytes(StandardCharsets.UTF_8)))) {
				if (!indexes.contains(index)) {
					admin.sendCommand(() -> "FT.DROPINDEX".getBytes(StandardCharsets.UTF_8), index.getBytes(StandardCharsets.UTF_8));
				}
			}
			for (String key : admin.keys("*")) {
				if (!keys.contains(key)) {
					admin.unlink(key);
				}
			}
		} catch (Exception e) {
			failed++;
			System.out.println("FAIL " + name + ": the server's inventory or cleanup failed: " + e);
		}
	}

	Jedis admin() {
		URI uri = URI.create(server);
		DefaultJedisClientConfig.Builder config = DefaultJedisClientConfig.builder().protocol(RedisProtocol.RESP2);
		String password = System.getenv(RedisDriver.DEFAULT_PASSWORD_ENV);
		if (password != null) {
			config.password(password);
		}
		return new Jedis(new HostAndPort(uri.getHost(), uri.getPort() < 0 ? 6379 : uri.getPort()), config.build());
	}

	static List<String> strings(Object reply) {
		List<String> out = new ArrayList<>();
		if (reply instanceof List<?> items) {
			for (Object item : items) {
				out.add(item instanceof byte[] b ? new String(b, StandardCharsets.UTF_8) : String.valueOf(item));
			}
		}
		return out;
	}

	static void require(boolean condition, String message) {
		if (!condition) {
			throw new AssertionError(message);
		}
	}

	static VdbcException raises(String code, Body body) throws Exception {
		try {
			body.run();
		} catch (VdbcException e) {
			require(code.equals(e.getCode()), "raised " + e.getCode() + " (" + e.getMessage() + "), expected " + code);
			return e;
		}
		throw new AssertionError("nothing raised, expected " + code);
	}

	String sample(String name) throws Exception {
		return Files.readString(root.resolve("spec/conformance/" + name + "/program.vecDSL"), StandardCharsets.UTF_8);
	}

	static Object session(Connection c) throws Exception {
		java.lang.reflect.Field field = c.getClass().getDeclaredField("session");
		field.setAccessible(true);
		return field.get(c);
	}

	/**
	 * The fake server: a RESP2 reader of command arrays; PING answers PONG, INFO the server section of Redis 8.10.3,
	 * HELLO (Jedis's handshake when a protocol is set, with AUTH inside) and AUTH are recorded and answered,
	 * SELECT and CLIENT INFO keep and report the connection's database, a command
	 * named FAIL answers with the error of its first argument, everything else +OK.
	 */
	static final class Fake implements AutoCloseable {
		final ServerSocket socket;
		final List<List<String>> commands = new CopyOnWriteArrayList<>();
		final Thread thread;

		Fake() throws IOException {
			socket = new ServerSocket(0, 50, InetAddress.getLoopbackAddress());
			thread = new Thread(this::serve, "fake-redis");
			thread.setDaemon(true);
			thread.start();
		}

		String url() {
			return "redis://127.0.0.1:" + socket.getLocalPort();
		}

		/** The user and password of the last AUTH, or of the last HELLO with AUTH; null when none was sent. */
		List<String> credentials() {
			List<String> last = null;
			for (List<String> command : commands) {
				if (command.get(0).equalsIgnoreCase("AUTH")) {
					last = command.subList(1, command.size());
				}
				int at = command.indexOf("AUTH");
				if (command.get(0).equalsIgnoreCase("HELLO") && at > 0 && at + 2 < command.size()) {
					last = command.subList(at + 1, at + 3);
				}
			}
			return last;
		}

		List<List<String>> named(String name) {
			List<List<String>> out = new ArrayList<>();
			for (List<String> command : commands) {
				if (command.get(0).equalsIgnoreCase(name)) {
					out.add(command);
				}
			}
			return out;
		}

		void serve() {
			while (!socket.isClosed()) {
				try {
					Socket client = socket.accept();
					Thread one = new Thread(() -> talk(client), "fake-redis-client");
					one.setDaemon(true);
					one.start();
				} catch (IOException e) {
					return;
				}
			}
		}

		static String line(InputStream in) throws IOException {
			StringBuilder s = new StringBuilder();
			int c;
			while ((c = in.read()) >= 0) {
				if (c == '\r') {
					in.read();
					return s.toString();
				}
				s.append((char) c);
			}
			return null;
		}

		void talk(Socket client) {
			try (client; InputStream in = new BufferedInputStream(client.getInputStream());
					OutputStream out = client.getOutputStream()) {
				int db = 0;
				while (true) {
					String head = line(in);
					if (head == null || !head.startsWith("*")) {
						return;
					}
					List<String> command = new ArrayList<>();
					int n = Integer.parseInt(head.substring(1));
					for (int i = 0; i < n; i++) {
						int length = Integer.parseInt(line(in).substring(1));
						byte[] bytes = in.readNBytes(length);
						in.read();
						in.read();
						command.add(new String(bytes, StandardCharsets.UTF_8));
					}
					commands.add(command);
					String name = command.get(0).toUpperCase(java.util.Locale.ROOT);
					String reply;
					if (name.equals("PING")) {
						reply = "+PONG\r\n";
					} else if (name.equals("INFO")) {
						String info = "# Server\r\nredis_version:8.10.3\r\nredis_mode:standalone\r\n";
						reply = "$" + info.getBytes(StandardCharsets.UTF_8).length + "\r\n" + info + "\r\n";
					} else if (name.equals("HELLO")) {
						reply = "*4\r\n$6\r\nserver\r\n$5\r\nredis\r\n$5\r\nproto\r\n:" + (command.size() > 1 ? command.get(1)
								: "2") + "\r\n";
					} else if (name.equals("SELECT")) {
						db = Integer.parseInt(command.get(1));
						reply = "+OK\r\n";
					} else if (name.equals("CLIENT") && command.size() > 1 && command.get(1).equalsIgnoreCase("INFO")) {
						String info = "id=1 addr=127.0.0.1:1 fd=8 name= db=" + db + " resp=2\n";
						reply = "$" + info.length() + "\r\n" + info + "\r\n";
					} else if (name.equals("FAIL")) {
						reply = "-" + command.get(1) + "\r\n";
					} else {
						reply = "+OK\r\n";
					}
					out.write(reply.getBytes(StandardCharsets.UTF_8));
					out.flush();
				}
			} catch (IOException | RuntimeException e) {
				// the client went away
			}
		}

		@Override
		public void close() throws IOException {
			socket.close();
		}
	}

	/** Stands for the runtime's ConflictException, whose constructor is not public. */
	static final class ConflictException extends IllegalStateException {
		private static final long serialVersionUID = 1L;

		ConflictException(String message) {
			super(message);
		}
	}

	@SuppressWarnings("unchecked")
	void run() throws Exception {
		check("descriptor and features: VDBC 0.1, the pinned SDK (its pom.properties), no cancel, the core's timeout", () -> {
			var d = driver.descriptor();
			require(d.vendor().equals("redis") && d.driverVersion().equals("0.1.0") && d.vdbcVersion().equals("0.1")
					&& d.vecdslRange().equals(">=1.0,<2.0") && d.conformance() == Driver.Conformance.EXECUTE, "descriptor " + d);
			require(d.sdk().packageName().equals("redis.clients:jedis") && "8.0.2".equals(d.sdk().installed())
					&& d.sdk().supported().equals("[8.0.2]"), "sdk " + d.sdk());
			Capabilities.DriverFeatures f = driver.features();
			require(!f.cancel() && f.timeout() == Capabilities.TimeoutEnforcement.CORE && !f.nativeScore() && !f.streaming()
					&& f.transactions() == Capabilities.Transactions.NONE && f.async() == Capabilities.AsyncStyle.NONE
					&& !f.windowedTotals() && f.sessionSettings().isEmpty(), "features " + f);
			require(registry.drivers().stream().anyMatch(x -> x.vendor().equals("redis")), "ServiceLoader finds it");
		});
		check("the shipped runtime is the generator's (package line aside) and the range is the generated pom's pin", () -> {
			String generator = "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/redis/";
			String template = Files.readString(root.resolve(generator + "java/RedisRuntime.java.template"),
					StandardCharsets.UTF_8);
			String shipped;
			try (var in = RedisDriver.class.getClassLoader().getResourceAsStream("META-INF/vecdsl/runtime/RedisRuntime.java")) {
				require(in != null, "the jar carries META-INF/vecdsl/runtime/RedisRuntime.java");
				shipped = new String(in.readAllBytes(), StandardCharsets.UTF_8);
			}
			require(shipped.equals(template.replace("{{java.package}}", "org.ftn.vecdsl.vdbc.driver.redis.runtime")),
					"the shipped runtime differs from the rendered template (its only placeholder is the package line)");
			String properties = Files.readString(root.resolve(generator + "redis.properties"));
			Matcher pin = Pattern.compile("(?m)^sdk\\.java\\.version=(\\S+)").matcher(properties);
			require(pin.find() && RedisDriver.SUPPORTED.equals("[" + pin.group(1) + "]"), "pin " + RedisDriver.SUPPORTED);
		});
		check("URLs: VN000 for user information, a database other than 0, a query, an unknown option or a bad timeout; "
				+ "VN002 for a secret", () -> {
			require(driver.accepts("vecdsl:redis:redis://127.0.0.1:6379") && driver.accepts("vecdsl:redis:rediss://r:6380")
					&& !driver.accepts("vecdsl:redis:redis://") && !driver.accepts("vecdsl:redis:http://127.0.0.1:6379"),
					"accepts");
			raises("VN000", () -> driver.open("vecdsl:redis:redis://default@127.0.0.1:9", Map.of(), System::getenv));
			raises("VN000", () -> driver.open("vecdsl:redis:redis://127.0.0.1:9/2", Map.of(), System::getenv));
			raises("VN000", () -> driver.open("vecdsl:redis:redis://127.0.0.1:9/0?x=1", Map.of(), System::getenv));
			raises("VN000", () -> registry.connect("vecdsl:redis:redis://127.0.0.1:9", Map.of("unknownOption", 1),
					System::getenv));
			raises("VN000", () -> registry.connect("vecdsl:redis:redis://127.0.0.1:9", Map.of("user", "u"),
					System::getenv));
			raises("VN000", () -> registry.connect("vecdsl:redis:redis://127.0.0.1:9", Map.of("timeoutSeconds", -1),
					System::getenv));
			raises("VN002", () -> registry.connect("vecdsl:redis:redis://127.0.0.1:9", Map.of("password", "x"),
					System::getenv));
			raises("VN002", () -> registry.connect("vecdsl:redis:redis://default:secret@127.0.0.1:9"));
		});
		check("credentials through the resolver: username option, else VECDSL_REDIS_USER; unset password means none; "
				+ "database /0 accepted; RESP2", () -> {
			try (Fake fake = new Fake()) {
				try (Connection c = registry.connect("vecdsl:redis:" + fake.url(), Map.of("username", "u", "passwordEnv", "P"),
						name -> name.equals("P") ? "pw" : null)) {
					require(c.isValid(2000), "valid");
				}
				require(List.of("u", "pw").equals(fake.credentials()), "AUTH u pw: " + fake.commands);
				try (Connection c = registry.connect("vecdsl:redis:" + fake.url() + "/0", Map.of(),
						name -> name.equals("VECDSL_REDIS_USER") ? "v" : name.equals("VECDSL_REDIS_PASSWORD") ? "pw2" : null)) {
					require(c.isValid(2000), "valid");
					require(driver.serverVersion((org.ftn.vecdsl.vdbc.spi.Session) session(c)).equals("8.10.3"), "version");
					require(c.unwrap(Object.class) instanceof Jedis, "unwrap: the Jedis");
				}
				require(List.of("v", "pw2").equals(fake.credentials()), "AUTH v pw2: " + fake.commands);
				fake.commands.clear();
				try (Connection c = registry.connect("vecdsl:redis:" + fake.url(), Map.of(), name -> null)) {
					require(c.isValid(2000), "valid");
				}
				require(fake.credentials() == null, "no credential, no AUTH: " + fake.commands);
				require(fake.named("HELLO").stream().noneMatch(h -> h.size() > 1 && h.get(1).equals("3")), "never RESP3");
			}
		});
		check("a closed port: the connection is refused with VN000 (transient)", () -> {
			VdbcException e = raises("VN000", () -> registry.connect("vecdsl:redis:redis://127.0.0.1:9",
					Map.of("timeoutSeconds", 2), name -> null));
			require(e.isTransient(), "transient " + e);
		});
		check("translate: the reply's error prefix and the Query Engine's message; Jedis's connection errors; WATCH", () -> {
			Map<RuntimeException, String[]> cases = new java.util.LinkedHashMap<>();
			cases.put(new JedisDataException("ERR unknown command 'X'"), new String[] {"VE000", "ERR"});
			cases.put(new JedisDataException("Unknown index name"), new String[] {"VE003", "JedisDataException"});
			cases.put(new JedisDataException("SEARCH_INDEX_NOT_FOUND products: no such index"), new String[] {"VE003",
					"SEARCH_INDEX_NOT_FOUND"});
			cases.put(new JedisDataException("Index already exists"), new String[] {"VE002", "JedisDataException"});
			cases.put(new JedisDataException("WRONGTYPE Operation against a key holding the wrong kind of value"),
					new String[] {"VE000", "WRONGTYPE"});
			cases.put(new JedisDataException("LOADING Redis is loading the dataset in memory"), new String[] {"VE001",
					"LOADING"});
			cases.put(new JedisAccessControlException("WRONGPASS invalid username-password pair or user is disabled."),
					new String[] {"VN000", "WRONGPASS"});
			cases.put(new JedisDataException("NOPERM User u has no permissions"), new String[] {"VN000", "NOPERM"});
			cases.put(new JedisConnectionException("Unexpected end of stream."), new String[] {"VN001",
					"JedisConnectionException"});
			cases.put(new JedisConnectionException(new java.net.SocketTimeoutException("Read timed out")),
					new String[] {"VT000", "JedisConnectionException"});
			cases.put(new JedisConnectionException(new java.net.ConnectException("Connection refused")),
					new String[] {"VN000", "JedisConnectionException"});
			for (Map.Entry<RuntimeException, String[]> e : cases.entrySet()) {
				VendorFailure f = driver.translate(e.getKey());
				require(f.code().equals(e.getValue()[0]) && f.vendorCode().equals(e.getValue()[1])
						&& f.vendorMessage().equals(String.valueOf(e.getKey().getMessage())), e.getKey() + ": " + f);
				require(driver.translate(new IllegalStateException("wrapped", e.getKey())).code().equals(e.getValue()[0]),
						"in the cause chain: " + e.getKey());
			}
			// the runtime's ConflictException (package-private constructor): translate goes by its simple name
			VendorFailure watch = driver.translate(new ConflictException("a written key changed"));
			require(watch.code().equals("VE002") && watch.vendorCode().equals("WATCH"), "WATCH " + watch);
		});
		check("hits: the key under id (whatever the key field), score out of each record; a total is windowed", () -> {
			StatementPlan.CollectionInfo items = new StatementPlan.CollectionInfo("items", "sku", "int",
					Map.of("v", Map.of("metric", "cosine")));
			Map<String, Object> search = Map.of("$type", "VectorSearch", "collection", "items", "$norm", Map.of("score", true));
			RawResult.Hits hits = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, search, Map.of("items", items),
					List.of(Map.of("id", 7, "sku", 7, "score", 0.5, "title", "a")), false);
			RawResult.CandidateHit hit = hits.hits().get(0);
			require(hit.key().equals(7) && hit.score() == 0.5 && hit.fields().equals(Map.of("title", "a")), "search " + hit);
			Map<String, Object> get = Map.of("$type", "GetById", "collection", "items");
			RawResult.Hits records = (RawResult.Hits) Raw.adapt(StatementResult.Kind.ROWS, get, Map.of("items", items),
					List.of(Map.of("id", 8, "title", "b", "score", 3)), false);
			require(records.hits().get(0).key().equals(8) && records.hits().get(0).score() == null
					&& records.hits().get(0).fields().equals(Map.of("title", "b", "score", 3)), "get " + records);
			RawResult windowed = Raw.adapt(StatementResult.Kind.ROWS, search, Map.of("items", items),
					Map.of("hits", List.of(Map.of("id", 1, "score", 0.1)), "total", 4), false);
			require(windowed instanceof RawResult.Windowed w && w.total() == 4L, "windowed " + windowed);
		});
		check("wrap: VN004 for another client or a RESP3 Jedis, VN000 for an option or database 2; a RESP2 Jedis, left open", () -> {
			raises("VN004", () -> registry.wrap(new Object(), "redis", Map.of(), System::getenv));
			try (Fake fake = new Fake()) {
				HostAndPort at = new HostAndPort("127.0.0.1", URI.create(fake.url()).getPort());
				try (Jedis resp3 = new Jedis(at, DefaultJedisClientConfig.builder().protocol(RedisProtocol.RESP3).build())) {
					raises("VN004", () -> registry.wrap(resp3, "redis", Map.of(), System::getenv));
				}
				try (Jedis other = new Jedis(at, DefaultJedisClientConfig.builder().protocol(RedisProtocol.RESP2).database(2)
						.build())) {
					raises("VN000", () -> registry.wrap(other, "redis", Map.of(), System::getenv));
				}
				Jedis app = new Jedis(at, DefaultJedisClientConfig.builder().protocol(RedisProtocol.RESP2).build());
				raises("VN000", () -> registry.wrap(app, "redis", Map.of("username", "u"), System::getenv));
				try (Connection wrapped = registry.wrap(app, "redis", Map.of(), System::getenv)) {
					require(wrapped.unwrap(Object.class) == app && wrapped.isValid(2000), "unwrap and valid");
				}
				require("PONG".equals(app.ping()), "the application's Jedis is usable after close");
				app.close();
			}
		});
		serverCheck("redis_demo through the core: the statements of the server recording (results.json)", () -> {
			Map<String, Object> recorded = Json.parseObject(Files.readString(root.resolve(
					"vdbc-tck/expected/redis_demo/redis/results.json"), StandardCharsets.UTF_8));
			try (Connection c = registry.connect("vecdsl:redis:" + server, Map.of(), System::getenv)) {
				PreparedStatement p = c.prepare(sample("redis_demo"));
				for (Diagnostic d : p.diagnostics()) {
					require(!"VI000".equals(d.code()), "prepare: " + d.message());
				}
				ExecutionResult r = p.execute();
				for (Object s : (List<Object>) recorded.get("statements")) {
					Map<String, Object> st = (Map<String, Object>) s;
					String label = String.valueOf(st.get("label"));
					StatementResult got = r.get(label);
					require(got.kind().name().equals(st.get("kind")), label + ": kind " + got.kind());
					if ("ROWS".equals(st.get("kind"))) {
						List<Object> keys = new ArrayList<>();
						for (Hit h : got.rows()) {
							keys.add(String.valueOf(h.key()));
						}
						List<Object> wantKeys = new ArrayList<>();
						for (Object row : (List<Object>) st.get("rows")) {
							wantKeys.add(String.valueOf(((Map<String, Object>) row).get("key")));
						}
						require(keys.equals(wantKeys), label + ": " + keys + " vs " + wantKeys);
					}
				}
				String version = driver.serverVersion((org.ftn.vecdsl.vdbc.spi.Session) session(c));
				require(version != null && version.startsWith("8."), "server version " + version);
			}
		});
		serverCheck("passwordEnv through the connection's resolver; a wrong password is VN000 at connect", () -> {
			String password = System.getenv(RedisDriver.DEFAULT_PASSWORD_ENV);
			try (Connection c = registry.connect("vecdsl:redis:" + server, Map.of("passwordEnv", "VDBC_TEST_OTHER"),
					name -> name.equals("VDBC_TEST_OTHER") ? password : null)) {
				require(c.isValid(5000), "valid through the named variable");
			}
			if (password != null) {
				raises("VN000", () -> registry.connect("vecdsl:redis:" + server, Map.of("passwordEnv", "VDBC_TEST_OTHER"),
						name -> name.equals("VDBC_TEST_OTHER") ? "wrong" : null));
			}
		});
		serverCheck("a statement error of the Query Engine keeps its message and prefix (a search of a missing index)", () -> {
			try (Connection c = registry.connect("vecdsl:redis:" + server, Map.of(), System::getenv)) {
				Object s = session(c);
				Object runtime = ((java.util.function.Function<Class<?>, Object>) ((org.ftn.vecdsl.vdbc.spi.Session) s)
						.runtimeClient()).apply(org.ftn.vecdsl.vdbc.driver.redis.runtime.RedisRuntime.class);
				try {
					org.ftn.vecdsl.vdbc.driver.redis.runtime.RedisRuntime.command(
							(org.ftn.vecdsl.vdbc.driver.redis.runtime.RedisRuntime.Client) runtime,
							Map.of("args", List.of("FT.INFO", "ay_missing_index")));
					throw new AssertionError("FT.INFO of a missing index answered");
				} catch (JedisDataException e) {
					VendorFailure f = driver.translate(e);
					require(f.code().equals("VE003") && f.vendorMessage().equals(e.getMessage()), "translated " + f);
				}
			}
		});
		check("the terms of a query text are joined by the operator", () -> {
			java.lang.reflect.Method expand = org.ftn.vecdsl.vdbc.driver.redis.runtime.RedisRuntime.class.getDeclaredMethod("expand", Map.class, Map.class);
			expand.setAccessible(true);
			Map<String, String> texts = Map.of("and", "$t_0 $t_1", "or", "$t_0 | $t_1", "prefix", "$t_0* $t_1*", "any-prefix", "$t_0* | $t_1*",
					"fuzzy2", "%%$t_0%% %%$t_1%%", "any-fuzzy2", "%%$t_0%% | %%$t_1%%", "prefixlast", "$t_0 $t_1*");
			for (String mode : texts.keySet()) {
				List<?> sent = (List<?>) expand.invoke(null, Map.of("command", List.of("FT.SEARCH", "items", "@title:({{" + mode + ":t}})",
						"DIALECT", "2"), "texts", Map.of("t", "red fox")), Map.of());
				require(sent.get(2).equals("@title:(" + texts.get(mode) + ")"), mode + ": " + sent.get(2));
			}
		});
		check("a whole number that a 64-bit floating point number would round is refused", () -> {
			require(org.ftn.vecdsl.vdbc.driver.redis.runtime.RedisRuntime.plain(9007199254740991L).equals("9007199254740991"), "2^53 - 1");
			require(org.ftn.vecdsl.vdbc.driver.redis.runtime.RedisRuntime.plain(1L << 60).equals("1152921504606846976"), "2^60");
			for (long value : new long[] {9007199254740993L, -9007199254740993L}) {
				try {
					org.ftn.vecdsl.vdbc.driver.redis.runtime.RedisRuntime.plain(value);
				} catch (IllegalArgumentException e) {
					require(e.getMessage().startsWith("the whole number " + value + ": ") && e.getMessage().endsWith("varchar field"), e.getMessage());
					continue;
				}
				throw new AssertionError("accepted " + value);
			}
		});
		System.out.println("unit tests (java driver redis): " + passed + " passed, " + failed + " failed, " + skipped
				+ " skipped");
	}

	public static void main(String[] args) throws Exception {
		RedisDriverTests tests = new RedisDriverTests();
		tests.run();
		System.exit(tests.failed == 0 ? 0 : 1);
	}
}
