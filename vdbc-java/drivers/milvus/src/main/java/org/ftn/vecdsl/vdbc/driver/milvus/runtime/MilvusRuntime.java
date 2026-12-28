package org.ftn.vecdsl.vdbc.driver.milvus.runtime;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.lang.reflect.Field;
import java.lang.reflect.InaccessibleObjectException;
import java.lang.reflect.Modifier;
import java.math.BigDecimal;
import java.math.BigInteger;
import java.math.RoundingMode;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.IdentityHashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.SortedMap;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Collectors;
import java.util.stream.Stream;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParseException;
import com.google.gson.JsonParser;
import com.google.gson.ToNumberPolicy;
import com.google.gson.reflect.TypeToken;

import io.milvus.client.MilvusServiceClient;
import io.milvus.grpc.FlushResponse;
import io.milvus.grpc.GetFlushStateResponse;
import io.milvus.grpc.LoadState;
import io.milvus.param.ConnectParam;
import io.milvus.param.R;
import io.milvus.param.collection.FlushParam;
import io.milvus.param.control.GetFlushStateParam;
import io.milvus.orm.iterator.QueryIterator;
import io.milvus.response.QueryResultsWrapper;
import io.milvus.v2.client.ConnectConfig;
import io.milvus.v2.client.MilvusClientV2;
import io.milvus.v2.common.ConsistencyLevel;
import io.milvus.v2.service.collection.request.AlterCollectionFieldReq;
import io.milvus.v2.service.collection.request.CreateCollectionReq;
import io.milvus.v2.service.collection.request.CreateCollectionReq.CollectionSchema;
import io.milvus.v2.service.collection.request.DescribeCollectionReq;
import io.milvus.v2.service.collection.request.DropCollectionFieldReq;
import io.milvus.v2.service.collection.request.GetCollectionStatsReq;
import io.milvus.v2.service.collection.request.HasCollectionReq;
import io.milvus.v2.service.collection.request.GetLoadStateReq;
import io.milvus.v2.service.collection.request.LoadCollectionReq;
import io.milvus.v2.service.collection.request.ReleaseCollectionReq;
import io.milvus.v2.service.collection.request.TruncateCollectionReq;
import io.milvus.v2.service.index.request.DescribeIndexReq;
import io.milvus.v2.service.index.request.ListIndexesReq;
import io.milvus.v2.service.index.response.DescribeIndexResp;
import io.milvus.v2.service.partition.request.HasPartitionReq;
import io.milvus.v2.service.rbac.request.CreateRoleReq;
import io.milvus.v2.service.rbac.request.CreateUserReq;
import io.milvus.v2.service.rbac.request.DropRoleReq;
import io.milvus.v2.service.rbac.request.DropUserReq;
import io.milvus.v2.service.rbac.request.GrantPrivilegeReqV2;
import io.milvus.v2.service.rbac.request.GrantRoleReq;
import io.milvus.v2.service.partition.request.ListPartitionsReq;
import io.milvus.v2.service.snapshot.request.CreateSnapshotReq;
import io.milvus.v2.service.snapshot.request.DropSnapshotReq;
import io.milvus.v2.service.snapshot.request.GetRestoreSnapshotStateReq;
import io.milvus.v2.service.snapshot.request.ListSnapshotsReq;
import io.milvus.v2.service.snapshot.request.RestoreSnapshotReq;
import io.milvus.v2.service.snapshot.response.RestoreSnapshotJobInfo;
import io.milvus.v2.service.utility.request.AddFileResourceReq;
import io.milvus.v2.service.utility.request.CompactReq;
import io.milvus.v2.service.utility.request.DropAliasReq;
import io.milvus.v2.service.utility.request.FlushReq;
import io.milvus.v2.service.utility.request.GetCompactionStateReq;
import io.milvus.v2.service.utility.request.GetRefreshExternalCollectionProgressReq;
import io.milvus.v2.service.utility.request.ListRefreshExternalCollectionJobsReq;
import io.milvus.v2.service.utility.request.RefreshExternalCollectionReq;
import io.milvus.v2.service.utility.request.ListAliasesReq;
import io.milvus.v2.service.utility.request.RemoveFileResourceReq;
import io.milvus.v2.service.utility.response.RefreshExternalCollectionJobInfo;
import io.milvus.v2.service.vector.request.DeleteReq;
import io.milvus.v2.service.vector.request.GetReq;
import io.milvus.v2.service.vector.request.InsertReq;
import io.milvus.v2.service.vector.request.QueryIteratorReq;
import io.milvus.v2.service.vector.request.QueryReq;
import io.milvus.v2.service.vector.request.RunAnalyzerReq;
import io.milvus.v2.service.vector.request.SearchReq;
import io.milvus.v2.service.vector.request.data.FloatVec;
import io.milvus.v2.service.vector.request.highlighter.LexicalHighlighter;
import io.milvus.v2.service.vector.request.UpsertReq;
import io.milvus.v2.service.vector.response.InsertResp;
import io.milvus.v2.service.vector.response.QueryResp;
import io.milvus.v2.service.vector.response.RunAnalyzerResp;
import io.milvus.v2.service.vector.response.SearchResp;

/** Runtime support for vecDSL programs generated for Milvus with the Milvus Java SDK. Generated by vecDSL 7. Do not edit. */
public final class MilvusRuntime {

	public static final String SDK = "io.milvus:milvus-sdk-java:3.0.12";
	public static final String SERVER_SERIES = "3.0";

	private static final int PAGE = 1000;
	/** The primary key Milvus gives an external collection (common.VirtualPKFieldName); never a field of a vecDSL record. */
	private static final String VIRTUAL_PK = "__virtual_pk__";
	private static final Gson GSON = new GsonBuilder().serializeNulls().create();
	private static final Gson PRETTY = new GsonBuilder().serializeNulls().setPrettyPrinting().create();
	private static final Pattern PLACEHOLDER = Pattern.compile("\\{([A-Za-z_][A-Za-z0-9_]*)\\}");
	private static final Pattern DURATION = Pattern.compile("^\\s*(\\d+(?:\\.\\d+)?)\\s*(ms|s|m|h|d|w)\\s*$");
	private static final Map<String, Double> DURATION_SECONDS = Map.of("ms", 0.001, "s", 1.0, "m", 60.0, "h", 3600.0,
			"d", 86400.0, "w", 604800.0);
	private static final Map<MilvusClientV2, String> SERVER_VERSIONS = new ConcurrentHashMap<>();
	private static final Map<MilvusClientV2, ConnectConfig> ENDPOINTS = new ConcurrentHashMap<>();
	private static final Gson NUMBERS = new GsonBuilder().setObjectToNumberStrategy(ToNumberPolicy.LONG_OR_DOUBLE).create();
	private static final HttpClient HTTP = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();
	private static final Random RANDOM = new Random();
	public static final String ANALYZER_PROBE = "vecDSL Analyzer CHECK";

	private MilvusRuntime() {
	}

	public static final class UnsupportedFeature extends UnsupportedOperationException {
		private static final long serialVersionUID = 1L;

		UnsupportedFeature(String message) {
			super(message);
		}
	}

	public static UnsupportedFeature unsupported(String vendor, String feature) {
		return new UnsupportedFeature(feature + " is not supported for target " + vendor);
	}

	// ------------------------------------------------------------- values

	// BEGIN D32 values (SDK-free: the result values of SPEC 9.3 and the canonical keys of introspection, D32)

	private static final int DIGITS = 6;

	/**
	 * Result values in one form for every host language (D32): floats rounded once, at the end, to six fraction digits
	 * (half to even on the exact binary value), integral floats as integers; lists and maps item by item (keys kept).
	 */
	public static Object round(Object item) {
		if (item instanceof Float || item instanceof Double) {
			double number = ((Number) item).doubleValue();
			if (!Double.isFinite(number)) {
				return number;
			}
			double rounded = new BigDecimal(number).setScale(DIGITS, RoundingMode.HALF_EVEN).doubleValue();
			return rounded == Math.rint(rounded) && Math.abs(rounded) < 1e15 ? (Object) (long) rounded : (Object) rounded;
		}
		if (item instanceof List<?> items) {
			List<Object> result = new ArrayList<>(items.size());
			items.forEach(entry -> result.add(round(entry)));
			return result;
		}
		if (item instanceof SortedMap<?, ?> map) {
			SortedMap<Object, Object> result = new TreeMap<>();
			map.forEach((key, entry) -> result.put(key, round(entry)));
			return result;
		}
		if (item instanceof Map<?, ?> map) {
			Map<Object, Object> result = new LinkedHashMap<>();
			map.forEach((key, entry) -> result.put(key, round(entry)));
			return result;
		}
		return item;
	}

	/** Rows of a result with their values rounded (round keeps the shape: a list of maps stays one). */
	@SuppressWarnings("unchecked")
	public static List<Map<String, Object>> roundRows(List<Map<String, Object>> rows) {
		return (List<Map<String, Object>>) round(rows);
	}

	/** The fields of a record; the SDK gives the value of a json field as an object of Gson, a caller gets maps, lists, text and numbers. */
	private static Map<String, Object> values(Map<String, Object> entity) {
		Map<String, Object> result = new LinkedHashMap<>(entity);
		result.replaceAll((name, value) -> value instanceof JsonElement json ? NUMBERS.fromJson(json, Object.class) : value);
		return result;
	}

	/**
	 * An SDK answer as a JSON value (D32): maps, lists, text, numbers, booleans and null only. An SDK object becomes the map
	 * of its fields, an enum its name, a JDK value (a time, a URI) its text; never the text of an object such as
	 * "DescribeCollectionResp{...}".
	 */
	public static Object jsonOf(Object item) {
		return jsonOf(item, new IdentityHashMap<>(), 0);
	}

	private static Object jsonOf(Object item, Map<Object, Boolean> seen, int depth) {
		if (item == null || item instanceof String || item instanceof Boolean || item instanceof Number) {
			return item;
		}
		if (item instanceof Character || item instanceof CharSequence) {
			return item.toString();
		}
		if (item instanceof Enum<?> constant) {
			return constant.name();
		}
		if (depth > 32 || seen.containsKey(item)) {
			return null;
		}
		seen.put(item, Boolean.TRUE);
		try {
			if (item instanceof Map<?, ?> map) {
				Map<String, Object> result = new LinkedHashMap<>();
				map.forEach((key, entry) -> result.put(String.valueOf(key), jsonOf(entry, seen, depth + 1)));
				return result;
			}
			if (item instanceof Iterable<?> items) {
				List<Object> result = new ArrayList<>();
				items.forEach(entry -> result.add(jsonOf(entry, seen, depth + 1)));
				return result;
			}
			if (item.getClass().isArray()) {
				List<Object> result = new ArrayList<>();
				for (int i = 0; i < java.lang.reflect.Array.getLength(item); i++) {
					result.add(jsonOf(java.lang.reflect.Array.get(item, i), seen, depth + 1));
				}
				return result;
			}
			if (item.getClass().getName().startsWith("java.")) {
				return item.toString(); // a JDK value type (java.time, java.net.URI, java.util.UUID): its text is its value
			}
			Map<String, Object> result = new LinkedHashMap<>();
			for (Class<?> type = item.getClass(); type != null && type != Object.class; type = type.getSuperclass()) {
				for (Field field : type.getDeclaredFields()) {
					int modifiers = field.getModifiers();
					if (Modifier.isStatic(modifiers) || Modifier.isTransient(modifiers) || field.isSynthetic()
							|| result.containsKey(field.getName())) {
						continue;
					}
					try {
						field.setAccessible(true);
						result.put(field.getName(), jsonOf(field.get(item), seen, depth + 1));
					} catch (IllegalAccessException | InaccessibleObjectException | SecurityException e) {
						// a field the module system keeps closed is left out
					}
				}
			}
			return result;
		} finally {
			seen.remove(item);
		}
	}

	private static Object first(Map<?, ?> map, String... keys) {
		for (String key : keys) {
			if (map.get(key) != null) {
				return map.get(key);
			}
		}
		return null;
	}

	private static Long integerOf(Object item) {
		if (item == null || "".equals(item)) {
			return null;
		}
		return item instanceof Number number ? number.longValue() : Long.valueOf(item.toString().trim());
	}

