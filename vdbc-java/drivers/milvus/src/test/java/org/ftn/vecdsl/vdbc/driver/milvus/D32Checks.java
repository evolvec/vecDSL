/*
 * vecdsl-driver-milvus for Java: the D32 checks of the shipped runtime. Apache-2.0.
 */
package org.ftn.vecdsl.vdbc.driver.milvus;

import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

import org.ftn.vecdsl.vdbc.driver.milvus.runtime.MilvusRuntime;

/**
 * D32: the value of `await index` and `describe` is JSON with the canonical keys of SPEC 9.3 and the SDK's
 * answer in "vendor", never the text of an SDK object; result values are rounded once, at the end, half to even. The
 * SDK classes are stood in for by classes with the Java SDK's field names (the toString of the AS run on Milvus 3.0.4,
 * vdbc-tck/work/AS-milvus-*), so the checks need no server and no SDK call.
 */
final class D32Checks {

	private static final Pattern OBJECT_TEXT = Pattern.compile("^[A-Za-z_$][\\w$.]*\\{.*\\}$", Pattern.DOTALL);

	enum IndexType { HNSW, AUTOINDEX }

	enum MetricType { COSINE, INVALID }

	enum IndexBuildState { Finished, InProgress }

	/** Stands in for DescribeIndexResp.IndexDesc (its fields and its Lombok-style toString). */
	static final class IndexDesc {
		final String fieldName;
		final String indexName;
		final long id = 470817188889018369L;
		final IndexType indexType;
		final MetricType metricType;
		final Map<String, String> extraParams;
		final long indexedRows = 7;
		final long totalRows = 9;
		final long pendingIndexRows = 2;
		final IndexBuildState indexState = IndexBuildState.InProgress;
		final String indexFailedReason = "";

		IndexDesc(String fieldName, String indexName, IndexType indexType, MetricType metricType, Map<String, String> extraParams) {
			this.fieldName = fieldName;
			this.indexName = indexName;
			this.indexType = indexType;
			this.metricType = metricType;
			this.extraParams = extraParams;
		}

		@Override
		public String toString() {
			return "IndexDesc{fieldName='" + fieldName + "', indexName='" + indexName + "'}";
		}
	}

	/** Stands in for DescribeIndexResp. */
	static final class DescribeIndexResp {
		final List<IndexDesc> indexDescriptions;

		DescribeIndexResp(IndexDesc description) {
			this.indexDescriptions = List.of(description);
		}

		@Override
		public String toString() {
			return "DescribeIndexResp{indexDescriptions=" + indexDescriptions + "}";
		}
	}

	private D32Checks() {
	}

	static void require(boolean condition, String message) {
		if (!condition) {
			throw new AssertionError(message);
		}
	}

	static void noObjectText(Object value) {
		if (value instanceof String text) {
			require(!OBJECT_TEXT.matcher(text.trim()).matches(), "the text of an object: " + text);
		} else if (value instanceof Map<?, ?> map) {
			map.values().forEach(D32Checks::noObjectText);
		} else if (value instanceof List<?> list) {
			list.forEach(D32Checks::noObjectText);
		} else if (value != null) {
			require(value instanceof Number || value instanceof Boolean, "not JSON: " + value.getClass());
		}
	}

	/** jsonOf: an SDK object becomes the map of its fields, an enum its name; the value has no object text. */
	static void toJson() {
		IndexDesc hnsw = new IndexDesc("embedding", "embeddingIndex", IndexType.HNSW, MetricType.COSINE,
				Map.of("M", "16", "efConstruction", "200"));
		Object json = MilvusRuntime.jsonOf(new DescribeIndexResp(hnsw));
		noObjectText(json);
		Map<?, ?> description = (Map<?, ?>) ((List<?>) ((Map<?, ?>) json).get("indexDescriptions")).get(0);
		require(description.get("indexType").equals("HNSW") && description.get("indexState").equals("InProgress")
				&& description.get("totalRows").equals(9L), "fields " + description);
	}

