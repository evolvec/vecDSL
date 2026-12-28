/*
 * The Java adapter of the VDBC TCK: the Chroma and Weaviate parts. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.tck;

import java.net.URI;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.ftn.vecdsl.vdbc.spi.StatementPlan;

/**
 * The vendor parts of the Java adapter for the Chroma and Weaviate drivers, kept in one file so that the
 * shared files (Execute.java, Servers.java, adapter.sh) change only by one-line insertions that call it, as the other vendor files
 * MilvusElasticsearch.java: the application clients of T-CONN-1 and T-CONN-2 (Chroma: the ChromaRuntime.Client of a
 * generated program, here the driver's copy; Weaviate: a WeaviateClient of connectToCustom; both by reflection, the
 * adapter compiles against the core only), their probe and close, the old libraries of T-VER-2, the options of
 * T-REG-2, Weaviate's gRPC port from VECDSL_WEAVIATE_GRPC_PORT, T-SPI-1 read from the statement's generated Java method
 * with the rules of the Python adapter's chroma_spi1 and weaviate_spi1, the runtime class of T-SPI-2 for
 * Weaviate (its runtime client is the SDK's client), and the Weaviate backup limit of the results cases (the
 * Python adapter's server_limit).
 */
final class ChromaWeaviate {

	private ChromaWeaviate() {
	}

	static final String CHROMA_TOKEN = "VECDSL_CHROMA_TOKEN";
	static final String WEAVIATE_KEY = "VECDSL_WEAVIATE_API_KEY";
	static final String WEAVIATE_GRPC_PORT = "VECDSL_WEAVIATE_GRPC_PORT";
	static final String CHROMA_RUNTIME = "org.ftn.vecdsl.vdbc.driver.chroma.runtime.ChromaRuntime";
	static final String CHROMA_DRIVER = "org.ftn.vecdsl.vdbc.driver.chroma.ChromaDriver";
	static final String WEAVIATE_CLIENT = "io.weaviate.client6.v1.api.WeaviateClient";
	static final String WEAVIATE_DRIVER = "org.ftn.vecdsl.vdbc.driver.weaviate.WeaviateDriver";

	/**
	 * T-VER-2: a version outside each driver's range. Chroma: Gson's previous minor (2.12.1, the last
	 * 2.12), the library the driver pins because generated Java code has no Chroma SDK; Weaviate: client6's previous minor
	 * (6.2.1, the last 6.2). And the file name prefix of the pinned jar the child JVM leaves out.
	 */
	static final Map<String, String> OLD_SDK = Map.of("chroma", "com.google.code.gson:gson:2.12.1", "weaviate",
			"io.weaviate:client6:6.2.1");
	static final Map<String, String> PINNED_JAR = Map.of("chroma", "gson-", "weaviate", "client6-");

	static boolean handles(String target) {
		return target.equals("chroma") || target.equals("weaviate");
	}

	/** T-REG-2: an option of each driver that names an environment variable (the Python adapter's). */
	static Map<String, Object> naming(String target) {
		return switch (target) {
		case "chroma" -> Map.of("tokenEnv", CHROMA_TOKEN);
		case "weaviate" -> Map.of("apiKeyEnv", WEAVIATE_KEY, "grpcPort", grpcPort());
		default -> null;
		};
	}

	static boolean isServer(String vendor, String part) {
		return handles(vendor) && (part.startsWith("http://") || part.startsWith("https://"));
	}

	/** The gRPC port of the Weaviate server of the run (VECDSL_WEAVIATE_GRPC_PORT, default 50051). */
	static int grpcPort() {
		String port = System.getenv(WEAVIATE_GRPC_PORT);
		return port == null || port.isBlank() ? 50051 : Integer.parseInt(port.strip());
	}

	/** Connection options for a server URL: Weaviate's gRPC port when VECDSL_WEAVIATE_GRPC_PORT is set; else null. */
	static Map<String, Object> options(String url) {
		if (Execute.vendorOf(url).equals("weaviate")) {
			String port = System.getenv(WEAVIATE_GRPC_PORT);
			return port == null || port.isBlank() ? Map.of() : Map.of("grpcPort", grpcPort());
		}
		return null;
	}

	// ------------------------------------------------------------------------------------------------ app clients

