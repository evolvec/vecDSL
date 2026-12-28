/*
 * vecdsl-driver-vespa for Java. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.vespa;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

import com.google.gson.Gson;
import com.google.gson.JsonParser;
import com.google.gson.ToNumberPolicy;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

/**
 * A small in-memory model of a single Vespa node's HTTP APIs on two local ports, the Java counterpart of the Python
 * driver's tests/fake_vespa.py: the config server (health, the deploy API with prepareandactivate, the
 * application listing, the deployed schemas and services.xml, serviceconverge, reindex and reindexing, application
 * removal, /ApplicationStatus) and the container (status page, the query API with a totalCount, document/v1 GET, POST,
 * PUT and DELETE). Queries return no hits. Not an engine (no Vespa is needed).
 */
final class FakeVespa implements AutoCloseable {

	static final String VERSION = "8.781.11";
	static final String INSTANCE = "/application/v2/tenant/default/application/default/environment/prod/region/default"
			+ "/instance/default";
	private static final Gson GSON = new com.google.gson.GsonBuilder().setObjectToNumberStrategy(ToNumberPolicy.LONG_OR_DOUBLE)
			.create();

	Map<String, String> files;
	int session = 1;
	final Map<String, Map<String, Object>> documents = new TreeMap<>();
	/** The bodies of POST /search/. */
	final List<Map<String, Object>> queries = new ArrayList<>();
	/** "METHOD path" and the Authorization header of every request, in order. */
	final List<String[]> requests = new CopyOnWriteArrayList<>();
	final Map<String, Map<String, Object>> reindexing = new LinkedHashMap<>();
	final Map<String, Integer> pending = new LinkedHashMap<>();
	int reindexPolls = 1;
	/** path prefix -> {status, body} answered instead. */
	final Map<String, Object[]> fail = new LinkedHashMap<>();
	/** The configChangeActions the next prepareandactivate answers with (D39), then cleared. */
	Map<String, Object> changeActions;
	/**
	 * As observed on a node: the schemas of an application that was removed (DELETE) stay on the content node; a type
	 * deployed again with other fields answers a filter with HTTP 500 "attribute not found" (stale). A schema removed by a
	 * deployment (schema-removal) leaves nothing behind.
	 */
	final Map<String, String> kept = new LinkedHashMap<>();
	final java.util.Set<String> stale = new TreeSet<>();
	/** A validation message that prepareandactivate answers with 400, as Vespa without an override. */
	String refuse;
	/** When set, /search/ evaluates the subset of YQL of evaluated() instead of answering no hits. */
	boolean answersQueries;
	/** Visits (GET of a whole document type) so far. */
	int visits;
	/** Milliseconds each document/v1 request takes, outside the lock (a node's write latency). */
	volatile long delayMillis;
	int inflight;
	/** The most document/v1 requests in flight at once so far. */
	int peak;
	final HttpServer config;
	final HttpServer query;
	final String configUrl;
	final String url;

	interface Handler {
		Object[] handle(String method, String path, String rawQuery, byte[] body) throws IOException;
	}

	FakeVespa() throws IOException {
		this(0);
	}

	/** With the config server on a given port (0: any free one), as a stand-in node for a TCK wiring run on 19071. */
	FakeVespa(int configPort) throws IOException {
		config = serve(this::config, configPort);
		query = serve(this::container, 0);
		configUrl = "http://127.0.0.1:" + config.getAddress().getPort();
		url = "http://127.0.0.1:" + query.getAddress().getPort();
	}

	private HttpServer serve(Handler handler, int port) throws IOException {
		HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", port), 0);
		server.createContext("/", exchange -> answer(exchange, handler));
		server.setExecutor(java.util.concurrent.Executors.newCachedThreadPool(r -> {
			Thread t = new Thread(r, "fake-vespa");
			t.setDaemon(true);
			return t;
		}));
		server.start();
		return server;
	}

