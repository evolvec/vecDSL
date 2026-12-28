// D32: the value of `await index` and `describe` in the shipped Milvus runtime is JSON with the canonical
// keys of SPEC 9.3 and the SDK's answer in "vendor", and result values are rounded once, at the end, half to even. The
// fixtures are the Node SDK's answers on Milvus 3.0.4 (milvus_full), shortened; the
// expected keys are those the Python and Java runtimes give for the same objects.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { describe, test } from "node:test";
import { fileURLToPath } from "node:url";

const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const runtimePath = process.env.VECDSL_D32_RUNTIME ?? join(PACKAGE, "dist", "runtime", "vecdslMilvusRuntime.js");
type Row = Record<string, unknown>;
const rt = createRequire(import.meta.url)(runtimePath) as {
  indexView(info: Row): Row; describeView(vendor: Row): Row; toJson(item: unknown): unknown; round<T>(item: T): T;
};

const HNSW: Row = {
  params: [{ key: "params", value: "{\"M\":16,\"efConstruction\":200}" }, { key: "index_type", value: "HNSW" }, { key: "metric_type", value: "COSINE" }],
  index_name: "embeddingIndex", indexID: "470805182979710035", field_name: "embedding", indexed_rows: "2", total_rows: "2",
  state: "Finished", index_state_fail_reason: "", pending_index_rows: "0", min_index_version: 2147483647, max_index_version: -2147483648,
};
const STL: Row = { params: [{ key: "index_type", value: "AUTOINDEX" }], index_name: "priceRange", field_name: "price", state: "InProgress",
  indexed_rows: "7", total_rows: "9", pending_index_rows: "2" };
const COLLECTION: Row = {
  collection_name: "books", aliases: ["stacks", "shelf"], collectionID: "470805182979710029",
  properties: [{ key: "collection.ttl.seconds", value: "86400" }],
  schema: {
    name: "books", description: "Books about databases",
    fields: [
      { name: "title", data_type: "VarChar", element_type: "None", is_primary_key: false, nullable: false,
        type_params: [{ key: "max_length", value: "256" }, { key: "enable_match", value: "true" }, { key: "enable_analyzer", value: "true" }] },
      { name: "id", data_type: "Int64", element_type: "None", is_primary_key: true, nullable: false, type_params: [] },
      { name: "tags", data_type: "Array", element_type: "VarChar", is_primary_key: false, nullable: false,
        type_params: [{ key: "max_length", value: "65535" }, { key: "max_capacity", value: "8" }] },
      { name: "embedding", data_type: "FloatVector", element_type: "None", is_primary_key: false, nullable: true,
        type_params: [{ key: "dim", value: "4" }] },
    ],
    functions: [{ name: "titleBm25", type: "BM25", input_field_names: ["title"], output_field_names: ["titleSparse"] }],
  },
};

describe("D32: introspection values of the Milvus runtime", () => {
  test("await index: canonical keys from the gRPC message, declared parameters as text, the message in vendor", () => {
    const view = rt.indexView(HNSW);
    assert.deepEqual(view, { index: "embeddingIndex", field: "embedding", type: "HNSW", metric: "COSINE",
      params: { M: "16", efConstruction: "200" }, state: "finished", total_rows: 2, indexed_rows: 2, pending_index_rows: 0 });
    assert.deepEqual(rt.indexView(STL).metric, null);
    assert.deepEqual(rt.indexView(STL).state, "inprogress");
  });

  test("describe: collection, count and indexes in canonical names, sorted by name; the answers in vendor", () => {
    const vendor = { collection: COLLECTION, stats: { data: { row_count: "9" }, stats: [{ key: "row_count", value: "9" }] }, indexes: [HNSW, STL] };
    const value = rt.describeView(vendor);
    assert.deepEqual(Object.keys(value), ["collection", "count", "indexes", "vendor"]);
    assert.equal(value.count, 9);
    assert.deepEqual((value.indexes as Row[]).map((i) => i.index), ["embeddingIndex", "priceRange"]);
    const collection = value.collection as Row;
    assert.deepEqual(collection.aliases, ["shelf", "stacks"]);
    assert.equal(collection.ttlSeconds, 86400);
    assert.deepEqual((collection.fields as Row[]).map((f) => [f.name, f.type, f.element, f.dim, f.maxLength, f.maxCapacity, f.primary, f.nullable, f.analyzer, f.match]), [
      ["embedding", "FloatVector", null, 4, null, null, false, true, false, false],
      ["id", "Int64", null, null, null, null, true, false, false, false],
      ["tags", "Array", "VarChar", null, 65535, 8, false, false, false, false],
      ["title", "VarChar", null, null, 256, null, false, false, true, true],
    ]);
    assert.deepEqual(collection.functions, [{ name: "titleBm25", type: "BM25", input: ["title"], output: ["titleSparse"] }]);
    assert.equal(value.vendor, vendor);
  });

  test("vendor is JSON: 64-bit integers as text, no object text anywhere", () => {
    const json = rt.toJson({ id: 470805182979710035n, nested: [{ when: new Date(0) }] }) as Row;
    assert.deepEqual(json, { id: "470805182979710035", nested: [{ when: "1970-01-01T00:00:00.000Z" }] });
    const text = JSON.stringify(rt.describeView({ collection: COLLECTION, indexes: [HNSW] }));
    assert.doesNotMatch(text, /"[A-Za-z_$][\w$.]*\{/);
  });

  test("result values: rounded once, at the end, to six digits half to even on the exact binary value", () => {
    assert.deepEqual(rt.round([{ id: "7", score: 0.1234565, v: [0.5000005, 2.0000004999], n: 3 }]),
      [{ id: "7", score: 0.123456, v: [0.5, 2], n: 3 }]);
    // the expected values are Python's round(x, 6) (the recording host): ties on the exact binary value go to even
    assert.equal(rt.round(0.0000025), 0.000003);
    assert.equal(rt.round(-0.0000035), -0.000003);
    assert.equal(rt.round(0.0000015), 0.000002);
    assert.equal(rt.round(1.0000025), 1.000002);
    assert.equal(Object.is(rt.round(-0.0000001), -0), false);
  });
});