	/** The application's own client of the target, or null for another target. */
	static Object client(String target, String url) throws Exception {
		return switch (target) {
		case "chroma" -> chromaClient(url);
		case "weaviate" -> weaviateClient(url);
		default -> null;
		};
	}

	/** A generated runtime's Client of the server the URL names (the driver's copy: the adapter has no program's). */
	static Object chromaClient(String url) throws Exception {
		Map<String, Object> args = new LinkedHashMap<>();
		args.put("uri", url.split(":", 3)[2]);
		return Class.forName(CHROMA_RUNTIME).getMethod("connect", Map.class).invoke(null, args);
	}

	/** A WeaviateClient of the server the URL names: connectToCustom, gRPC on the run's port, the default key. */
	@SuppressWarnings({"unchecked", "rawtypes"})
	static Object weaviateClient(String url) throws Exception {
		URI endpoint = URI.create(url.split(":", 3)[2]);
		boolean secure = "https".equals(endpoint.getScheme());
		int port = endpoint.getPort() > 0 ? endpoint.getPort() : secure ? 443 : 80;
		String key = System.getenv(WEAVIATE_KEY);
		Class<?> client = Class.forName(WEAVIATE_CLIENT);
		Class<?> custom = Class.forName("io.weaviate.client6.v1.api.Config$Custom");
		Class<?> builder = Class.forName("io.weaviate.client6.v1.api.Config$Builder");
		Function<Object, Object> configure = c -> {
			try {
				custom.getMethod("scheme", String.class).invoke(c, secure ? "https" : "http");
				custom.getMethod("httpHost", String.class).invoke(c, endpoint.getHost());
				custom.getMethod("httpPort", int.class).invoke(c, port);
				custom.getMethod("grpcHost", String.class).invoke(c, endpoint.getHost());
				custom.getMethod("grpcPort", int.class).invoke(c, grpcPort());
				if (key != null && !key.isEmpty()) {
					Object auth = Class.forName("io.weaviate.client6.v1.api.Authentication").getMethod("apiKey", String.class)
							.invoke(null, key);
					builder.getMethod("authentication", Class.forName("io.weaviate.client6.v1.api.Authentication")).invoke(c, auth);
				}
				return c;
			} catch (ReflectiveOperationException e) {
				throw new IllegalStateException(e);
			}
		};
		return client.getMethod("connectToCustom", Function.class).invoke(null, (Function) configure);
	}

	/** True for the clients of this file. */
	static boolean handlesClient(Object client) {
		return isChroma(client) || isWeaviate(client);
	}

	static boolean isChroma(Object client) {
		return client != null && client.getClass().getSimpleName().equals("Client")
				&& client.getClass().getEnclosingClass() != null
				&& client.getClass().getEnclosingClass().getSimpleName().equals("ChromaRuntime");
	}

	/** True for a WeaviateClient (the application's, or the driver's subclass). */
	static boolean isWeaviate(Object client) {
		for (Class<?> c = client == null ? null : client.getClass(); c != null; c = c.getSuperclass()) {
			if (c.getName().equals(WEAVIATE_CLIENT)) {
				return true;
			}
		}
		return false;
	}

	/**
	 * A use of the client within five seconds. Chroma: not marked closed by the driver (the runtime's Client has no state
	 * of its own) and the server answers the heartbeat at the client's base URL. Weaviate: a gRPC request (the size
	 * of a class that does not exist, answered with "could not find class"); a closed client still answers over REST,
	 * so REST would not show it closed.
	 */
	static boolean probe(Object client) {
		CompletableFuture<Boolean> use = CompletableFuture.supplyAsync(() -> {
			try {
				if (isChroma(client)) {
					if ((Boolean) Class.forName(CHROMA_DRIVER).getMethod("isClosed", Object.class).invoke(null, client)) {
						return false;
					}
					java.lang.reflect.Field base = client.getClass().getDeclaredField("base");
					base.setAccessible(true);
					java.net.http.HttpResponse<String> r = java.net.http.HttpClient.newHttpClient().send(
							java.net.http.HttpRequest.newBuilder(URI.create(base.get(client) + "/api/v2/heartbeat")).build(),
							java.net.http.HttpResponse.BodyHandlers.ofString());
					return r.statusCode() == 200;
				}
				return (Boolean) Class.forName(WEAVIATE_DRIVER).getMethod("grpcAnswers", Class.forName(WEAVIATE_CLIENT))
						.invoke(null, client);
			} catch (Exception e) {
				return false;
			}
		});
		try {
			return use.get(5, TimeUnit.SECONDS);
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			return false;
		} catch (Exception e) {
			return false;
		}
	}

