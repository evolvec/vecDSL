package org.ftn.vecdsl.vdbc.driver.redis.runtime;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.net.URI;
import java.net.URLDecoder;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.UUID;
import java.util.concurrent.ThreadLocalRandom;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonParseException;
import com.google.gson.JsonParser;
import com.google.gson.ToNumberPolicy;

import redis.clients.jedis.DefaultJedisClientConfig;
import redis.clients.jedis.HostAndPort;
import redis.clients.jedis.Jedis;
import redis.clients.jedis.RedisProtocol;
import redis.clients.jedis.SslOptions;
import redis.clients.jedis.commands.ProtocolCommand;
import redis.clients.jedis.exceptions.JedisDataException;

/**
 * Runtime support for vecDSL programs generated for Redis Open Source with the Query Engine, through Jedis and Gson. Generated
 * by vecDSL 7. Do not edit.
 *
 * Every statement arrives as Redis command argument arrays built by the generator, identical in the Python, TypeScript and Java
 * programs; values travel as separate arguments or as PARAMS of a query, never inside a query string. Records are JSON documents
 * under the collection's key prefix. Writes read the affected documents under WATCH, compute the new documents and commit them
 * in one MULTI/EXEC, so a write is atomic and fails when another client changed a key in between. Replies are read in RESP2
 * through Jedis.sendCommand, as raw bytes.
 */
public final class RedisRuntime {

	private static final int DIGITS = 6;
	private static final int BATCH = 500;
	private static final int PAGE = 1000;
	private static final int TIMEOUT = 10_000;
	private static final String SCORE = "vecdsl_score";
	private static final String SEPARATORS = " \t,./(){}[]:;~!@#$%^&*-=+|'`\"<>?";
	private static final Pattern MARKER = Pattern.compile("\\{\\{(and|or|(?:any-)?(?:fuzzy[123]|prefix)|prefixlast|tags):([A-Za-z0-9_]+)\\}\\}");
	// A TAG group of a query (@attr:{...}) and the parameters it names: the Query Engine reads a backslash in a parameter
	// value of a TAG group as an escape, so the runtime doubles it there (Redis server finding 4).
	private static final Pattern TAG_GROUP = Pattern.compile("@[^\\s:(){}|]+:\\{([^}]*)\\}");
	private static final Pattern PARAMETER = Pattern.compile("\\$([A-Za-z_][A-Za-z0-9_]*)");
	/** RediSearch's built-in stop-word list (src/stopwords.h), which an index uses unless STOPWORDS is given. */
	private static final List<String> DEFAULT_STOPWORDS = List.of("a", "is", "the", "an", "and", "are", "as", "at", "be", "but", "by", "for",
			"if", "in", "into", "it", "no", "not", "of", "on", "or", "such", "that", "their", "then", "there", "these", "they", "this", "to",
			"was", "will", "with");
	private static final Gson PRETTY = new GsonBuilder().serializeNulls().setPrettyPrinting().create();
	private static final Gson NUMBERS = new GsonBuilder().setObjectToNumberStrategy(ToNumberPolicy.LONG_OR_DOUBLE).create();

	private RedisRuntime() {
	}

	public static final class UnsupportedFeature extends UnsupportedOperationException {

		private static final long serialVersionUID = 1L;

		UnsupportedFeature(String message) {
			super(message);
		}
	}

	public static final class ConflictException extends IllegalStateException {

		private static final long serialVersionUID = 1L;

		ConflictException(String message) {
			super(message);
		}
	}

	public static RuntimeException unsupported(String vendor, String feature) {
		return new UnsupportedFeature(feature + " is not supported for target " + vendor);
	}

	// ---------------------------------------------------------------- program values

	public static Map<String, Object> args(Object... pairs) {
		Map<String, Object> result = new LinkedHashMap<>();
		for (int i = 0; i < pairs.length; i += 2) {
			result.put((String) pairs[i], pairs[i + 1]);
		}
		return result;
	}

	public static List<Object> list(Object... items) {
		return new ArrayList<>(Arrays.asList(items));
	}

	public static String env(String name) {
		String value = System.getenv(name);
		if (value == null) {
			throw new IllegalStateException("environment variable " + name + " is not set");
		}
		return value;
	}

	public static String envOr(String name, String fallback) {
		String value = System.getenv(name);
		return value == null ? fallback : value;
	}

	public static String text(Object value) {
		return value == null ? null : value.toString();
	}

	public static long integer(Object value) {
		return ((Number) value).longValue();
	}

	public static double decimal(Object value) {
		return ((Number) value).doubleValue();
	}

	public static boolean flag(Object value) {
		return (Boolean) value;
	}

	public static List<Float> floats(Object value) {
		return ((Collection<?>) value).stream().map(item -> ((Number) item).floatValue()).toList();
	}

	public static List<String> texts(Object value) {
		return ((Collection<?>) value).stream().map(String::valueOf).toList();
	}

	@SuppressWarnings("unchecked")
	public static List<Map<String, Object>> records(Object value) {
		return (List<Map<String, Object>>) value;
	}

	public static String toJson(Object value) {
		return PRETTY.toJson(value);
	}

	public static Map<String, Object> parameters(Map<String, Object> given, Map<String, Object> defaults, List<String> names) {
		Set<String> unknown = new HashSet<>(given.keySet());
		unknown.removeAll(names);
		if (!unknown.isEmpty()) {
			throw new IllegalArgumentException("unknown program parameters: " + unknown);
		}
		Map<String, Object> values = new LinkedHashMap<>(defaults);
		values.putAll(given);
		List<String> missing = names.stream().filter(name -> !values.containsKey(name)).toList();
		if (!missing.isEmpty()) {
			throw new IllegalArgumentException("missing program parameters: " + missing);
		}
		return values;
	}

	public static Map<String, Object> parseArguments(String[] arguments) {
		Map<String, Object> parameters = new LinkedHashMap<>();
		for (String argument : arguments) {
			int separator = argument.indexOf('=');
			if (separator < 0) {
				throw new IllegalArgumentException("expected name=value, got " + argument);
			}
			String raw = argument.substring(separator + 1);
			Object value;
			try {
				value = NUMBERS.fromJson(JsonParser.parseString(raw), Object.class);
			} catch (JsonParseException e) {
				value = raw;
			}
			parameters.put(argument.substring(0, separator), value);
		}
		return parameters;
	}

	// ---------------------------------------------------------------- values

	/**
	 * A number as text in one form for every host language: integers without a fraction, others in plain decimal notation. A whole
	 * number that is no 64-bit floating point number is refused: neighbouring keys would become one.
	 */
	public static String plain(Number value) {
		boolean whole = value instanceof Long || value instanceof java.math.BigInteger;
		if (whole && new BigDecimal(value.toString()).compareTo(new BigDecimal(value.doubleValue())) != 0) {
			throw new IllegalArgumentException("the whole number " + value + ": Redis indexes numbers as 64-bit floating point numbers, which would round"
					+ " it; keep numbers beyond 9007199254740991 in a varchar field");
		}
		double number = value.doubleValue();
		if (!Double.isFinite(number)) {
			throw new IllegalArgumentException("JSON has no infinite or NaN numbers");
		}
		if (whole) {
			return value.toString();
		}
		if (number == Math.rint(number) && Math.abs(number) < 1e15) {
			return Long.toString((long) number);
		}
		String shortest = value instanceof Float single ? Float.toString(single) : Double.toString(number);
		return new BigDecimal(shortest).stripTrailingZeros().toPlainString();
	}

	/** Compact JSON with numbers written by plain(), so that the three runtimes send identical documents. */
	public static String dumps(Object value) {
		StringBuilder out = new StringBuilder();
		json(value, out);
		return out.toString();
	}

	private static void json(Object value, StringBuilder out) {
		if (value == null) {
			out.append("null");
		} else if (value instanceof String text) {
			out.append(PRETTY.toJson(text));
		} else if (value instanceof Boolean flag) {
			out.append(flag);
		} else if (value instanceof Number number) {
			out.append(plain(number));
		} else if (value instanceof Map<?, ?> map) {
			out.append('{');
			boolean first = true;
			for (Map.Entry<?, ?> entry : map.entrySet()) {
				if (!first) {
					out.append(',');
				}
				first = false;
				out.append(PRETTY.toJson(String.valueOf(entry.getKey()))).append(':');
				json(entry.getValue(), out);
			}
			out.append('}');
		} else if (value instanceof Collection<?> items) {
			out.append('[');
			boolean first = true;
			for (Object item : items) {
				if (!first) {
					out.append(',');
				}
				first = false;
				json(item, out);
			}
			out.append(']');
		} else {
			throw new IllegalArgumentException("cannot write " + value.getClass().getSimpleName() + " as JSON");
		}
	}

	/** Result values in one form for every host language: floats rounded, integral numbers as integers. */
	@SuppressWarnings("unchecked")
	static Object value(Object item) {
		if (item instanceof Float || item instanceof Double) {
			double number = ((Number) item).doubleValue();
			if (!Double.isFinite(number)) {
				return number;
			}
			double rounded = new BigDecimal(number).setScale(DIGITS, RoundingMode.HALF_EVEN).doubleValue();
			return rounded == Math.rint(rounded) && Math.abs(rounded) < 1e15 ? (Object) (long) rounded : (Object) rounded;
		}
		if (item instanceof Number number) {
			return number.longValue();
		}
		if (item instanceof Collection<?> items) {
			return items.stream().map(RedisRuntime::value).toList();
		}
		if (item instanceof Map<?, ?> map) {
			Map<String, Object> result = new LinkedHashMap<>();
			((Map<String, Object>) map).forEach((key, entry) -> result.put(key, value(entry)));
			return result;
		}
		return item;
	}

	private static String argument(Object value) {
		if (value instanceof Boolean flag) {
			return flag ? "true" : "false";
		}
		if (value instanceof Number number) {
			return plain(number);
		}
		if (value instanceof String text) {
			return text;
		}
		throw new IllegalArgumentException("a query parameter must be a string, number or boolean, not " + value);
	}

	public static String keyText(Object identifier) {
		if (identifier instanceof Number number) {
			return plain(number);
		}
		if (identifier instanceof String text) {
			return text;
		}
		throw new IllegalArgumentException("invalid record key " + identifier);
	}

	private static int float16(float number) {
		int bits = Float.floatToRawIntBits(number);
		int sign = (bits >>> 16) & 0x8000;
		int exponent = (bits >>> 23) & 0xff;
		int mantissa = bits & 0x7fffff;
		if (exponent == 0xff) {
			return sign | 0x7c00 | (mantissa != 0 ? 0x200 : 0);
		}
		int half = exponent - 112;
		if (half >= 0x1f) {
			return sign | 0x7c00;
		}
		long significand = half > 0 ? mantissa : mantissa | 0x800000;
		int shift = half > 0 ? 13 : 14 - half;
		if (shift > 24) {
			return sign;
		}
		long kept = significand >>> shift;
		long rest = significand - (kept << shift);
		long middle = 1L << (shift - 1);
		long rounded = kept + (rest > middle || (rest == middle && (kept & 1) == 1) ? 1 : 0);
		return (int) (sign | (half > 0 ? ((long) half << 10) + rounded : rounded));
	}

	private static int bfloat16(float number) {
		int bits = Float.floatToRawIntBits(number);
		return ((bits + 0x7fff + ((bits >>> 16) & 1)) >>> 16) & 0xffff;
	}

	/** A query vector as the little-endian bytes of the attribute's element type. */
	public static byte[] blob(List<?> vector, String kind) {
		int size = switch (kind) {
		case "FLOAT32" -> 4;
		case "FLOAT64" -> 8;
		case "FLOAT16", "BFLOAT16" -> 2;
		case "INT8", "UINT8" -> 1;
		default -> throw new IllegalArgumentException("unknown vector type " + kind);
		};
		ByteBuffer buffer = ByteBuffer.allocate(size * vector.size()).order(ByteOrder.LITTLE_ENDIAN);
		for (Object item : vector) {
			double number = ((Number) item).doubleValue();
			switch (kind) {
			case "FLOAT32" -> buffer.putFloat((float) number);
			case "FLOAT64" -> buffer.putDouble(number);
			case "FLOAT16" -> buffer.putShort((short) float16((float) number));
			case "BFLOAT16" -> buffer.putShort((short) bfloat16((float) number));
			default -> buffer.put((byte) (long) number);
			}
		}
		return buffer.array();
	}

