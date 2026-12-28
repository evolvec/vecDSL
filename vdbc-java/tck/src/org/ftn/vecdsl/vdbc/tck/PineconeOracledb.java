/*
 * The Java adapter of the VDBC TCK: the Pinecone and Oracle parts. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.tck;

import java.lang.reflect.Field;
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
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.ftn.vecdsl.vdbc.Connection;
import org.ftn.vecdsl.vdbc.Driver;
import org.ftn.vecdsl.vdbc.PreparedStatement;
import org.ftn.vecdsl.vdbc.spi.StatementPlan;

/**
 * The vendor parts of the Java adapter for the Pinecone and Oracle drivers, kept in one file so that the
 * shared files (Execute.java, Servers.java, adapter.sh) change only by one-line insertions that call it, as
 * MongodbVespa.java does: the application clients of T-CONN-1 to T-CONN-3 (the Pinecone runtime's own Client, the object a
 * Pinecone connection wraps; an Oracle JDBC connection with the user and password the driver reads by default;
 * both built by reflection or DriverManager, the adapter compiles against the core only), their probe, T-CONN-2 on
 * Oracle (wrap switches auto-commit off and reports it), T-CONN-3 on Pinecone (the runtime's Client has no closed
 * state, as the Python adapter's Vespa rule), the old SDK of T-VER-2 for Oracle and the SDK-less T-VER-2 and T-VER-3 of
 * Pinecone, the options of T-REG-2, Pinecone's index host from VECDSL_PINECONE_INDEX_HOST (the API mock), and
 * T-SPI-1 read from the statement's generated Java method with the rules of the Python adapter's _pinecone_call
 * and named_calls_spi1 (Pinecone) and of its SQL check (Oracle).
 */
final class PineconeOracledb {

	private PineconeOracledb() {
	}

	static final String PINECONE_KEY = "VECDSL_PINECONE_API_KEY";
	static final String PINECONE_INDEX_HOST = "VECDSL_PINECONE_INDEX_HOST";
	static final String ORACLEDB_USER = "VECDSL_ORACLEDB_USER";
	static final String ORACLEDB_PASSWORD = "VECDSL_ORACLEDB_PASSWORD";
	static final String PINECONE_RUNTIME = "org.ftn.vecdsl.vdbc.driver.pinecone.runtime.PineconeRuntime";
	static final String PINECONE_CLIENT = PINECONE_RUNTIME + "$Client";

	/**
	 * T-VER-2: the ojdbc17 release before the pinned 23.26.4.0.0 (ojdbc-bom 23.26.3.0.0 on Maven Central names it; the caller
	 * fetches it), and
	 * the file name prefix of the pinned jar.
	 */
	static final Map<String, String> OLD_SDK = Map.of("oracledb", "com.oracle.database.jdbc:ojdbc17:23.26.3.0.0");
	static final Map<String, String> PINNED_JAR = Map.of("oracledb", "ojdbc17-");

	static boolean handlesTarget(String target) {
		return target.equals("pinecone") || target.equals("oracledb");
	}

	/** Pinecone's generated Java code uses the JDK only: no vendor SDK. */
	static boolean noSdk(String target) {
		return target.equals("pinecone");
	}

	/** T-REG-2: an option of each driver that names an environment variable. */
	static Map<String, Object> naming(String target) {
		return switch (target) {
		case "pinecone" -> Map.of("apiKeyEnv", PINECONE_KEY);
		case "oracledb" -> Map.of("passwordEnv", ORACLEDB_PASSWORD);
		default -> null;
		};
	}

	/** tcklib/servers.py's is_server: an Easy Connect string is always a server; Pinecone over http(s). */
	static boolean isServer(String vendor, String part) {
		return vendor.equals("oracledb") ? !part.isEmpty() && !part.contains("://")
				: vendor.equals("pinecone") && (part.startsWith("http://") || part.startsWith("https://"));
	}

	/** Pinecone's index host from VECDSL_PINECONE_INDEX_HOST when it is set (the API mock serves one data plane). */
	static Map<String, Object> options(String url) {
		if (!Execute.vendorOf(url).equals("pinecone")) {
			return null;
		}
		String host = System.getenv(PINECONE_INDEX_HOST);
		return host != null && !host.isBlank() ? Map.of("indexHost", host.strip()) : Map.of();
	}

	// ------------------------------------------------------------------------------------------------ T-VER-2, T-VER-3

	static String[] ver2NotApplicable(String target) {
		return new String[] {"skip", target + ": the generated Java code speaks Pinecone's REST API 2026-07 with the JDK's "
				+ "java.net.http (the Java SDK has no Documents API), so there is no vendor SDK whose version could fall "
				+ "outside a range (as Vespa); not applicable"};
	}

