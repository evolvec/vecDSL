/*
 * The Java adapter of the VDBC TCK: the MongoDB and Vespa parts. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.tck;

import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;

/**
 * The vendor parts of the Java adapter for the MongoDB and Vespa drivers, kept in one file so that the
 * shared files (Execute.java, Servers.java, adapter.sh) change only by one-line insertions that call it, as
 * MilvusElasticsearch.java does: the application clients of T-CONN-1 to T-CONN-3 (a MongoClient with the credential the
 * driver reads by default; the Vespa runtime's own Client, the object a Vespa connection wraps; both built by
 * reflection, the adapter compiles against the core only), their probe, the old SDK of T-VER-2 and the SDK-less T-VER-2
 * and T-VER-3 of Vespa, the options of T-REG-2, Vespa's config server from VECDSL_VESPA_CONFIG_URL, and
 * T-SPI-1 read from the statement's generated Java method with the rules of the Python adapter's _mongo_call,
 * _vespa_call and named_calls_spi1.
 */
final class MongodbVespa {

	private MongodbVespa() {
	}

	static final String MONGODB_USER = "VECDSL_MONGODB_USER";
	static final String MONGODB_PASSWORD = "VECDSL_MONGODB_PASSWORD";
	static final String VESPA_TOKEN = "VECDSL_VESPA_TOKEN";
	static final String VESPA_CONFIG_URL = "VECDSL_VESPA_CONFIG_URL";
	static final String MONGO_CLIENT = "com.mongodb.client.MongoClient";
	static final String VESPA_CLIENT = "org.ftn.vecdsl.vdbc.driver.vespa.runtime.VespaRuntime$Client";

	/** T-VER-2: the previous minor of mongodb-driver-sync, and the file name prefix of the pinned jar. */
	static final Map<String, String> OLD_SDK = Map.of("mongodb", "org.mongodb:mongodb-driver-sync:5.13.0");
	static final Map<String, String> PINNED_JAR = Map.of("mongodb", "mongodb-driver-sync-");

	static boolean handlesTarget(String target) {
		return target.equals("mongodb") || target.equals("vespa");
	}

	/** Vespa's generated code uses the JDK only: no vendor SDK. */
	static boolean noSdk(String target) {
		return target.equals("vespa");
	}

	/** T-REG-2: an option of each driver that names an environment variable. */
	static Map<String, Object> naming(String target) {
		return switch (target) {
		case "mongodb" -> Map.of("passwordEnv", MONGODB_PASSWORD);
		case "vespa" -> Map.of("tokenEnv", VESPA_TOKEN);
		default -> null;
		};
	}

	static boolean isServer(String vendor, String part) {
		return vendor.equals("mongodb") ? part.startsWith("mongodb://") || part.startsWith("mongodb+srv://")
				: vendor.equals("vespa") && (part.startsWith("http://") || part.startsWith("https://"));
	}

	static boolean isVespaServer(String url) {
		return Execute.vendorOf(url).equals("vespa") && Servers.isServer(url);
	}

	/** Vespa's config server from VECDSL_VESPA_CONFIG_URL when it is set (the Python adapter's server_options). */
	static Map<String, Object> options(String url) {
		String config = System.getenv(VESPA_CONFIG_URL);
		return config != null && !config.isBlank() ? Map.of("configUrl", config.strip()) : Map.of();
	}

	// ------------------------------------------------------------------------------------------------ T-VER-2, T-VER-3

	static String[] ver2NotApplicable(String target) {
		return new String[] {"skip", target + ": the generated Java code speaks Vespa's HTTP APIs with the JDK's "
				+ "java.net.http, so there is no vendor SDK whose version could fall outside a range (as in the Python "
				+ "adapter); not applicable"};
	}

