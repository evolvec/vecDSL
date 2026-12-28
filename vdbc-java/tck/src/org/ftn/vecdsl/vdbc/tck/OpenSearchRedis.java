/*
 * The Java adapter of the VDBC TCK: the OpenSearch and Redis parts. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.tck;

import java.lang.reflect.Array;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.ftn.vecdsl.vdbc.spi.StatementPlan;

/**
 * The vendor parts of the Java adapter for the OpenSearch and Redis drivers, kept in one file so that the
 * shared files (Execute.java, Servers.java, adapter.sh) change only by one-line insertions that call it (as
 * MilvusElasticsearch.java does): the application clients of T-CONN-1 to T-CONN-3 (an OpenSearchClient over an
 * ApacheHttpClient5Transport; a Jedis in RESP2; both built by reflection, the adapter compiles against the core only),
 * their probe and close, the old SDKs of T-VER-2, the options of T-REG-2, and T-SPI-1, read from the statement's
 * generated Java method with the rules of the Python adapter's named_calls_spi1 (_os_call, _redis_call).
 */
final class OpenSearchRedis {

	private OpenSearchRedis() {
	}

	static final String OS_USER = "VECDSL_OPENSEARCH_USER";
	static final String OS_PASSWORD = "VECDSL_OPENSEARCH_PASSWORD";
	static final String REDIS_USER = "VECDSL_REDIS_USER";
	static final String REDIS_PASSWORD = "VECDSL_REDIS_PASSWORD";
	static final String OS_CLIENT = "org.opensearch.client.opensearch.OpenSearchClient";
	static final String JEDIS = "redis.clients.jedis.Jedis";

	/**
	 * T-VER-2: the previous minor of each SDK (opensearch-java 3.9.0, the release before the pinned
	 * 3.10.0; jedis 7.5.3, the last of the minor before 8.0), and the file name prefix of the pinned jar.
	 */
	static final Map<String, String> OLD_SDK = Map.of("opensearch", "org.opensearch.client:opensearch-java:3.9.0", "redis",
			"redis.clients:jedis:7.5.3");
	static final Map<String, String> PINNED_JAR = Map.of("opensearch", "opensearch-java-", "redis", "jedis-");

	/** T-REG-2: an option of each driver that names an environment variable (the Python adapter's). */
	static Map<String, Object> naming(String target) {
		return switch (target) {
		case "opensearch" -> Map.of("passwordEnv", OS_PASSWORD);
		case "redis" -> Map.of("passwordEnv", REDIS_PASSWORD);
		default -> null;
		};
	}

	static boolean isServer(String vendor, String part) {
		return vendor.equals("opensearch") ? part.startsWith("http://") || part.startsWith("https://")
				: vendor.equals("redis") && (part.startsWith("redis://") || part.startsWith("rediss://"));
	}

	// ------------------------------------------------------------------------------------------------ app clients

	/** The application's own client of the target, or null for another target. */
	static Object client(String target, String url) throws Exception {
		return switch (target) {
		case "opensearch" -> osClient(url);
		case "redis" -> jedis(url);
		default -> null;
		};
	}

	/**
	 * An OpenSearchClient over an ApacheHttpClient5Transport of the server the URL names, with the credential the
	 * driver reads by default (user VECDSL_OPENSEARCH_USER, else admin, with VECDSL_OPENSEARCH_PASSWORD).
	 */
	static Object osClient(String url) throws Exception {
		URI endpoint = URI.create(url.split(":", 3)[2]);
		Class<?> host = Class.forName("org.apache.hc.core5.http.HttpHost");
		Object hostValue = host.getMethod("create", URI.class).invoke(null, endpoint);
		Object hosts = Array.newInstance(host, 1);
		Array.set(hosts, 0, hostValue);
		Class<?> builderType = Class.forName("org.opensearch.client.transport.httpclient5.ApacheHttpClient5TransportBuilder");
		Object builder = builderType.getMethod("builder", hosts.getClass()).invoke(null, hosts);
		Object mapper = Class.forName("org.opensearch.client.json.jackson.JacksonJsonpMapper").getConstructor().newInstance();
		builder = builderType.getMethod("setMapper", Class.forName("org.opensearch.client.json.JsonpMapper"))
				.invoke(builder, mapper);
		String password = System.getenv(OS_PASSWORD);
		if (password != null) {
			String user = System.getenv(OS_USER) == null || System.getenv(OS_USER).isEmpty() ? "admin" : System.getenv(OS_USER);
			Class<?> header = Class.forName("org.apache.hc.core5.http.Header");
			Object headers = Array.newInstance(header, 1);
			Array.set(headers, 0, Class.forName("org.apache.hc.core5.http.message.BasicHeader")
					.getConstructor(String.class, Object.class).newInstance("Authorization", "Basic " + Base64.getEncoder()
							.encodeToString((user + ":" + password).getBytes(StandardCharsets.UTF_8))));
			builder = builderType.getMethod("setDefaultHeaders", headers.getClass()).invoke(builder, headers);
		}
		Object transport = builderType.getMethod("build").invoke(builder);
		return Class.forName(OS_CLIENT).getConstructor(Class.forName("org.opensearch.client.transport.OpenSearchTransport"))
				.newInstance(transport);
	}