	private void answer(HttpExchange exchange, Handler handler) throws IOException {
		String method = exchange.getRequestMethod();
		String path = exchange.getRequestURI().getRawPath();
		String raw = exchange.getRequestURI().getRawQuery();
		byte[] body = exchange.getRequestBody().readAllBytes();
		if (path.startsWith("/document/v1/") && delayMillis > 0) {
			synchronized (this) {
				inflight++;
				peak = Math.max(peak, inflight);
			}
			try {
				Thread.sleep(delayMillis);
			} catch (InterruptedException e) {
				Thread.currentThread().interrupt();
			}
			synchronized (this) {
				inflight--;
			}
		}
		Object[] result;
		synchronized (this) {
			requests.add(new String[] {method + " " + path, exchange.getRequestHeaders().getFirst("Authorization")});
			result = null;
			for (Map.Entry<String, Object[]> f : fail.entrySet()) {
				if (path.startsWith(f.getKey())) {
					result = new Object[] {f.getValue()[0], f.getValue()[1], "application/json"};
				}
			}
			if (result == null) {
				result = handler.handle(method, path, raw, body);
			}
		}
		Object content = result[1];
		byte[] bytes = (content instanceof String text ? text : GSON.toJson(content)).getBytes(StandardCharsets.UTF_8);
		exchange.getResponseHeaders().add("Content-Type", String.valueOf(result[2]));
		exchange.sendResponseHeaders((int) result[0], bytes.length == 0 ? -1 : bytes.length);
		if (bytes.length > 0) {
			try (OutputStream out = exchange.getResponseBody()) {
				out.write(bytes);
			}
		}
		exchange.close();
	}

	@Override
	public void close() {
		config.stop(0);
		query.stop(0);
	}

	/** How many requests went to "METHOD path". */
	long count(String request) {
		return requests.stream().filter(r -> r[0].equals(request)).count();
	}

	/** Package deployments (prepareandactivate) and application removals so far (D39 counts both). */
	long deployments() {
		return count("POST /application/v2/tenant/default/prepareandactivate")
				+ count("DELETE /application/v2/tenant/default/application/default");
	}

	synchronized List<String> types() {
		List<String> out = new ArrayList<>();
		if (files != null) {
			for (String name : new TreeSet<>(files.keySet())) {
				if (name.startsWith("schemas/") && name.endsWith(".sd")) {
					out.add(name.substring("schemas/".length(), name.length() - 3));
				}
			}
		}
		return out;
	}

	/** An application that is not a vecDSL package (no content cluster vecdsl). */
	synchronized void deployForeign() {
		files = new LinkedHashMap<>(Map.of("services.xml",
				"<services version=\"1.0\"><content id=\"music\" version=\"1.0\"/></services>", "schemas/music.sd",
				"schema music { document music { } }"));
	}

	synchronized void deployOurs(String type) {
		files = new LinkedHashMap<>(Map.of("services.xml", "<services><content id=\"vecdsl\" version=\"1.0\"/></services>",
				"schemas/" + type + ".sd", "schema " + type + " { document " + type + " { } }"));
	}

	static Map<String, String> params(String raw) {
		Map<String, String> out = new LinkedHashMap<>();
		if (raw != null) {
			for (String pair : raw.split("&")) {
				String[] kv = pair.split("=", 2);
				out.put(URLDecoder.decode(kv[0], StandardCharsets.UTF_8), kv.length > 1 ? URLDecoder.decode(kv[1],
						StandardCharsets.UTF_8) : "");
			}
		}
		return out;
	}

	private static Object[] json(int status, Object body) {
		return new Object[] {status, body, "application/json"};
	}

	// ------------------------------------------------------------------------------------------------ config server