	/** The terms of a text as the Query Engine tokenizes it (separators of src/toksep.h), without the index's stop words. */
	public static List<String> terms(String text, List<String> stopwords) {
		List<String> result = new ArrayList<>();
		StringBuilder current = new StringBuilder();
		text.codePoints().forEach(character -> {
			if (character < 128 && SEPARATORS.indexOf(character) >= 0) {
				if (current.length() > 0) {
					result.add(current.toString());
					current.setLength(0);
				}
			} else {
				current.appendCodePoint(character);
			}
		});
		if (current.length() > 0) {
			result.add(current.toString());
		}
		Set<String> stop = new HashSet<>();
		stopwords.forEach(word -> stop.add(word.toLowerCase(java.util.Locale.ROOT)));
		return result.stream().filter(term -> !stop.contains(term.toLowerCase(java.util.Locale.ROOT))).toList();
	}

	// ---------------------------------------------------------------- connection

	/** One RESP2 connection; the user and password come from the environment, never from the URL. */
	public static final class Client implements AutoCloseable {

		private final Jedis jedis;

		Client(Jedis jedis) {
			this.jedis = jedis;
		}

		Object call(List<?> args) {
			byte[][] raw = new byte[args.size() - 1][];
			for (int i = 1; i < args.size(); i++) {
				Object item = args.get(i);
				raw[i - 1] = item instanceof byte[] bytes ? bytes : String.valueOf(item).getBytes(StandardCharsets.UTF_8);
			}
			byte[] name = String.valueOf(args.get(0)).getBytes(StandardCharsets.UTF_8);
			ProtocolCommand command = () -> name;
			return decode(jedis.sendCommand(command, raw));
		}

		@Override
		public void close() {
			jedis.close();
		}
	}

	private static Object decode(Object reply) {
		if (reply instanceof byte[] bytes) {
			return new String(bytes, StandardCharsets.UTF_8);
		}
		if (reply instanceof JedisDataException error) {
			throw error;
		}
		if (reply instanceof List<?> items) {
			List<Object> result = new ArrayList<>(items.size());
			for (Object item : items) {
				result.add(decode(item));
			}
			return result;
		}
		return reply;
	}

	public static Client connect(Map<String, Object> args) {
		URI uri = URI.create((String) args.get("url"));
		if (!"redis".equals(uri.getScheme()) && !"rediss".equals(uri.getScheme())) {
			throw new IllegalArgumentException("expected a redis:// or rediss:// URL, got " + uri);
		}
		String info = uri.getRawUserInfo();
		if (info != null && info.contains(":")) {
			throw new IllegalArgumentException("the connection URL must not contain a password; set it in the environment");
		}
		String database = uri.getPath() == null ? "" : uri.getPath().replaceFirst("^/", "");
		if (!database.isEmpty() && !database.equals("0")) {
			throw new IllegalArgumentException("the Query Engine indexes only database 0 (FT.CREATE answers 'Cannot create index on db != 0')");
		}
		String userVariable = (String) args.getOrDefault("user_variable", "VECDSL_REDIS_USER");
		String user = System.getenv(userVariable);
		if ((user == null || user.isEmpty()) && info != null && !info.isEmpty()) {
			user = URLDecoder.decode(info, StandardCharsets.UTF_8);
		}
		String password = System.getenv((String) args.getOrDefault("password_variable", "VECDSL_REDIS_PASSWORD"));
		DefaultJedisClientConfig.Builder config = DefaultJedisClientConfig.builder().connectionTimeoutMillis(TIMEOUT)
				.socketTimeoutMillis(3 * TIMEOUT).protocol(RedisProtocol.RESP2);
		if ("rediss".equals(uri.getScheme())) {
			config.sslOptions(SslOptions.defaults());
		}
		if (user != null && !user.isEmpty()) {
			config.user(user);
		}
		if (password != null) {
			config.password(password);
		}
		String host = uri.getHost() == null ? "127.0.0.1" : uri.getHost();
		int port = uri.getPort() < 0 ? 6379 : uri.getPort();
		Jedis jedis = new Jedis(new HostAndPort(host, port), config.build());
		jedis.connect();
		return new Client(jedis);
	}

	private static Object send(Client client, List<?> args) {
		return client.call(args);
	}

	@SuppressWarnings("unchecked")
	private static List<String> strings(Object value) {
		return value == null ? List.of() : (List<String>) value;
	}

	/** One command; an error whose message contains one of the ignored phrases (lower case) returns null. */
	/** Whether a lookup command (ACL GETUSER, for one) answers with a value rather than nil. */
	public static boolean exists(Client client, Map<String, Object> args) {
		return send(client, (List<?>) args.get("args")) != null;
	}

	public static Object command(Client client, Map<String, Object> args) {
		List<?> command = (List<?>) args.get("args");
		Object answer;
		try {
			answer = send(client, command);
		} catch (JedisDataException e) {
			String message = String.valueOf(e.getMessage()).toLowerCase(java.util.Locale.ROOT);
			if (strings(args.get("ignore")).stream().anyMatch(message::contains)) {
				return null;
			}
			throw e;
		}
		// a scan of the existing keys that still runs indexes the documents written meanwhile a second time, and the statistics of
		// keyword scores count them twice until the server collects them
		if (command.get(0).equals("FT.CREATE")) awaitIndex(client, Map.of("index", command.get(1)));
		return answer;
	}

	/** Waits until the local append-only file has fsynced every write so far (WAITAOF 1 0, at most ten seconds). */
	public static void durable(Client client, Map<String, Object> args) {
		durable(client);
	}

	private static void durable(Client client) {
		List<?> reply = (List<?>) send(client, List.of("WAITAOF", "1", "0", String.valueOf(TIMEOUT)));
		if (((Number) reply.get(0)).longValue() < 1) {
			throw new IllegalStateException("WAITAOF: the append-only file was not fsynced within ten seconds");
		}
	}

	// ---------------------------------------------------------------- documents

	private static List<String> scan(Client client, String prefix) {
		String pattern = prefix.replaceAll("([*?\\[\\]\\\\])", "\\\\$1") + "*";
		String cursor = "0";
		Set<String> keys = new TreeSet<>();
		do {
			List<?> reply = (List<?>) send(client, List.of("SCAN", cursor, "MATCH", pattern, "COUNT", String.valueOf(PAGE)));
			cursor = (String) reply.get(0);
			keys.addAll(strings(reply.get(1)));
		} while (!cursor.equals("0"));
		return new ArrayList<>(keys);
	}

	@SuppressWarnings("unchecked")
	private static List<Map<String, Object>> documents(Client client, List<String> keys) {
		List<Map<String, Object>> result = new ArrayList<>();
		if (keys.isEmpty()) {
			return result;
		}
		List<Object> args = new ArrayList<>();
		args.add("JSON.MGET");
		args.addAll(keys);
		args.add("$");
		for (Object reply : (List<?>) send(client, args)) {
			result.add(reply == null ? null : (Map<String, Object>) ((List<?>) NUMBERS.fromJson((String) reply, Object.class)).get(0));
		}
		return result;
	}

	@SuppressWarnings("unchecked")
	private static Map<String, Object> project(Map<String, Object> document, String key, List<String> output, List<String> vectors, Double score) {
		Map<String, Object> hit = new LinkedHashMap<>();
		hit.put("id", document.get(key));
		if (score != null) {
			hit.put("score", score);
		}
		for (String name : output) {
			hit.put(name, document.get(name));
		}
		for (String name : vectors) {
			hit.put(name, document.get(name));
		}
		return (Map<String, Object>) value(hit);
	}

	private static final class Plan {

		final Client client;
		final Map<String, Map<String, Object>> docs = new LinkedHashMap<>();
		final Map<String, Long> ttl = new LinkedHashMap<>();
		final Map<String, Long> expire = new LinkedHashMap<>();
		final List<String> changed = new ArrayList<>();

		Plan(Client client) {
			this.client = client;
		}

		void load(List<String> keys) {
			List<String> fresh = new ArrayList<>(new LinkedHashSet<>(keys));
			fresh.removeIf(docs::containsKey);
			if (fresh.isEmpty()) {
				return;
			}
			List<Object> watch = new ArrayList<>();
			watch.add("WATCH");
			watch.addAll(fresh);
			send(client, watch);
			List<Map<String, Object>> found = documents(client, fresh);
			for (int i = 0; i < fresh.size(); i++) {
				docs.put(fresh.get(i), found.get(i));
				if (found.get(i) != null) {
					ttl.put(fresh.get(i), ((Number) send(client, List.of("PTTL", fresh.get(i)))).longValue());
				}
			}
		}

		void put(String key, Map<String, Object> document) {
			docs.put(key, document);
			if (!changed.contains(key)) {
				changed.add(key);
			}
		}

		void commit(boolean wait) {
			if (changed.isEmpty()) {
				send(client, List.of("UNWATCH"));
				return;
			}
			send(client, List.of("MULTI"));
			try {
				for (String key : changed) {
					Map<String, Object> document = docs.get(key);
					if (document == null) {
						send(client, List.of("DEL", key));
						continue;
					}
					send(client, List.of("JSON.SET", key, "$", dumps(document)));
					if (expire.containsKey(key)) {
						send(client, List.of("EXPIRE", key, String.valueOf(expire.get(key))));
					} else if (ttl.getOrDefault(key, -1L) > 0) {
						send(client, List.of("PEXPIRE", key, String.valueOf(ttl.get(key))));
					}
				}
			} catch (RuntimeException e) {
				send(client, List.of("DISCARD"));
				throw e;
			}
			if (send(client, List.of("EXEC")) == null) {
				throw new ConflictException("another client changed a written key during the write (WATCH); nothing was written");
			}
			if (wait) {
				durable(client);
			}
		}
	}

	@SuppressWarnings("unchecked")
	private static Map<String, Object> recordDocument(Map<String, Object> record, String key, Map<String, Object> vectors, Map<String, Object> slices) {
		if (record.get(key) == null) {
			throw new IllegalArgumentException("a record without its key field " + key);
		}
		Map<String, Object> document = new LinkedHashMap<>();
		record.forEach((name, item) -> {
			if (item != null) {
				document.put(name, item);
			}
		});
		for (Map.Entry<String, Object> entry : vectors.entrySet()) {
			Object vector = document.get(entry.getKey());
			long dim = ((Number) entry.getValue()).longValue();
			if (vector instanceof List<?> items && items.size() != dim) {
				throw new IllegalArgumentException("vector field " + entry.getKey() + " has " + items.size() + " dimensions, the index expects " + dim);
			}
		}
		if (slices != null) {
			document.putAll(slices);
		}
		return document;
	}

	@SuppressWarnings("unchecked")
	private static Map<String, Object> map(Object value) {
		return value == null ? Map.of() : (Map<String, Object>) value;
	}

	@SuppressWarnings("unchecked")
	private static List<Object> items(Object value) {
		return (List<Object>) value;
	}

