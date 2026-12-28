/*
 * The Java adapter of the VDBC TCK: the Milvus and Elasticsearch parts. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.tck;

import java.lang.reflect.Array;
import java.lang.reflect.Method;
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
 * The vendor parts of the Java adapter for the Milvus and Elasticsearch drivers, kept in one file so that
 * the shared files (Execute.java, Servers.java, adapter.sh) change only by one-line insertions that call it:
 * the application clients of T-CONN-1 and T-CONN-2 (a MilvusClientV2 over gRPC; an ElasticsearchClient over a
 * Rest5Client transport; both built by reflection, the adapter compiles against the core only), their probe and
 * close, the old SDKs of T-VER-2, the options of T-REG-2, and T-SPI-1, read from the statement's generated Java method
 * with the rules of the Python adapter's named_calls_spi1 (_milvus_call, _es_call).
 */
final class MilvusElasticsearch {

	private MilvusElasticsearch() {
	}

	static final String MILVUS_TOKEN = "VECDSL_MILVUS_TOKEN";
	static final String ES_PASSWORD = "VECDSL_ELASTICSEARCH_PASSWORD";
	static final String ES_API_KEY = "VECDSL_ELASTICSEARCH_API_KEY";
	static final String MILVUS_CLIENT = "io.milvus.v2.client.MilvusClientV2";
	static final String ES_CLIENT = "co.elastic.clients.elasticsearch.ElasticsearchClient";

	/** T-VER-2: the previous minor of each SDK, and the file name prefix of the pinned jar. */
	static final Map<String, String> OLD_SDK = Map.of("milvus", "io.milvus:milvus-sdk-java:2.6.0", "elasticsearch",
			"co.elastic.clients:elasticsearch-java:9.4.0");
	static final Map<String, String> PINNED_JAR = Map.of("milvus", "milvus-sdk-java-", "elasticsearch",
			"elasticsearch-java-");

	/** T-REG-2: an option of each driver that names an environment variable. */
	static Map<String, Object> naming(String target) {
		return switch (target) {
		case "milvus" -> Map.of("tokenEnv", MILVUS_TOKEN);
		case "elasticsearch" -> Map.of("passwordEnv", ES_PASSWORD, "apiKeyEnv", ES_API_KEY);
		default -> null;
		};
	}

	static boolean isServer(String vendor, String part) {
		return (vendor.equals("milvus") || vendor.equals("elasticsearch"))
				&& (part.startsWith("http://") || part.startsWith("https://"));
	}

	// ------------------------------------------------------------------------------------------------ app clients

	/** The application's own client of the target, or null for another target. */
	static Object client(String target, String url) throws Exception {
		return switch (target) {
		case "milvus" -> milvusClient(url);
		case "elasticsearch" -> esClient(url);
		default -> null;
		};
	}

	/** A MilvusClientV2 of the server the URL names, with the token of VECDSL_MILVUS_TOKEN when it is set. */
	static Object milvusClient(String url) throws Exception {
		String part = url.split(":", 3)[2];
		Class<?> configType = Class.forName("io.milvus.v2.client.ConnectConfig");
		Object builder = configType.getMethod("builder").invoke(null);
		builder = builder.getClass().getMethod("uri", String.class).invoke(builder, part);
		String token = System.getenv(MILVUS_TOKEN);
		if (token != null && !token.isEmpty()) {
			builder = builder.getClass().getMethod("token", String.class).invoke(builder, token);
		}
		Object config = builder.getClass().getMethod("build").invoke(builder);
		return Class.forName(MILVUS_CLIENT).getConstructor(configType).newInstance(config);
	}