	/** A Jedis in RESP2 of the server the URL names, with VECDSL_REDIS_USER and VECDSL_REDIS_PASSWORD when set. */
	static Object jedis(String url) throws Exception {
		URI endpoint = URI.create(url.split(":", 3)[2]);
		Class<?> configType = Class.forName("redis.clients.jedis.DefaultJedisClientConfig");
		Object builder = configType.getMethod("builder").invoke(null);
		Class<?> protocol = Class.forName("redis.clients.jedis.RedisProtocol");
		builder = builder.getClass().getMethod("protocol", protocol).invoke(builder, protocol.getField("RESP2").get(null));
		String user = System.getenv(REDIS_USER);
		if (user != null && !user.isEmpty()) {
			builder = builder.getClass().getMethod("user", String.class).invoke(builder, user);
		}
		String password = System.getenv(REDIS_PASSWORD);
		if (password != null) {
			builder = builder.getClass().getMethod("password", String.class).invoke(builder, password);
		}
		if ("rediss".equals(endpoint.getScheme())) {
			builder = builder.getClass().getMethod("ssl", boolean.class).invoke(builder, true);
		}
		Object config = builder.getClass().getMethod("build").invoke(builder);
		Class<?> hostAndPort = Class.forName("redis.clients.jedis.HostAndPort");
		Object at = hostAndPort.getConstructor(String.class, int.class).newInstance(endpoint.getHost(),
				endpoint.getPort() < 0 ? 6379 : endpoint.getPort());
		return Class.forName(JEDIS).getConstructor(hostAndPort, Class.forName("redis.clients.jedis.JedisClientConfig"))
				.newInstance(at, config);
	}

	/** True for the clients of this file. */
	static boolean handles(Object client) {
		return client != null && (isA(client, OS_CLIENT) || isA(client, JEDIS));
	}

	private static boolean isA(Object client, String name) {
		for (Class<?> c = client.getClass(); c != null; c = c.getSuperclass()) {
			if (c.getName().equals(name)) {
				return true;
			}
		}
		return false;
	}

	/**
	 * A use of the client within five seconds: OpenSearch answers GET / with 200 through the client's generic client
	 * (so the probe does not depend on decoding the answer); Redis answers PING with PONG.
	 */
	static boolean probe(Object client) {
		CompletableFuture<Object> use = CompletableFuture.supplyAsync(() -> {
			try {
				if (isA(client, JEDIS)) {
					return "PONG".equals(client.getClass().getMethod("ping").invoke(client)) ? Boolean.TRUE : null;
				}
				Object generic = client.getClass().getMethod("generic").invoke(client);
				Class<?> request = Class.forName("org.opensearch.client.opensearch.generic.Request");
				Object get = Class.forName("org.opensearch.client.opensearch.generic.Requests")
						.getMethod("create", String.class, String.class, java.util.Collection.class, Map.class,
								Class.forName("org.opensearch.client.opensearch.generic.Body"))
						.invoke(null, "GET", "/", List.of(), Map.of(), null);
				Object response = generic.getClass().getMethod("execute", request).invoke(generic, get);
				// the methods of the public interface: the transport's Response class is not public
				int status = (int) Class.forName("org.opensearch.client.opensearch.generic.Response").getMethod("getStatus")
						.invoke(response);
				((AutoCloseable) response).close();
				return status == 200 ? Boolean.TRUE : null;
			} catch (Exception e) {
				throw new IllegalStateException(e.getCause() != null ? e.getCause() : e);
			}
		});
		try {
			return use.get(5, TimeUnit.SECONDS) != null;
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			return false;
		} catch (Exception e) {
			return false;
		}
	}

	/** Closes the client: a Jedis itself; an OpenSearchClient's transport (the client is not AutoCloseable). */
	static void close(Object client) throws Exception {
		if (isA(client, JEDIS)) {
			client.getClass().getMethod("close").invoke(client);
			return;
		}
		Object transport = client.getClass().getMethod("_transport").invoke(client);
		((AutoCloseable) transport).close();
	}