	/** Closes the client as an application would (the runtime's Client.close() is empty; WeaviateClient.close()). */
	static void close(Object client) throws Exception {
		client.getClass().getMethod("close").invoke(client);
	}

	static String conn2Kind(String target) {
		return target.equals("chroma") ? "Chroma runtime clients" : "Weaviate clients";
	}

	// ------------------------------------------------------------------------------------------------ T-SPI-1

	static final Map<String, String> CHROMA_SPACE = Map.of("cosine", "cosine", "dot", "ip", "ip", "ip", "euclidean", "l2",
			"l2", "l2");
	static final Map<String, String> WEAVIATE_DISTANCE = Map.of("cosine", "cosine", "dot", "dot", "ip", "dot", "euclidean",
			"l2-squared", "l2", "l2-squared", "manhattan", "manhattan", "hamming", "hamming");

	static String how(String target) {
		return target.equals("chroma")
				? "name, key, embedding field, metric and dimension of every `collection` argument and the metric of a "
						+ "created collection"
				: "name (with Weaviate's capital), key, named vectors, searched metric, and the vectors and distances of a "
						+ "created collection";
	}

	/** The problems of one statement's generated method body against one of the plan's collections. */
	static List<String> spi1(String target, String label, StatementPlan.CollectionInfo info, String body) {
		List<Map<String, Object>> calls = Execute.calls(body);
		return target.equals("chroma") ? chromaSpi1(label, info, calls) : weaviateSpi1(label, info, calls);
	}

	static String lower(Object value) {
		return value == null ? "" : String.valueOf(value).toLowerCase(Locale.ROOT);
	}

	/** The rules of the Python adapter's chroma_spi1. */
	@SuppressWarnings("unchecked")
	static List<String> chromaSpi1(String label, StatementPlan.CollectionInfo info, List<Map<String, Object>> calls) {
		List<String> problems = new ArrayList<>();
		Map<String, Map<String, Object>> dense = info.vectorFields();
		for (Map<String, Object> call : calls) {
			if (call.get("collection") instanceof Map<?, ?> m && info.name().equals(m.get("name"))) {
				Map<String, Object> collection = (Map<String, Object>) m;
				if (!info.keyField().equals(collection.get("key"))) {
					problems.add(label + ": key " + collection.get("key") + " vs plan " + info.keyField());
				}
				Object vector = collection.get("vector");
				if (vector != null && !dense.containsKey(String.valueOf(vector))) {
					problems.add(label + ": embedding field " + vector + " vs plan " + dense.keySet());
				}
				Map<String, Object> field = vector == null ? Map.of() : dense.getOrDefault(String.valueOf(vector), Map.of());
				if (collection.get("metric") != null && !lower(collection.get("metric")).equals(lower(field.get("metric")))) {
					problems.add(label + ": metric " + collection.get("metric") + " of " + vector + " vs plan " + field.get("metric"));
				}
				if (collection.get("dim") != null && !String.valueOf(collection.get("dim")).equals(String.valueOf(field.get("dimension")))) {
					problems.add(label + ": dimension " + collection.get("dim") + " of " + vector + " vs plan " + field.get("dimension"));
				}
			}
			if ("createCollection".equals(call.get("call")) && info.name().equals(call.get("name")) && dense.size() == 1) {
				String planned = lower(dense.values().iterator().next().get("metric"));
				String wanted = CHROMA_SPACE.getOrDefault(planned, planned);
				String created = lower(call.get("metric"));
				if (call.get("metric") != null && !created.equals(planned) && !created.equals(wanted)) {
					problems.add(label + ": created metric " + call.get("metric") + " vs plan " + planned);
				}
			}
		}
		return problems;
	}