	/** T-VER-3 of an SDK-less target: the generated module's pom.xml pins no vendor SDK, only Gson. */
	static String[] ver3NoSdk(String target) throws Exception {
		Driver.SdkInfo sdk = Execute.driver(target).sdk();
		String irHash;
		try (Connection connection = Adapter.Reg.R.coreConnection(target, null)) {
			PreparedStatement prepared = connection.prepare(Execute.sampleText(Execute.runnableSample(target), target));
			irHash = ((org.ftn.vecdsl.vdbc.core.PreparedImpl) prepared).irHash();
		}
		String pom = Execute.moduleFile(irHash, target, "pom.xml");
		if (pom == null) {
			return new String[] {"fail", "the generated module of " + Execute.runnableSample(target) + " has no pom.xml"};
		}
		int from = pom.indexOf("<dependencies>");
		int to = pom.indexOf("</dependencies>");
		List<String> artifacts = new ArrayList<>();
		if (from >= 0 && to > from) {
			Matcher m = Pattern.compile("<groupId>([^<]+)</groupId>\\s*<artifactId>([^<]+)</artifactId>").matcher(
					pom.substring(from, to));
			while (m.find()) {
				artifacts.add(m.group(1) + ":" + m.group(2));
			}
		}
		boolean ok = artifacts.equals(List.of("com.google.code.gson:gson")) && sdk.packageName().equals("java.net.http");
		return Execute.verdict(ok, "the driver names " + sdk.packageName() + " (" + sdk.supported() + "); the generated "
				+ "pom.xml of " + Execute.runnableSample(target) + " depends on " + artifacts + " (no vendor SDK)");
	}

	// ------------------------------------------------------------------------------------------------ app clients

	/** The application's own client of the target, or null for another target. */
	static Object client(String target, String url) throws Exception {
		return switch (target) {
		case "mongodb" -> mongoClient(url);
		case "vespa" -> vespaClient(url);
		default -> null;
		};
	}

	/** A MongoClient of the server the URL names, with the user and password the driver reads by default. */
	static Object mongoClient(String url) throws Exception {
		String part = url.split(":", 3)[2];
		Class<?> connectionString = Class.forName("com.mongodb.ConnectionString");
		Class<?> settingsType = Class.forName("com.mongodb.MongoClientSettings");
		Object builder = settingsType.getMethod("builder").invoke(null);
		builder = builder.getClass().getMethod("applyConnectionString", connectionString).invoke(builder,
				connectionString.getConstructor(String.class).newInstance(part));
		String user = System.getenv(MONGODB_USER);
		String password = System.getenv(MONGODB_PASSWORD);
		if (user != null && !user.isEmpty() && password != null) {
			Class<?> credential = Class.forName("com.mongodb.MongoCredential");
			Object made = credential.getMethod("createCredential", String.class, String.class, char[].class).invoke(null,
					user, "admin", password.toCharArray());
			builder = builder.getClass().getMethod("credential", credential).invoke(builder, made);
		}
		Object settings = builder.getClass().getMethod("build").invoke(builder);
		return Class.forName("com.mongodb.client.MongoClients").getMethod("create", settingsType).invoke(null, settings);
	}

	/** The Vespa runtime's Client (the driver's copy) of the node the URL names, its config server and token. */
	static Object vespaClient(String url) throws Exception {
		String part = url.split(":", 3)[2].replaceAll("/+$", "");
		Object config = options(url).get("configUrl");
		String configUrl = config != null ? String.valueOf(config) : part.substring(0, part.lastIndexOf(':')) + ":19071";
		String token = System.getenv(VESPA_TOKEN);
		Constructor<?> make = Class.forName(VESPA_CLIENT).getDeclaredConstructor(String.class, String.class, String.class,
				double.class);
		make.setAccessible(true);
		return make.newInstance(part, configUrl, token == null || token.isEmpty() ? null : token, 30.0);
	}

	/** True for the clients of this file. */
	static boolean handles(Object client) {
		return client != null && (isA(client, MONGO_CLIENT) || client.getClass().getName().equals(VESPA_CLIENT));
	}

	private static boolean isA(Object client, String name) {
		for (Class<?> c = client.getClass(); c != null; c = c.getSuperclass()) {
			if (c.getName().equals(name)) {
				return true;
			}
			for (Class<?> i : c.getInterfaces()) {
				if (i.getName().equals(name)) {
					return true;
				}
			}
		}
		return false;
	}

	private static Object field(Object target, String name) throws ReflectiveOperationException {
		Field f = target.getClass().getDeclaredField(name);
		f.setAccessible(true);
		return f.get(target);
	}