	private static int writeInto(Plan plan, String prefix, String key, List<Map<String, Object>> records, String policy,
			Map<String, Object> vectors, Map<String, Object> slices, Object ttl) {
		List<Map<String, Object>> docs = records.stream().map(record -> recordDocument(record, key, vectors, slices)).toList();
		List<String> keys = docs.stream().map(document -> prefix + keyText(document.get(key))).toList();
		if (policy.equals("error") && new HashSet<>(keys).size() != keys.size()) {
			throw new IllegalArgumentException("duplicate keys in one insert");
		}
		plan.load(keys);
		int written = 0;
		for (int i = 0; i < keys.size(); i++) {
			if (plan.docs.get(keys.get(i)) != null && (policy.equals("error") || policy.equals("ignore"))) {
				if (policy.equals("error")) {
					throw new IllegalArgumentException("duplicate key " + keys.get(i));
				}
				continue;
			}
			plan.put(keys.get(i), docs.get(i));
			if (ttl != null) {
				plan.expire.put(keys.get(i), ((Number) ttl).longValue());
			}
			written++;
		}
		return written;
	}

	/**
	 * The records of an insert into an auto-id collection, each with a random UUID as its key (MAPPING.md, Generated keys). They get their
	 * keys before the first request, so a repeated request finds the record it wrote. A record that brings a key is refused.
	 */
	private static List<Map<String, Object>> keyed(List<Map<String, Object>> records, String key) {
		if (records.stream().anyMatch(record -> record.containsKey(key))) {
			throw new IllegalArgumentException("a record with the key " + key
					+ " for an auto-id collection, which generates its keys; leave the key out of the record");
		}
		List<Map<String, Object>> result = new ArrayList<>();
		for (Map<String, Object> record : records) {
			Map<String, Object> keyed = args(key, UUID.randomUUID().toString());
			keyed.putAll(record);
			result.add(keyed);
		}
		return result;
	}

	/**
	 * Writes records as documents in batches, each batch atomic; policy error, ignore or replace (update and upsert). With auto_id
	 * the records get generated keys, which the result lists as generated_keys in the order of the records.
	 */
	@SuppressWarnings("unchecked")
	public static Map<String, Object> write(Client client, Map<String, Object> args) {
		String key = (String) args.get("key");
		boolean generated = Boolean.TRUE.equals(args.get("auto_id"));
		List<Map<String, Object>> given = (List<Map<String, Object>>) args.get("records");
		List<Map<String, Object>> records = generated ? keyed(given, key) : given;
		int size = args.containsKey("batch_size") ? ((Number) args.get("batch_size")).intValue() : BATCH;
		boolean wait = Boolean.TRUE.equals(args.get("wait"));
		long total = 0;
		long committed = 0;
		try {
			for (int start = 0; start < records.size(); start += size) {
				Plan plan = new Plan(client);
				total += writeInto(plan, (String) args.get("prefix"), key, records.subList(start, Math.min(start + size, records.size())),
						(String) args.get("policy"), map(args.get("vectors")), (Map<String, Object>) args.get("slices"), args.get("ttl"));
				plan.commit(false);
				committed = total;
			}
		} catch (RuntimeException e) {
			if (wait && committed > 0) {
				try {
					durable(client);
				} catch (RuntimeException suppressed) {
					// the batches written before stay; the caller gets the error of the write
					e.addSuppressed(suppressed);
				}
			}
			throw e;
		}
		if (wait && committed > 0) {
			durable(client);
		}
		Map<String, Object> result = new LinkedHashMap<>();
		result.put((String) args.get("counter"), total);
		if (generated) {
			result.put("generated_keys", records.stream().map(record -> record.get(key)).toList());
		}
		return result;
	}

	private static List<String> select(Client client, String prefix, List<Object> ids, Map<String, Object> search) {
		if (ids != null) {
			return new ArrayList<>(new LinkedHashSet<>(ids.stream().map(identifier -> prefix + keyText(identifier)).toList()));
		}
		if (search != null) {
			return keys(client, search, null);
		}
		return scan(client, prefix);
	}

	@SuppressWarnings("unchecked")
	private static Map<String, Object> change(Map<String, Object> document, Map<String, Object> edit) {
		Map<String, Object> result = new LinkedHashMap<>(document);
		Map<String, Object> replace = (Map<String, Object>) edit.get("replace");
		if (replace != null) {
			Map<String, Object> kept = new LinkedHashMap<>();
			for (String name : strings(replace.get("keep"))) {
				if (result.containsKey(name)) {
					kept.put(name, result.get(name));
				}
			}
			result = kept;
		}
		for (Map.Entry<String, Object> entry : map(edit.get("set")).entrySet()) {
			if (entry.getValue() == null) {
				result.remove(entry.getKey());
			} else {
				result.put(entry.getKey(), entry.getValue());
			}
		}
		for (Map.Entry<String, Object> entry : map(edit.get("append")).entrySet()) {
			List<Object> combined = new ArrayList<>();
			if (result.get(entry.getKey()) instanceof List<?> existing) {
				combined.addAll(existing);
			}
			combined.addAll(items(entry.getValue()));
			result.put(entry.getKey(), combined);
		}
		for (Map.Entry<String, Object> entry : map(edit.get("remove")).entrySet()) {
			if (result.get(entry.getKey()) instanceof List<?> existing) {
				Set<String> removed = new HashSet<>();
				items(entry.getValue()).forEach(item -> removed.add(dumps(item)));
				result.put(entry.getKey(), existing.stream().filter(item -> !removed.contains(dumps(item))).toList());
			}
		}
		for (String name : strings(edit.get("delete"))) {
			result.remove(name);
		}
		return result;
	}

	@SuppressWarnings("unchecked")
	private static int updateInto(Plan plan, Client client, String prefix, String key, Map<String, Object> edit, List<Object> ids,
			Map<String, Object> search, List<Map<String, Object>> records) {
		Map<String, Map<String, Object>> byKey = new LinkedHashMap<>();
		List<String> targets;
		if (records != null) {
			records.forEach(record -> byKey.put(prefix + keyText(record.get(key)), record));
			Set<String> allowed = ids == null ? null : new HashSet<>(ids.stream().map(identifier -> prefix + keyText(identifier)).toList());
			targets = new ArrayList<>(byKey.keySet().stream().filter(name -> allowed == null || allowed.contains(name)).toList());
		} else {
			targets = select(client, prefix, ids, search);
		}
		plan.load(targets);
		int updated = 0;
		for (String name : targets) {
			Map<String, Object> document = plan.docs.get(name);
			if (document == null) {
				continue;
			}
			if (records != null) {
				Map<String, Object> given = new LinkedHashMap<>(byKey.get(name));
				given.remove(key);
				Map<String, Object> withSet = new LinkedHashMap<>(edit);
				withSet.put("set", given);
				plan.put(name, change(document, withSet));
			} else {
				plan.put(name, change(document, edit));
			}
			updated++;
		}
		return updated;
	}

	/** Changes existing documents: set fields (null removes one), append to and remove from arrays, delete fields, replace. */
	@SuppressWarnings("unchecked")
	public static Map<String, Object> update(Client client, Map<String, Object> args) {
		Plan plan = new Plan(client);
		int count = updateInto(plan, client, (String) args.get("prefix"), (String) args.get("key"), args, (List<Object>) args.get("ids"),
				(Map<String, Object>) args.get("search"), (List<Map<String, Object>>) args.get("records"));
		plan.commit(Boolean.TRUE.equals(args.get("wait")));
		Map<String, Object> result = new LinkedHashMap<>();
		result.put("update_count", (long) count);
		return result;
	}

	/** Deletes documents by key, by a filter (in key order, at most limit) or all documents under the prefix. */
	@SuppressWarnings("unchecked")
	public static Map<String, Object> delete(Client client, Map<String, Object> args) {
		Map<String, Object> search = (Map<String, Object>) args.get("search");
		Integer limit = args.get("limit") == null ? null : ((Number) args.get("limit")).intValue();
		List<String> keys = search != null ? keys(client, search, limit) : select(client, (String) args.get("prefix"), (List<Object>) args.get("ids"), null);
		long count = 0;
		for (int start = 0; start < keys.size(); start += PAGE) {
			List<Object> command = new ArrayList<>();
			command.add("DEL");
			command.addAll(keys.subList(start, Math.min(start + PAGE, keys.size())));
			count += ((Number) send(client, command)).longValue();
		}
		if (Boolean.TRUE.equals(args.get("wait"))) {
			durable(client);
		}
		Map<String, Object> result = new LinkedHashMap<>();
		result.put("delete_count", count);
		return result;
	}

	/** Writes by key of several statements in one MULTI/EXEC; each step sees the documents the earlier steps wrote. */
	@SuppressWarnings("unchecked")
	public static List<Object> transaction(Client client, Map<String, Object> args) {
		Plan plan = new Plan(client);
		List<Object> results = new ArrayList<>();
		for (Object item : (List<?>) args.get("steps")) {
			Map<String, Object> step = (Map<String, Object>) item;
			String prefix = (String) step.get("prefix");
			Map<String, Object> result = new LinkedHashMap<>();
			switch ((String) step.get("op")) {
			case "write" -> {
				String key = (String) step.get("key");
				boolean generated = Boolean.TRUE.equals(step.get("auto_id"));
				List<Map<String, Object>> given = (List<Map<String, Object>>) step.get("records");
				List<Map<String, Object>> records = generated ? keyed(given, key) : given;
				result.put((String) step.get("counter"), (long) writeInto(plan, prefix, key, records, (String) step.get("policy"),
						map(step.get("vectors")), (Map<String, Object>) step.get("slices"), step.get("ttl")));
				if (generated) {
					result.put("generated_keys", records.stream().map(record -> record.get(key)).toList());
				}
			}
			case "update" -> result.put("update_count", (long) updateInto(plan, client, prefix, (String) step.get("key"), step,
					(List<Object>) step.get("ids"), null, (List<Map<String, Object>>) step.get("records")));
			default -> {
				List<String> names = new ArrayList<>(new LinkedHashSet<>(items(step.get("ids")).stream().map(identifier -> prefix + keyText(identifier)).toList()));
				plan.load(names);
				long count = 0;
				for (String name : names) {
					if (plan.docs.get(name) != null) {
						plan.put(name, null);
						count++;
					}
				}
				result.put("delete_count", count);
			}
			}
			results.add(result);
		}
		plan.commit(Boolean.TRUE.equals(args.get("wait")));
		return results;
	}

	public static Map<String, Object> truncate(Client client, Map<String, Object> args) {
		return delete(client, args("prefix", args.get("prefix")));
	}

	/** FT.DROPINDEX without DD, then every key under the prefix (DD deletes only the documents the index holds). */
	public static void dropCollection(Client client, Map<String, Object> args) {
		String index = (String) args.get("index");
		if (!(Boolean.TRUE.equals(args.get("if_exists")) && !strings(send(client, List.of("FT._LIST"))).contains(index))) {
			send(client, List.of("FT.DROPINDEX", index));
		}
		truncate(client, args("prefix", args.get("prefix")));
	}

	/** Records of a local JSON array or JSON Lines file (file:// URI or path); with columns (field to kind), of a CSV file. */
	@SuppressWarnings("unchecked")
	public static List<Map<String, Object>> readRecords(Client client, Map<String, Object> args) {
		String location = (String) args.get("location");
		Path path = Path.of(location.startsWith("file://") ? location.substring("file://".length()) : location);
		String text;
		try {
			text = Files.readString(path, StandardCharsets.UTF_8);
		} catch (IOException e) {
			throw new UncheckedIOException(e);
		}
		if (args.get("columns") != null) {
			return csvRecords(text, (Map<String, Object>) args.get("columns"));
		}
		if (text.stripLeading().startsWith("[")) {
			return (List<Map<String, Object>>) NUMBERS.fromJson(text, Object.class);
		}
		List<Map<String, Object>> records = new ArrayList<>();
		for (String line : text.split("\\R")) {
			if (!line.isBlank()) {
				records.add((Map<String, Object>) NUMBERS.fromJson(line, Object.class));
			}
		}
		return records;
	}