	/** The rules of the Python adapter's weaviate_spi1 (the collection's name is the plan's with a capital first letter). */
	@SuppressWarnings("unchecked")
	static List<String> weaviateSpi1(String label, StatementPlan.CollectionInfo info, List<Map<String, Object>> calls) {
		List<String> problems = new ArrayList<>();
		String name = info.name().substring(0, 1).toUpperCase(Locale.ROOT) + info.name().substring(1);
		for (Map<String, Object> call : calls) {
			if (call.get("collection") instanceof Map<?, ?> m && name.equals(m.get("name"))) {
				Map<String, Object> collection = (Map<String, Object>) m;
				if (!info.keyField().equals(collection.get("key"))) {
					problems.add(label + ": key " + collection.get("key") + " vs plan " + info.keyField());
				}
				if (collection.get("vectors") instanceof List<?> vectors) {
					for (Object v : vectors) {
						if (!info.vectorFields().containsKey(String.valueOf(v))) {
							problems.add(label + ": vectors " + vectors + " vs plan " + info.vectorFields().keySet());
							break;
						}
					}
				}
				Object searched = call.get("field");
				Object metric = call.get("metric");
				if (searched != null && metric != null) {
					Map<String, Object> field = info.vectorFields().getOrDefault(String.valueOf(searched), Map.of());
					String planned = lower(field.get("metric"));
					if (!WEAVIATE_DISTANCE.getOrDefault(planned, planned).equals(lower(metric))) {
						problems.add(label + ": metric " + metric + " of " + searched + " vs plan " + planned);
					}
				}
			}
			if ("createCollection".equals(call.get("call")) && name.equals(call.get("name"))
					&& call.get("vectors") instanceof List<?> created) {
				for (Object item : created) {
					Map<String, Object> vector = item instanceof Map<?, ?> v ? (Map<String, Object>) v : Map.of();
					Map<String, Object> field = info.vectorFields().get(String.valueOf(vector.get("name")));
					if (field == null) {
						problems.add(label + ": created vector " + vector.get("name") + " not in the plan");
						continue;
					}
					String planned = lower(field.get("metric"));
					if (!WEAVIATE_DISTANCE.getOrDefault(planned, planned).equals(lower(vector.get("distance")))) {
						problems.add(label + ": distance of " + vector.get("name") + " " + vector.get("distance") + " vs plan " + planned);
					}
				}
			}
		}
		return problems;
	}

	// ------------------------------------------------------------------------------------------------ T-SPI-2

	/** The driver's runtime class for a refusal when the runtime client is the SDK's WeaviateClient; else null. */
	static Class<?> runtimeFor(Object runtimeClient, String message) throws ClassNotFoundException {
		return isWeaviate(runtimeClient) ? Class.forName(Execute.runtimeOf(message)) : null;
	}

	// ------------------------------------------------------------------------------------------------ results cases

	/**
	 * Weaviate's message as client6 and the runtime keep it: the REST body JSON-escaped ({@code backup \"nightly\" already
	 * exists}) or unescaped ({@code backup "nightly" already exists}).
	 */
	private static final Pattern BACKUP_EXISTS = Pattern.compile("backup \\\\?\"([^\"\\\\]+)\\\\?\" already exists");

	/**
	 * The skip reason of a results case on a Weaviate server whose execution stopped because a backup the program
	 * creates is on the server already (the Python adapter's server_limit): Weaviate has no API that deletes a
	 * backup, so the reset cannot remove one an earlier run made, and the file can run once per server volume. Null for
	 * anything else.
	 */
	@SuppressWarnings("unchecked")
	static String serverLimit(Map<String, Object> observed, String url) {
		if (!Execute.vendorOf(url).equals("weaviate") || !Servers.isServer(url)) {
			return null;
		}
		for (Object s : (List<Object>) observed.getOrDefault("steps", List.of())) {
			Map<String, Object> step = (Map<String, Object>) s;
			if (!"execute".equals(step.get("op")) || !(step.get("raised") instanceof Map<?, ?> r)) {
				continue;
			}
			Map<String, Object> raised = (Map<String, Object>) r;
			if (!"VE002".equals(String.valueOf(raised.get("code")))) {
				continue;
			}
			Object vendor = raised.get("vendor");
			String message = vendor instanceof Map<?, ?> v && v.get("message") != null ? String.valueOf(v.get("message"))
					: String.valueOf(raised.get("message"));
			Matcher m = BACKUP_EXISTS.matcher(message);
			if (!m.find()) {
				return null;
			}
			return "statement " + raised.get("failedIndex") + " (" + raised.get("failedLabel") + ") creates backup \""
					+ m.group(1) + "\", which an earlier run left on the Weaviate server (" + url + "): Weaviate has no API "
					+ "that deletes a backup, so the case runs once per server volume (docker compose down -v, then up)";
		}
		return null;
	}
}