	private static String textOf(Object item) {
		if (item == null) {
			return null;
		}
		if (item instanceof Double || item instanceof Float) {
			double number = ((Number) item).doubleValue();
			return number == Math.rint(number) ? String.valueOf((long) number) : String.valueOf(number);
		}
		return item.toString();
	}

	private static boolean flagOf(Object item) {
		return item instanceof Boolean flag ? flag : item != null && item.toString().equalsIgnoreCase("true");
	}

	private static String typeOf(Object item) {
		if (item == null || "".equals(item)) {
			return null;
		}
		String name = item.toString();
		return name.equals("None") || name.equals("Unknown") || name.equals("INVALID") ? null : name;
	}

	private static String upperOf(Object item) {
		String name = typeOf(item);
		return name == null ? null : name.toUpperCase();
	}

	private static Map<?, ?> mapOf(Object item) {
		return item instanceof Map<?, ?> map ? map : Map.of();
	}

	private static List<?> listOf(Object item) {
		return item instanceof List<?> list ? list : List.of();
	}

	private static List<String> textsOf(Object item) {
		List<String> result = new ArrayList<>();
		listOf(item).forEach(entry -> result.add(String.valueOf(entry)));
		return result;
	}

	private static List<Map<String, Object>> sortedBy(List<Map<String, Object>> items, String key) {
		List<Map<String, Object>> result = new ArrayList<>(items);
		result.sort(Comparator.comparing(item -> String.valueOf(item.get(key))));
		return result;
	}

	/**
	 * The canonical keys of one index description (the Java SDK's IndexDesc as JSON): index, field, type, metric, the
	 * declared parameters as a flat map of text, state, and the row counts of the build (D32).
	 */
	public static Map<String, Object> indexView(Map<?, ?> info) {
		SortedMap<String, Object> params = new TreeMap<>();
		mapOf(info.get("extraParams")).forEach((key, value) -> {
			if (!"mmap.enabled".equals(key)) {
				params.put(String.valueOf(key), textOf(value));
			}
		});
		Object state = first(info, "indexState", "state");
		return args("index", first(info, "indexName"), "field", first(info, "fieldName"), "type", upperOf(first(info, "indexType")),
				"metric", upperOf(first(info, "metricType")), "params", new LinkedHashMap<>(params),
				"state", state == null ? null : state.toString().toLowerCase(), "total_rows", integerOf(first(info, "totalRows")),
				"indexed_rows", integerOf(first(info, "indexedRows")), "pending_index_rows", integerOf(first(info, "pendingIndexRows")));
	}

	private static Map<String, Object> fieldView(Map<?, ?> field) {
		String kind = typeOf(first(field, "dataType"));
		boolean text = "VarChar".equals(kind) || "String".equals(kind) || "Array".equals(kind);
		return args("name", first(field, "name"), "type", kind, "element", typeOf(first(field, "elementType")),
				"primary", flagOf(first(field, "isPrimaryKey", "primaryKey")), "nullable", flagOf(first(field, "isNullable", "nullable")),
				"dim", integerOf(first(field, "dimension")), "maxLength", text ? integerOf(first(field, "maxLength")) : null,
				"maxCapacity", "Array".equals(kind) ? integerOf(first(field, "maxCapacity")) : null,
				"analyzer", flagOf(first(field, "enableAnalyzer")), "match", flagOf(first(field, "enableMatch")));
	}

	/** The canonical keys of a collection description (the Java SDK's DescribeCollectionResp as JSON, D32). */
	public static Map<String, Object> collectionView(Map<?, ?> collection) {
		Map<?, ?> schema = mapOf(collection.get("collectionSchema"));
		List<Map<String, Object>> fields = new ArrayList<>();
		listOf(schema.get("fieldSchemaList")).forEach(field -> fields.add(fieldView(mapOf(field))));
		List<Map<String, Object>> functions = new ArrayList<>();
		listOf(schema.get("functionList")).forEach(item -> {
			Map<?, ?> function = mapOf(item);
			functions.add(args("name", function.get("name"), "type", typeOf(first(function, "functionType", "type")),
					"input", textsOf(function.get("inputFieldNames")), "output", textsOf(function.get("outputFieldNames"))));
		});
		List<String> aliases = textsOf(collection.get("aliases"));
		Collections.sort(aliases);
		return args("name", first(collection, "collectionName"), "description", collection.get("description"), "aliases", aliases,
				"ttlSeconds", integerOf(mapOf(collection.get("properties")).get("collection.ttl.seconds")),
				"fields", sortedBy(fields, "name"), "functions", sortedBy(functions, "name"));
	}

	/** The value of `describe` from the SDK's answers as JSON (vendor: collection, and stats and indexes when asked for). */
	public static Map<String, Object> describeView(Map<String, Object> vendor) {
		Map<String, Object> result = args("collection", collectionView(mapOf(vendor.get("collection"))));
		if (vendor.containsKey("stats")) {
			Map<?, ?> stats = mapOf(vendor.get("stats"));
			Object count = stats.get("numOfEntities");
			result.put("count", integerOf(count != null ? count : mapOf(stats.get("stats")).get("row_count")));
		}
		if (vendor.containsKey("indexes")) {
			List<Map<String, Object>> indexes = new ArrayList<>();
			mapOf(vendor.get("indexes")).values().forEach(response -> {
				List<?> descriptions = listOf(mapOf(response).get("indexDescriptions"));
				indexes.add(indexView(mapOf(descriptions.isEmpty() ? response : descriptions.get(0))));
			});
			result.put("indexes", sortedBy(indexes, "index"));
		}
		result.put("vendor", vendor);
		return result;
	}

	// END D32 values

	public static Map<String, Object> args(Object... pairs) {
		Map<String, Object> result = new LinkedHashMap<>();
		for (int i = 0; i < pairs.length; i += 2) {
			result.put((String) pairs[i], pairs[i + 1]);
		}
		return result;
	}

	public static Map<String, String> strings(Map<String, Object> values) {
		Map<String, String> result = new LinkedHashMap<>();
		values.forEach((key, value) -> result.put(key, value instanceof String s ? s : GSON.toJson(value)));
		return result;
	}

	public static String json(Object value) {
		return GSON.toJson(value);
	}