	/** The records of a CSV text (RFC 4180) whose header row names fields: each cell read by the kind of its field, an empty cell null. */
	private static List<Map<String, Object>> csvRecords(String text, Map<String, Object> columns) {
		List<List<String>> rows = csvRows(text.startsWith("\uFEFF") ? text.substring(1) : text);
		List<String> header = rows.isEmpty() ? List.of() : rows.get(0);
		for (String name : header) {
			if (!columns.containsKey(name)) {
				throw new IllegalArgumentException("the CSV column " + name + " is no field of the collection");
			}
		}
		List<Map<String, Object>> records = new ArrayList<>();
		for (int number = 1; number < rows.size(); number++) {
			List<String> row = rows.get(number);
			if (row.size() != header.size()) {
				throw new IllegalArgumentException("CSV record " + number + " has " + row.size() + " cells, its header " + header.size());
			}
			Map<String, Object> record = new LinkedHashMap<>();
			for (int i = 0; i < header.size(); i++) {
				record.put(header.get(i), csvCell(header.get(i), row.get(i), (String) columns.get(header.get(i))));
			}
			records.add(record);
		}
		return records;
	}

	private static List<List<String>> csvRows(String text) {
		List<List<String>> rows = new ArrayList<>();
		List<String> row = new ArrayList<>();
		int at = 0;
		while (at < text.length()) {
			StringBuilder cell = new StringBuilder();
			if (text.charAt(at) == '"') {
				int end = text.indexOf('"', at + 1);
				while (end >= 0 && end + 1 < text.length() && text.charAt(end + 1) == '"') {
					cell.append(text, at + 1, end + 1);
					at = end + 1;
					end = text.indexOf('"', at + 1);
				}
				if (end < 0 || end + 1 < text.length() && ",\r\n".indexOf(text.charAt(end + 1)) < 0) {
					throw new IllegalArgumentException("malformed quotes in CSV record " + rows.size());
				}
				cell.append(text, at + 1, end);
				at = end + 1;
			} else {
				int start = at;
				while (at < text.length() && ",\r\n".indexOf(text.charAt(at)) < 0) {
					at++;
				}
				cell.append(text, start, at);
				if (cell.isEmpty() && row.isEmpty() && text.charAt(at) != ',') {
					at++;
					continue;
				}
			}
			row.add(cell.toString());
			if (at < text.length() && text.charAt(at) == ',') {
				at++;
				if (at < text.length()) {
					continue;
				}
				row.add("");
			}
			rows.add(row);
			row = new ArrayList<>();
			at += text.startsWith("\r\n", at) ? 2 : 1;
		}
		return rows;
	}

	private static Object csvCell(String name, String cell, String kind) {
		if (cell.isEmpty()) {
			return null;
		}
		if (kind.equals("text")) {
			return cell;
		}
		if (kind.equals("json")) {
			return NUMBERS.fromJson(cell, Object.class);
		}
		String value = cell.strip();
		if (kind.equals("boolean") && value.matches("(?i)true|false|1|0")) {
			return value.equalsIgnoreCase("true") || value.equals("1");
		}
		if (kind.equals("integer") && value.matches("[+-]?[0-9]+")) {
			return Long.parseLong(value);
		}
		if (kind.equals("number") && value.matches("[+-]?([0-9]+(\\.[0-9]*)?|\\.[0-9]+)([eE][+-]?[0-9]+)?")) {
			return Double.parseDouble(value);
		}
		throw new IllegalArgumentException("the CSV cell " + cell + " of field " + name + " is no " + kind);
	}

	/** The records of a local file written as write does. With auto_id they get generated keys, which the result does not list. */
	public static Map<String, Object> importFile(Client client, Map<String, Object> args) {
		Map<String, Object> write = new LinkedHashMap<>(args);
		List<Map<String, Object>> records = readRecords(client, args);
		write.put("records", Boolean.TRUE.equals(write.remove("auto_id")) ? keyed(records, (String) args.get("key")) : records);
		return write(client, write);
	}

	// ---------------------------------------------------------------- queries

	@SuppressWarnings("unchecked")
	private static List<Object> expand(Map<String, Object> search, Map<String, byte[]> vectors) {
		Map<String, Object> params = new LinkedHashMap<>();
		map(search.get("params")).forEach((name, item) -> params.put(name, argument(item)));
		List<String> stopwords = search.get("stopwords") == null ? DEFAULT_STOPWORDS : strings(search.get("stopwords"));
		Map<String, Object> texts = map(search.get("texts"));
		List<Object> args = new ArrayList<>();
		for (String item : (List<String>) search.get("command")) {
			Matcher matcher = MARKER.matcher(item);
			StringBuilder out = new StringBuilder();
			while (matcher.find()) {
				String mode = matcher.group(1);
				String name = matcher.group(2);
				Object value = texts.get(name);
				List<String> found = mode.equals("tags") ? items(value).stream().map(RedisRuntime::argument).toList() : terms(String.valueOf(value), stopwords);
				if (found.isEmpty()) {
					throw new IllegalArgumentException("the text " + PRETTY.toJson(value) + " has no terms to search for");
				}
				List<String> names = new ArrayList<>();
				for (int i = 0; i < found.size(); i++) {
					params.put(name + "_" + i, found.get(i));
					names.add("$" + name + "_" + i);
				}
				boolean any = mode.startsWith("any-");
				String kind = any ? mode.substring("any-".length()) : mode;
				if (kind.startsWith("fuzzy")) {
					String marks = "%".repeat(kind.charAt(kind.length() - 1) - '0');
					names.replaceAll(term -> marks + term + marks);
				} else if (kind.equals("prefix")) {
					names.replaceAll(term -> term + "*");
				} else if (kind.equals("prefixlast")) {
					names.set(names.size() - 1, names.get(names.size() - 1) + "*");
				}
				String replacement = String.join(any || mode.equals("or") || mode.equals("tags") ? " | " : " ", names);
				matcher.appendReplacement(out, Matcher.quoteReplacement(replacement));
			}
			matcher.appendTail(out);
			args.add(out.toString());
		}
		Set<String> tagged = new LinkedHashSet<>();
		for (Object item : args) {
			Matcher group = TAG_GROUP.matcher(String.valueOf(item));
			while (group.find()) {
				Matcher ref = PARAMETER.matcher(group.group(1));
				while (ref.find()) {
					tagged.add(ref.group(1));
				}
			}
		}
		for (String name : tagged) {
			if (params.get(name) instanceof String value) {
				params.put(name, value.replace("\\", "\\\\"));
			}
		}
		params.putAll(vectors);
		if (!params.isEmpty()) {
			args.add("PARAMS");
			args.add(String.valueOf(2 * params.size()));
			params.forEach((name, item) -> {
				args.add(name);
				args.add(item);
			});
		}
		return args;
	}

	@SuppressWarnings("unchecked")
	private static List<Double> queryVector(Client client, Map<String, Object> lookup) {
		List<List<Double>> positives = new ArrayList<>();
		List<List<Double>> negatives = new ArrayList<>();
		for (Object vector : lookup.get("positive_vectors") == null ? List.of() : items(lookup.get("positive_vectors"))) {
			positives.add(doubles(vector));
		}
		for (Object vector : lookup.get("negative_vectors") == null ? List.of() : items(lookup.get("negative_vectors"))) {
			negatives.add(doubles(vector));
		}
		String prefix = (String) lookup.get("prefix");
		String path = (String) lookup.get("path");
		for (int side = 0; side < 2; side++) {
			Object ids = lookup.get(side == 0 ? "positive_ids" : "negative_ids");
			List<String> names = ids == null ? List.of() : items(ids).stream().map(identifier -> prefix + keyText(identifier)).toList();
			List<Map<String, Object>> found = documents(client, names);
			for (int i = 0; i < names.size(); i++) {
				Map<String, Object> document = found.get(i);
				if (document == null || !(document.get(path) instanceof List<?>)) {
					throw new IllegalArgumentException("no vector " + path + " stored under " + names.get(i));
				}
				(side == 0 ? positives : negatives).add(doubles(document.get(path)));
			}
		}
		if (positives.isEmpty()) {
			throw new IllegalArgumentException("no positive example to search with");
		}
		List<Double> positive = mean(positives);
		if (negatives.isEmpty()) {
			return positive;
		}
		List<Double> negative = mean(negatives);
		List<Double> result = new ArrayList<>();
		for (int i = 0; i < positive.size(); i++) {
			result.add(2 * positive.get(i) - negative.get(i));
		}
		return result;
	}

	private static List<Double> doubles(Object vector) {
		return ((List<?>) vector).stream().map(item -> ((Number) item).doubleValue()).toList();
	}

	private static List<Double> mean(List<List<Double>> vectors) {
		List<Double> result = new ArrayList<>();
		for (int i = 0; i < vectors.get(0).size(); i++) {
			double sum = 0;
			for (List<Double> vector : vectors) {
				sum += vector.get(i);
			}
			result.add(sum / vectors.size());
		}
		return result;
	}

	private static double similarity(double distance, String metric, boolean nativeScore) {
		if (metric == null || nativeScore) {
			return distance;
		}
		if (metric.equals("euclidean")) {
			return -Math.sqrt(Math.max(distance, 0.0));
		}
		return 1.0 - distance;
	}

	private static Map<String, Object> pairs(List<?> reply) {
		Map<String, Object> result = new LinkedHashMap<>();
		for (int i = 0; i + 1 < reply.size(); i += 2) {
			result.put(String.valueOf(reply.get(i)), reply.get(i + 1));
		}
		return result;
	}

	private record Scored(String key, Double score) {
	}

	private static List<Scored> scored(Client client, Map<String, Object> search) {
		return scored(client, search, null);
	}

	/** The keys and raw scores of a search, best first; an EXPLAINSCORE reply fills explanations (key -> text). */
	@SuppressWarnings("unchecked")
	private static List<Scored> scored(Client client, Map<String, Object> search, Map<String, Object> explanations) {
		Map<String, List<?>> raw = new LinkedHashMap<>();
		Map<String, Object> lookup = (Map<String, Object>) search.get("lookup");
		if (lookup != null) {
			raw.put((String) lookup.get("param"), queryVector(client, lookup));
		}
		Map<String, Object> blobs = map(search.get("blobs"));
		Map<String, Object> params = new LinkedHashMap<>();
		map(search.get("params")).forEach((name, item) -> {
			if (blobs.containsKey(name)) {
				raw.putIfAbsent(name, (List<?>) item);
			} else {
				params.put(name, item);
			}
		});
		Map<String, byte[]> vectors = new LinkedHashMap<>();
		blobs.forEach((name, kind) -> vectors.put(name, blob(raw.get(name), (String) kind)));
		Map<String, Object> definition = new LinkedHashMap<>(search);
		definition.put("params", params);
		List<?> reply = (List<?>) send(client, expand(definition, vectors));
		String form = String.valueOf(search.get("reply"));
		List<Scored> result = new ArrayList<>();
		if (form.equals("hybrid")) {
			for (Object row : (List<?>) pairs(reply).get("results")) {
				Map<String, Object> values = pairs((List<?>) row);
				result.add(new Scored((String) values.get("__key"), Double.parseDouble(String.valueOf(values.get("__score")))));
			}
			return result;
		}
		List<?> rest = reply.subList(1, reply.size());
		if (form.equals("scores")) {
			for (int i = 0; i < rest.size(); i += 2) {
				result.add(new Scored((String) rest.get(i), Double.parseDouble(String.valueOf(rest.get(i + 1)))));
			}
		} else if (form.equals("explained")) {
			for (int i = 0; i < rest.size(); i += 2) {
				List<?> scoreAndText = (List<?>) rest.get(i + 1);
				result.add(new Scored((String) rest.get(i), Double.parseDouble(String.valueOf(scoreAndText.get(0)))));
				if (explanations != null) {
					explanations.put((String) rest.get(i), scoreAndText.get(1));
				}
			}
		} else if (form.equals("knn")) {
			for (int i = 0; i < rest.size(); i += 2) {
				result.add(new Scored((String) rest.get(i), Double.parseDouble(String.valueOf(pairs((List<?>) rest.get(i + 1)).get(SCORE)))));
			}
		} else {
			for (Object row : rest) {
				List<?> values = (List<?>) row;
				result.add(new Scored((String) values.get(values.indexOf("__key") + 1), null));
			}
		}
		return result;
	}