	private Object[] config(String method, String route, String raw, byte[] body) throws IOException {
		Map<String, String> q = params(raw);
		if (route.equals("/state/v1/health")) {
			return json(200, Map.of("status", Map.of("code", "up")));
		}
		if (route.equals("/ApplicationStatus")) {
			return json(200, Map.of("application", Map.of("vespa", Map.of("version", VERSION))));
		}
		if (route.equals("/application/v2/tenant/default/application/")) {
			return json(200, files != null ? List.of(configUrl + "/application/v2/tenant/default/application/default")
					: List.of());
		}
		if (route.equals("/application/v2/tenant/default/prepareandactivate") && method.equals("POST")) {
			Map<String, String> unpacked = new LinkedHashMap<>();
			try (ZipInputStream archive = new ZipInputStream(new ByteArrayInputStream(body))) {
				for (ZipEntry entry; (entry = archive.getNextEntry()) != null;) {
					unpacked.put(entry.getName(), new String(archive.readAllBytes(), StandardCharsets.UTF_8));
				}
			}
			if (refuse != null) {
				return json(400, Map.of("error-code", "INVALID_APPLICATION_PACKAGE", "message", "Invalid application: " + refuse));
			}
			List<String> removed = new ArrayList<>(types());
			removed.removeIf(t -> unpacked.containsKey("schemas/" + t + ".sd"));
			if (!removed.isEmpty() && !unpacked.getOrDefault("validation-overrides.xml", "").contains("schema-removal")) {
				return json(400, Map.of("error-code", "INVALID_APPLICATION_PACKAGE", "message", "Invalid application: schema-removal: "
						+ removed));
			}
			files = unpacked;
			for (String t : types()) {
				String before = kept.remove(t);
				if (before != null && !before.equals(files.get("schemas/" + t + ".sd"))) {
					stale.add(t);
				}
			}
			stale.retainAll(types());
			session++;
			Map<String, Object> result = new LinkedHashMap<>(Map.of("session-id", String.valueOf(session), "message", "activated"));
			if (changeActions != null) {
				result.put("configChangeActions", changeActions);
				changeActions = null;
			}
			return json(200, result);
		}
		if (route.equals("/application/v2/tenant/default/application/default") && method.equals("DELETE")) {
			for (String t : types()) {
				kept.put(t, files.get("schemas/" + t + ".sd"));
			}
			files = null;
			return json(200, Map.of("message", "deleted"));
		}
		if (route.equals("/application/v2/tenant/default/application/default")) {
			return json(200, Map.of("generation", session));
		}
		if (route.equals(INSTANCE + "/serviceconverge")) {
			return json(200, Map.of("converged", true, "currentGeneration", session, "wantedGeneration", session));
		}
		if (route.equals(INSTANCE + "/content/schemas/")) {
			if (files == null) {
				return json(404, Map.of("error-code", "NOT_FOUND"));
			}
			List<String> listed = new ArrayList<>();
			for (String t : types()) {
				listed.add(configUrl + INSTANCE + "/content/schemas/" + t + ".sd");
			}
			return json(200, listed);
		}
		if (route.startsWith(INSTANCE + "/content/") && files != null) {
			String name = route.substring((INSTANCE + "/content/").length());
			if (files.containsKey(name)) {
				return new Object[] {200, files.get(name), "text/plain"};
			}
		}
		if (route.equals(INSTANCE + "/reindex") && method.equals("POST")) {
			pending.put(q.get("documentType"), reindexPolls);
			return json(200, Map.of("message", "Reindexing document types in 'vecdsl' of application default.default"));
		}
		if (route.equals(INSTANCE + "/reindexing")) {
			Map<String, Object> waiting = new LinkedHashMap<>();
			for (String name : new ArrayList<>(pending.keySet())) {
				int left = pending.get(name);
				if (left <= 0) {
					pending.remove(name);
					long stamp = System.currentTimeMillis() + reindexing.size();
					reindexing.put(name, Map.of("readyMillis", stamp, "startedMillis", stamp, "endedMillis", stamp, "state",
							"successful", "progress", 1.0));
				} else {
					pending.put(name, left - 1);
					waiting.put(name, session);
				}
			}
			return json(200, Map.of("clusters", Map.of("vecdsl", Map.of("pending", waiting, "ready", new LinkedHashMap<>(
					reindexing)))));
		}
		return json(404, Map.of("error-code", "NOT_FOUND", "message", "no route " + method + " " + route));
	}

	// ------------------------------------------------------------------------------------------------ container

	private static final Pattern WHOLE = Pattern.compile("/document/v1/vecdsl/(\\w+)/docid/?");
	private static final Pattern ONE = Pattern.compile("/document/v1/vecdsl/(\\w+)/docid/(.+)");
	private static final Pattern FROM = Pattern.compile("from (\\w+)");

	private static List<String> split(String text, String word) {
		List<String> parts = new ArrayList<>();
		int depth = 0;
		int start = 0;
		for (int index = 0; index < text.length(); index++) {
			char c = text.charAt(index);
			if (c == '(' || c == '{') {
				depth++;
			} else if (c == ')' || c == '}') {
				depth--;
			} else if (depth == 0 && text.startsWith(word, index)) {
				parts.add(text.substring(start, index));
				index += word.length() - 1;
				start = index + 1;
			}
		}
		parts.add(text.substring(start));
		return parts;
	}

	private static boolean balanced(String text) {
		int depth = 0;
		for (char c : text.toCharArray()) {
			depth += c == '(' ? 1 : c == ')' ? -1 : 0;
			if (depth < 0) {
				return false;
			}
		}
		return depth == 0;
	}