	/** T-VER-3 of Pinecone: the generated module's pom.xml pins no vendor SDK, only Gson. */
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
		case "pinecone" -> pineconeClient(url);
		case "oracledb" -> oracleConnection(url);
		default -> null;
		};
	}

	/** The Pinecone runtime's Client (the driver's copy) of the control plane the URL names, with the default key. */
	static Object pineconeClient(String url) throws Exception {
		String part = url.split(":", 3)[2].replaceAll("/+$", "");
		Map<String, Object> args = new LinkedHashMap<>();
		args.put("uri", part);
		String key = System.getenv(PINECONE_KEY);
		args.put("api_key", key == null ? "" : key);
		Object host = options(url).get("indexHost");
		args.put("index_host", host == null ? null : String.valueOf(host));
		args.put("timeout", 30.0);
		return Class.forName(PINECONE_RUNTIME).getMethod("connect", Map.class).invoke(null, args);
	}

	/** An Oracle JDBC connection (thin driver) with the user and password the driver reads by default. */
	static java.sql.Connection oracleConnection(String url) throws java.sql.SQLException {
		String part = url.split(":", 3)[2];
		String user = System.getenv(ORACLEDB_USER);
		return java.sql.DriverManager.getConnection("jdbc:oracle:thin:@//" + part, user == null || user.isEmpty() ? "VECDSL"
				: user, System.getenv(ORACLEDB_PASSWORD));
	}

	static boolean isOracle(Object client) {
		if (!(client instanceof java.sql.Connection c)) {
			return false;
		}
		try {
			String url = c.getMetaData().getURL();
			return url != null && url.startsWith("jdbc:oracle:");
		} catch (java.sql.SQLException | RuntimeException e) {
			return false;
		}
	}

	/** True for the clients of this file (an Oracle connection whose metadata cannot be read any more: false). */
	static boolean handles(Object client) {
		return client != null && (client.getClass().getName().equals(PINECONE_CLIENT) || isOracle(client));
	}

	private static Object field(Object target, String name) throws ReflectiveOperationException {
		Field f = target.getClass().getDeclaredField(name);
		f.setAccessible(true);
		return f.get(target);
	}

	/**
	 * A use of the client within five seconds: the Pinecone control plane lists the indexes through the Client's own
	 * HttpClient (the driver's close() of an owned connection closes it); Oracle answers SELECT 42 FROM DUAL (a
	 * closed JDBC connection raises SQLException).
	 */
	static boolean probe(Object client) {
		CompletableFuture<Object> use = CompletableFuture.supplyAsync(() -> {
			try {
				if (client instanceof java.sql.Connection c) {
					try (java.sql.Statement s = c.createStatement(); java.sql.ResultSet r = s.executeQuery("SELECT 42 FROM DUAL")) {
						return r.next() && r.getInt(1) == 42 ? Boolean.TRUE : null;
					}
				}
				HttpClient http = (HttpClient) field(client, "http");
				String control = (String) field(client, "control");
				String key = (String) field(client, "apiKey");
				HttpResponse<String> answer = http.send(HttpRequest.newBuilder(URI.create(control + "/indexes"))
						.timeout(Duration.ofSeconds(5)).header("Api-Key", key).header("X-Pinecone-Api-Version", "2026-07")
						.GET().build(), HttpResponse.BodyHandlers.ofString());
				return answer.statusCode() == 200 ? Boolean.TRUE : null;
			} catch (ReflectiveOperationException | java.io.IOException | java.sql.SQLException e) {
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

	/** T-CONN-2's kind of client without session settings (Pinecone). */
	static String conn2Kind(String target) {
		return "Pinecone runtime clients";
	}

	/**
	 * T-CONN-2 on Oracle: a fresh application connection in the JDBC default (auto-commit on), wrapped; the driver
	 * switches auto-commit off (the runtime calls commit and rollback itself, which the thin driver refuses with
	 * auto-commit on) and the session reports exactly the declared settings.
	 */
	static String[] conn2Oracle(String url, List<String> declared) throws Exception {
		try (java.sql.Connection client = oracleConnection(url)) {
			boolean before = client.getAutoCommit();
			List<String> reported;
			try (Connection wrapped = Adapter.Reg.R.wrap(client, "oracledb", Map.of(), System::getenv)) {
				reported = Execute.sessionSettings(wrapped);
			}
			boolean after = client.getAutoCommit();
			boolean ok = before && !after && reported.equals(declared) && declared.equals(List.of("autocommit"));
			return Execute.verdict(ok, "features().sessionSettings " + declared + "; auto-commit " + before + " before and "
					+ after + " after wrap; the session reports " + reported);
		}
	}

	/**
	 * T-CONN-3 on Pinecone: the runtime's Client has no closed state (its close() clears the index host caches; its
	 * HttpClient stays open), so a wrapped client stays valid after the application closes it, as the Python adapter
	 * rules for Vespa's runtime Client; the owned half is checked as on every target.
	 */
	static String[] conn3Pinecone(boolean before, boolean after, boolean ownedValid, boolean ownedClosed) {
		return Execute.verdict(before && ownedValid && !ownedClosed, "wrapped: isValid " + before + " (the generated "
				+ "runtime's PineconeRuntime.Client has no closed state: its close() clears the host caches, so isValid after "
				+ "the application's close is " + after + "); owned: " + ownedValid + " open, " + ownedClosed + " closed "
				+ "(the driver's close() closes the owned client's HttpClient)");
	}

	static void close(Object client) throws Exception {
		((AutoCloseable) client).close();
	}

	// ------------------------------------------------------------------------------------------------ T-SPI-1

	/** The Python adapter's PINECONE_METRIC: the planned metric's name in an index schema. */
	static final Map<String, String> PINECONE_METRIC = Map.of("cosine", "cosine", "dot", "dotproduct", "ip", "dotproduct",
			"euclidean", "euclidean", "l2", "euclidean");

	/** _pinecone_index: the Pinecone index name of a collection, its lower-case words joined by '-'. */
	static String pineconeIndex(String name) {
		Matcher m = Pattern.compile("[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])").matcher(name);
		List<String> words = new ArrayList<>();
		while (m.find()) {
			words.add(m.group().toLowerCase(Locale.ROOT));
		}
		return String.join("-", words);
	}

	static String how(String target) {
		return target.equals("pinecone")
				? "index (the collection's words joined by '-'), key, searched field and metric of every runtime call, and "
						+ "the dense fields of a created index with their dimensions and metrics"
				: "the collection's quoted name in every generated SQL text";
	}

	/** The problems of one statement's generated method body against one of the plan's collections. */
	static List<String> spi1(String target, String label, StatementPlan.CollectionInfo info, String body) {
		if (target.equals("oracledb")) {
			List<String> problems = new ArrayList<>();
			if (!body.contains("\\\"" + info.name() + "\\\"") && !body.contains(info.name())) {
				problems.add(label + ": collection " + info.name() + " not in the generated SQL");
			}
			return problems;
		}
		List<Map<String, Object>> calls = new ArrayList<>();
		for (Map<String, Object> call : Execute.calls(body)) {
			calls.add(pineconeCall(call));
		}
		return named(label, info, calls);
	}

	/** _pinecone_call: the index and key of the collection layout (or the name of a control-plane call), the searched
	 * field and metric, and the dense fields of a created index with their dimensions and metrics. */
	@SuppressWarnings("unchecked")
	static Map<String, Object> pineconeCall(Map<String, Object> args) {
		Map<String, Object> seen = new LinkedHashMap<>();
		String call = String.valueOf(args.get("call"));
		seen.put("call", call);
		Object layout = args.get("collection");
		seen.put("collection", layout instanceof Map<?, ?> l ? l.get("name") : args.get("name"));
		seen.put("key", layout instanceof Map<?, ?> l ? l.get("key") : null);
		seen.put("field", args.get("field"));
		seen.put("metric", args.get("metric"));
		if (call.equals("createCollection")) {
			Map<String, Object[]> vectors = new LinkedHashMap<>();
			if (args.get("fields") instanceof Map<?, ?> fields) {
				for (Map.Entry<?, ?> e : ((Map<Object, Object>) fields).entrySet()) {
					if (e.getValue() instanceof Map<?, ?> spec && "dense_vector".equals(spec.get("type"))) {
						vectors.put(String.valueOf(e.getKey()), new Object[] {spec.get("dimension"), spec.get("metric")});
					}
				}
			}
			seen.put("vectors", vectors);
			seen.put("call", "create_collection");
		}
		return seen;
	}

	/** named_calls_spi1 of the Python adapter for Pinecone. */
	static List<String> named(String label, StatementPlan.CollectionInfo info, List<Map<String, Object>> calls) {
		List<String> problems = new ArrayList<>();
		Map<String, String> plannedMetric = new LinkedHashMap<>();
		Map<String, Object> plannedDim = new LinkedHashMap<>();
		info.vectorFields().forEach((name, spec) -> {
			plannedMetric.put(name, spec == null || spec.get("metric") == null ? "" : String.valueOf(spec.get("metric"))
					.toLowerCase(Locale.ROOT));
			plannedDim.put(name, spec == null ? null : spec.get("dimension"));
		});
		String own = pineconeIndex(info.name());
		for (Map<String, Object> call : calls) {
			if (!own.equals(call.get("collection"))) {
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
				} else {
					String wanted = PINECONE_METRIC.get(plannedMetric.get(field));
					Object metric = call.get("metric");
					if (wanted != null && metric != null && !String.valueOf(metric).equalsIgnoreCase(wanted)) {
						problems.add(label + ": metric " + metric + " of " + field + " vs plan " + plannedMetric.get(field));
					}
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
					if (PINECONE_METRIC.containsKey(metric) && !PINECONE_METRIC.get(metric).equals(String.valueOf(created[1]))) {
						problems.add(label + ": metric of " + field + " " + created[1] + " vs plan " + metric);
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