	/**
	 * An ElasticsearchClient over a Rest5ClientTransport of the server the URL names, with the credential the driver
	 * reads by default (the API key, else user elastic with VECDSL_ELASTICSEARCH_PASSWORD).
	 */
	static Object esClient(String url) throws Exception {
		URI endpoint = URI.create(url.split(":", 3)[2]);
		Class<?> rest5 = Class.forName("co.elastic.clients.transport.rest5_client.low_level.Rest5Client");
		Object builder = rest5.getMethod("builder", URI[].class).invoke(null, (Object) new URI[] {endpoint});
		String authorization = null;
		String key = System.getenv(ES_API_KEY);
		String password = System.getenv(ES_PASSWORD);
		if (key != null && !key.isEmpty()) {
			authorization = "ApiKey " + key;
		} else if (password != null) {
			authorization = "Basic " + Base64.getEncoder().encodeToString(("elastic:" + password).getBytes(StandardCharsets.UTF_8));
		}
		if (authorization != null) {
			Class<?> header = Class.forName("org.apache.hc.core5.http.Header");
			Object headers = Array.newInstance(header, 1);
			Array.set(headers, 0, Class.forName("org.apache.hc.core5.http.message.BasicHeader")
					.getConstructor(String.class, Object.class).newInstance("Authorization", authorization));
			builder = builder.getClass().getMethod("setDefaultHeaders", headers.getClass()).invoke(builder, headers);
		}
		Object rest = builder.getClass().getMethod("build").invoke(builder);
		Class<?> mapper = Class.forName("co.elastic.clients.json.JsonpMapper");
		Object jackson = Class.forName("co.elastic.clients.json.jackson.Jackson3JsonpMapper").getConstructor().newInstance();
		Object transport = Class.forName("co.elastic.clients.transport.rest5_client.Rest5ClientTransport")
				.getConstructor(rest5, mapper).newInstance(rest, jackson);
		return Class.forName(ES_CLIENT).getConstructor(Class.forName("co.elastic.clients.transport.ElasticsearchTransport"))
				.newInstance(transport);
	}

	/** True for the clients of this file. */
	static boolean handles(Object client) {
		return client != null && (isA(client, MILVUS_CLIENT) || isA(client, ES_CLIENT));
	}