	private static final Pattern TEST = Pattern.compile("(\\w+) (=|contains) @(\\w+)");
	private static final Pattern NEAREST = Pattern.compile("\\{targetHits: (\\d+)[^}]*\\}nearestNeighbor\\((\\w+), vecdsl_q\\)");

	private static boolean matches(Map<String, Object> fields, String term, Map<String, Object> request) {
		String text = term.strip();
		while (text.startsWith("(") && text.endsWith(")") && balanced(text.substring(1, text.length() - 1))) {
			text = text.substring(1, text.length() - 1).strip();
		}
		if (text.equals("true")) {
			return true;
		}
		if (split(text, " and ").size() > 1) {
			return split(text, " and ").stream().allMatch(part -> matches(fields, part, request));
		}
		if (split(text, " or ").size() > 1) {
			return split(text, " or ").stream().anyMatch(part -> matches(fields, part, request));
		}
		Matcher test = TEST.matcher(text);
		if (!test.matches()) {
			return true;
		}
		Object stored = fields.get(test.group(1));
		Object wanted = request.get(test.group(3));
		return stored != null && (test.group(2).equals("contains") ? String.valueOf(stored).equals(String.valueOf(wanted))
				: ((Number) stored).doubleValue() == ((Number) wanted).doubleValue());
	}

	/**
	 * The subset of YQL the prefetch and copy tests send: from type; {targetHits: n}nearestNeighbor(f, vecdsl_q) ranked
	 * by the angular distance; tests x = @p and x contains @p with and and or; true. Ties go by key.
	 */
	@SuppressWarnings("unchecked")
	private Map<String, Object> evaluated(Map<String, Object> request) {
		String yql = String.valueOf(request.get("yql"));
		Matcher from = FROM.matcher(yql);
		from.find();
		String type = from.group(1);
		String where = yql.substring(yql.indexOf(" where ") + 7);
		List<Object[]> matched = new ArrayList<>();
		for (Map.Entry<String, Map<String, Object>> entry : documents.entrySet()) {
			if (entry.getKey().startsWith(type + "::") && matches(entry.getValue(), where, request)) {
				matched.add(new Object[] { entry.getKey().substring(type.length() + 2), entry.getValue(), 0.0 });
			}
		}
		int hits = ((Number) request.getOrDefault("hits", 10)).intValue();
		Matcher nearest = NEAREST.matcher(yql);
		List<Object> children = new ArrayList<>();
		long total;
		if (nearest.find()) {
			String field = nearest.group(2);
			List<Number> query = (List<Number>) ((Map<String, Object>) request.get("input")).get("query(vecdsl_q)");
			List<Object[]> scored = new ArrayList<>();
			for (Object[] item : matched) {
				Object stored = ((Map<String, Object>) item[1]).get(field);
				if (stored instanceof List<?> vector) {
					double dot = 0;
					double left = 0;
					double right = 0;
					for (int i = 0; i < vector.size(); i++) {
						double a = ((Number) vector.get(i)).doubleValue();
						double b = query.get(i).doubleValue();
						dot += a * b;
						left += a * a;
						right += b * b;
					}
					scored.add(new Object[] { item[0], item[1], Math.acos(Math.max(-1, Math.min(1, dot / (Math.sqrt(left) * Math.sqrt(right))))) });
				}
			}
			scored.sort(java.util.Comparator.<Object[]>comparingDouble(item -> (Double) item[2]).thenComparing(item -> (String) item[0]));
			List<Object[]> kept = scored.subList(0, Math.min(Integer.parseInt(nearest.group(1)), scored.size()));
			total = kept.size();
			for (Object[] item : kept.subList(0, Math.min(hits, kept.size()))) {
				Map<String, Object> fields = new LinkedHashMap<>((Map<String, Object>) item[1]);
				fields.put("matchfeatures", Map.of("distance(field," + field + ")", item[2]));
				children.add(Map.of("id", "id:vecdsl:" + type + "::" + item[0], "relevance", 1 / (1 + (Double) item[2]), "fields", fields));
			}
		} else {
			total = matched.size();
			for (Object[] item : matched.subList(0, Math.min(hits, matched.size()))) {
				children.add(Map.of("id", "id:vecdsl:" + type + "::" + item[0], "relevance", 0.0, "fields", item[1]));
			}
		}
		return Map.of("root", Map.of("fields", Map.of("totalCount", total), "coverage", Map.of("full", true), "children", children));
	}