	@SuppressWarnings("unchecked")
	private static List<String> paged(Object args, int offset, int limit) {
		List<String> result = new ArrayList<>((List<String>) args);
		int at = result.indexOf("LIMIT");
		result.set(at + 1, String.valueOf(offset));
		result.set(at + 2, String.valueOf(limit));
		return result;
	}

	/** Keys of the documents a filter matches, in key order: every page of an FT.AGGREGATE, or the first limit keys. */
	private static List<String> keys(Client client, Map<String, Object> search, Integer limit) {
		Map<String, Object> page = new LinkedHashMap<>(search);
		page.put("reply", "keys");
		if (limit != null) {
			page.put("command", paged(search.get("command"), 0, limit));
			return scored(client, page).stream().map(Scored::key).toList();
		}
		List<String> keys = new ArrayList<>();
		while (true) {
			page.put("command", paged(search.get("command"), keys.size(), PAGE));
			List<String> found = scored(client, page).stream().map(Scored::key).toList();
			keys.addAll(found);
			if (found.size() < PAGE) {
				return keys;
			}
		}
	}

	private static List<Object> hits(Client client, List<Scored> found, String key, List<String> output, List<String> vectors, String metric,
			boolean nativeScore, Number low, Number high) {
		List<Map<String, Object>> docs = documents(client, found.stream().map(Scored::key).toList());
		List<Object> result = new ArrayList<>();
		for (int i = 0; i < found.size(); i++) {
			Map<String, Object> document = docs.get(i);
			if (document == null) {
				continue;
			}
			Double score = found.get(i).score() == null ? null : similarity(found.get(i).score(), metric, nativeScore);
			if (score != null && ((low != null && score < low.doubleValue()) || (high != null && score > high.doubleValue()))) {
				continue;
			}
			result.add(project(document, key, output, vectors, score));
		}
		return result;
	}

	/**
	 * A search built by the generator: the hits (id, score, output fields, vector fields), or {hits, total} with total; with a
	 * shape, the result shapes of the pgvector target (cursor, boost, mmr, group-by, sort, aggregations, highlight, explain).
	 */
	@SuppressWarnings("unchecked")
	public static Object search(Client client, Map<String, Object> args) {
		if (args.get("shape") != null) {
			return shapedSearch(client, args, (Map<String, Object>) args.get("shape"));
		}
		List<Object> result = hits(client, scored(client, args), (String) args.get("key"), strings(args.get("output")), strings(args.get("vectors")),
				(String) args.get("metric"), Boolean.TRUE.equals(args.get("native")), (Number) args.get("low"), (Number) args.get("high"));
		if (args.get("total") == null) {
			return result;
		}
		Map<String, Object> withTotal = new LinkedHashMap<>();
		withTotal.put("hits", result);
		withTotal.put("total", count(client, (Map<String, Object>) args.get("total")));
		return withTotal;
	}

	/**
	 * Documents in the order of an FT.AGGREGATE SORTBY: one page, or with every all pages from the command's offset; a shape
	 * continues after a cursor record and keeps one slice (MAPPING notes 33 and 41), then applies its offset and limit.
	 */
	@SuppressWarnings("unchecked")
	public static List<Object> scroll(Client client, Map<String, Object> args) {
		Map<String, Object> definition = new LinkedHashMap<>(args);
		definition.put("reply", "keys");
		List<String> names = Boolean.TRUE.equals(args.get("every")) ? keys(client, definition, null)
				: scored(client, definition).stream().map(Scored::key).toList();
		if (args.get("shape") != null) {
			names = scrollShape(names, (Map<String, Object>) args.get("shape"));
		}
		return hits(client, names.stream().map(name -> new Scored(name, null)).toList(), (String) args.get("key"), strings(args.get("output")),
				strings(args.get("vectors")), null, false, null, null);
	}

	private static int compareIds(Object left, Object right) {
		boolean leftNumber = left instanceof Number;
		boolean rightNumber = right instanceof Number;
		if (leftNumber != rightNumber) {
			return leftNumber ? -1 : 1;
		}
		if (leftNumber) {
			return Double.compare(((Number) left).doubleValue(), ((Number) right).doubleValue());
		}
		return String.valueOf(left).compareTo(String.valueOf(right));
	}

	private static boolean within(double value, Number low, Number high) {
		return (low == null || value >= low.doubleValue()) && (high == null || value <= high.doubleValue());
	}

	/**
	 * Legs searched one by one and fused as vecDSL defines rrf (sum of 1/(k + rank)), weighted and relative_score; ties by key.
	 * A shape works on every fused candidate (the union of the leg windows), as the pgvector target does.
	 */
	@SuppressWarnings("unchecked")
	public static Object hybrid(Client client, Map<String, Object> args) {
		List<Object> legs = items(args.get("legs"));
		String fusion = (String) args.get("fusion");
		String key = (String) args.get("key");
		double k = args.containsKey("k") ? ((Number) args.get("k")).doubleValue() : 60;
		Map<String, Double> fused = new LinkedHashMap<>();
		Map<String, List<Object>> details = new LinkedHashMap<>();
		for (int i = 0; i < legs.size(); i++) {
			Map<String, Object> leg = (Map<String, Object>) legs.get(i);
			double weight = args.containsKey("weights") ? ((Number) items(args.get("weights")).get(i)).doubleValue() : 1.0;
			Map<String, Object> explanations = new LinkedHashMap<>();
			List<Scored> found = new ArrayList<>();
			List<Double> values = new ArrayList<>();
			for (Scored item : scored(client, leg, explanations)) {
				double value = similarity(item.score() == null ? 0.0 : item.score(), (String) leg.get("metric"), false);
				if (within(value, (Number) leg.get("low"), (Number) leg.get("high"))) {
					found.add(item);
					values.add(value);
				}
			}
			if (fusion.equals("relative_score") && !values.isEmpty()) {
				double least = Collections.min(values);
				double most = Collections.max(values);
				values.replaceAll(value -> most == least ? 1.0 : (value - least) / (most - least));
			}
			for (int rank = 0; rank < found.size(); rank++) {
				double part = fusion.equals("rrf") ? 1.0 / (k + rank + 1) : weight * values.get(rank);
				String name = found.get(rank).key();
				fused.merge(name, part, Double::sum);
				Map<String, Object> entry = new LinkedHashMap<>();
				entry.put("rank", (long) rank + 1);
				entry.put("score", values.get(rank));
				if (explanations.containsKey(name)) {
					entry.put("explanation", explanations.get(name));
				}
				details.computeIfAbsent(name, missing -> new ArrayList<>(Collections.nCopies(legs.size(), null))).set(i, entry);
			}
		}
		List<String> names = new ArrayList<>(fused.keySet());
		List<Map<String, Object>> docs = documents(client, names);
		Map<String, Map<String, Object>> found = new LinkedHashMap<>();
		for (int i = 0; i < names.size(); i++) {
			if (docs.get(i) != null) {
				found.put(names.get(i), docs.get(i));
			}
		}
		List<String> ranked = new ArrayList<>(found.keySet());
		ranked.sort((left, right) -> {
			int byScore = Double.compare(fused.get(right), fused.get(left));
			return byScore != 0 ? byScore : compareIds(found.get(left).get(key), found.get(right).get(key));
		});
		Number low = (Number) args.get("low");
		Number high = (Number) args.get("high");
		if (args.get("shape") != null) {
			Map<String, Object> shape = new LinkedHashMap<>((Map<String, Object>) args.get("shape"));
			shape.put("limit", args.get("limit"));
			shape.put("offset", args.containsKey("offset") ? args.get("offset") : 0L);
			List<Candidate> candidates = new ArrayList<>();
			for (String name : ranked) {
				Candidate candidate = new Candidate(name, found.get(name), found.get(name).get(key), fused.get(name), fused.get(name));
				if (Boolean.TRUE.equals(shape.get("explain"))) {
					Map<String, Object> explanation = new LinkedHashMap<>();
					explanation.put("fusion", fusion);
					explanation.put("legs", details.get(name));
					candidate.explanation = explanation;
				}
				candidates.add(candidate);
			}
			return finish(client, candidates, key, strings(args.get("output")), strings(args.get("vectors")), low, high, shape, null);
		}
		int offset = args.containsKey("offset") ? ((Number) args.get("offset")).intValue() : 0;
		int limit = ((Number) args.get("limit")).intValue();
		List<Object> result = new ArrayList<>();
		for (String name : ranked.subList(Math.min(offset, ranked.size()), Math.min(offset + limit, ranked.size()))) {
			double value = fused.get(name);
			if (within(value, low, high)) {
				result.add(project(found.get(name), key, strings(args.get("output")), strings(args.get("vectors")), value));
			}
		}
		return result;
	}

	// ---------------------------------------------------------------- result shapes
	// Cursor, boost, mmr, group-by, sort, aggregations, highlight and explain over the scored candidates, in the order and with the
	// meaning of the pgvector target (its MAPPING notes 25 to 35; redis MAPPING notes 32 to 41).

	private static final double[] PERCENTS = {1, 5, 25, 50, 75, 95, 99};
	private static final Pattern KNN_COUNT = Pattern.compile("=>\\[KNN [0-9]+ ");

	/** One scored candidate of a shaped search: its key, document, record key, reported score and canonical relevance. */
	private static final class Candidate {
		final String name;
		final Map<String, Object> doc;
		final Object id;
		double score;
		double rel;
		Object explanation;

		Candidate(String name, Map<String, Object> doc, Object id, double score, double rel) {
			this.name = name;
			this.doc = doc;
			this.id = id;
			this.score = score;
			this.rel = rel;
		}
	}

	/** The generator's command reading its first size hits: the KNN count of the query and the LIMIT. */
	private static List<String> widened(Object command, int size) {
		List<String> result = paged(command, 0, size);
		result.set(2, KNN_COUNT.matcher(result.get(2)).replaceAll(Matcher.quoteReplacement("=>[KNN " + size + " ")));
		return result;
	}

	/** The command restricted to the documents under the given keys (INKEYS after the query). */
	@SuppressWarnings("unchecked")
	private static List<String> inKeys(Object command, List<String> names) {
		List<String> source = (List<String>) command;
		List<String> result = new ArrayList<>(source.subList(0, 3));
		result.add("INKEYS");
		result.add(String.valueOf(names.size()));
		result.addAll(names);
		result.addAll(source.subList(3, source.size()));
		return result;
	}

	private static Object atPath(Object document, List<String> path) {
		Object value = document;
		for (String name : path) {
			if (!(value instanceof Map<?, ?> map)) {
				return null;
			}
			value = map.get(name);
		}
		return value;
	}

	private static Double numeric(Object value) {
		return value instanceof Number number ? number.doubleValue() : null;
	}

	/** The canonical similarity (D3) of two stored vectors: cosine, dot product, or minus the euclidean distance. */
	private static double vectorSimilarity(List<?> u, List<?> v, String metric) {
		if (metric.equals("euclidean")) {
			double sum = 0;
			for (int i = 0; i < u.size(); i++) {
				double d = ((Number) u.get(i)).doubleValue() - ((Number) v.get(i)).doubleValue();
				sum += d * d;
			}
			return -Math.sqrt(sum);
		}
		double dot = 0;
		double left = 0;
		double right = 0;
		for (int i = 0; i < u.size(); i++) {
			double a = ((Number) u.get(i)).doubleValue();
			double b = ((Number) v.get(i)).doubleValue();
			dot += a * b;
			left += a * a;
			right += b * b;
		}
		if (metric.equals("dot")) {
			return dot;
		}
		double norms = Math.sqrt(left) * Math.sqrt(right);
		return norms != 0 ? dot / norms : 0.0;
	}