	/** True for a MilvusClientV2 (the application's, or the driver's subclass). */
	static boolean isMilvus(Object client) {
		return client != null && isA(client, MILVUS_CLIENT);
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
	 * A use of the client within five seconds: Milvus lists its collections; Elasticsearch answers GET / with 200
	 * through the client's own Rest5Client (the low-level call, so the probe does not depend on decoding the answer).
	 */
	static boolean probe(Object client) {
		CompletableFuture<Object> use = CompletableFuture.supplyAsync(() -> {
			try {
				if (isA(client, MILVUS_CLIENT)) {
					return client.getClass().getMethod("listCollections").invoke(client);
				}
				Object transport = client.getClass().getMethod("_transport").invoke(client);
				Object rest = transport.getClass().getMethod("restClient").invoke(transport);
				Class<?> request = Class.forName("co.elastic.clients.transport.rest5_client.low_level.Request");
				Object get = request.getConstructor(String.class, String.class).newInstance("GET", "/");
				Object response = rest.getClass().getMethod("performRequest", request).invoke(rest, get);
				int status = (int) response.getClass().getMethod("getStatusCode").invoke(response);
				return status == 200 ? Boolean.TRUE : null;
			} catch (ReflectiveOperationException e) {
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

	/** Closes the client (MilvusClientV2 is not AutoCloseable). */
	static void close(Object client) throws Exception {
		client.getClass().getMethod("close").invoke(client);
	}

	// ------------------------------------------------------------------------------------------------ T-SPI-1

	static final Map<String, String> MILVUS_METRIC = Map.of("cosine", "COSINE", "dot", "IP", "ip", "IP", "euclidean", "L2",
			"l2", "L2", "hamming", "HAMMING", "jaccard", "JACCARD", "bm25", "BM25");
	static final Map<String, Set<String>> ES_SIMILARITY = Map.of("cosine", Set.of("cosine"), "dot",
			Set.of("dot_product", "max_inner_product"), "ip", Set.of("dot_product", "max_inner_product"), "euclidean",
			Set.of("l2_norm"), "l2", Set.of("l2_norm"), "manhattan", Set.of("l1_norm"), "hamming", Set.of("hamming"));
	private static final Pattern STRING = Pattern.compile("\"((?:[^\"\\\\]|\\\\.)*)\"");

	static String how(String target) {
		return target.equals("milvus")
				? "name, key, searched field and metric of every runtime and client call, and the created schema's vector "
						+ "fields, dimensions and metrics"
				: "index and key of every runtime call, and the created mapping's dense vector fields, dimensions and "
						+ "similarities";
	}

	/** The problems of one statement's generated method body against one of the plan's collections. */
	static List<String> spi1(String target, String label, StatementPlan.CollectionInfo info, String body) {
		List<Map<String, Object>> calls = new ArrayList<>();
		for (Map<String, Object> call : Execute.calls(body)) {
			calls.add(target.equals("milvus") ? milvusCall(call) : esCall(call));
		}
		if (target.equals("milvus")) {
			calls.addAll(milvusClientCalls(body));
		}
		return named(target, label, info, calls);
	}

	/** _milvus_call of a runtime helper: collection_name, primary_key, field, metric. */
	static Map<String, Object> milvusCall(Map<String, Object> args) {
		Map<String, Object> seen = new LinkedHashMap<>();
		seen.put("call", args.get("call"));
		seen.put("collection", args.get("collection_name"));
		seen.put("key", args.get("primary_key"));
		seen.put("field", args.get("field"));
		seen.put("metric", args.get("metric"));
		return seen;
	}

	/** _es_call of a runtime function: index, key, field, and the dense vectors of a PUT of /<index> with mappings. */
	@SuppressWarnings("unchecked")
	static Map<String, Object> esCall(Map<String, Object> args) {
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
					if (e.getValue() instanceof Map<?, ?> field && "dense_vector".equals(field.get("type"))) {
						vectors.put(String.valueOf(e.getKey()), new Object[] {field.get("dims"), field.get("similarity")});
					}
				}
			}
			seen.put("vectors", vectors);
		}
		return seen;
	}

	/**
	 * _milvus_call of the client's own calls the generated code makes (search, hybridSearch, createCollection): the
	 * collection name of the request builder, the searched field and metric, the legs of a hybrid search, and the
	 * created schema's key, vector fields with their dimension, and the index metrics.
	 */
	static List<Map<String, Object>> milvusClientCalls(String body) {
		List<Map<String, Object>> out = new ArrayList<>();
		for (String name : List.of("search", "hybridSearch", "createCollection")) {
			int from = 0;
			String opening = "client." + name + "(";
			while ((from = body.indexOf(opening, from)) >= 0) {
				int start = from + opening.length();
				String call = balanced(body, start);
				from = start;
				Map<String, Object> seen = new LinkedHashMap<>();
				seen.put("call", name);
				seen.put("collection", first(call, "collectionName"));
				seen.put("key", null);
				if (name.equals("search")) {
					seen.put("field", first(call, "annsField"));
					seen.put("metric", metric(call));
				} else if (name.equals("hybridSearch")) {
					List<Object[]> legs = new ArrayList<>();
					for (String leg : segments(call, "AnnSearchReq.builder()")) {
						legs.add(new Object[] {first(leg, "vectorFieldName"), metric(leg)});
					}
					seen.put("legs", legs);
				} else {
					Map<String, Object> vectors = new LinkedHashMap<>();
					for (String field : segments(call, "AddFieldReq.builder()")) {
						String fieldName = first(field, "fieldName");
						String type = first(field, "dataType", "DataType\\.(\\w+)");
						if (field.contains(".isPrimaryKey(true)")) {
							seen.put("key", fieldName);
						}
						if (type != null && type.toUpperCase(Locale.ROOT).contains("VECTOR")) {
							vectors.put(fieldName, first(field, "dimension", "(\\d+)"));
						}
					}
					seen.put("vectors", vectors);
					Map<String, Object> metrics = new LinkedHashMap<>();
					for (String index : segments(call, "IndexParam.builder()")) {
						metrics.put(first(index, "fieldName"), metric(index));
					}
					seen.put("metrics", metrics);
				}
				out.add(seen);
			}
		}
		return out;
	}

	/** The text from start to the parenthesis that closes the one before start (quotes respected). */
	static String balanced(String text, int start) {
		int depth = 0;
		boolean quoted = false;
		for (int i = start; i < text.length(); i++) {
			char c = text.charAt(i);
			if (quoted) {
				if (c == '\\') {
					i++;
				} else if (c == '"') {
					quoted = false;
				}
			} else if (c == '"') {
				quoted = true;
			} else if (c == '(') {
				depth++;
			} else if (c == ')') {
				if (depth == 0) {
					return text.substring(start, i);
				}
				depth--;
			}
		}
		return text.substring(start);
	}

	/** The parts of a call that start at each marker and end at the matching build(). */
	static List<String> segments(String call, String marker) {
		List<String> out = new ArrayList<>();
		int from = 0;
		while ((from = call.indexOf(marker, from)) >= 0) {
			int end = call.indexOf(".build()", from + marker.length());
			// a nested builder (analyzer params, a function) ends before ours: take up to the next marker or the end
			int next = call.indexOf(marker, from + marker.length());
			int stop = next < 0 ? call.length() : next;
			out.add(call.substring(from, end < 0 || end > stop ? stop : end));
			from += marker.length();
		}
		return out;
	}

	/** The first argument of {@code .name("...")} in the text, or null. */
	static String first(String text, String name) {
		Matcher m = Pattern.compile("\\." + name + "\\(\\s*" + STRING.pattern() + "\\s*\\)").matcher(text);
		return m.find() ? m.group(1) : null;
	}

	/** The first argument of {@code .name(...)} matched by group 1 of the pattern, or null. */
	static String first(String text, String name, String argument) {
		Matcher m = Pattern.compile("\\." + name + "\\(\\s*" + argument + "\\s*\\)").matcher(text);
		return m.find() ? m.group(1) : null;
	}

	static String metric(String text) {
		return first(text, "metricType", "IndexParam\\.MetricType\\.(\\w+)");
	}

	/** named_calls_spi1 of the Python adapter for Milvus and Elasticsearch. */
	@SuppressWarnings("unchecked")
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
			List<Object[]> legs = new ArrayList<>();
			if (call.get("legs") instanceof List<?> l) {
				legs.addAll((List<Object[]>) l);
			} else if (call.get("field") != null) {
				legs.add(new Object[] {call.get("field"), call.get("metric")});
			}
			for (Object[] leg : legs) {
				String field = String.valueOf(leg[0]);
				if (!info.vectorFields().containsKey(field)) {
					if (target.equals("milvus") || !"search".equals(call.get("call"))) {
						problems.add(label + ": searched field " + field + " is not a vector field of the plan");
					}
					continue;
				}
				String wanted = target.equals("milvus") ? MILVUS_METRIC.get(plannedMetric.get(field)) : null;
				if (wanted != null && leg[1] != null && !String.valueOf(leg[1]).toUpperCase(Locale.ROOT).equals(wanted)) {
					problems.add(label + ": metric " + leg[1] + " of " + field + " vs plan " + plannedMetric.get(field));
				}
			}
			if (call.get("vectors") instanceof Map<?, ?> vectors) {
				for (Map.Entry<?, ?> e : vectors.entrySet()) {
					String field = String.valueOf(e.getKey());
					if (!info.vectorFields().containsKey(field)) {
						problems.add(label + ": created vector field " + field + " is not in the plan");
						continue;
					}
					Object dims = target.equals("milvus") ? e.getValue() : ((Object[]) e.getValue())[0];
					Object planned = plannedDim.get(field);
					if (planned != null && dims != null && (int) Double.parseDouble(String.valueOf(dims))
							!= (int) Double.parseDouble(String.valueOf(planned))) {
						problems.add(label + ": dimension of " + field + " " + dims + " vs plan " + planned);
					}
					if (target.equals("elasticsearch") && ES_SIMILARITY.containsKey(plannedMetric.get(field))
							&& !ES_SIMILARITY.get(plannedMetric.get(field)).contains(String.valueOf(((Object[]) e.getValue())[1]))) {
						problems.add(label + ": similarity of " + field + " " + ((Object[]) e.getValue())[1] + " vs plan "
								+ plannedMetric.get(field));
					}
				}
			}
			if (call.get("metrics") instanceof Map<?, ?> metrics) {
				for (Map.Entry<?, ?> e : metrics.entrySet()) {
					String wanted = MILVUS_METRIC.get(plannedMetric.getOrDefault(String.valueOf(e.getKey()), ""));
					if (wanted != null && e.getValue() != null && !String.valueOf(e.getValue()).toUpperCase(Locale.ROOT)
							.equals(wanted)) {
						problems.add(label + ": index metric " + e.getValue() + " of " + e.getKey() + " vs plan "
								+ plannedMetric.get(String.valueOf(e.getKey())));
					}
				}
			}
			if ("createCollection".equals(call.get("call"))) {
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