	// ------------------------------------------------------------------------------------------------ T-SPI-1

	static final Map<String, Set<String>> OS_SPACE = Map.of("cosine", Set.of("cosinesimil"), "dot", Set.of("innerproduct"),
			"ip", Set.of("innerproduct"), "euclidean", Set.of("l2"), "l2", Set.of("l2"), "manhattan", Set.of("l1"), "hamming",
			Set.of("hamming", "hammingbit"));
	static final Map<String, String> REDIS_METRIC = Map.of("cosine", "COSINE", "dot", "IP", "ip", "IP", "euclidean", "L2",
			"l2", "L2");
	private static final Pattern KNN = Pattern.compile("KNN\\s+\\S+\\s+@([A-Za-z0-9_]+)");

	static String how(String target) {
		return target.equals("opensearch")
				? "index and key of every runtime call, and the created mapping's knn_vector fields, dimensions and space types"
				: "index or key prefix, key field, KNN field and metric of every runtime call, and the vector attributes of "
						+ "the FT.CREATE with their dimensions and distance metrics";
	}

	/** The problems of one statement's generated method body against one of the plan's collections. */
	static List<String> spi1(String target, String label, StatementPlan.CollectionInfo info, String body) {
		List<Map<String, Object>> calls = new ArrayList<>();
		for (Map<String, Object> call : Execute.calls(body)) {
			calls.add(target.equals("opensearch") ? osCall(call) : redisCall(call));
		}
		return named(target, label, info, calls);
	}

	/** _os_call: index, key, field, and the knn_vector fields of a PUT of /<index> with mappings. */
	static Map<String, Object> osCall(Map<String, Object> args) {
		Map<String, Object> seen = new LinkedHashMap<>();
		seen.put("call", args.get("call"));
		seen.put("collection", args.get("index"));
		seen.put("key", args.get("key"));
		seen.put("field", args.get("field"));
		if ("request".equals(args.get("call")) && "PUT".equals(args.get("method")) && args.get("body") instanceof Map<?, ?> body
				&& body.containsKey("mappings")) {
			String path = String.valueOf(args.get("path"));
			seen.put("collection", path.replaceAll("^/+", "").split("/")[0]);
			Object mappings = body.get("mappings");
			Object properties = mappings instanceof Map<?, ?> m ? m.get("properties") : null;
			Map<String, Object[]> vectors = new LinkedHashMap<>();
			if (properties instanceof Map<?, ?> p) {
				for (Map.Entry<?, ?> e : p.entrySet()) {
					if (e.getValue() instanceof Map<?, ?> field && "knn_vector".equals(field.get("type"))) {
						Object space = field.get("method") instanceof Map<?, ?> method && method.get("space_type") != null
								? method.get("space_type") : field.get("space_type");
						vectors.put(String.valueOf(e.getKey()), new Object[] {field.get("dimension"), space});
					}
				}
			}
			seen.put("vectors", vectors);
		}
		return seen;
	}

	/**
	 * _redis_call: the index a command or search names (or the key prefix of a write), the key field, the KNN field of
	 * a query with its metric, and the vector attributes of an FT.CREATE with DIM and DISTANCE_METRIC.
	 */
	static Map<String, Object> redisCall(Map<String, Object> args) {
		List<String> command = new ArrayList<>();
		Object words = args.get("command") != null ? args.get("command") : args.get("args");
		if (words instanceof List<?> list) {
			for (Object word : list) {
				command.add(String.valueOf(word));
			}
		}
		Object index = args.get("index");
		if (index == null && command.size() > 1 && command.get(0).toUpperCase(Locale.ROOT).startsWith("FT.")) {
			index = command.get(1);
		}
		Object prefix = args.get("prefix");
		Map<String, Object> seen = new LinkedHashMap<>();
		seen.put("call", args.get("call"));
		seen.put("collection", index != null ? index : prefix != null ? String.valueOf(prefix).replaceAll(":+$", "") : null);
		seen.put("key", args.get("key"));
		seen.put("field", null);
		seen.put("metric", null);
		Matcher found = KNN.matcher(String.join(" ", command));
		if (found.find()) {
			seen.put("field", found.group(1));
			seen.put("metric", args.get("metric"));
		}
		if (!command.isEmpty() && command.get(0).equals("FT.CREATE") && command.contains("SCHEMA")) {
			Map<String, Object[]> vectors = new LinkedHashMap<>();
			List<String> schema = command.subList(command.indexOf("SCHEMA") + 1, command.size());
			for (int i = 0; i < schema.size(); i++) {
				if (schema.get(i).equals("VECTOR") && i >= 2 && schema.get(i - 2).equals("AS") && i + 2 < schema.size()) {
					int count;
					try {
						count = Integer.parseInt(schema.get(i + 2));
					} catch (NumberFormatException e) {
						continue;
					}
					Map<String, String> pairs = new LinkedHashMap<>();
					for (int j = i + 3; j + 1 < Math.min(schema.size(), i + 3 + count); j += 2) {
						pairs.put(schema.get(j), schema.get(j + 1));
					}
					vectors.put(schema.get(i - 1), new Object[] {pairs.get("DIM"), pairs.get("DISTANCE_METRIC")});
				}
			}
			seen.put("vectors", vectors);
			seen.put("call", "create_collection");
		}
		return seen;
	}