	/** Values of one field in one order for every host language: numbers before text, text by code point. */
	private static int compareValues(Object a, Object b) {
		Double left = numeric(a);
		Double right = numeric(b);
		if (left != null && right != null) {
			return left < right ? -1 : left > right ? 1 : 0;
		}
		if (left != null) {
			return -1;
		}
		if (right != null) {
			return 1;
		}
		String x = a instanceof String text ? text : dumps(a);
		String y = b instanceof String text ? text : dumps(b);
		return Integer.signum(x.compareTo(y));
	}

	/** Best first by relevance, the key breaking ties (the order key of pgvector's ord, key). */
	private static List<Candidate> ranked(List<Candidate> candidates) {
		List<Candidate> result = new ArrayList<>(candidates);
		result.sort((a, b) -> {
			int byRelevance = a.rel < b.rel ? 1 : a.rel > b.rel ? -1 : 0;
			return byRelevance != 0 ? byRelevance : compareIds(a.id, b.id);
		});
		return result;
	}

	private static List<Candidate> candidatesOf(Client client, List<Scored> found, String key, String metric, boolean nativeScore,
			Map<String, Object> explanations, boolean explain) {
		List<Map<String, Object>> docs = documents(client, found.stream().map(Scored::key).toList());
		List<Candidate> result = new ArrayList<>();
		for (int i = 0; i < found.size(); i++) {
			Map<String, Object> document = docs.get(i);
			if (document == null) {
				continue;
			}
			double distance = found.get(i).score() == null ? 0.0 : found.get(i).score();
			String name = found.get(i).key();
			Candidate candidate = new Candidate(name, document, document.get(key), similarity(distance, metric, nativeScore), similarity(distance, metric, false));
			if (explanations.containsKey(name)) {
				candidate.explanation = explanations.get(name);
			} else if (explain) {
				Map<String, Object> explanation = new LinkedHashMap<>();
				explanation.put("metric", metric);
				explanation.put("distance", distance);
				explanation.put("score", similarity(distance, metric, false));
				candidate.explanation = explanation;
			}
			result.add(candidate);
		}
		return ranked(result);
	}

	/** The keys a prefetch stage retrieves: its own KNN query, over the keys of its nested stages when it has some. */
	@SuppressWarnings("unchecked")
	private static List<String> stageKeys(Client client, Map<String, Object> stage) {
		Map<String, Object> definition = new LinkedHashMap<>((Map<String, Object>) stage.get("search"));
		List<Object> nested = stage.get("nested") == null ? List.of() : items(stage.get("nested"));
		if (!nested.isEmpty()) {
			Set<String> inner = new LinkedHashSet<>();
			for (Object child : nested) {
				inner.addAll(stageKeys(client, (Map<String, Object>) child));
			}
			if (inner.isEmpty()) {
				return List.of();
			}
			int size = (int) Math.max(count(client, (Map<String, Object>) stage.get("every")), 1);
			definition.put("command", inKeys(widened(definition.get("command"), size), new ArrayList<>(inner)));
		}
		List<String> names = scored(client, definition).stream().map(Scored::key).toList();
		return names.subList(0, Math.min(((Number) stage.get("limit")).intValue(), names.size()));
	}

	/**
	 * A search whose candidates the shape ranks: every match (boost, group-by, cursor, aggregations), the MMR pool, or limit plus
	 * offset; prefetch stages restrict the candidates to the keys the stages retrieve.
	 */
	@SuppressWarnings("unchecked")
	private static Object shapedSearch(Client client, Map<String, Object> args, Map<String, Object> shape) {
		Map<String, Object> definition = new LinkedHashMap<>(args);
		Integer size = null;
		if (shape.get("every") != null) {
			size = (int) count(client, (Map<String, Object>) shape.get("every"));
		} else if (shape.get("pool") != null) {
			size = ((Number) shape.get("pool")).intValue();
		}
		if (size != null) {
			definition.put("command", widened(definition.get("command"), Math.max(size, 1)));
		}
		if (shape.get("stages") != null) {
			Set<String> names = new LinkedHashSet<>();
			for (Object stage : items(shape.get("stages"))) {
				names.addAll(stageKeys(client, (Map<String, Object>) stage));
			}
			definition.put("command", inKeys(definition.get("command"), new ArrayList<>(names)));
			size = names.size();
		}
		Map<String, Object> explanations = new LinkedHashMap<>();
		List<Scored> found = size != null && size == 0 ? List.of() : scored(client, definition, explanations);
		List<Candidate> candidates = candidatesOf(client, found, (String) args.get("key"), (String) args.get("metric"),
				Boolean.TRUE.equals(args.get("native")), explanations, "vector".equals(shape.get("explain")));
		Long total = args.get("total") == null ? null : count(client, (Map<String, Object>) args.get("total"));
		return finish(client, candidates, (String) args.get("key"), strings(args.get("output")), strings(args.get("vectors")),
				(Number) args.get("low"), (Number) args.get("high"), shape, total);
	}

	/** One boost function (D8): the weighted field value, the weighted decay, or the weight; null where the field is missing or the condition does not hold. */
	@SuppressWarnings("unchecked")
	private static Double boostValue(Map<String, Object> function, Candidate candidate, Set<String> matched) {
		if (matched != null && !matched.contains(candidate.name)) {
			return null;
		}
		double weight = function.get("weight") == null ? 1.0 : ((Number) function.get("weight")).doubleValue();
		String kind = (String) function.get("kind");
		if (kind.equals("condition")) {
			return weight;
		}
		Double value = numeric(atPath(candidate.doc, (List<String>) function.get("field")));
		if (value == null) {
			return null;
		}
		if (kind.equals("field_value")) {
			return weight * value;
		}
		double offset = function.get("offset") == null ? 0.0 : ((Number) function.get("offset")).doubleValue();
		double distance = Math.max(Math.abs(value - ((Number) function.get("origin")).doubleValue()) - offset, 0.0)
				/ ((Number) function.get("scale")).doubleValue();
		double rate = function.get("rate") == null ? 0.5 : ((Number) function.get("rate")).doubleValue();
		String shape = (String) function.get("shape");
		double decay;
		if (shape.equals("gauss")) {
			decay = Math.pow(rate, distance * distance);
		} else if (shape.equals("exp")) {
			decay = Math.pow(rate, distance);
		} else {
			decay = Math.max(1.0 - distance * (1.0 - rate), 0.0);
		}
		return weight * decay;
	}

	private static Double combineBoost(String mode, List<Double> values) {
		if (values.size() == 1) {
			return values.get(0);
		}
		List<Double> present = values.stream().filter(java.util.Objects::nonNull).toList();
		if (present.isEmpty()) {
			return null;
		}
		double result;
		switch (mode) {
		case "sum" -> {
			result = 0;
			for (double value : present) {
				result += value;
			}
		}
		case "multiply" -> {
			result = 1;
			for (double value : present) {
				result *= value;
			}
		}
		case "max" -> result = Collections.max(present);
		case "avg" -> {
			result = 0;
			for (double value : present) {
				result += value;
			}
			result /= present.size();
		}
		default -> result = present.get(0);
		}
		return result;
	}

	private static double applyBoost(String mode, double relevance, Double boost) {
		if (boost == null) {
			return relevance;
		}
		return switch (mode) {
		case "sum" -> relevance + boost;
		case "multiply" -> relevance * boost;
		case "max" -> Math.max(relevance, boost);
		case "avg" -> (relevance + boost) / 2;
		default -> boost;
		};
	}

	@SuppressWarnings("unchecked")
	private static List<Candidate> boosted(Client client, List<Candidate> candidates, Map<String, Object> boost) {
		List<Object> functions = items(boost.get("functions"));
		List<Set<String>> conditions = new ArrayList<>();
		for (Object function : functions) {
			Object when = ((Map<String, Object>) function).get("when");
			conditions.add(when == null ? null : new HashSet<>(keys(client, (Map<String, Object>) when, null)));
		}
		String combine = boost.get("combine") == null ? "multiply" : (String) boost.get("combine");
		String apply = boost.get("apply") == null ? "multiply" : (String) boost.get("apply");
		for (Candidate candidate : candidates) {
			List<Double> values = new ArrayList<>();
			for (int i = 0; i < functions.size(); i++) {
				values.add(boostValue((Map<String, Object>) functions.get(i), candidate, conditions.get(i)));
			}
			candidate.score = applyBoost(apply, candidate.rel, combineBoost(combine, values));
			candidate.rel = candidate.score;
		}
		return ranked(candidates);
	}

	/**
	 * Maximal marginal relevance (Carbonell and Goldstein 1998) over the first candidates with a vector: each pick maximizes
	 * lambda * relevance - (1 - lambda) * the largest similarity to the picks so far; ties keep the candidate order.
	 */
	private static List<Candidate> mmrPicks(List<Candidate> candidates, Map<String, Object> mmr, int wanted) {
		String field = (String) mmr.get("field");
		String metric = (String) mmr.get("metric");
		double lambda = ((Number) mmr.get("lambda")).doubleValue();
		double diversity = ((Number) mmr.get("diversity")).doubleValue();
		List<Candidate> pool = new ArrayList<>(candidates.stream().filter(candidate -> candidate.doc.get(field) instanceof List<?>).toList());
		pool = new ArrayList<>(pool.subList(0, Math.min(((Number) mmr.get("candidates")).intValue(), pool.size())));
		List<Candidate> picked = new ArrayList<>();
		while (!pool.isEmpty() && picked.size() < wanted) {
			Candidate best = null;
			double bestValue = 0;
			for (Candidate candidate : pool) {
				List<?> vector = (List<?>) candidate.doc.get(field);
				double similar = 0;
				for (int i = 0; i < picked.size(); i++) {
					double value = vectorSimilarity(vector, (List<?>) picked.get(i).doc.get(field), metric);
					similar = i == 0 ? value : Math.max(similar, value);
				}
				double value = lambda * candidate.rel - diversity * similar;
				if (best == null || value > bestValue) {
					best = candidate;
					bestValue = value;
				}
			}
			picked.add(best);
			pool.remove(best);
		}
		return picked;
	}

	/** percentile_cont: linear interpolation between the closest ranks. */
	private static Double percentile(List<Double> values, double fraction) {
		if (values.isEmpty()) {
			return null;
		}
		double position = fraction * (values.size() - 1);
		int lower = (int) Math.floor(position);
		int upper = Math.min(lower + 1, values.size() - 1);
		return values.get(lower) + (values.get(upper) - values.get(lower)) * (position - lower);
	}