	public static String toJson(Object value) {
		return PRETTY.toJson(value);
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

	public static List<String> texts(Object value) {
		return ((Collection<?>) value).stream().map(String::valueOf).toList();
	}

	@SuppressWarnings("unchecked")
	public static List<Map<String, Object>> records(Object value) {
		return (List<Map<String, Object>>) value;
	}

	public static List<Float> floats(Object value) {
		if (value instanceof float[] array) {
			List<Float> result = new ArrayList<>(array.length);
			for (float item : array) {
				result.add(item);
			}
			return result;
		}
		return ((Collection<?>) value).stream().map(item -> ((Number) item).floatValue()).toList();
	}

	public static SortedMap<Long, Float> sparse(long[] indexes, float[] weights) {
		SortedMap<Long, Float> result = new TreeMap<>();
		for (int i = 0; i < indexes.length; i++) {
			result.put(indexes[i], weights[i]);
		}
		return result;
	}

	public static SortedMap<Long, Float> sparseMap(Object value) {
		SortedMap<Long, Float> result = new TreeMap<>();
		((Map<?, ?>) value).forEach((key, weight) -> result.put(Long.valueOf(key.toString()), ((Number) weight).floatValue()));
		return result;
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
		return value == null || value.isEmpty() ? fallback : value;
	}

	// ------------------------------------------------------------- connection

	/** Opens a client, waiting for a server that is still starting (for example a fresh docker compose up). */
	public static MilvusClientV2 connect(ConnectConfig config) {
		long deadline = System.currentTimeMillis()
				+ (long) (Double.parseDouble(envOr("VECDSL_CONNECT_TIMEOUT", "120")) * 1000);
		while (true) {
			try {
				MilvusClientV2 client = new MilvusClientV2(config);
				client.getServerVersion();
				ENDPOINTS.put(client, config);
				return client;
			} catch (RuntimeException e) {
				if (System.currentTimeMillis() >= deadline) {
					throw e;
				}
				sleep(2000);
			}
		}
	}

	public static String serverVersion(MilvusClientV2 client) {
		return SERVER_VERSIONS.computeIfAbsent(client, MilvusClientV2::getServerVersion);
	}

	public static boolean isLite(MilvusClientV2 client) {
		return serverVersion(client).startsWith("milvus_lite");
	}

	public static String checkServer(MilvusClientV2 client) {
		String found = serverVersion(client);
		List<Integer> expected = versionTuple(SERVER_SERIES);
		List<Integer> actual = versionTuple(found);
		if (!isLite(client) && !actual.subList(0, Math.min(actual.size(), expected.size())).equals(expected)) {
			System.err.println("warning: program generated for Milvus " + SERVER_SERIES + ".x is connected to Milvus " + found);
		}
		return found;
	}

	public static void requireServer(MilvusClientV2 client, String feature) {
		if (isLite(client)) {
			throw unsupported("milvus-lite", feature);
		}
	}

	public static void useDatabase(MilvusClientV2 client, String name) {
		try {
			client.useDatabase(name);
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			throw new IllegalStateException("interrupted while switching to database " + name, e);
		}
	}

	private static List<Integer> versionTuple(String text) {
		List<Integer> parts = new ArrayList<>();
		for (String token : text.replaceFirst("^v", "").split("[.+\\-]")) {
			if (!token.matches("\\d+")) {
				break;
			}
			parts.add(Integer.parseInt(token));
		}
		return parts;
	}

	private static void sleep(long milliseconds) {
		try {
			Thread.sleep(milliseconds);
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			throw new IllegalStateException(e);
		}
	}

	// ------------------------------------------------------------- filters and scores

	public static String lit(Object value) {
		if (value instanceof Boolean b) {
			return b ? "true" : "false";
		}
		if (value instanceof Number || value instanceof String) {
			return GSON.toJson(value);
		}
		if (value instanceof Collection<?> items) {
			return items.stream().map(MilvusRuntime::lit).collect(Collectors.joining(", ", "[", "]"));
		}
		throw new IllegalArgumentException("cannot use " + value + " in a Milvus filter expression");
	}

	public static String expr(String template, Map<String, Object> values) {
		Matcher matcher = PLACEHOLDER.matcher(template);
		StringBuilder out = new StringBuilder();
		while (matcher.find()) {
			String name = matcher.group(1);
			matcher.appendReplacement(out, Matcher.quoteReplacement(values.containsKey(name) ? lit(values.get(name)) : matcher.group()));
		}
		return matcher.appendTail(out).toString();
	}

	public static double timeValue(Map<String, Object> args) {
		Object value = args.get("value");
		if (value instanceof Number n) {
			return n.doubleValue();
		}
		String text = value.toString().trim();
		if (text.equals("now")) {
			return System.currentTimeMillis() / 1000.0;
		}
		Matcher duration = DURATION.matcher(text);
		if (duration.matches()) {
			return Double.parseDouble(duration.group(1)) * DURATION_SECONDS.get(duration.group(2));
		}
		try {
			return OffsetDateTime.parse(text).toEpochSecond();
		} catch (DateTimeParseException e) {
			return LocalDateTime.parse(text).toEpochSecond(ZoneOffset.UTC);
		}
	}

	public static double similarity(String metric, double distance) {
		return switch (metric) {
		case "L2" -> -Math.sqrt(Math.max(distance, 0));
		case "HAMMING" -> -distance;
		case "JACCARD" -> 1 - distance;
		default -> distance;
		};
	}

	/**
	 * The Milvus lexical highlighter that marks the terms of each query text in each named field (TextMatch queries,
	 * MAPPING.md note 12); the server's default tags <em> and </em> are kept.
	 */
	public static LexicalHighlighter lexicalHighlighter(Map<String, Object> args) {
		List<LexicalHighlighter.HighlightQuery> queries = new ArrayList<>();
		for (String field : texts(args.get("fields"))) {
			for (String text : texts(args.get("texts"))) {
				queries.add(new LexicalHighlighter.HighlightQuery("TextMatch", field, text));
			}
		}
		return LexicalHighlighter.builder().highlightQueries(queries).build();
	}

	private static Map<String, Object> fragments(SearchResp.SearchResult hit, List<String> fields) {
		Map<String, Object> result = new LinkedHashMap<>();
		Map<String, SearchResp.HighlightResult> marked = hit.getHighlightResults();
		for (String field : fields) {
			SearchResp.HighlightResult found = marked == null ? null : marked.get(field);
			result.put(field, found == null || found.getFragments() == null ? new ArrayList<String>() : new ArrayList<>(found.getFragments()));
		}
		return result;
	}

	/**
	 * The hits of a search with the canonical score. With highlight, each hit carries the fragments of the named fields under
	 * "highlight"; the hidden fields, which the server returns only because it highlights them, are left out (MAPPING.md
	 * note 12).
	 */
	public static List<Map<String, Object>> hits(Map<String, Object> args) {
		SearchResp results = (SearchResp) args.get("results");
		List<String> highlight = args.get("highlight") == null ? List.of() : texts(args.get("highlight"));
		List<String> hidden = args.get("hidden") == null ? List.of() : texts(args.get("hidden"));
		String metric = (String) args.get("metric");
		boolean nativeScore = Boolean.TRUE.equals(args.get("native"));
		Number maxScore = (Number) args.get("max_score");
		Number minScore = (Number) args.get("min_score");
		String primaryKey = (String) args.get("primary_key");
		// key_field: a collection derived from an external source (MAPPING.md note 15), whose hit id is the virtual key
		String keyField = (String) args.get("key_field");
		List<Map<String, Object>> rows = new ArrayList<>();
		if (results.getSearchResults().isEmpty()) {
			return rows;
		}
		for (SearchResp.SearchResult hit : results.getSearchResults().get(0)) {
			double score = nativeScore ? hit.getScore() : similarity(metric, hit.getScore());
			if (maxScore != null && score > maxScore.doubleValue() || minScore != null && score < minScore.doubleValue()) {
				continue;
			}
			Map<String, Object> entity = values(hit.getEntity());
			Map<String, Object> row = new LinkedHashMap<>();
			row.put("id", keyField == null ? hit.getId() : entity.get(keyField));
			row.put("score", score);
			entity.forEach((key, value) -> {
				if (!key.equals(primaryKey) && !key.equals(keyField) && !key.equals(VIRTUAL_PK) && !hidden.contains(key)) {
					row.put(key, value);
				}
			});
			if (!highlight.isEmpty()) {
				row.put("highlight", fragments(hit, highlight));
			}
			rows.add(row);
		}
		// exact: the candidate window of the shared module, which rounds once at the end
		return Boolean.TRUE.equals(args.get("exact")) ? rows : roundRows(rows);
	}

	/**
	 * The groups of a grouping search in the order of their best hits; Milvus returns the hits of every group in one list. path
	 * leads to the group value in a hit; hidden drops the group field, which the output does not name.
	 */
	public static List<Map<String, Object>> grouped(Map<String, Object> args) {
		List<String> path = texts(args.get("path"));
		Map<String, Map<String, Object>> groups = new LinkedHashMap<>();
		for (Map<String, Object> hit : records(args.get("hits"))) {
			Object value = hit;
			for (String name : path) {
				value = value instanceof Map<?, ?> fields ? fields.get(name) : null;
			}
			Object group = value;
			Map<String, Object> row = new LinkedHashMap<>(hit);
			if (Boolean.TRUE.equals(args.get("hidden"))) {
				row.remove(path.get(0));
			}
			records(groups.computeIfAbsent(json(group), key -> args("group", group, "hits", new ArrayList<>())).get("hits")).add(row);
		}
		return new ArrayList<>(groups.values());
	}

	/** Aggregations that compare values or count them, and never calculate with them. */
	private static final Set<String> COMPARED = Set.of("count", "distinct_count", "cardinality", "min", "max", "terms", "facet");

	/**
	 * The shared module over the candidates. It compares numbers as binary64, which takes neighbouring whole numbers beyond 2^53 - 1
	 * for one, so each whole number that large in a key or a field gets a stand-in for the call: 2^53 and up in steps of 2, exact as
	 * binary64 and in the order of the values. What needs the value itself (a sum, a boost by the value) is an error.
	 */
	private static Object shaped(List<Map<String, Object>> candidates, Map<String, Object> spec) {
		Set<String> wide = new HashSet<>();
		TreeSet<Long> large = new TreeSet<>();
		Set<Double> decimals = new HashSet<>();
		boolean wideKeys = false;
		for (Map<String, Object> candidate : candidates) {
			wideKeys |= collect(candidate.get("key"), large, decimals);
			for (Map.Entry<?, ?> field : ((Map<?, ?>) candidate.get("fields")).entrySet()) {
				if (!(candidate.get("vectors") instanceof Map<?, ?> vectors && vectors.containsKey(field.getKey())) && collect(field.getValue(), large, decimals)) {
					wide.add((String) field.getKey());
				}
			}
		}
		if (large.isEmpty()) {
			return Shapes.shape(candidates, spec);
		}
		List<Object> functions = spec.get("boost") instanceof Map<?, ?> boost && boost.get("functions") instanceof List<?> listed ? new ArrayList<>(listed) : List.of();
		if (spec.get("aggregations") instanceof List<?> aggregations) {
			for (Object aggregation : aggregations) {
				if (!COMPARED.contains(((Map<?, ?>) aggregation).get("kind"))) {
					refuseWide(wide, ((Map<?, ?>) aggregation).get("field"), String.valueOf(((Map<?, ?>) aggregation).get("kind")));
				}
			}
		}
		functions.forEach(function -> refuseWide(wide, ((Map<?, ?>) function).get("field"), "a boost"));
		Map<String, Object> exact = new LinkedHashMap<>(spec);
		String cursor = String.valueOf(spec.get("cursor")).strip();
		if (wideKeys && cursor.matches("-?[0-9]{1,19}") && new BigInteger(cursor).bitLength() < 64) {
			exact.put("cursor", new BigInteger(cursor).longValue());
			collect(exact.get("cursor"), large, decimals);
		}
		tests(functions, wide, test -> collect(test, large, decimals));
		Map<Long, Long> standIns = new HashMap<>();
		Map<Long, Long> values = new HashMap<>();
		long next = 1L << 53;
		for (Long number : Stream.concat(large.tailSet(0L).stream(), large.headSet(0L, false).descendingSet().stream()).toList()) {
			while (decimals.contains((double) next) || decimals.contains((double) -next)) {
				next += 2;
			}
			standIns.put(number, number < 0 ? -next : next);
			values.put(number < 0 ? -next : next, number);
			next += 2;
		}
		exact.put("cursor", replaced(exact.get("cursor"), standIns));
		if (!functions.isEmpty()) {
			Map<Object, Object> boost = new LinkedHashMap<>((Map<?, ?>) spec.get("boost"));
			boost.put("functions", tests(functions, wide, test -> replaced(test, standIns)));
			exact.put("boost", boost);
		}
		List<Map<String, Object>> changed = new ArrayList<>();
		for (Map<String, Object> candidate : candidates) {
			Map<String, Object> copy = new LinkedHashMap<>(candidate);
			copy.put("key", replaced(candidate.get("key"), standIns));
			Map<Object, Object> fields = new LinkedHashMap<>((Map<?, ?>) candidate.get("fields"));
			wide.forEach(name -> fields.computeIfPresent(name, (field, value) -> replaced(value, standIns)));
			copy.put("fields", fields);
			changed.add(copy);
		}
		return replaced(Shapes.shape(changed, exact), values);
	}

	/** Adds the whole numbers from 2^53 up in a value to large and its other numbers from there to decimals; whether it holds one. */
	private static boolean collect(Object value, Set<Long> large, Set<Double> decimals) {
		if (value instanceof Long number) {
			return (number >= 1L << 53 || number <= -(1L << 53)) && (large.add(number) || true);
		}
		if (value instanceof Double number && Math.abs(number) >= 1L << 53) {
			decimals.add(number);
		}
		boolean found = false;
		for (Object item : value instanceof Map<?, ?> entries ? entries.values() : value instanceof Collection<?> items ? items : List.of()) {
			found |= collect(item, large, decimals);
		}
		return found;
	}

	private static void refuseWide(Set<String> wide, Object path, String kind) {
		if (path instanceof List<?> names && wide.contains(names.get(0))) {
			throw unsupported("milvus", kind + " over the field " + String.join(".", names.stream().map(String::valueOf).toList())
					+ ", which holds whole numbers beyond 9007199254740991 that a 64-bit floating point number would round,");
		}
	}

	/** Boost functions with the operands of each test on a wide field changed. */
	private static Object tests(Object condition, Set<String> wide, Function<Object, Object> change) {
		if (condition instanceof List<?> parts) {
			List<Object> result = new ArrayList<>();
			parts.forEach(part -> result.add(tests(part, wide, change)));
			return result;
		}
		if (!(condition instanceof Map<?, ?> entries)) {
			return condition;
		}
		boolean test = entries.containsKey("op") && entries.get("field") instanceof List<?> path && wide.contains(path.get(0));
		Map<Object, Object> result = new LinkedHashMap<>();
		entries.forEach((name, value) -> result.put(name, test && (name.equals("value") || name.equals("upper")) ? change.apply(value) : tests(value, wide, change)));
		return result;
	}

	private static Object replaced(Object value, Map<Long, Long> by) {
		if (value instanceof Map<?, ?> entries) {
			Map<Object, Object> result = new LinkedHashMap<>();
			entries.forEach((name, entry) -> result.put(name, replaced(entry, by)));
			return result;
		}
		if (value instanceof Collection<?> items) {
			List<Object> result = new ArrayList<>();
			items.forEach(item -> result.add(replaced(item, by)));
			return result;
		}
		return value instanceof Long number ? by.getOrDefault(number, number) : value;
	}

	/**
	 * The result-shape clauses over a candidate window by the shared module Shapes (MAPPING.md note 6): each hit or scroll row
	 * becomes a candidate {key, score, fields, vectors}; its fields hold the key and the other fields, the stored vectors it
	 * carries go to vectors and stay among the fields only where the output names them.
	 */
	@SuppressWarnings("unchecked")
	public static Object shape(Map<String, Object> args) {
		Map<String, Object> spec = (Map<String, Object>) args.get("spec");
		List<Map<String, Object>> candidates = (List<Map<String, Object>>) args.get("candidates");
		List<String> carried = (List<String>) args.get("vectors");
		String key = (String) spec.get("keyField");
		List<String> listed = (List<String>) spec.get("output");
		// the records of a scroll have no score, so a field may have these names
		boolean scored = !spec.containsKey("score") || spec.get("score") != null;
		List<Map<String, Object>> items = new ArrayList<>();
		for (Map<String, Object> record : candidates) {
			Map<String, Object> fields = new LinkedHashMap<>();
			record.forEach((name, value) -> {
				if (!(scored && (name.equals("score") || name.equals("highlight"))) && (!carried.contains(name) || (listed != null && listed.contains(name)))) {
					fields.put(name, value);
				}
			});
			Map<String, Object> stored = new LinkedHashMap<>();
			for (String name : carried) {
				if (record.containsKey(name)) {
					stored.put(name, record.get(name));
				}
			}
			Map<String, Object> item = new LinkedHashMap<>();
			item.put("key", record.get(key));
			item.put("score", scored ? record.get("score") : null);
			item.put("fields", fields);
			item.put("vectors", stored);
			item.put("highlight", scored ? record.get("highlight") : null);
			items.add(item);
		}
		try {
			return shaped(items, spec);
		} catch (Shapes.UnsupportedShape error) {
			throw unsupported("milvus", error.getMessage());
		}
	}

	// ------------------------------------------------------------- data

	/**
	 * The fragments of the named fields for the hits of a hybrid search, whose request has no highlighter (MAPPING.md note
	 * 12): one search over the dense field with the hits' keys as filter and limit, so that it returns exactly those records
	 * whatever the query vector, highlights the query texts in them; a hit without a match gets empty lists.
	 */
	@SuppressWarnings("unchecked")
	public static List<Map<String, Object>> highlightHits(MilvusClientV2 client, Map<String, Object> args) {
		List<Map<String, Object>> rows = (List<Map<String, Object>>) args.get("rows");
		String key = args.get("key") == null ? "id" : (String) args.get("key");
		List<String> fields = texts(args.get("fields"));
		List<Object> keys = rows.stream().map(row -> row.get(key)).toList();
		Map<String, Map<String, Object>> marked = new LinkedHashMap<>();
		if (!keys.isEmpty()) {
			SearchResp found = client.search(SearchReq.builder().collectionName((String) args.get("collection_name"))
					.data(List.of(new FloatVec(floats(args.get("vector"))))).annsField((String) args.get("field")).limit(keys.size())
					.filter(args.get("primary_key") + " in " + lit(keys)).outputFields(List.of((String) args.get("primary_key")))
					.metricType(io.milvus.v2.common.IndexParam.MetricType.valueOf((String) args.get("metric")))
					.highlighter(lexicalHighlighter(args)).build());
			if (!found.getSearchResults().isEmpty()) {
				for (SearchResp.SearchResult hit : found.getSearchResults().get(0)) {
					marked.put(key(hit.getId()), fragments(hit, fields));
				}
			}
		}
		List<Map<String, Object>> result = new ArrayList<>();
		for (Map<String, Object> row : rows) {
			Map<String, Object> copy = new LinkedHashMap<>(row);
			Map<String, Object> highlight = marked.get(key(row.get(key)));
			if (highlight == null) {
				highlight = new LinkedHashMap<>();
				for (String field : fields) {
					highlight.put(field, new ArrayList<String>());
				}
			}
			copy.put("highlight", highlight);
			result.add(copy);
		}
		return result;
	}

	public static boolean hasCollection(MilvusClientV2 client, Map<String, Object> args) {
		return client.hasCollection(HasCollectionReq.builder().collectionName((String) args.get("collection_name")).build());
	}

	public static boolean hasDatabase(MilvusClientV2 client, Map<String, Object> args) {
		return client.listDatabases().getDatabaseNames().contains((String) args.get("db_name"));
	}

	public static List<Map<String, Object>> readRecords(Map<String, Object> args) {
		String location = (String) args.get("location");
		String path = location.startsWith("file://") ? location.substring("file://".length()) : location;
		if (path.contains("://")) {
			throw unsupported("milvus", "reading records from " + location + "; it requires server-side bulk import");
		}
		String format = (String) args.get("format");
		String kind = (format != null ? format : path.substring(path.lastIndexOf('.') + 1)).toLowerCase();
		try {
			String text = Files.readString(Path.of(path), StandardCharsets.UTF_8).trim();
			java.lang.reflect.Type rowType = new TypeToken<Map<String, Object>>() {
			}.getType();
			switch (kind) {
			case "json", "jsonl", "ndjson" -> {
				if (text.startsWith("[")) {
					return NUMBERS.fromJson(text, new TypeToken<List<Map<String, Object>>>() {
					}.getType());
				}
				List<Map<String, Object>> rows = new ArrayList<>();
				for (String line : text.split("\\R")) {
					if (!line.isBlank()) {
						rows.add(NUMBERS.fromJson(line, rowType));
					}
				}
				return rows;
			}
			case "csv" -> {
				String[] lines = text.split("\\R");
				String[] names = lines[0].split(",");
				List<Map<String, Object>> rows = new ArrayList<>();
				for (int i = 1; i < lines.length; i++) {
					String[] cells = lines[i].split(",", -1);
					Map<String, Object> row = new LinkedHashMap<>();
					for (int c = 0; c < names.length; c++) {
						row.put(names[c], c < cells.length ? cells[c] : null);
					}
					rows.add(row);
				}
				return rows;
			}
			default -> throw unsupported("milvus", "record format " + kind);
			}
		} catch (IOException e) {
			throw new UncheckedIOException(e);
		}
	}

	private static List<JsonObject> jsonRows(List<Map<String, Object>> rows) {
		return rows.stream().map(row -> GSON.toJsonTree(row).getAsJsonObject()).toList();
	}

	private static List<Map<String, Object>> withDefaults(List<Map<String, Object>> rows, Map<String, Object> defaults) {
		List<Map<String, Object>> result = new ArrayList<>();
		for (Map<String, Object> row : rows) {
			Map<String, Object> merged = new LinkedHashMap<>();
			if (defaults != null) {
				merged.putAll(defaults);
			}
			merged.putAll(row);
			result.add(merged);
		}
		return result;
	}

	private static <T> List<List<T>> batches(List<T> items, int size) {
		List<List<T>> result = new ArrayList<>();
		for (int start = 0; start < items.size(); start += size) {
			result.add(items.subList(start, Math.min(items.size(), start + size)));
		}
		return result;
	}

	private static int batchSize(Map<String, Object> args) {
		Object size = args.get("batch_size");
		return size == null ? PAGE : ((Number) size).intValue();
	}

	@SuppressWarnings("unchecked")
	private static List<Map<String, Object>> rows(Map<String, Object> args) {
		return (List<Map<String, Object>>) args.get("rows");
	}

	@SuppressWarnings("unchecked")
	private static List<Object> objects(Object value) {
		return value == null ? null : new ArrayList<>((Collection<Object>) value);
	}

	@SuppressWarnings("unchecked")
	private static List<String> names(Object value) {
		return value == null ? null : (List<String>) value;
	}

	private static String key(Object value) {
		return value instanceof Number n && n.doubleValue() == Math.rint(n.doubleValue()) ? String.valueOf(n.longValue())
				: String.valueOf(value);
	}

	/** The records of the keys, their values rounded at the end (D32); the runtime's own reads use fetchRows. */
	public static List<Map<String, Object>> getRows(MilvusClientV2 client, Map<String, Object> args) {
		return roundRows(args.get("key_field") == null ? fetchRows(client, args) : fetchBySourceKey(client, args));
	}

	/**
	 * The records of the keys of a collection derived from an external source (MAPPING.md note 15): Milvus gets by its
	 * virtual primary key, so they are queried by the source-backed key, in the order of the keys asked for.
	 */
	private static List<Map<String, Object>> fetchBySourceKey(MilvusClientV2 client, Map<String, Object> args) {
		String keyField = (String) args.get("key_field");
		List<Object> ids = objects(args.get("ids"));
		QueryReq.QueryReqBuilder request = QueryReq.builder().collectionName((String) args.get("collection_name"))
				.filter(keyField + " in " + lit(ids)).outputFields(names(args.get("output_fields")));
		if (args.get("consistency_level") != null) {
			request.consistencyLevel((ConsistencyLevel) args.get("consistency_level"));
		}
		if (args.get("partition_names") != null) {
			request.partitionNames(names(args.get("partition_names")));
		}
		Map<String, Map<String, Object>> found = new LinkedHashMap<>();
		for (QueryResp.QueryResult result : client.query(request.build()).getQueryResults()) {
			Map<String, Object> record = values(result.getEntity());
			record.remove(VIRTUAL_PK);
			found.putIfAbsent(key(record.get(keyField)), record);
		}
		List<Map<String, Object>> rows = new ArrayList<>();
		for (Object id : ids) {
			if (found.containsKey(key(id))) {
				rows.add(found.get(key(id)));
			}
		}
		return rows;
	}

	private static List<Map<String, Object>> fetchRows(MilvusClientV2 client, Map<String, Object> args) {
		if (args.get("consistency_level") != null) {
			return queryByIds(client, args);
		}
		GetReq.GetReqBuilder request = GetReq.builder().collectionName((String) args.get("collection_name"))
				.ids(objects(args.get("ids"))).outputFields(names(args.get("output_fields")));
		if (args.get("partition_names") != null) {
			request.partitionNames(names(args.get("partition_names")));
		}
		return client.get(request.build()).getGetResults().stream().map(QueryResp.QueryResult::getEntity)
				.map(MilvusRuntime::values).toList();
	}

	/** GetReq has no consistency level; the same QueryRequest by primary keys is sent through QueryReq, as pymilvus and Node do. */
	private static List<Map<String, Object>> queryByIds(MilvusClientV2 client, Map<String, Object> args) {
		QueryReq.QueryReqBuilder request = QueryReq.builder().collectionName((String) args.get("collection_name"))
				.ids(objects(args.get("ids"))).outputFields(names(args.get("output_fields")))
				.consistencyLevel((ConsistencyLevel) args.get("consistency_level"));
		if (args.get("partition_names") != null) {
			request.partitionNames(names(args.get("partition_names")));
		}
		return client.query(request.build()).getQueryResults().stream().map(QueryResp.QueryResult::getEntity)
				.map(MilvusRuntime::values).toList();
	}

	private static Set<String> existingIds(MilvusClientV2 client, String collection, String primaryKey, List<Object> ids) {
		Set<String> found = new HashSet<>();
		for (List<Object> chunk : batches(ids, PAGE)) {
			for (Map<String, Object> row : fetchRows(client, args("collection_name", collection, "ids", chunk,
					"output_fields", List.of(primaryKey)))) {
				found.add(key(row.get(primaryKey)));
			}
		}
		return found;
	}

	/**
	 * The commit interval of a growing segment's text-match index (Milvus 3.0 creates it with 200 ms): rows a growing
	 * segment received become visible to TEXT_MATCH and PHRASE_MATCH at the index's next commit and reload, which a
	 * text-match query triggers only once 200 ms have passed since the last commit.
	 */
	private static final long TEXT_COMMIT_MILLIS = 200;
	private static final long TEXT_MARGIN_MILLIS = 50;
	private static final Set<String> TEXT_WRITTEN = ConcurrentHashMap.newKeySet();

	private static void checkLengths(Collection<Map<String, Object>> rows, Map<String, Object> args) {
		if (args.get("lengths") instanceof Map<?, ?> lengths) {
			rows.forEach(row -> checkLengths(row, lengths, ""));
		}
	}

	/** The declared max-length in characters, before anything is written: Milvus counts bytes, so its columns are wider. The limits of an
	 * array of structs are those of its sub-fields. */
	private static void checkLengths(Map<?, ?> row, Map<?, ?> lengths, String below) {
		lengths.forEach((name, limit) -> {
			for (Object item : row.get(name) instanceof Collection<?> items ? items : Collections.singletonList(row.get(name))) {
				if (limit instanceof Map<?, ?> members) {
					if (item instanceof Map<?, ?> element) {
						checkLengths(element, members, below + name + ".");
					}
				} else if (item instanceof String text && text.codePointCount(0, text.length()) > ((Number) limit).intValue()) {
					throw new IllegalArgumentException(below + name + " is longer than " + limit + " characters");
				}
			}
		});
	}

	/**
	 * Waits until rows this process wrote to the collection are visible to text matching: after an insert or upsert into the collection, one Strong count (it returns only once the query node
	 * holds every acknowledged row), then one commit interval of the text-match index and a margin. Without a write since
	 * the last wait it returns at once; Milvus Lite never waits.
	 */
	public static void awaitTextMatch(MilvusClientV2 client, Map<String, Object> args) {
		String collection = (String) args.get("collection_name");
		if (!TEXT_WRITTEN.remove(collection) || isLite(client)) {
			return;
		}
		client.query(QueryReq.builder().collectionName(collection).filter("").outputFields(List.of("count(*)"))
				.consistencyLevel(ConsistencyLevel.STRONG).build());
		sleep(TEXT_COMMIT_MILLIS + TEXT_MARGIN_MILLIS);
	}

	@SuppressWarnings("unchecked")
	public static Map<String, Object> insertRows(MilvusClientV2 client, Map<String, Object> args) {
		boolean generates = Boolean.TRUE.equals(args.get("auto_id"));
		String collection = (String) args.get("collection_name");
		String primaryKey = (String) args.get("primary_key");
		String onConflict = args.get("on_conflict") == null ? "error" : (String) args.get("on_conflict");
		List<Map<String, Object>> records = withDefaults(rows(args), (Map<String, Object>) args.get("defaults"));
		checkLengths(records, args);
		if (generates && records.stream().anyMatch(row -> row.containsKey(primaryKey))) {
			throw new IllegalArgumentException("a record with the key " + primaryKey
					+ " for an auto-id collection, which generates its keys; leave the key out of the record");
		}
		if (onConflict.equals("update") || onConflict.equals("replace")) {
			Map<String, Object> upsert = new LinkedHashMap<>(args);
			upsert.put("rows", records);
			upsert.remove("defaults");
			return args("insert_count", upsertRows(client, upsert).get("upsert_count"), "skipped", 0L);
		}
		List<Object> ids = records.stream().filter(row -> row.containsKey(primaryKey)).map(row -> row.get(primaryKey)).toList();
		Set<String> duplicates = ids.isEmpty() ? Set.of() : existingIds(client, collection, primaryKey, ids);
		if (!duplicates.isEmpty() && onConflict.equals("error")) {
			throw new IllegalStateException(duplicates.size() + " records already exist in " + collection + ": "
					+ duplicates.stream().limit(10).toList());
		}
		List<Map<String, Object>> fresh = records.stream().filter(row -> !duplicates.contains(key(row.get(primaryKey)))).toList();
		long inserted = 0;
		List<Object> generated = new ArrayList<>();
		for (List<Map<String, Object>> chunk : batches(fresh, batchSize(args))) {
			InsertReq.InsertReqBuilder request = InsertReq.builder().collectionName(collection).data(jsonRows(chunk));
			if (args.get("partition_name") != null) {
				request.partitionName((String) args.get("partition_name"));
			}
			InsertResp answer = client.insert(request.build());
			inserted += answer.getInsertCnt();
			generated.addAll(answer.getPrimaryKeys());
			TEXT_WRITTEN.add(collection);
		}
		Map<String, Object> result = args("insert_count", inserted, "skipped", (long) duplicates.size());
		if (generates) {
			result.put("generated_keys", generated);
		}
		return result;
	}

	@SuppressWarnings("unchecked")
	public static Map<String, Object> upsertRows(MilvusClientV2 client, Map<String, Object> args) {
		long upserted = 0;
		List<Map<String, Object>> records = withDefaults(rows(args), (Map<String, Object>) args.get("defaults"));
		checkLengths(records, args);
		for (List<Map<String, Object>> chunk : batches(records, batchSize(args))) {
			UpsertReq.UpsertReqBuilder request = UpsertReq.builder().collectionName((String) args.get("collection_name"))
					.data(jsonRows(chunk));
			if (args.get("partition_name") != null) {
				request.partitionName((String) args.get("partition_name"));
			}
			upserted += client.upsert(request.build()).getUpsertCnt();
			TEXT_WRITTEN.add((String) args.get("collection_name"));
		}
		return args("upsert_count", upserted);
	}

	private static Set<String> functionOutputs(MilvusClientV2 client, String collection) {
		CreateCollectionReq.CollectionSchema schema = client
				.describeCollection(DescribeCollectionReq.builder().collectionName(collection).build()).getCollectionSchema();
		Set<String> outputs = new HashSet<>();
		if (schema != null && schema.getFunctionList() != null) {
			schema.getFunctionList().forEach(function -> outputs.addAll(function.getOutputFieldNames()));
		}
		return outputs;
	}

	private static List<Object> arrayItems(Object value) {
		return value == null ? List.of() : new ArrayList<>((List<?>) value);
	}

	@SuppressWarnings("unchecked")
	private static List<Object> setItems(Map<String, Object> args, String name) {
		Map<String, Object> values = (Map<String, Object>) args.get("values");
		if (values == null || !values.containsKey(name)) {
			throw new IllegalArgumentException("array-append and array-remove of " + name + " need its items in 'set'");
		}
		Object value = values.get(name);
		return value instanceof List<?> list ? new ArrayList<>(list) : new ArrayList<>(java.util.Collections.singletonList(value));
	}

	@SuppressWarnings("unchecked")
	public static Map<String, Object> updateRows(MilvusClientV2 client, Map<String, Object> args) {
		String collection = (String) args.get("collection_name");
		String primaryKey = (String) args.get("primary_key");
		Map<String, Map<String, Object>> replacements = new LinkedHashMap<>();
		if (args.get("rows") != null) {
			rows(args).forEach(row -> replacements.put(key(row.get(primaryKey)), row));
		}
		checkLengths(replacements.values(), args);
		checkLengths(args.get("values") == null ? List.of() : List.of((Map<String, Object>) args.get("values")), args);
		List<Object> ids = objects(args.get("ids"));
		String filter = (String) args.get("filter");
		if ((ids == null || ids.isEmpty()) && filter == null) {
			if (replacements.isEmpty()) {
				throw new IllegalArgumentException("update requires ids, a filter or records");
			}
			ids = rows(args).stream().map(row -> row.get(primaryKey)).toList();
		}
		List<String> scope = args.get("partition_name") == null ? null : List.of((String) args.get("partition_name"));
		List<Map<String, Object>> current = ids != null && !ids.isEmpty()
				? fetchRows(client, args("collection_name", collection, "ids", ids, "output_fields", List.of("*"), "partition_names", scope))
				: scrollRows(client, args("collection_name", collection, "filter", filter, "output_fields", List.of("*"), "partition_names", scope));
		Set<String> derived = functionOutputs(client, collection);
		boolean merge = args.get("mode") == null || args.get("mode").equals("merge");
		List<Map<String, Object>> updated = new ArrayList<>();
		for (Map<String, Object> row : current) {
			Map<String, Object> merged = new LinkedHashMap<>();
			if (merge) {
				row.forEach((name, value) -> {
					if (!derived.contains(name)) {
						merged.put(name, value);
					}
				});
			} else {
				merged.put(primaryKey, row.get(primaryKey));
			}
			merged.putAll(replacements.getOrDefault(key(row.get(primaryKey)), Map.of()));
			if (args.get("values") != null) {
				merged.putAll((Map<String, Object>) args.get("values"));
			}
			if (args.get("remove") != null) {
				names(args.get("remove")).forEach(name -> merged.put(name, null));
			}
			// append and pull name array fields whose 'set' value holds items (a single value is one item): append keeps the
			// stored elements, then adds the items (a null array starts empty); pull removes every stored element equal to an
			// item, in order (MAPPING.md note 8)
			if (args.get("append") != null) {
				for (String name : names(args.get("append"))) {
					List<Object> result = new ArrayList<>(arrayItems(row.get(name)));
					result.addAll(setItems(args, name));
					merged.put(name, result);
				}
			}
			if (args.get("pull") != null) {
				for (String name : names(args.get("pull"))) {
					List<Object> items = setItems(args, name);
					List<Object> result = new ArrayList<>();
					for (Object item : arrayItems(row.get(name))) {
						if (items.stream().noneMatch(removed -> sameItem(removed, item))) {
							result.add(item);
						}
					}
					merged.put(name, result);
				}
			}
			updated.add(merged);
		}
		return upsertRows(client, args("collection_name", collection, "rows", updated, "partition_name", args.get("partition_name")));
	}

	/** Equal values, whole numbers whatever their Java type: the program writes an Integer where Milvus stores a Long. */
	private static boolean sameItem(Object left, Object right) {
		boolean whole = (left instanceof Integer || left instanceof Long) && (right instanceof Integer || right instanceof Long || right instanceof Short);
		return whole ? ((Number) left).longValue() == ((Number) right).longValue() : java.util.Objects.equals(left, right);
	}

	public static Map<String, Object> deleteRows(MilvusClientV2 client, Map<String, Object> args) {
		DeleteReq.DeleteReqBuilder request = DeleteReq.builder().collectionName((String) args.get("collection_name"));
		List<Object> ids = objects(args.get("ids"));
		if (ids != null && !ids.isEmpty()) {
			request.ids(ids);
		} else {
			request.filter(args.get("filter") == null ? "" : (String) args.get("filter"));
		}
		if (args.get("partition_name") != null) {
			request.partitionName((String) args.get("partition_name"));
		}
		return args("delete_count", client.delete(request.build()).getDeleteCnt());
	}

	/** Empties the collection; a truncation reports no number, so the records are counted first. */
	public static Map<String, Object> deleteAll(MilvusClientV2 client, Map<String, Object> args) {
		String collection = (String) args.get("collection_name");
		long total = count(client, args("collection_name", collection, "consistency_level", ConsistencyLevel.STRONG));
		client.truncateCollection(TruncateCollectionReq.builder().collectionName(collection).build());
		return args("delete_count", total);
	}

	public static long count(MilvusClientV2 client, Map<String, Object> args) {
		QueryReq.QueryReqBuilder request = QueryReq.builder().collectionName((String) args.get("collection_name"))
				.filter(args.get("filter") == null ? "" : (String) args.get("filter")).outputFields(List.of("count(*)"));
		if (args.get("partition_names") != null) {
			request.partitionNames(names(args.get("partition_names")));
		}
		if (args.get("consistency_level") != null) {
			request.consistencyLevel((ConsistencyLevel) args.get("consistency_level"));
		}
		return ((Number) client.query(request.build()).getQueryResults().get(0).getEntity().get("count(*)")).longValue();
	}

	/** The matching records, their values rounded at the end (D32); the runtime's own reads use scrollRows. */
	public static List<Map<String, Object>> scroll(MilvusClientV2 client, Map<String, Object> args) {
		List<Map<String, Object>> rows = scrollRows(client, args);
		if (args.get("key_field") != null) {
			// a collection derived from an external source (MAPPING.md note 15): its virtual key is left out
			rows.forEach(row -> row.remove(VIRTUAL_PK));
		}
		return roundRows(rows);
	}

	private static List<Map<String, Object>> scrollRows(MilvusClientV2 client, Map<String, Object> args) {
		QueryIteratorReq.QueryIteratorReqBuilder request = QueryIteratorReq.builder()
				.collectionName((String) args.get("collection_name"))
				.expr(args.get("filter") == null ? "" : (String) args.get("filter"))
				.outputFields(names(args.get("output_fields")) == null ? List.of() : names(args.get("output_fields")))
				.batchSize(PAGE);
		if (args.get("limit") != null) {
			request.limit(((Number) args.get("limit")).longValue());
		}
		if (args.get("offset") != null) {
			request.offset(((Number) args.get("offset")).longValue());
		}
		if (args.get("partition_names") != null) {
			request.partitionNames(names(args.get("partition_names")));
		}
		QueryIterator iterator = client.queryIterator(request.build());
		List<Map<String, Object>> rows = new ArrayList<>();
		try {
			while (true) {
				List<QueryResultsWrapper.RowRecord> batch = iterator.next();
				if (batch.isEmpty()) {
					return rows;
				}
				batch.forEach(record -> rows.add(new LinkedHashMap<>(record.getFieldValues())));
			}
		} finally {
			iterator.close();
		}
	}

	public static List<Float> lookupVector(MilvusClientV2 client, Map<String, Object> args) {
		String field = (String) args.get("field");
		List<Map<String, Object>> rows = fetchRows(client, args("collection_name", args.get("collection_name"), "ids",
				List.of(args.get("id")), "output_fields", List.of(field)));
		if (rows.isEmpty()) {
			throw new IllegalArgumentException("record " + args.get("id") + " not found in " + args.get("collection_name"));
		}
		return floats(rows.get(0).get(field));
	}

	public static List<Object> exampleIds(Map<String, Object> args) {
		List<Object> result = new ArrayList<>();
		for (String side : List.of("positives", "negatives")) {
			List<Object> items = objects(args.get(side));
			if (items != null) {
				items.stream().filter(item -> !(item instanceof Collection<?>)).forEach(result::add);
			}
		}
		return result;
	}

	public static List<Float> recommendVector(MilvusClientV2 client, Map<String, Object> args) {
		List<List<Float>> positive = resolve(client, args, objects(args.get("positives")));
		List<List<Float>> negative = resolve(client, args, objects(args.get("negatives")));
		if (positive.isEmpty()) {
			throw new IllegalArgumentException("recommend requires at least one positive example");
		}
		List<Float> centroid = mean(positive);
		if (negative.isEmpty()) {
			return centroid;
		}
		List<Float> anti = mean(negative);
		List<Float> result = new ArrayList<>();
		for (int i = 0; i < centroid.size(); i++) {
			result.add(2 * centroid.get(i) - anti.get(i));
		}
		return result;
	}

	private static List<List<Float>> resolve(MilvusClientV2 client, Map<String, Object> args, List<Object> items) {
		List<List<Float>> vectors = new ArrayList<>();
		if (items == null) {
			return vectors;
		}
		List<Object> keys = new ArrayList<>();
		for (Object item : items) {
			if (item instanceof Collection<?>) {
				vectors.add(floats(item));
			} else {
				keys.add(item);
			}
		}
		if (!keys.isEmpty()) {
			String field = (String) args.get("field");
			fetchRows(client, args("collection_name", args.get("collection_name"), "ids", keys, "output_fields", List.of(field)))
					.forEach(row -> vectors.add(floats(row.get(field))));
		}
		return vectors;
	}

	private static List<Float> mean(List<List<Float>> vectors) {
		List<Float> result = new ArrayList<>();
		for (int i = 0; i < vectors.get(0).size(); i++) {
			float sum = 0;
			for (List<Float> vector : vectors) {
				sum += vector.get(i);
			}
			result.add(sum / vectors.size());
		}
		return result;
	}

	private static double pairwise(String metric, List<Float> left, List<Float> right) {
		double dot = 0;
		double leftNorm = 0;
		double rightNorm = 0;
		double squared = 0;
		for (int i = 0; i < left.size(); i++) {
			dot += left.get(i) * right.get(i);
			leftNorm += left.get(i) * left.get(i);
			rightNorm += right.get(i) * right.get(i);
			squared += (left.get(i) - right.get(i)) * (left.get(i) - right.get(i));
		}
		return switch (metric) {
		case "L2" -> -Math.sqrt(squared);
		case "COSINE" -> leftNorm == 0 || rightNorm == 0 ? 0 : dot / Math.sqrt(leftNorm * rightNorm);
		case "IP" -> dot;
		default -> throw unsupported("milvus", "distance matrix for metric " + metric);
		};
	}

	public static List<Map<String, Object>> distanceMatrix(MilvusClientV2 client, Map<String, Object> args) {
		String field = (String) args.get("field");
		String primaryKey = (String) args.get("primary_key");
		String metric = (String) args.get("metric");
		long sample = args.get("sample") == null ? 100 : ((Number) args.get("sample")).longValue();
		long limit = args.get("limit") == null ? 10 : ((Number) args.get("limit")).longValue();
		QueryReq.QueryReqBuilder request = QueryReq.builder().collectionName((String) args.get("collection_name"))
				.filter(args.get("filter") == null ? "" : (String) args.get("filter"))
				.outputFields(List.of(primaryKey, field)).limit(sample);
		if (args.get("consistency_level") != null) {
			request.consistencyLevel((ConsistencyLevel) args.get("consistency_level"));
		}
		List<Map<String, Object>> rows = client.query(request.build()).getQueryResults().stream()
				.map(QueryResp.QueryResult::getEntity).toList();
		List<Map<String, Object>> result = new ArrayList<>();
		for (Map<String, Object> row : rows) {
			List<Map<String, Object>> neighbours = rows.stream()
					.filter(other -> !key(other.get(primaryKey)).equals(key(row.get(primaryKey))))
					.map(other -> args("id", other.get(primaryKey), "score", pairwise(metric, floats(row.get(field)), floats(other.get(field)))))
					.sorted(Comparator.comparingDouble((Map<String, Object> entry) -> (Double) entry.get("score")).reversed())
					.limit(limit).toList();
			result.add(args("id", row.get(primaryKey), "neighbours", neighbours));
		}
		return roundRows(result);
	}

	// ------------------------------------------------------------- operations

	public static Map<String, Object> compact(MilvusClientV2 client, Map<String, Object> args) {
		Long id = client.compact(CompactReq.builder().collectionName((String) args.get("collection_name")).build()).getCompactionID();
		if (Boolean.FALSE.equals(args.get("wait"))) {
			return args("compaction_id", id);
		}
		while (true) {
			String state = client.getCompactionState(GetCompactionStateReq.builder().compactionID(id).build()).getState().name();
			if (state.equalsIgnoreCase("Completed")) {
				return args("compaction_id", id, "state", state);
			}
			sleep(1000);
		}
	}

	/**
	 * Waits for an index build; the value is the index's canonical keys and the SDK's description as JSON in "vendor"
	 * (D32), the same keys as the Python and TypeScript runtimes.
	 */
	@SuppressWarnings("unchecked")
	public static Map<String, Object> awaitIndex(MilvusClientV2 client, Map<String, Object> args) {
		String collection = (String) args.get("collection_name");
		String index = (String) args.get("index_name");
		String until = args.get("until") == null ? "ready" : (String) args.get("until");
		Long deadline = args.get("timeout") == null ? null
				: System.currentTimeMillis() + (long) (((Number) args.get("timeout")).doubleValue() * 1000);
		while (true) {
			DescribeIndexResp.IndexDesc info;
			try {
				info = client.describeIndex(DescribeIndexReq.builder().collectionName(collection).indexName(index).build())
						.getIndexDescriptions().get(0);
			} catch (RuntimeException e) {
				info = client.describeIndex(DescribeIndexReq.builder().collectionName(collection)
						.fieldName((String) args.get("field_name")).build()).getIndexDescriptions().get(0);
			}
			String state = String.valueOf(info.getIndexState()).toLowerCase();
			Map<String, Object> vendor = (Map<String, Object>) jsonOf(info);
			Map<String, Object> result = indexView(vendor);
			result.put("vendor", vendor);
			if (state.contains("fail")) {
				if (until.equals("failed")) {
					return result;
				}
				throw new IllegalStateException("index " + index + " on " + collection + " failed: " + info.getIndexFailedReason());
			}
			if (until.equals("pending") || until.equals("building") || (state.equals("finished") && info.getPendingIndexRows() == 0)) {
				return result;
			}
			if (deadline != null && System.currentTimeMillis() > deadline) {
				throw new IllegalStateException("index " + index + " on " + collection + " not ready within " + args.get("timeout") + " s");
			}
			sleep(1000);
		}
	}

	/**
	 * The collection's canonical keys (with its row count and its indexes when asked for) and the SDK's answers as JSON in
	 * "vendor" (D32); never the SDK objects themselves, whose text the host would otherwise write.
	 */
	@SuppressWarnings("unchecked")
	public static Map<String, Object> describe(MilvusClientV2 client, Map<String, Object> args) {
		String collection = (String) args.get("collection_name");
		Map<String, Object> vendor = args("collection",
				jsonOf(client.describeCollection(DescribeCollectionReq.builder().collectionName(collection).build())));
		if (Boolean.TRUE.equals(args.get("stats"))) {
			vendor.put("stats", jsonOf(client.getCollectionStats(GetCollectionStatsReq.builder().collectionName(collection).build())));
		}
		if (Boolean.TRUE.equals(args.get("index_progress"))) {
			Map<String, Object> indexes = new LinkedHashMap<>();
			for (String name : client.listIndexes(ListIndexesReq.builder().collectionName(collection).build())) {
				indexes.put(name, jsonOf(client.describeIndex(DescribeIndexReq.builder().collectionName(collection).indexName(name).build())));
			}
			vendor.put("indexes", indexes);
		}
		return (Map<String, Object>) redact(describeView(vendor));
	}

	public static List<String> listObjects(MilvusClientV2 client, Map<String, Object> args) {
		String kind = (String) args.get("kind");
		String scope = args.get("scope") == null ? "" : (String) args.get("scope");
		List<String> names = switch (kind) {
		case "collections" -> client.listCollections().getCollectionNames();
		case "databases" -> client.listDatabases().getDatabaseNames();
		case "indexes" -> client.listIndexes(ListIndexesReq.builder().collectionName(scope).build());
		case "partitions" -> client.listPartitions(ListPartitionsReq.builder().collectionName(scope).build());
		case "aliases" -> client.listAliases(ListAliasesReq.builder().collectionName(scope).build()).getAlias();
		case "tenants", "namespaces" -> client.listPartitions(ListPartitionsReq.builder().collectionName(scope).build()).stream()
				.filter(name -> args.get("only") != null && names(args.get("only")).contains(name)).toList();
		case "snapshots" -> {
			List<String> found = new ArrayList<>();
			for (String owner : scope.isEmpty() ? client.listCollections().getCollectionNames() : List.of(scope)) {
				found.addAll(client.listSnapshots(ListSnapshotsReq.builder().collectionName(owner).build()).getSnapshots());
			}
			yield found.stream().sorted().toList();
		}
		default -> throw unsupported("milvus", "listing " + kind);
		};
		String prefix = (String) args.get("prefix");
		List<String> filtered = names.stream().filter(name -> prefix == null || name.startsWith(prefix)).sorted().toList();
		return args.get("limit") == null ? filtered : filtered.stream().limit(((Number) args.get("limit")).longValue()).toList();
	}

	// ------------------------------------------------------------- schema evolution, snapshots and import

	public static boolean hasPartition(MilvusClientV2 client, Map<String, Object> args) {
		return client.hasPartition(HasPartitionReq.builder().collectionName((String) args.get("collection_name"))
				.partitionName((String) args.get("partition_name")).build());
	}

	public static void dropField(MilvusClientV2 client, Map<String, Object> args) {
		client.dropCollectionField(DropCollectionFieldReq.builder().collectionName((String) args.get("collection_name"))
				.fieldName((String) args.get("field_name")).build());
	}

	@SuppressWarnings("unchecked")
	public static void alterField(MilvusClientV2 client, Map<String, Object> args) {
		client.alterCollectionField(AlterCollectionFieldReq.builder().collectionName((String) args.get("collection_name"))
				.fieldName((String) args.get("field_name")).properties(strings((Map<String, Object>) args.get("field_params")))
				.build());
	}

	public static void addFileResource(MilvusClientV2 client, Map<String, Object> args) {
		client.addFileResource(AddFileResourceReq.builder().name((String) args.get("name")).path((String) args.get("path")).build());
	}

	public static void removeFileResource(MilvusClientV2 client, Map<String, Object> args) {
		client.removeFileResource(RemoveFileResourceReq.builder().name((String) args.get("name")).build());
	}

	/** Runs the analyzer on the server over a fixed text; the server rejects analyzer settings it cannot build. */
	@SuppressWarnings("unchecked")
	public static List<String> checkAnalyzer(MilvusClientV2 client, Map<String, Object> args) {
		RunAnalyzerResp response = client.runAnalyzer(RunAnalyzerReq.builder().texts(List.of(ANALYZER_PROBE))
				.analyzerParams((Map<String, Object>) args.get("analyzer_params")).build());
		return response.getResults().get(0).getTokens().stream().map(RunAnalyzerResp.AnalyzerToken::getToken).toList();
	}

	private static int compareKeys(Object left, Object right) {
		if (left instanceof Number a && right instanceof Number b) {
			return Long.compare(a.longValue(), b.longValue());
		}
		return String.valueOf(left).compareTo(String.valueOf(right));
	}

	private static List<Object> keys(MilvusClientV2 client, String collection, String primaryKey, Object filter, Object partitionNames) {
		Map<String, Object> request = args("collection_name", collection, "filter", filter, "output_fields", List.of(primaryKey));
		if (partitionNames != null) {
			request.put("partition_names", partitionNames);
		}
		List<Object> found = new ArrayList<>();
		for (Map<String, Object> row : scrollRows(client, request)) {
			found.add(row.get(primaryKey));
		}
		found.sort(MilvusRuntime::compareKeys);
		return found;
	}

	/** Deletes the matching records, or the first n in primary key order: Milvus deletes take no limit. */
	public static Map<String, Object> deleteMatching(MilvusClientV2 client, Map<String, Object> args) {
		String collection = (String) args.get("collection_name");
		Object partition = args.get("partition_name");
		List<Object> found = keys(client, collection, (String) args.get("primary_key"), args.get("filter"),
				partition == null ? null : List.of(partition));
		if (args.get("limit") != null) {
			found = found.subList(0, (int) Math.min(found.size(), integer(args.get("limit"))));
		}
		long deleted = 0;
		for (List<Object> chunk : batches(found, PAGE)) {
			deleted += ((Number) deleteRows(client, args("collection_name", collection, "ids", chunk, "partition_name", partition))
					.get("delete_count")).longValue();
		}
		return args("delete_count", deleted);
	}

	/** Exactly min(size, matches) records: a uniform draw over the matching keys, or the first ones in key order. */
	public static List<Map<String, Object>> sampleRows(MilvusClientV2 client, Map<String, Object> args) {
		String primaryKey = (String) args.get("primary_key");
		List<Object> found = keys(client, (String) args.get("collection_name"), primaryKey, args.get("filter"),
				args.get("partition_names"));
		int size = (int) Math.min(found.size(), integer(args.get("size")));
		List<Object> chosen;
		if (Boolean.TRUE.equals(args.get("first"))) {
			chosen = new ArrayList<>(found.subList(0, size));
		} else {
			List<Object> pool = new ArrayList<>(found);
			Collections.shuffle(pool, RANDOM);
			chosen = new ArrayList<>(pool.subList(0, size));
			chosen.sort(MilvusRuntime::compareKeys);
		}
		if (chosen.isEmpty()) {
			return List.of();
		}
		List<String> output = new ArrayList<>(List.of(primaryKey));
		output.addAll(names(args.get("output_fields")));
		Map<String, Object> request = args("collection_name", args.get("collection_name"), "ids", chosen, "output_fields", output);
		if (args.get("partition_names") != null) {
			request.put("partition_names", args.get("partition_names"));
		}
		Map<String, Map<String, Object>> byKey = new LinkedHashMap<>();
		getRows(client, request).forEach(row -> byKey.put(key(row.get(primaryKey)), row));
		return chosen.stream().map(id -> byKey.get(key(id))).toList();
	}

	/** POST to the Milvus RESTful API v2 at the endpoint the client was opened with (for calls the SDK lacks). */
	private static Map<String, Object> rest(MilvusClientV2 client, String path, Map<String, Object> body) {
		ConnectConfig config = ENDPOINTS.get(client);
		if (config == null) {
			throw new IllegalStateException("the client was not opened with MilvusRuntime.connect, so its REST endpoint is unknown");
		}
		String base = config.getUri().matches("^https?://.*") ? config.getUri() : "http://" + config.getUri();
		Map<String, Object> payload = new LinkedHashMap<>();
		if (config.getDbName() != null && !config.getDbName().isEmpty()) {
			payload.put("dbName", config.getDbName());
		}
		payload.putAll(body);
		HttpRequest.Builder request = HttpRequest.newBuilder(URI.create(base.replaceAll("/+$", "") + "/v2/vectordb" + path))
				.header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofString(NUMBERS.toJson(payload)));
		String token = config.getToken() != null && !config.getToken().isEmpty() ? config.getToken()
				: config.getUsername() != null && !config.getUsername().isEmpty() ? config.getUsername() + ":" + config.getPassword() : null;
		if (token != null) {
			request.header("Authorization", "Bearer " + token);
		}
		try {
			HttpResponse<String> response = HTTP.send(request.build(), HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
			Map<String, Object> reply = NUMBERS.fromJson(response.body(), new TypeToken<Map<String, Object>>() {
			}.getType());
			if (reply.get("code") instanceof Number code && code.longValue() != 0) {
				throw new IllegalStateException("Milvus REST " + path + " failed: " + reply.get("message"));
			}
			@SuppressWarnings("unchecked")
			Map<String, Object> data = (Map<String, Object>) reply.get("data");
			return data == null ? Map.of() : data;
		} catch (IOException e) {
			throw new UncheckedIOException(e);
		} catch (InterruptedException e) {
			Thread.currentThread().interrupt();
			throw new IllegalStateException("interrupted during Milvus REST " + path, e);
		}
	}

	/** Starts a Milvus import job over files in the server's bucket and, unless asked not to, waits for it. */
	public static Map<String, Object> bulkImport(MilvusClientV2 client, Map<String, Object> args) {
		Map<String, Object> body = args("collectionName", args.get("collection_name"), "files", args.get("files"));
		if (args.get("partition_name") != null) {
			body.put("partitionName", args.get("partition_name"));
		}
		String jobId = String.valueOf(rest(client, "/jobs/import/create", body).get("jobId"));
		if (Boolean.FALSE.equals(args.get("wait"))) {
			return args("job_id", jobId);
		}
		while (true) {
			Map<String, Object> progress = rest(client, "/jobs/import/describe", args("jobId", jobId));
			Object state = progress.get("state");
			if ("Completed".equals(state)) {
				Object imported = progress.get("importedRows");
				return args("job_id", jobId, "state", state, "imported_rows", imported == null ? 0L : ((Number) imported).longValue());
			}
			if ("Failed".equals(state)) {
				throw new IllegalStateException("import job " + jobId + " into " + args.get("collection_name") + " failed: " + progress.get("reason"));
			}
			sleep(1000);
		}
	}

	public static void dropAliases(MilvusClientV2 client, Map<String, Object> args) {
		String collection = (String) args.get("collection_name");
		for (String alias : client.listAliases(ListAliasesReq.builder().collectionName(collection).build()).getAlias()) {
			client.dropAlias(DropAliasReq.builder().alias(alias).build());
		}
	}

	/**
	 * Flushes and waits until every channel of the collection has checkpointed past the flush timestamp, because a snapshot
	 * includes only segments behind the channel checkpoint. MilvusClientV2.flush cannot be used: it returns no flush timestamp,
	 * and its wait (UtilityService.waitFlush in milvus-sdk-java 3.0.12) sends GetFlushState without the collection name, so
	 * Milvus 3.0.4 finds no channels and answers "flushed" at once. The SDK's v1 client takes the collection name.
	 */
	private static void flushToCheckpoint(MilvusClientV2 client, String collection) {
		ConnectConfig config = ENDPOINTS.get(client);
		if (config == null) {
			throw new IllegalStateException("the client was not opened with MilvusRuntime.connect, so its endpoint is unknown");
		}
		ConnectParam.Builder connect = ConnectParam.newBuilder().withUri(config.getUri());
		if (config.getToken() != null && !config.getToken().isEmpty()) {
			connect.withToken(config.getToken());
		} else if (config.getUsername() != null && !config.getUsername().isEmpty()) {
			connect.withAuthorization(config.getUsername(), config.getPassword());
		}
		boolean named = config.getDbName() != null && !config.getDbName().isEmpty();
		if (named) {
			connect.withDatabaseName(config.getDbName());
		}
		MilvusServiceClient v1 = new MilvusServiceClient(connect.build());
		try {
			FlushParam.Builder flush = FlushParam.newBuilder().withCollectionNames(List.of(collection)).withSyncFlush(false);
			if (named) {
				flush.withDatabaseName(config.getDbName());
			}
			long deadline = System.currentTimeMillis() + 60000;
			R<FlushResponse> flushed;
			while (true) {
				flushed = v1.flush(flush.build());
				if (flushed.getStatus() == R.Status.Success.getCode()) {
					break;
				}
				if (!String.valueOf(flushed.getMessage()).toLowerCase().matches("(?s).*rate ?limit.*")
						|| System.currentTimeMillis() > deadline) {
					throw new IllegalStateException("flushing " + collection + " failed: " + flushed.getMessage());
				}
				sleep(1000);
			}
			Long flushTs = flushed.getData().getCollFlushTsMap().get(collection);
			if (flushTs == null) {
				return;
			}
			GetFlushStateParam.Builder state = GetFlushStateParam.newBuilder().withCollectionName(collection).withFlushTs(flushTs);
			if (named) {
				state.withDatabaseName(config.getDbName());
			}
			while (true) {
				R<GetFlushStateResponse> reply = v1.getFlushState(state.build());
				if (reply.getStatus() != R.Status.Success.getCode()) {
					throw new IllegalStateException("GetFlushState for " + collection + " failed: " + reply.getMessage());
				}
				if (reply.getData().getFlushed()) {
					return;
				}
				if (System.currentTimeMillis() > deadline) {
					throw new IllegalStateException(collection + " did not reach its flush checkpoint within 60 s");
				}
				sleep(500);
			}
		} finally {
			try {
				v1.close(5);
			} catch (InterruptedException e) {
				Thread.currentThread().interrupt();
			}
		}
	}

	/** Flushes first: a snapshot records sealed segments, so writes and deletes still in memory would be missing. */
	public static void createSnapshot(MilvusClientV2 client, Map<String, Object> args) {
		flushToCheckpoint(client, (String) args.get("collection_name"));
		CreateSnapshotReq.CreateSnapshotReqBuilder request = CreateSnapshotReq.builder()
				.collectionName((String) args.get("collection_name")).snapshotName((String) args.get("snapshot_name"));
		if (args.get("description") != null) {
			request.description((String) args.get("description"));
		}
		client.createSnapshot(request.build());
	}

	/**
	 * Copies a snapshot to external storage and waits for the copy (MAPPING.md note 13): REST export, as no pinned SDK has
	 * ExportSnapshot in MilvusClientV2, then its state until ExportSnapshotCompleted. Without an external spec the server
	 * writes with its own storage credentials, so the location is a path in the server's bucket or a URI it reaches.
	 */
	public static void exportSnapshot(MilvusClientV2 client, Map<String, Object> args) {
		String jobId = String.valueOf(rest(client, "/jobs/snapshot/export", args("collectionName", args.get("collection_name"),
				"snapshotName", args.get("snapshot_name"), "targetS3Path", args.get("location"))).get("jobId"));
		while (true) {
			Map<String, Object> info = rest(client, "/jobs/snapshot/export/describe", args("jobId", jobId));
			Object state = info.get("state");
			if ("ExportSnapshotCompleted".equals(state)) {
				return;
			}
			if ("ExportSnapshotFailed".equals(state)) {
				throw new IllegalStateException("exporting " + args.get("snapshot_name") + " to " + args.get("location") + " failed: " + info.get("reason"));
			}
			sleep(1000);
		}
	}

	private static String snapshotOwner(MilvusClientV2 client, String snapshot) {
		List<String> owners = client.listCollections().getCollectionNames().stream().filter(name -> client.listSnapshots(
				ListSnapshotsReq.builder().collectionName(name).build()).getSnapshots().contains(snapshot)).toList();
		if (owners.size() != 1) {
			throw new IllegalArgumentException("snapshot " + snapshot + " belongs to " + owners.size() + " collections; name its collection");
		}
		return owners.get(0);
	}

	/** Restores a snapshot into a new collection and, when waiting, loads it so it serves queries. */
	public static Map<String, Object> restoreSnapshot(MilvusClientV2 client, Map<String, Object> args) {
		String snapshot = (String) args.get("snapshot_name");
		String target = (String) args.get("collection_name");
		String source = args.get("source_collection_name") != null ? (String) args.get("source_collection_name")
				: snapshotOwner(client, snapshot);
		Long jobId = client.restoreSnapshot(RestoreSnapshotReq.builder().snapshotName(snapshot).sourceCollectionName(source)
				.targetCollectionName(target).build()).getJobId();
		if (Boolean.FALSE.equals(args.get("wait"))) {
			return args("job_id", jobId);
		}
		while (true) {
			RestoreSnapshotJobInfo info = client.getRestoreSnapshotState(GetRestoreSnapshotStateReq.builder().jobId(jobId).build())
					.getJobInfo();
			if ("RestoreSnapshotCompleted".equals(info.getState())) {
				client.loadCollection(LoadCollectionReq.builder().collectionName(target).build());
				return args("job_id", jobId, "state", info.getState());
			}
			if ("RestoreSnapshotFailed".equals(info.getState())) {
				throw new IllegalStateException("restoring " + snapshot + " into " + target + " failed: " + info.getReason());
			}
			sleep(1000);
		}
	}

	/**
	 * An export or a restore releases its pin on the snapshot a moment after it reports completion, and the server drops no pinned
	 * snapshot: a refusal for that reason is repeated for up to 30 seconds.
	 */
	public static void dropSnapshot(MilvusClientV2 client, Map<String, Object> args) {
		String snapshot = (String) args.get("snapshot_name");
		String owner = args.get("collection_name") != null ? (String) args.get("collection_name") : snapshotOwner(client, snapshot);
		long deadline = System.nanoTime() + 30_000_000_000L;
		while (true) {
			try {
				client.dropSnapshot(DropSnapshotReq.builder().collectionName(owner).snapshotName(snapshot).build());
				return;
			} catch (RuntimeException error) {
				if (!String.valueOf(error.getMessage()).contains("active pins exist") || System.nanoTime() > deadline) {
					throw error;
				}
			}
			sleep(500);
		}
	}

	/** A materialized copy: a temporary snapshot restored under the new name, then dropped. */
	public static Map<String, Object> cloneCollection(MilvusClientV2 client, Map<String, Object> args) {
		String source = (String) args.get("collection_name");
		String target = (String) args.get("target_name");
		String snapshot = "vecdsl_clone_" + target;
		createSnapshot(client, args("collection_name", source, "snapshot_name", snapshot));
		try {
			restoreSnapshot(client, args("snapshot_name", snapshot, "collection_name", target, "source_collection_name", source));
		} finally {
			dropSnapshot(client, args("snapshot_name", snapshot, "collection_name", source));
		}
		return args("collection", target, "count", count(client, args("collection_name", target)));
	}

	// ------------------------------------------------------------- program entry

	// ------------------------------------------------------------- external collections (MAPPING.md note 15)

	public static final String EXTFS_ACCESS_KEY_ID = "VECDSL_MILVUS_EXTFS_ACCESS_KEY_ID";
	public static final String EXTFS_ACCESS_KEY_VALUE = "VECDSL_MILVUS_EXTFS_ACCESS_KEY_VALUE";
	public static final String EXTFS_REGION = "VECDSL_MILVUS_EXTFS_REGION";
	public static final String EXTFS_ANONYMOUS = "VECDSL_MILVUS_EXTFS_ANONYMOUS";
	public static final String EXTFS_USE_IAM = "VECDSL_MILVUS_EXTFS_USE_IAM";
	/** extfs.cloud_provider of each source scheme (pkg/util/externalspec, v3.0.4: required unless the scheme is minio). */
	private static final Map<String, String> EXTFS_PROVIDERS = Map.of("minio", "minio", "s3", "aws", "s3a", "aws", "aws", "aws",
			"gs", "gcp", "gcs", "gcp", "oss", "aliyun", "cos", "tencent", "obs", "huawei", "azure", "azure");
	/** The extfs keys whose values Milvus treats as credentials (secretExtfsKeys). */
	private static final Set<String> SECRET_EXTFS_KEYS = Set.of("access_key_id", "access_key_value", "ssl_ca_cert", "external_id");
	private static final String REDACTED = "***";

	/**
	 * The external_spec of a collection derived from an external source: its format and the extfs storage settings. Milvus
	 * 3.0.4 inherits nothing from its own storage configuration (ValidateExtfsComplete), so the credentials come from the
	 * environment, never from the program: VECDSL_MILVUS_EXTFS_ACCESS_KEY_ID and VECDSL_MILVUS_EXTFS_ACCESS_KEY_VALUE, or
	 * VECDSL_MILVUS_EXTFS_ANONYMOUS=true (a public bucket), or VECDSL_MILVUS_EXTFS_USE_IAM=true (the server's cloud
	 * identity); VECDSL_MILVUS_EXTFS_REGION is required for s3, s3a and aws sources. A missing variable is an error before
	 * any call to the server.
	 */
	public static JsonObject externalSpec(Map<String, Object> args) {
		String source = (String) args.get("source");
		String scheme = source.contains("://") ? source.substring(0, source.indexOf("://")).toLowerCase() : "";
		JsonObject extfs = new JsonObject();
		extfs.addProperty("cloud_provider", EXTFS_PROVIDERS.getOrDefault(scheme, scheme));
		String keyId = envOr(EXTFS_ACCESS_KEY_ID, "");
		String keyValue = envOr(EXTFS_ACCESS_KEY_VALUE, "");
		if (keyId.isEmpty() != keyValue.isEmpty()) {
			throw new IllegalStateException("set both " + EXTFS_ACCESS_KEY_ID + " and " + EXTFS_ACCESS_KEY_VALUE + " (one of them is not set)");
		}
		if (!keyId.isEmpty()) {
			extfs.addProperty("access_key_id", keyId);
			extfs.addProperty("access_key_value", keyValue);
		} else if ("true".equalsIgnoreCase(envOr(EXTFS_ANONYMOUS, ""))) {
			extfs.addProperty("anonymous", "true");
		} else if ("true".equalsIgnoreCase(envOr(EXTFS_USE_IAM, ""))) {
			extfs.addProperty("use_iam", "true");
		} else {
			throw new IllegalStateException("the source " + source + " needs storage credentials: set " + EXTFS_ACCESS_KEY_ID + " and "
					+ EXTFS_ACCESS_KEY_VALUE + ", or " + EXTFS_ANONYMOUS + "=true, or " + EXTFS_USE_IAM + "=true");
		}
		if (List.of("s3", "s3a", "aws").contains(scheme)) {
			String region = envOr(EXTFS_REGION, "");
			if (region.isEmpty()) {
				throw new IllegalStateException("the source " + source + " needs " + EXTFS_REGION + " (s3 sources are signed for a region)");
			}
			extfs.addProperty("region", region);
		}
		JsonObject spec = new JsonObject();
		spec.add("extfs", extfs);
		spec.addProperty("format", (String) args.get("format"));
		return spec;
	}

	/**
	 * A collection schema derived from an external source: CollectionSchema's setExternalSource and setExternalSpec return
	 * nothing, so the generated builder chain hands the schema here.
	 */
	public static CollectionSchema externalSchema(CollectionSchema schema, Map<String, Object> args) {
		schema.setExternalSource((String) args.get("source"));
		schema.setExternalSpec(externalSpec(args));
		return schema;
	}

	/**
	 * The value with the extfs credentials replaced by ***: the secret keys of every external_spec it holds, and the values
	 * of the two credential variables wherever they occur in text (describe results, error messages).
	 */
	public static Object redact(Object value) {
		List<String> secrets = new ArrayList<>();
		for (String name : List.of(EXTFS_ACCESS_KEY_ID, EXTFS_ACCESS_KEY_VALUE)) {
			String secret = envOr(name, "");
			if (!secret.isEmpty() && !secret.equals(REDACTED) && !secrets.contains(secret)) {
				secrets.add(secret);
			}
		}
		secrets.sort(Comparator.comparingInt(String::length).reversed());
		return scrub(value, null, secrets);
	}

	private static Object scrub(Object item, String key, List<String> secrets) {
		if (item instanceof Map<?, ?> map) {
			Map<String, Object> result = new LinkedHashMap<>();
			map.forEach((name, part) -> result.put(String.valueOf(name), SECRET_EXTFS_KEYS.contains(String.valueOf(name))
					&& part != null && !"".equals(part) ? REDACTED : scrub(part, String.valueOf(name), secrets)));
			return result;
		}
		if (item instanceof List<?> list) {
			List<Object> result = new ArrayList<>();
			list.forEach(part -> result.add(scrub(part, null, secrets)));
			return result;
		}
		if (item instanceof String text) {
			if ("external_spec".equals(key) && text.startsWith("{")) {
				try {
					return GSON.toJson(scrub(NUMBERS.fromJson(text, Object.class), null, secrets));
				} catch (JsonParseException error) {
					// not JSON: scrubbed as text below
				}
			}
			String result = text;
			for (String secret : secrets) {
				result = result.replace(secret, REDACTED);
			}
			return result;
		}
		return item;
	}

	/** The load state once no load is running: at most 300 s, then an error that names the collection. */
	private static LoadState settledLoadState(MilvusClientV2 client, String collection) {
		long deadline = System.nanoTime() + 300_000_000_000L;
		while (true) {
			LoadState state = client.getLoadStateV2(GetLoadStateReq.builder().collectionName(collection).build()).getState();
			if (state != LoadState.LoadStateLoading) {
				return state;
			}
			if (System.nanoTime() > deadline) {
				throw new IllegalStateException("refreshing " + collection + ": the collection did not finish loading within 300 s");
			}
			sleep(200);
		}
	}

	private static List<Long> activeRefreshes(MilvusClientV2 client, String collection) {
		List<Long> jobs = new ArrayList<>();
		for (RefreshExternalCollectionJobInfo job : client.listRefreshExternalCollectionJobs(
				ListRefreshExternalCollectionJobsReq.builder().collectionName(collection).build()).getJobs()) {
			if (List.of("RefreshPending", "RefreshInProgress").contains(String.valueOf(job.getState()))) {
				jobs.add(job.getJobId());
			}
		}
		return jobs;
	}

	private static void awaitRefresh(MilvusClientV2 client, String collection, long jobId) {
		while (true) {
			RefreshExternalCollectionJobInfo info = client.getRefreshExternalCollectionProgress(
					GetRefreshExternalCollectionProgressReq.builder().jobId(jobId).build()).getJobInfo();
			String state = String.valueOf(info.getState());
			if (state.equals("RefreshCompleted")) {
				return;
			}
			if (state.equals("RefreshFailed")) {
				throw new IllegalStateException((String) redact("refreshing " + collection + " failed: " + info.getReason()));
			}
			sleep(1000);
		}
	}

	/**
	 * Reads the source files of a collection derived from an external source again: refreshExternalCollection with the
	 * persisted source and spec. Milvus runs one refresh job per collection, so a running job is waited for first. Unless
	 * async (wait false), the job is waited for and the collection, when loaded, is loaded again, so that the next statement
	 * reads the refreshed records (SEMANTICS.md, Sequence).
	 */
	public static void refreshExternal(MilvusClientV2 client, Map<String, Object> args) {
		String collection = (String) args.get("collection_name");
		for (long job : activeRefreshes(client, collection)) {
			awaitRefresh(client, collection, job);
		}
		long jobId;
		try {
			jobId = client.refreshExternalCollection(RefreshExternalCollectionReq.builder().collectionName(collection).build()).getJobId();
		} catch (RuntimeException error) {
			throw new IllegalStateException((String) redact("refreshing " + collection + ": " + error.getMessage()));
		}
		if (Boolean.FALSE.equals(args.get("wait"))) {
			return;
		}
		awaitRefresh(client, collection, jobId);
		// createCollection with index parameters loads asynchronously in the Java SDK; a load still running here
		// would serve the records from before the refresh, so it is waited for before the reload is decided
		if (settledLoadState(client, collection) == LoadState.LoadStateLoaded) {
			client.releaseCollection(ReleaseCollectionReq.builder().collectionName(collection).build());
			client.loadCollection(LoadCollectionReq.builder().collectionName(collection).build());
		}
	}

	// ------------------------------------------------------------- roles and users (MAPPING.md notes 16 and 17)

	public static boolean hasRole(MilvusClientV2 client, Map<String, Object> args) {
		return client.listRoles().contains((String) args.get("role_name"));
	}

	/**
	 * A role and its privileges: createRole, then grantPrivilegeV2 per privilege (a privilege or a built-in privilege group
	 * on a collection, or on every collection of the database with "*"). Milvus enforces a role only when authorization is
	 * enabled on the server (common.security.authorizationEnabled).
	 */
	@SuppressWarnings("unchecked")
	public static void createRole(MilvusClientV2 client, Map<String, Object> args) {
		String role = (String) args.get("role_name");
		if (Boolean.TRUE.equals(args.get("if_not_exists")) && hasRole(client, args)) {
			return;
		}
		client.createRole(CreateRoleReq.builder().roleName(role).build());
		for (Object grant : (List<Object>) args.get("grants")) {
			Map<String, Object> privilege = (Map<String, Object>) grant;
			client.grantPrivilegeV2(GrantPrivilegeReqV2.builder().roleName(role).privilege((String) privilege.get("privilege"))
					.dbName((String) privilege.get("db_name")).collectionName((String) privilege.get("collection_name")).build());
		}
	}

	/** Drops a role with its grants (forceDrop: Milvus refuses to drop a role that still holds privileges). */
	public static void dropRole(MilvusClientV2 client, Map<String, Object> args) {
		if (Boolean.TRUE.equals(args.get("if_exists")) && !hasRole(client, args)) {
			return;
		}
		client.dropRole(DropRoleReq.builder().roleName((String) args.get("role_name")).forceDrop(true).build());
	}

	/** A user with the password the program reads from its variable, granted the roles. */
	public static void createUser(MilvusClientV2 client, Map<String, Object> args) {
		String user = (String) args.get("user_name");
		String password = (String) args.get("password");
		if (!(Boolean.TRUE.equals(args.get("if_not_exists")) && client.listUsers().contains(user))) {
			try {
				client.createUser(CreateUserReq.builder().userName(user).password(password).build());
			} catch (RuntimeException error) {
				String message = String.valueOf(error.getMessage());
				throw new IllegalStateException(password == null || password.isEmpty() ? message : message.replace(password, REDACTED));
			}
		}
		for (String role : args.get("roles") == null ? List.<String>of() : texts(args.get("roles"))) {
			client.grantRole(GrantRoleReq.builder().userName(user).roleName(role).build());
		}
	}

	public static void dropUser(MilvusClientV2 client, Map<String, Object> args) {
		String user = (String) args.get("user_name");
		if (Boolean.TRUE.equals(args.get("if_exists")) && !client.listUsers().contains(user)) {
			return;
		}
		client.dropUser(DropUserReq.builder().userName(user).build());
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
				value = GSON.fromJson(JsonParser.parseString(raw), Object.class);
			} catch (JsonParseException e) {
				value = raw;
			}
			parameters.put(argument.substring(0, separator), value);
		}
		return parameters;
	}
}