	/** named_calls_spi1 of the Python adapter for OpenSearch and Redis. */
	static List<String> named(String target, String label, StatementPlan.CollectionInfo info, List<Map<String, Object>> calls) {
		List<String> problems = new ArrayList<>();
		Map<String, String> plannedMetric = new LinkedHashMap<>();
		Map<String, Object> plannedDim = new LinkedHashMap<>();
		info.vectorFields().forEach((name, spec) -> {
			plannedMetric.put(name, spec == null || spec.get("metric") == null ? "" : String.valueOf(spec.get("metric"))
					.toLowerCase(Locale.ROOT));
			plannedDim.put(name, spec == null ? null : spec.get("dimension"));
		});
		for (Map<String, Object> call : calls) {
			if (!info.name().equals(call.get("collection"))) {
				continue;
			}
			if (call.get("key") != null && !info.keyField().equals(call.get("key"))) {
				problems.add(label + ": " + call.get("call") + " key " + call.get("key") + " vs plan " + info.keyField());
			}
			if (call.get("field") != null) {
				String field = String.valueOf(call.get("field"));
				if (!info.vectorFields().containsKey(field)) {
					if (!"search".equals(call.get("call"))) {
						problems.add(label + ": searched field " + field + " is not a vector field of the plan");
					}
				} else if (target.equals("redis") && call.get("metric") != null
						&& !String.valueOf(call.get("metric")).toUpperCase(Locale.ROOT)
								.equals(plannedMetric.get(field).toUpperCase(Locale.ROOT))) {
					problems.add(label + ": metric " + call.get("metric") + " of " + field + " vs plan " + plannedMetric.get(field));
				}
			}
			if (call.get("vectors") instanceof Map<?, ?> vectors) {
				for (Map.Entry<?, ?> e : vectors.entrySet()) {
					String field = String.valueOf(e.getKey());
					if (!info.vectorFields().containsKey(field)) {
						problems.add(label + ": created vector field " + field + " is not in the plan");
						continue;
					}
					Object[] created = (Object[]) e.getValue();
					Object planned = plannedDim.get(field);
					if (planned != null && created[0] != null && (int) Double.parseDouble(String.valueOf(created[0]))
							!= (int) Double.parseDouble(String.valueOf(planned))) {
						problems.add(label + ": dimension of " + field + " " + created[0] + " vs plan " + planned);
					}
					String metric = plannedMetric.get(field);
					if (target.equals("opensearch") && OS_SPACE.containsKey(metric)
							&& !OS_SPACE.get(metric).contains(String.valueOf(created[1]))) {
						problems.add(label + ": space type of " + field + " " + created[1] + " vs plan " + metric);
					}
					if (target.equals("redis") && REDIS_METRIC.containsKey(metric)
							&& !String.valueOf(created[1]).toUpperCase(Locale.ROOT).equals(REDIS_METRIC.get(metric))) {
						problems.add(label + ": distance metric of " + field + " " + created[1] + " vs plan " + metric);
					}
				}
			}
			if ("create_collection".equals(call.get("call"))) {
				List<String> missing = new ArrayList<>();
				Map<?, ?> created = call.get("vectors") instanceof Map<?, ?> v ? v : Map.of();
				info.vectorFields().forEach((name, spec) -> {
					boolean sparse = spec != null && String.valueOf(spec.get("type")).toLowerCase(Locale.ROOT).contains("sparse");
					if (!sparse && !created.containsKey(name)) {
						missing.add(name);
					}
				});
				if (!missing.isEmpty()) {
					java.util.Collections.sort(missing);
					problems.add(label + ": dense vector fields " + missing + " of the plan not created");
				}
			}
		}
		return problems;
	}
}