	@SuppressWarnings("unchecked")
	private static Object aggregate(Map<String, Object> aggregation, List<Map<String, Object>> docs) {
		List<Object> found = new ArrayList<>();
		for (Map<String, Object> document : docs) {
			Object value = atPath(document, (List<String>) aggregation.get("field"));
			for (Object item : value instanceof List<?> list ? list : java.util.Collections.singletonList(value)) {
				if (item != null) {
					found.add(item);
				}
			}
		}
		List<Double> numbers = new ArrayList<>();
		for (Object item : found) {
			Double number = numeric(item);
			if (number != null) {
				numbers.add(number);
			}
		}
		double sum = 0;
		for (double number : numbers) {
			sum += number;
		}
		String kind = (String) aggregation.get("kind");
		switch (kind) {
		case "count":
			return (long) found.size();
		case "sum":
			return numbers.isEmpty() ? null : (Object) sum;
		case "avg":
			return numbers.isEmpty() ? null : (Object) (sum / numbers.size());
		case "min":
		case "max": {
			if (found.isEmpty()) {
				return null;
			}
			List<Object> ordered = new ArrayList<>(found);
			ordered.sort(RedisRuntime::compareValues);
			return kind.equals("min") ? ordered.get(0) : ordered.get(ordered.size() - 1);
		}
		case "distinct_count":
		case "cardinality": {
			Set<String> distinct = new HashSet<>();
			for (Object item : found) {
				distinct.add(dumps(item));
			}
			return (long) distinct.size();
		}
		case "stats": {
			Map<String, Object> stats = new LinkedHashMap<>();
			stats.put("count", (long) numbers.size());
			stats.put("min", numbers.isEmpty() ? null : Collections.min(numbers));
			stats.put("max", numbers.isEmpty() ? null : Collections.max(numbers));
			stats.put("avg", numbers.isEmpty() ? null : sum / numbers.size());
			stats.put("sum", numbers.isEmpty() ? null : sum);
			return stats;
		}
		case "terms":
		case "facet": {
			Map<String, Object[]> counts = new LinkedHashMap<>();
			for (Object item : found) {
				counts.computeIfAbsent(dumps(item), missing -> new Object[] {item, 0L});
				Object[] entry = counts.get(dumps(item));
				entry[1] = (Long) entry[1] + 1;
			}
			List<Object[]> buckets = new ArrayList<>(counts.values());
			buckets.sort((a, b) -> {
				int byCount = Long.compare((Long) b[1], (Long) a[1]);
				return byCount != 0 ? byCount : compareValues(a[0], b[0]);
			});
			List<Object> result = new ArrayList<>();
			for (Object[] bucket : buckets.subList(0, Math.min(((Number) aggregation.get("size")).intValue(), buckets.size()))) {
				Map<String, Object> entry = new LinkedHashMap<>();
				entry.put("key", bucket[0]);
				entry.put("count", bucket[1]);
				result.add(entry);
			}
			return result;
		}
		case "histogram": {
			double interval = ((Number) aggregation.get("interval")).doubleValue();
			Map<Double, Long> histogram = new TreeMap<>();
			for (double number : numbers) {
				histogram.merge(Math.floor(number / interval) * interval, 1L, Long::sum);
			}
			List<Object> result = new ArrayList<>();
			histogram.forEach((bucket, n) -> {
				Map<String, Object> entry = new LinkedHashMap<>();
				entry.put("key", bucket);
				entry.put("count", n);
				result.add(entry);
			});
			return result;
		}
		case "percentiles": {
			List<Double> ordered = new ArrayList<>(numbers);
			Collections.sort(ordered);
			Map<String, Object> result = new LinkedHashMap<>();
			for (double percent : PERCENTS) {
				result.put(plain(percent), percentile(ordered, percent / 100));
			}
			return result;
		}
		default:
			throw new UnsupportedFeature("aggregation " + kind + " is not supported for target redis");
		}
	}

	/** The marked values of the full-text fields: FT.SEARCH ... INKEYS <the hits> RETURN ... HIGHLIGHT FIELDS ... TAGS <b> </b>. */
	private static Map<String, Map<String, Object>> highlights(Client client, List<String> names, Map<String, Object> highlight) {
		Map<String, Map<String, Object>> result = new LinkedHashMap<>();
		if (names.isEmpty()) {
			return result;
		}
		Map<String, Object> definition = new LinkedHashMap<>(highlight);
		definition.put("command", paged(inKeys(highlight.get("command"), names), 0, names.size()));
		List<?> reply = (List<?>) send(client, expand(definition, Map.of()));
		for (int i = 1; i + 1 < reply.size(); i += 2) {
			result.put((String) reply.get(i), pairs((List<?>) reply.get(i + 1)));
		}
		return result;
	}

	/**
	 * The stages after the ranked candidates: boost, cursor, then group-by, MMR or limit and offset select the page, score bounds
	 * filter it, sort keys order it; total and aggregations count the matching candidates.
	 */
	@SuppressWarnings("unchecked")
	private static Object finish(Client client, List<Candidate> start, String key, List<String> output, List<String> vectors, Number low,
			Number high, Map<String, Object> shape, Long total) {
		int limit = ((Number) shape.get("limit")).intValue();
		int offset = shape.get("offset") == null ? 0 : ((Number) shape.get("offset")).intValue();
		List<Candidate> candidates = shape.get("boost") != null ? boosted(client, start, (Map<String, Object>) shape.get("boost")) : start;
		java.util.function.Predicate<Candidate> inside = candidate -> !((low != null && candidate.score < low.doubleValue())
				|| (high != null && candidate.score > high.doubleValue()));
		List<Candidate> matched = candidates.stream().filter(inside).toList();
		if (shape.get("cursor") != null) {
			int at = -1;
			for (int i = 0; i < candidates.size(); i++) {
				if (candidates.get(i).id != null && keyText(candidates.get(i).id).equals(shape.get("cursor"))) {
					at = i;
					break;
				}
			}
			candidates = at < 0 ? List.of() : candidates.subList(at + 1, candidates.size());
		}
		List<Object[]> groups = null;
		List<Candidate> page;
		if (shape.get("group") != null) {
			Map<String, Object> group = (Map<String, Object>) shape.get("group");
			Map<String, Object[]> found = new LinkedHashMap<>();
			for (Candidate candidate : candidates) {
				Object value = atPath(candidate.doc, (List<String>) group.get("field"));
				Object[] entry = found.computeIfAbsent(dumps(value), missing -> new Object[] {value, new ArrayList<Candidate>()});
				((List<Candidate>) entry[1]).add(candidate);
			}
			int size = ((Number) group.get("size")).intValue();
			List<Object[]> leaders = new ArrayList<>(found.values());
			groups = new ArrayList<>();
			page = new ArrayList<>();
			for (Object[] leader : leaders.subList(Math.min(offset, leaders.size()), Math.min(offset + limit, leaders.size()))) {
				List<Candidate> members = (List<Candidate>) leader[1];
				List<Candidate> kept = members.subList(0, Math.min(size, members.size())).stream().filter(inside).toList();
				if (!kept.isEmpty()) {
					groups.add(new Object[] {leader[0], kept});
					page.addAll(kept);
				}
			}
		} else {
			if (shape.get("mmr") != null) {
				List<Candidate> picks = mmrPicks(candidates, (Map<String, Object>) shape.get("mmr"), limit + offset);
				page = picks.subList(Math.min(offset, picks.size()), picks.size());
			} else {
				page = candidates.subList(Math.min(offset, candidates.size()), Math.min(offset + limit, candidates.size()));
			}
			page = new ArrayList<>(page.stream().filter(inside).toList());
			List<Object> sort = shape.get("sort") == null ? List.of() : items(shape.get("sort"));
			if (!sort.isEmpty()) {
				List<Candidate> before = new ArrayList<>(page);
				page.sort((a, b) -> {
					for (Object item : sort) {
						Map<String, Object> clause = (Map<String, Object>) item;
						List<String> field = (List<String>) clause.get("field");
						Object left = field == null ? (Object) a.rel : atPath(a.doc, field);
						Object right = field == null ? (Object) b.rel : atPath(b.doc, field);
						int order = left == null || right == null ? (left == null ? 1 : 0) - (right == null ? 1 : 0)
								: compareValues(left, right) * (Boolean.TRUE.equals(clause.get("desc")) ? -1 : 1);
						if (order != 0) {
							return order;
						}
					}
					return Integer.compare(before.indexOf(a), before.indexOf(b));
				});
			}
		}
		Map<String, Object> highlight = (Map<String, Object>) shape.get("highlight");
		Map<String, Map<String, Object>> marked = highlight == null ? null
				: highlights(client, page.stream().map(candidate -> candidate.name).toList(), highlight);
		java.util.function.Function<Candidate, Object> hit = candidate -> {
			Map<String, Object> result = new LinkedHashMap<>(project(candidate.doc, key, output, vectors, candidate.score));
			if (marked != null) {
				Map<String, Object> values = marked.getOrDefault(candidate.name, Map.of());
				Map<String, Object> fields = new LinkedHashMap<>();
				for (Object pair : items(highlight.get("fields"))) {
					String attribute = (String) ((List<?>) pair).get(0);
					String name = (String) ((List<?>) pair).get(1);
					Object own = candidate.doc.get(name);
					fields.put(name, List.of(values.containsKey(attribute) ? values.get(attribute) : own instanceof String text ? text : ""));
				}
				result.put("highlight", fields);
			}
			if (candidate.explanation != null) {
				result.put("explanation", candidate.explanation);
			}
			return value(result);
		};
		List<Object> rows = new ArrayList<>();
		if (groups != null) {
			for (Object[] group : groups) {
				Map<String, Object> row = new LinkedHashMap<>();
				row.put("group", value(group[0]));
				row.put("hits", ((List<Candidate>) group[1]).stream().map(hit).toList());
				rows.add(row);
			}
		} else {
			for (Candidate candidate : page) {
				rows.add(hit.apply(candidate));
			}
		}
		List<Object> aggregations = shape.get("aggregations") == null ? List.of() : items(shape.get("aggregations"));
		if (total == null && !Boolean.TRUE.equals(shape.get("total")) && aggregations.isEmpty()) {
			return rows;
		}
		Map<String, Object> result = new LinkedHashMap<>();
		result.put("hits", rows);
		if (total != null) {
			result.put("total", total);
		} else if (Boolean.TRUE.equals(shape.get("total"))) {
			result.put("total", (long) matched.size());
		}
		if (!aggregations.isEmpty()) {
			List<Map<String, Object>> docs = matched.stream().map(candidate -> candidate.doc).toList();
			Map<String, Object> computed = new LinkedHashMap<>();
			for (Object item : aggregations) {
				Map<String, Object> aggregation = (Map<String, Object>) item;
				computed.put((String) aggregation.get("name"), aggregate(aggregation, docs));
			}
			result.put("aggregations", value(computed));
		}
		return result;
	}

	/** The slice of a key: the first 28 bits of the md5 of its text, modulo the number of slices (pgvector MAPPING note 35). */
	private static int sliceOf(String text, int total) {
		try {
			byte[] digest = MessageDigest.getInstance("MD5").digest(text.getBytes(StandardCharsets.UTF_8));
			int first = ((digest[0] & 0xff) << 20) | ((digest[1] & 0xff) << 12) | ((digest[2] & 0xff) << 4) | ((digest[3] & 0xff) >>> 4);
			return first % total;
		} catch (NoSuchAlgorithmException e) {
			throw new IllegalStateException(e);
		}
	}

	/** The keys after the cursor record in the scroll order, of one slice, then offset and limit. */
	@SuppressWarnings("unchecked")
	private static List<String> scrollShape(List<String> start, Map<String, Object> shape) {
		String prefix = (String) shape.get("prefix");
		List<String> names = start;
		if (shape.get("cursor") != null) {
			int at = names.indexOf(prefix + shape.get("cursor"));
			names = at < 0 ? List.of() : names.subList(at + 1, names.size());
		}
		if (shape.get("slice") != null) {
			List<Object> slice = items(shape.get("slice"));
			int index = ((Number) slice.get(0)).intValue();
			int total = ((Number) slice.get(1)).intValue();
			names = names.stream().filter(name -> sliceOf(name.substring(prefix.length()), total) == index).toList();
		}
		int offset = shape.get("offset") == null ? 0 : ((Number) shape.get("offset")).intValue();
		int from = Math.min(offset, names.size());
		int to = shape.get("limit") == null ? names.size() : Math.min(offset + ((Number) shape.get("limit")).intValue(), names.size());
		return new ArrayList<>(names.subList(from, Math.max(from, to)));
	}

	/** The total of an FT.SEARCH with LIMIT 0 0. */
	public static long count(Client client, Map<String, Object> args) {
		List<?> reply = (List<?>) send(client, expand(args, Map.of()));
		return ((Number) reply.get(0)).longValue();
	}

	/** Documents by key, in the order of the ids; missing keys are skipped, and documents outside the slices (attribute -> values). */
	public static List<Object> get(Client client, Map<String, Object> args) {
		String prefix = (String) args.get("prefix");
		List<String> names = items(args.get("ids")).stream().map(identifier -> prefix + keyText(identifier)).toList();
		Map<String, Object> slices = map(args.get("slices"));
		List<Object> result = new ArrayList<>();
		for (Map<String, Object> document : documents(client, names)) {
			if (document != null && slices.entrySet().stream().allMatch(slice -> items(slice.getValue()).contains(document.get(slice.getKey())))) {
				result.add(project(document, (String) args.get("key"), strings(args.get("output")), strings(args.get("vectors")), null));
			}
		}
		return result;
	}