	@SuppressWarnings("unchecked")
	private Object[] container(String method, String route, String raw, byte[] body) {
		if (files == null) {
			return json(503, Map.of("message", "no application"));
		}
		if (route.equals("/status.html")) {
			return new Object[] {200, "<html>OK</html>", "text/html"};
		}
		if (route.equals("/ApplicationStatus")) {
			return json(200, Map.of("application", Map.of("vespa", Map.of("version", VERSION))));
		}
		if (route.equals("/search/")) {
			Map<String, Object> request = body.length == 0 ? Map.of() : GSON.fromJson(JsonParser.parseString(new String(body,
					StandardCharsets.UTF_8)), Map.class);
			queries.add(request);
			if (answersQueries) {
				return json(200, evaluated(request));
			}
			String yql = String.valueOf(request.getOrDefault("yql", ""));
			Matcher from = FROM.matcher(yql);
			boolean named = from.find();
			if (named && stale.contains(from.group(1)) && !yql.contains(" where true")) {
				return json(500, Map.of("root", Map.of("errors", List.of(Map.of("code", 0, "summary", "Internal server error.",
						"message", "attribute not found: title")))));
			}
			if (named && !types().contains(from.group(1))) {
				return json(400, Map.of("root", Map.of("errors", List.of(Map.of("code", 4, "summary",
						"Invalid query parameter", "message", "Could not find document type '" + from.group(1) + "'")))));
			}
			return json(200, Map.of("root", Map.of("fields", Map.of("totalCount", 0), "coverage", Map.of("full", true))));
		}
		Matcher whole = WHOLE.matcher(route);
		if (whole.matches() && method.equals("GET")) { // a visit: pages of wantedDocumentCount documents
			Map<String, String> parameters = new LinkedHashMap<>();
			for (String pair : raw == null ? new String[0] : raw.split("&")) {
				String[] parts = pair.split("=", 2);
				parameters.put(parts[0], parts.length > 1 ? java.net.URLDecoder.decode(parts[1], StandardCharsets.UTF_8) : "");
			}
			List<String> keys = documents.keySet().stream().filter(k -> k.startsWith(whole.group(1) + "::")).sorted().toList();
			int start = Integer.parseInt(parameters.getOrDefault("continuation", "0"));
			int size = Integer.parseInt(parameters.getOrDefault("wantedDocumentCount", "1000"));
			List<Object> page = new ArrayList<>();
			for (String key : keys.subList(Math.min(start, keys.size()), Math.min(start + size, keys.size()))) {
				page.add(Map.of("id", "id:vecdsl:" + key, "fields", new LinkedHashMap<>(documents.get(key))));
			}
			visits++;
			Map<String, Object> answer = new LinkedHashMap<>();
			answer.put("documents", page);
			if (start + size < keys.size()) {
				answer.put("continuation", String.valueOf(start + size));
			}
			return json(200, answer);
		}
		if (whole.matches() && method.equals("DELETE")) {
			documents.keySet().removeIf(k -> k.startsWith(whole.group(1) + "::"));
			return json(200, Map.of("pathId", route));
		}
		Matcher one = ONE.matcher(route);
		if (one.matches()) {
			String key = one.group(1) + "::" + one.group(2);
			Map<String, Object> request = body.length == 0 ? Map.of() : GSON.fromJson(JsonParser.parseString(new String(body,
					StandardCharsets.UTF_8)), Map.class);
			switch (method) {
			case "GET":
				return documents.containsKey(key) ? json(200, Map.of("id", "id:vecdsl:" + key, "fields", documents.get(key)))
						: json(404, Map.of("id", "id:vecdsl:" + key));
			case "POST":
				documents.put(key, new LinkedHashMap<>((Map<String, Object>) request.getOrDefault("fields", Map.of())));
				return json(200, Map.of("id", "id:vecdsl:" + key));
			case "PUT":
				if (!documents.containsKey(key)) {
					return json(412, Map.of("message", "condition not met"));
				}
				((Map<String, Object>) request.getOrDefault("fields", Map.of())).forEach((name, change) -> documents.get(key)
						.put(name, change instanceof Map<?, ?> m ? m.get("assign") : change));
				return json(200, Map.of("id", "id:vecdsl:" + key));
			case "DELETE":
				documents.remove(key);
				return json(200, Map.of("id", "id:vecdsl:" + key));
			default:
				break;
			}
		}
		return json(404, Map.of("message", "no route " + method + " " + route));
	}
}