	/** indexView and describeView: the canonical keys, equal to the Python and TypeScript runtimes' for the same index. */
	static void views() {
		Map<?, ?> hnsw = (Map<?, ?>) MilvusRuntime.jsonOf(new IndexDesc("embedding", "embeddingIndex", IndexType.HNSW,
				MetricType.COSINE, Map.of("M", "16", "efConstruction", "200", "mmap.enabled", "false")));
		Map<String, Object> view = MilvusRuntime.indexView(hnsw);
		require(view.equals(MilvusRuntime.args("index", "embeddingIndex", "field", "embedding", "type", "HNSW", "metric", "COSINE",
				"params", Map.of("M", "16", "efConstruction", "200"), "state", "inprogress", "total_rows", 9L, "indexed_rows", 7L,
				"pending_index_rows", 2L)), "await index view " + view);
		require(List.copyOf(view.keySet()).equals(List.of("index", "field", "type", "metric", "params", "state", "total_rows",
				"indexed_rows", "pending_index_rows")), "key order " + view.keySet());
		Map<?, ?> range = (Map<?, ?>) MilvusRuntime.jsonOf(new IndexDesc("price", "priceRange", IndexType.AUTOINDEX,
				MetricType.INVALID, Map.of()));
		require(MilvusRuntime.indexView(range).get("metric") == null, "INVALID is no metric");
		Map<String, Object> collection = MilvusRuntime.args("collectionName", "books", "description", "Books about databases",
				"aliases", List.of("stacks", "shelf"), "properties", Map.of("collection.ttl.seconds", "86400"),
				"collectionSchema", MilvusRuntime.args("fieldSchemaList", List.of(
						MilvusRuntime.args("name", "title", "dataType", "VarChar", "maxLength", 256L, "isPrimaryKey", false,
								"isNullable", false, "elementType", "None", "enableAnalyzer", true, "enableMatch", true),
						MilvusRuntime.args("name", "id", "dataType", "Int64", "maxLength", 65535L, "isPrimaryKey", true,
								"isNullable", false, "elementType", "None"),
						MilvusRuntime.args("name", "embedding", "dataType", "FloatVector", "dimension", 4L, "maxLength", 65535L,
								"isPrimaryKey", false, "isNullable", true, "elementType", "None")),
						"functionList", List.of(MilvusRuntime.args("name", "titleBm25", "functionType", "BM25",
								"inputFieldNames", List.of("title"), "outputFieldNames", List.of("titleSparse")))));
		Map<String, Object> vendor = MilvusRuntime.args("collection", collection, "stats",
				MilvusRuntime.args("numOfEntities", 9L), "indexes", MilvusRuntime.args("embeddingIndex", MilvusRuntime.jsonOf(
						new DescribeIndexResp(new IndexDesc("embedding", "embeddingIndex", IndexType.HNSW, MetricType.COSINE, Map.of())))));
		Map<String, Object> value = MilvusRuntime.describeView(vendor);
		require(List.copyOf(value.keySet()).equals(List.of("collection", "count", "indexes", "vendor")), "keys " + value.keySet());
		require(value.get("count").equals(9L) && value.get("vendor") == vendor, "count and vendor " + value);
		Map<?, ?> canonical = (Map<?, ?>) value.get("collection");
		require(canonical.get("aliases").equals(List.of("shelf", "stacks")) && canonical.get("ttlSeconds").equals(86400L), "collection " + canonical);
		List<?> fields = (List<?>) canonical.get("fields");
		require(((Map<?, ?>) fields.get(0)).get("name").equals("embedding") && ((Map<?, ?>) fields.get(0)).get("dim").equals(4L)
				&& ((Map<?, ?>) fields.get(0)).get("maxLength") == null, "fields sorted by name, maxLength only for text " + fields);
		require(((Map<?, ?>) fields.get(2)).get("maxLength").equals(256L) && ((Map<?, ?>) fields.get(2)).get("analyzer").equals(true),
				"title " + fields.get(2));
		require(canonical.get("functions").equals(List.of(MilvusRuntime.args("name", "titleBm25", "type", "BM25", "input",
				List.of("title"), "output", List.of("titleSparse")))), "functions " + canonical.get("functions"));
		noObjectText(value);
	}

	/** round: six fraction digits, half to even on the exact binary value (Python's round), integral floats as integers. */
	static void round() {
		require(MilvusRuntime.round(0.1234565).equals(0.123456), "0.1234565");
		require(MilvusRuntime.round(0.0000025).equals(0.000003) && MilvusRuntime.round(-0.0000035).equals(-0.000003)
				&& MilvusRuntime.round(0.0000015).equals(0.000002) && MilvusRuntime.round(1.0000025).equals(1.000002), "ties");
		require(MilvusRuntime.round(12.989999771118164f).equals(12.99), "a float32 value");
		require(MilvusRuntime.round(List.of(MilvusRuntime.args("id", 1L, "score", 2.0000004999))).equals(
				List.of(MilvusRuntime.args("id", 1L, "score", 2L))), "rows");
	}
}