	private static List<String> shuffled(List<String> items, int size) {
		List<String> copy = new ArrayList<>(items);
		Collections.shuffle(copy, ThreadLocalRandom.current());
		return copy.subList(0, Math.min(size, copy.size()));
	}

	/** first: the first records in key order; random: a uniform sample of the matching records (runs differ). */
	@SuppressWarnings("unchecked")
	public static List<Object> sample(Client client, Map<String, Object> args) {
		int size = ((Number) args.get("size")).intValue();
		boolean first = Boolean.TRUE.equals(args.get("first"));
		String key = (String) args.get("key");
		Map<String, Object> search = (Map<String, Object>) args.get("search");
		List<String> keys = search != null ? keys(client, search, first ? size : null) : scan(client, (String) args.get("prefix"));
		List<Map<String, Object>> docs;
		if (first && search == null) {
			docs = new ArrayList<>(documents(client, keys));
			docs.removeIf(document -> document == null);
			docs.sort((left, right) -> compareIds(left.get(key), right.get(key)));
			docs = docs.subList(0, Math.min(size, docs.size()));
		} else {
			docs = documents(client, first ? keys.subList(0, Math.min(size, keys.size())) : shuffled(keys, size));
		}
		List<Object> result = new ArrayList<>();
		for (Map<String, Object> document : docs) {
			if (document != null) {
				result.add(project(document, key, strings(args.get("output")), List.of(), null));
			}
		}
		return result;
	}

	/** Each sampled record with its nearest neighbours among the sample (canonical similarity, computed in the runtime). */
	@SuppressWarnings("unchecked")
	public static Object distanceMatrix(Client client, Map<String, Object> args) {
		Map<String, Object> search = (Map<String, Object>) args.get("search");
		String key = (String) args.get("key");
		String field = (String) args.get("field");
		String metric = (String) args.get("metric");
		List<String> keys = search != null ? keys(client, search, null) : scan(client, (String) args.get("prefix"));
		List<Map<String, Object>> chosen = new ArrayList<>(documents(client, shuffled(keys, ((Number) args.get("size")).intValue())));
		chosen.removeIf(document -> document == null || !(document.get(field) instanceof List<?>));
		List<Object> result = new ArrayList<>();
		for (Map<String, Object> left : chosen) {
			List<Double> u = doubles(left.get(field));
			List<Object[]> scores = new ArrayList<>();
			for (Map<String, Object> right : chosen) {
				if (right == left) {
					continue;
				}
				List<Double> v = doubles(right.get(field));
				double dot = 0;
				double squares = 0;
				double leftNorm = 0;
				double rightNorm = 0;
				for (int i = 0; i < u.size(); i++) {
					dot += u.get(i) * v.get(i);
					squares += (u.get(i) - v.get(i)) * (u.get(i) - v.get(i));
					leftNorm += u.get(i) * u.get(i);
					rightNorm += v.get(i) * v.get(i);
				}
				double norms = Math.sqrt(leftNorm) * Math.sqrt(rightNorm);
				double score = metric.equals("euclidean") ? -Math.sqrt(squares) : metric.equals("dot") ? dot : norms == 0 ? 0.0 : dot / norms;
				scores.add(new Object[] { score, right });
			}
			scores.sort((a, b) -> {
				int byScore = Double.compare((Double) b[0], (Double) a[0]);
				return byScore != 0 ? byScore : compareIds(((Map<String, Object>) a[1]).get(key), ((Map<String, Object>) b[1]).get(key));
			});
			for (Object[] pair : scores.subList(0, Math.min(((Number) args.get("limit")).intValue(), scores.size()))) {
				Map<String, Object> entry = new LinkedHashMap<>();
				entry.put("a", left.get(key));
				entry.put("b", ((Map<String, Object>) pair[1]).get(key));
				entry.put("score", pair[0]);
				result.add(entry);
			}
		}
		return value(result);
	}

	// ---------------------------------------------------------------- operations

	/** FT.INFO as {name, prefix, attributes} with count and indexing state on request. */
	public static Object describe(Client client, Map<String, Object> args) {
		Map<String, Object> info = pairs((List<?>) send(client, List.of("FT.INFO", (String) args.get("index"))));
		Map<String, Object> definition = pairs((List<?>) info.get("index_definition"));
		List<Object> attributes = new ArrayList<>();
		Set<String> known = Set.of("identifier", "attribute", "type", "WEIGHT", "SEPARATOR", "algorithm", "data_type", "dim", "distance_metric", "M",
				"ef_construction");
		for (Object item : (List<?>) info.get("attributes")) {
			List<Object> rest = new ArrayList<>((List<?>) item);
			Map<String, Object> fields = new LinkedHashMap<>();
			while (!rest.isEmpty()) {
				String name = String.valueOf(rest.remove(0));
				if (!rest.isEmpty() && known.contains(name)) {
					fields.put(name.toLowerCase(java.util.Locale.ROOT), rest.remove(0));
				}
			}
			Map<String, Object> attribute = new LinkedHashMap<>();
			attribute.put("name", fields.get("attribute"));
			attribute.put("path", fields.get("identifier"));
			attribute.put("type", fields.get("type"));
			attributes.add(attribute);
		}
		Map<String, Object> result = new LinkedHashMap<>();
		result.put("name", info.get("index_name"));
		List<?> prefixes = (List<?>) definition.get("prefixes");
		result.put("prefix", prefixes == null || prefixes.isEmpty() ? null : prefixes.get(0));
		result.put("attributes", attributes);
		if (Boolean.TRUE.equals(args.get("stats"))) {
			result.put("count", Long.parseLong(String.valueOf(info.get("num_docs"))));
		}
		if (Boolean.TRUE.equals(args.get("progress"))) {
			result.put("indexing", Long.parseLong(String.valueOf(info.get("indexing"))) != 0);
			result.put("percent_indexed", Double.parseDouble(String.valueOf(info.get("percent_indexed"))));
		}
		return value(result);
	}

	/** Polls FT.INFO until the background scan of existing keys has finished, at most timeout seconds. */
	public static Object awaitIndex(Client client, Map<String, Object> args) {
		String index = (String) args.get("index");
		double timeout = args.containsKey("timeout") ? ((Number) args.get("timeout")).doubleValue() : 60;
		long deadline = System.nanoTime() + (long) (timeout * 1e9);
		while (true) {
			Map<String, Object> info = pairs((List<?>) send(client, List.of("FT.INFO", index)));
			if (Long.parseLong(String.valueOf(info.get("indexing"))) == 0) {
				Map<String, Object> result = new LinkedHashMap<>();
				result.put("index", index);
				result.put("state", "ready");
				result.put("percent_indexed", value(Double.parseDouble(String.valueOf(info.get("percent_indexed")))));
				return result;
			}
			if (System.nanoTime() > deadline) {
				throw new IllegalStateException("index " + index + " was still indexing after " + timeout + " seconds");
			}
			try {
				Thread.sleep(200);
			} catch (InterruptedException e) {
				Thread.currentThread().interrupt();
				throw new IllegalStateException("interrupted while waiting for index " + index, e);
			}
		}
	}

	/** collections and databases (from FT._LIST), aliases (FT.ALIASLIST), tag values of a slice attribute (FT.TAGVALS). */
	public static List<String> names(Client client, Map<String, Object> args) {
		String kind = (String) args.get("kind");
		String database = (String) args.get("database");
		String index = (String) args.get("index");
		List<String> found;
		switch (kind) {
		case "collections" -> found = strings(send(client, List.of("FT._LIST"))).stream()
				.filter(name -> database == null ? !name.contains(":") : name.startsWith(database + ":"))
				.map(name -> database == null ? name : name.substring(name.indexOf(':') + 1)).toList();
		case "databases" -> found = new ArrayList<>(new LinkedHashSet<>(strings(send(client, List.of("FT._LIST"))).stream()
				.filter(name -> name.contains(":")).map(name -> name.substring(0, name.indexOf(':'))).toList()));
		case "aliases" -> found = index == null ? List.of() : strings(send(client, List.of("FT.ALIASLIST", index)));
		case "indexes" -> found = index == null ? List.of() : List.of(index);
		default -> found = strings(send(client, List.of("FT.TAGVALS", index, (String) args.get("attribute"))));
		}
		String prefix = (String) args.get("prefix");
		List<String> result = new ArrayList<>(found.stream().filter(name -> prefix == null || name.startsWith(prefix)).sorted().toList());
		return args.get("limit") == null ? result : result.subList(0, Math.min(((Number) args.get("limit")).intValue(), result.size()));
	}

	/** Drops the index without its documents and creates it again; the new index scans the existing keys in the background. */
	public static void recreate(Client client, Map<String, Object> args) {
		String index = (String) args.get("index");
		Object aliases = send(client, List.of("FT.ALIASLIST", index));
		send(client, List.of("FT.DROPINDEX", index));
		send(client, (List<?>) args.get("create"));
		for (Object alias : aliases instanceof List<?> list ? list : List.of()) {
			command(client, Map.<String, Object>of("args", List.of("FT.ALIASADD", String.valueOf(alias), index), "ignore", List.of("alias already exists")));
		}
		// the new index scans the existing keys in the background; the next statement sees every record (Redis server finding 5)
		awaitIndex(client, Map.of("index", index));
	}

	/** Renames or removes fields in every document under the prefix (an alter of the collection), in batches. */
	public static Map<String, Object> rewrite(Client client, Map<String, Object> args) {
		List<String> keys = scan(client, (String) args.get("prefix"));
		Map<String, Object> rename = map(args.get("rename"));
		List<String> removed = strings(args.get("delete"));
		long changed = 0;
		for (int start = 0; start < keys.size(); start += BATCH) {
			Plan plan = new Plan(client);
			List<String> batch = keys.subList(start, Math.min(start + BATCH, keys.size()));
			plan.load(batch);
			for (String name : batch) {
				Map<String, Object> document = plan.docs.get(name);
				if (document == null) {
					continue;
				}
				Map<String, Object> updated = new LinkedHashMap<>();
				document.forEach((field, item) -> {
					if (!removed.contains(field)) {
						updated.put((String) rename.getOrDefault(field, field), item);
					}
				});
				if (!dumps(updated).equals(dumps(document))) {
					plan.put(name, updated);
					changed++;
				}
			}
			plan.commit(false);
		}
		Map<String, Object> result = new LinkedHashMap<>();
		result.put("update_count", changed);
		return result;
	}

	/** EXPIRE on every key under the prefix (a collection ttl set by alter; later writes set it themselves). */
	public static Map<String, Object> expire(Client client, Map<String, Object> args) {
		long count = 0;
		for (String name : scan(client, (String) args.get("prefix"))) {
			count += ((Number) send(client, List.of("EXPIRE", name, plain((Number) args.get("seconds"))))).longValue();
		}
		Map<String, Object> result = new LinkedHashMap<>();
		result.put("expire_count", count);
		return result;
	}

	/** Copies (COPY) or renames (RENAME) every key under the prefix to the target prefix, then creates the target's index. */
	public static Map<String, Object> copyCollection(Client client, Map<String, Object> args) {
		String prefix = (String) args.get("prefix");
		boolean move = Boolean.TRUE.equals(args.get("move"));
		List<String> keys = scan(client, prefix);
		for (String name : keys) {
			send(client, List.of(move ? "RENAME" : "COPY", name, args.get("target") + name.substring(prefix.length())));
		}
		if (args.get("drop") != null) {
			send(client, List.of("FT.DROPINDEX", (String) args.get("drop")));
		}
		List<?> create = (List<?>) args.get("create");
		send(client, create);
		awaitIndex(client, Map.of("index", String.valueOf(create.get(1))));
		Map<String, Object> result = new LinkedHashMap<>();
		result.put(move ? "moved_count" : "copied_count", (long) keys.size());
		return result;
	}
}