	/**
	 * A use of the client within five seconds: MongoDB answers ping (a closed MongoClient raises IllegalStateException);
	 * the Vespa config server answers /state/v1/health through the Client's own HttpClient (shut down by its close()).
	 */
	static boolean probe(Object client) {
		CompletableFuture<Object> use = CompletableFuture.supplyAsync(() -> {
			try {
				if (isA(client, MONGO_CLIENT)) {
					Object db = client.getClass().getMethod("getDatabase", String.class).invoke(client, "admin");
					Class<?> document = Class.forName("org.bson.Document");
					Object ping = document.getConstructor(String.class, Object.class).newInstance("ping", 1);
					Method run = Class.forName("com.mongodb.client.MongoDatabase").getMethod("runCommand",
							Class.forName("org.bson.conversions.Bson"));
					Object answer = run.invoke(db, ping);
					Object ok = ((Map<?, ?>) answer).get("ok");
					return ok instanceof Number n && n.doubleValue() == 1.0 ? Boolean.TRUE : null;
				}
				HttpClient http = (HttpClient) field(client, "http");
				String config = (String) field(client, "configUrl");
				HttpResponse<String> answer = http.send(HttpRequest.newBuilder(URI.create(config + "/state/v1/health"))
						.timeout(Duration.ofSeconds(5)).GET().build(), HttpResponse.BodyHandlers.ofString());
				return answer.statusCode() == 200 ? Boolean.TRUE : null;
			} catch (ReflectiveOperationException | java.io.IOException e) {
				throw new IllegalStateException(e.getCause() != null ? e.getCause() : e);
			} catch (InterruptedException e) {
				Thread.currentThread().interrupt();
				throw new IllegalStateException(e);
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

	// ------------------------------------------------------------------------------------------------ T-SPI-1

	static final Map<String, String> MONGO_SIMILARITY = Map.of("cosine", "cosine", "dot", "dotProduct", "ip", "dotProduct",
			"euclidean", "euclidean", "l2", "euclidean");
	static final Map<String, Set<String>> VESPA_METRIC = Map.of("cosine", Set.of("angular", "prenormalized-angular"), "dot",
			Set.of("dotproduct"), "ip", Set.of("dotproduct"), "euclidean", Set.of("euclidean"), "l2", Set.of("euclidean"),
			"hamming", Set.of("hamming"));
	private static final Pattern FROM = Pattern.compile("\\bfrom\\s+([A-Za-z0-9_]+)");
	private static final Pattern NEAR = Pattern.compile("nearestNeighbor\\(\\s*([A-Za-z0-9_]+)\\s*,");
	private static final Pattern TENSOR = Pattern.compile("field\\s+([A-Za-z0-9_]+)\\s+type\\s+tensor<\\w+>\\(\\w\\[(\\d+)\\]\\)");
	/** Vespa's distance metrics by name: the reader's text glues the letter of an escaped line break to the word. */
	private static final Pattern METRIC = Pattern.compile("distance-metric:\\s*(prenormalized-angular|angular|euclidean|"
			+ "dotproduct|innerproduct|hamming|geodegrees)");

	static String how(String target) {
		return target.equals("mongodb")
				? "collection, key and $vectorSearch path of every runtime call, and the vector fields of the "
						+ "createSearchIndexes with their dimensions and similarities"
				: "document type, key and nearestNeighbor field of every runtime call, and the tensor fields of the deployed "
						+ "schema with their dimensions and distance metrics";
	}

	/** The problems of one statement's generated method body against one of the plan's collections. */
	static List<String> spi1(String target, String label, StatementPlan.CollectionInfo info, String body) {
		List<Map<String, Object>> calls = new ArrayList<>();
		for (Map<String, Object> call : Execute.calls(body)) {
			calls.add(target.equals("mongodb") ? mongoCall(call) : vespaCall(call));
		}
		return named(target, label, info, calls);
	}

	/** _mongo_call: the collection a call or a command names, the key, a pipeline's $vectorSearch path, created vectors. */
	@SuppressWarnings("unchecked")
	static Map<String, Object> mongoCall(Map<String, Object> args) {
		Map<String, Object> command = args.get("command") instanceof Map<?, ?> m ? (Map<String, Object>) m : Map.of();
		String verb = command.isEmpty() ? null : command.keySet().iterator().next();
		Object collection = args.get("collection");
		if (collection == null && verb != null && command.get(verb) instanceof String named) {
			collection = named;
		}
		Map<String, Object> seen = new LinkedHashMap<>();
		seen.put("call", args.get("call"));
		seen.put("collection", collection);
		seen.put("key", args.get("key"));
		seen.put("field", args.get("field"));
		if (args.get("pipeline") instanceof List<?> stages) {
			for (Object stage : stages) {
				if (stage instanceof Map<?, ?> s && s.get("$vectorSearch") instanceof Map<?, ?> search) {
					seen.put("field", search.get("path"));
				}
			}
		}
		if ("createSearchIndexes".equals(verb)) {
			Map<String, Object[]> vectors = new LinkedHashMap<>();
			if (command.get("indexes") instanceof List<?> indexes) {
				for (Object index : indexes) {
					Object definition = index instanceof Map<?, ?> i ? i.get("definition") : null;
					Object fields = definition instanceof Map<?, ?> d ? d.get("fields") : null;
					if (fields instanceof List<?> list) {
						for (Object field : list) {
							if (field instanceof Map<?, ?> f && "vector".equals(f.get("type"))) {
								vectors.put(String.valueOf(f.get("path")), new Object[] {f.get("numDimensions"),
										f.get("similarity")});
							}
						}
					}
				}
			}
			seen.put("vectors", vectors);
			seen.put("call", "create_collection");
		}
		return seen;
	}

	/**
	 * _vespa_call: the document type a call names (or the YQL's from), the key, a nearestNeighbor field, and the tensor
	 * fields of a schema a deploy creates. The adapter's argument reader keeps the letter after a backslash, so the
	 * schema text has no line breaks here; each tensor field's distance metric is the first one after it.
	 */
	@SuppressWarnings("unchecked")
	static Map<String, Object> vespaCall(Map<String, Object> args) {
		Map<String, Object> body = args.get("body") instanceof Map<?, ?> m ? (Map<String, Object>) m : Map.of();
		String yql = String.valueOf(body.getOrDefault("yql", ""));
		Matcher source = FROM.matcher(yql);
		Matcher near = NEAR.matcher(yql);
		Map<String, Object> seen = new LinkedHashMap<>();
		seen.put("call", args.get("call"));
		Object type = args.get("document_type");
		seen.put("collection", type != null ? type : source.find() ? source.group(1) : null);
		seen.put("key", args.get("key"));
		seen.put("field", near.find() ? near.group(1) : null);
		List<Object> created = args.get("created") instanceof List<?> l ? (List<Object>) l : List.of();
		if ("deploy".equals(args.get("call")) && !created.isEmpty()) {
			Map<String, Object> files = args.get("files") instanceof Map<?, ?> f ? (Map<String, Object>) f : Map.of();
			String schema = String.valueOf(files.getOrDefault("schemas/" + created.get(0) + ".sd", ""));
			Map<String, Object[]> vectors = new LinkedHashMap<>();
			Matcher field = TENSOR.matcher(schema);
			List<int[]> spans = new ArrayList<>();
			List<String[]> found = new ArrayList<>();
			while (field.find()) {
				spans.add(new int[] {field.start(), field.end()});
				found.add(new String[] {field.group(1), field.group(2)});
			}
			for (int i = 0; i < found.size(); i++) {
				int end = i + 1 < spans.size() ? spans.get(i + 1)[0] : schema.length();
				int next = schema.indexOf(" field ", spans.get(i)[1]);
				if (next >= 0 && next < end) {
					end = next;
				}
				Matcher metric = METRIC.matcher(schema.substring(spans.get(i)[1], end));
				vectors.put(found.get(i)[0], new Object[] {found.get(i)[1], metric.find() ? metric.group(1) : null});
			}
			seen.put("collection", String.valueOf(created.get(0)));
			seen.put("vectors", vectors);
			seen.put("call", "create_collection");
		}
		return seen;
	}

	/** named_calls_spi1 of the Python adapter for MongoDB and Vespa. */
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
				if (!info.vectorFields().containsKey(field) && !"search".equals(call.get("call"))) {
					problems.add(label + ": searched field " + field + " is not a vector field of the plan");
				}
			}
			if (call.get("vectors") instanceof Map<?, ?> vectors) {
				for (Map.Entry<?, ?> e : vectors.entrySet()) {
					String field = String.valueOf(e.getKey());
					Object[] created = (Object[]) e.getValue();
					if (!info.vectorFields().containsKey(field)) {
						problems.add(label + ": created vector field " + field + " is not in the plan");
						continue;
					}
					Object planned = plannedDim.get(field);
					if (planned != null && created[0] != null && (int) Double.parseDouble(String.valueOf(created[0]))
							!= (int) Double.parseDouble(String.valueOf(planned))) {
						problems.add(label + ": dimension of " + field + " " + created[0] + " vs plan " + planned);
					}
					String metric = plannedMetric.get(field);
					if (target.equals("mongodb") && MONGO_SIMILARITY.containsKey(metric)
							&& !MONGO_SIMILARITY.get(metric).equals(String.valueOf(created[1]))) {
						problems.add(label + ": similarity of " + field + " " + created[1] + " vs plan " + metric);
					}
					if (target.equals("vespa") && VESPA_METRIC.containsKey(metric)
							&& !VESPA_METRIC.get(metric).contains(String.valueOf(created[1]))) {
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
