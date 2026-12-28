// Unit tests of the runtime library the driver ships (dist/runtime, the generated runtime byte for byte), with fake clients
// in place of Milvus: the key bindings of filter expressions and the rows
// (external collections, roles and users; MAPPING.md notes 11 and 15 to 17).
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { afterEach, describe, test } from "node:test";
import { fileURLToPath } from "node:url";

const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
type Fn = (...args: any[]) => any;
const rt = createRequire(join(PACKAGE, "package.json"))(join(PACKAGE, "dist", "runtime", "vecdslMilvusRuntime.js")) as Record<string, Fn>;
const OK = { error_code: "Success", reason: "" };
const VARIABLES = ["VECDSL_MILVUS_EXTFS_ACCESS_KEY_ID", "VECDSL_MILVUS_EXTFS_ACCESS_KEY_VALUE", "VECDSL_MILVUS_EXTFS_REGION",
  "VECDSL_MILVUS_EXTFS_ANONYMOUS", "VECDSL_MILVUS_EXTFS_USE_IAM"];
const saved = Object.fromEntries(VARIABLES.map((name) => [name, process.env[name]]));

afterEach(() => {
  // no process-wide change outlives a test
  for (const name of VARIABLES) {
    if (saved[name] === undefined) delete process.env[name]; else process.env[name] = saved[name];
  }
});

const schemaOf = (fields: { name: string; data_type: string }[]) => async () => ({ status: OK, schema: { fields } });

describe("keys bound into filter expressions (MAPPING.md note 11)", () => {
  test("highlightHits binds the text keys of an INT64 primary key as numbers", async () => {
    const requests: Record<string, unknown>[] = [];
    const client = {
      describeCollection: schemaOf([{ name: "id", data_type: "Int64" }]),
      search: async (request: Record<string, unknown>) => {
        requests.push(request);
        return { status: OK, results: [{ id: "5", score: 1, highlight: { title: { fragments: ["<em>a</em>"] } } }] };
      },
    };
    const rows = await rt.highlightHits(client, {
      collection_name: "items", rows: [{ id: "1", score: 0.3 }, { id: "5", score: 0.2 }, { id: "6", score: 0.1 }],
      primary_key: "id", field: "embedding", vector: [1, 0], metric: "COSINE", fields: ["title"], texts: ["a"],
    });
    assert.equal(requests[0].filter, "id in [1, 5, 6]");
    assert.deepEqual(rows.map((row: Record<string, unknown>) => row.highlight), [{ title: [] }, { title: ["<em>a</em>"] }, { title: [] }]);
  });

  test("highlightHits keeps the keys of a VARCHAR primary key as text", async () => {
    const requests: Record<string, unknown>[] = [];
    const client = {
      describeCollection: schemaOf([{ name: "sku", data_type: "VarChar" }]),
      search: async (request: Record<string, unknown>) => {
        requests.push(request);
        return { status: OK, results: [] };
      },
    };
    await rt.highlightHits(client, {
      collection_name: "items", rows: [{ id: "7" }], primary_key: "sku", field: "embedding", vector: [1, 0],
      metric: "COSINE", fields: ["title"], texts: ["a"],
    });
    assert.equal(requests[0].filter, 'sku in ["7"]');
  });

  test("getRows of an external collection queries its declared key, INT64 text keys as numbers, in the order asked", async () => {
    const requests: Record<string, unknown>[] = [];
    const client = {
      describeCollection: schemaOf([{ name: "__virtual_pk__", data_type: "Int64" }, { name: "code", data_type: "Int64" }]),
      query: async (request: Record<string, unknown>) => {
        requests.push(request);
        return { status: OK, data: [{ __virtual_pk__: "11", code: "1", title: "x" }, { __virtual_pk__: "12", code: "2", title: "y" }] };
      },
    };
    const rows = await rt.getRows(client, { collection_name: "shelf", ids: ["2", "1"], output_fields: ["code", "title"], key_field: "code",
      integers: ["code"] });
    assert.equal(requests[0].filter, "code in [2, 1]");
    assert.deepEqual(rows, [{ code: 2, title: "y" }, { code: 1, title: "x" }]);
  });
});

describe("external collections (MAPPING.md note 15)", () => {
  test("hits take the key from the source-backed field and drop the virtual key", () => {
    const hits = rt.hits({ results: { status: OK, results: [{ id: "449", score: 0.5, sku: "b-2", title: "t", __virtual_pk__: "449" }] },
      metric: "COSINE", primary_key: "sku", key_field: "sku" });
    assert.deepEqual(hits, [{ id: "b-2", score: 0.5, title: "t" }]);
  });

  test("externalSpec reads its credentials from the environment and names the missing variables", () => {
    for (const name of VARIABLES) delete process.env[name];
    assert.throws(() => rt.externalSpec({ source: "minio://minio:9000/a-bucket/x", format: "parquet" }), /VECDSL_MILVUS_EXTFS_ACCESS_KEY_ID/);
    process.env.VECDSL_MILVUS_EXTFS_ACCESS_KEY_ID = "key-id";
    assert.throws(() => rt.externalSpec({ source: "minio://minio:9000/a-bucket/x", format: "parquet" }), /one of them is not set/);
    process.env.VECDSL_MILVUS_EXTFS_ACCESS_KEY_VALUE = "s3cr3t-value";
    assert.equal(rt.externalSpec({ source: "minio://minio:9000/a-bucket/x", format: "parquet" }),
      '{"extfs": {"access_key_id": "key-id", "access_key_value": "s3cr3t-value", "cloud_provider": "minio"}, "format": "parquet"}');
    assert.throws(() => rt.externalSpec({ source: "s3://lake/x", format: "parquet" }), /VECDSL_MILVUS_EXTFS_REGION/);
  });

  test("redact hides the extfs credentials in describe results and messages", () => {
    process.env.VECDSL_MILVUS_EXTFS_ACCESS_KEY_ID = "key-id";
    process.env.VECDSL_MILVUS_EXTFS_ACCESS_KEY_VALUE = "s3cr3t-value";
    const spec = rt.externalSpec({ source: "minio://m:9000/b/x", format: "parquet" });
    const redacted = rt.redact({ collection: { external_spec: spec, note: "failed with s3cr3t-value" } }) as { collection: Record<string, string> };
    assert.doesNotMatch(JSON.stringify(redacted), /s3cr3t-value|key-id/);
    assert.match(redacted.collection.external_spec, /"access_key_value": "\*\*\*"/);
    assert.equal(redacted.collection.note, "failed with ***");
  });

  test("refreshExternal waits for a running job, then for its own, and reloads a loaded collection", async () => {
    const calls: string[] = [];
    const states: Record<string, string[]> = { "7": ["RefreshCompleted"], "8": ["RefreshInProgress", "RefreshCompleted"] };
    let running = [{ job_id: "7", state: "RefreshInProgress" }];
    const client = {
      listRefreshExternalCollectionJobs: async () => {
        const jobs = running;
        running = [];
        return { status: OK, jobs };
      },
      getRefreshExternalCollectionProgress: async (request: { job_id: string }) => {
        calls.push(`progress ${request.job_id}`);
        return { status: OK, job_info: { state: states[request.job_id].shift(), reason: "" } };
      },
      refreshExternalCollection: async () => {
        calls.push("refresh");
        return { status: OK, job_id: "8" };
      },
      getLoadState: async () => ({ status: OK, state: "LoadStateLoaded" }),
      releaseCollection: async () => {
        calls.push("release");
        return OK;
      },
      loadCollectionSync: async () => {
        calls.push("load");
        return OK;
      },
    };
    await rt.refreshExternal(client, { collection_name: "shelf", wait: true });
    assert.deepEqual(calls, ["progress 7", "refresh", "progress 8", "progress 8", "release", "load"]);
  });
});

describe("roles and users (MAPPING.md notes 16 and 17)", () => {
  test("a role gets one grantPrivilegeV2 per privilege; a user gets its password and roles", async () => {
    const calls: unknown[] = [];
    const client = {
      hasRole: async () => ({ status: OK, hasRole: false }),
      createRole: async (request: unknown) => (calls.push(["createRole", request]), OK),
      grantPrivilegeV2: async (request: unknown) => (calls.push(["grant", request]), OK),
      listUsers: async () => ({ status: OK, usernames: ["root"] }),
      createUser: async (request: unknown) => (calls.push(["createUser", request]), OK),
      grantRole: async (request: unknown) => (calls.push(["grantRole", request]), OK),
      dropUser: async (request: unknown) => (calls.push(["dropUser", request]), OK),
    };
    await rt.createRole(client, { role_name: "readers", grants: [
      { privilege: "CollectionReadOnly", collection_name: "shelf", db_name: "default" },
      { privilege: "Search", collection_name: "*", db_name: "default" }], if_not_exists: true });
    await rt.createUser(client, { user_name: "reader", password: "pw", roles: ["readers"] });
    await rt.dropUser(client, { user_name: "absent", if_exists: true });
    assert.deepEqual(calls, [
      ["createRole", { roleName: "readers" }],
      ["grant", { role: "readers", privilege: "CollectionReadOnly", db_name: "default", collection_name: "shelf" }],
      ["grant", { role: "readers", privilege: "Search", db_name: "default", collection_name: "*" }],
      ["createUser", { username: "reader", password: "pw" }],
      ["grantRole", { username: "reader", roleName: "readers" }],
    ]);
  });
});

describe("groups and deletion of all records", () => {
  test("grouped lists the hits of each group in the order of its best hit", () => {
    const hits = [{ id: 1, genre: "a" }, { id: 2, genre: "b" }, { id: 3, genre: "a" }];
    assert.deepEqual(rt.grouped({ hits, path: ["genre"] }), [{ group: "a", hits: [hits[0], hits[2]] }, { group: "b", hits: [hits[1]] }]);
    assert.deepEqual(rt.grouped({ hits: [{ id: 1, meta: { lang: null } }], path: ["meta", "lang"], hidden: true }),
      [{ group: null, hits: [{ id: 1 }] }]);
  });

  test("deleteAll counts the records, then truncates", async () => {
    const calls: string[] = [];
    const client = {
      count: async () => { calls.push("count"); return { status: OK, data: 3 }; },
      query: async () => { calls.push("count"); return { status: OK, data: [{ "count(*)": 3 }] }; },
      truncateCollection: async () => { calls.push("truncate"); return { error_code: "Success", status: OK }; },
    };
    assert.deepEqual(await rt.deleteAll(client, { collection_name: "items" }), { delete_count: 3 });
    assert.deepEqual(calls, ["count", "truncate"]);
  });
});

describe("whole numbers beyond 2^53 - 1 (MAPPING.md note 11)", () => {
  // the first whole number a double rounds, two neighbouring keys of a server, and the bounds of 64 bits, as the Node SDK reads them
  const WIDE = ["-9223372036854775808", "-9007199254740993", "9007199254740993", "471396613845947751", "471396613845947752", "9223372036854775807"];
  const schema = { schema: { fields: [{ name: "id", data_type: "Int64", is_primary_key: true }, { name: "stock", data_type: "Int64" },
    { name: "ranks", data_type: "Array", element_type: "Int64" }, { name: "meta", data_type: "JSON" }], functions: [] } };
  const described = async () => ({ status: OK, ...schema });

  test("a sort, a window, a group and an aggregation keep neighbouring keys apart; a sum is refused", () => {
    const spec = { keyField: "id", output: ["stock"], integers: ["id", "stock"] };
    const rows = WIDE.map((id) => ({ id, score: 0.5, stock: String(-(BigInt(id) + 1n)) }));
    const ids = (answer: unknown) => (answer as Record<string, unknown>[]).map((row) => row.id);
    assert.deepEqual(ids(rt.shape({ candidates: rows, spec: { ...spec, sort: [{ field: ["stock"], direction: "asc" }] }, vectors: [] })), [...WIDE].reverse());
    assert.deepEqual(ids(rt.shape({ candidates: [...rows].reverse(), spec: { ...spec, sort: [{ field: ["id"], direction: "asc" }], limit: 5 }, vectors: [] })), WIDE.slice(0, 5));
    const grouped = rt.shape({ candidates: rows, spec: { ...spec, group: { field: ["stock"], size: 1 } }, vectors: [] }) as { group: unknown }[];
    assert.deepEqual(grouped.map((group) => group.group), rows.map((row) => row.stock));
    const aggregated = (kind: string) => rt.shape({ candidates: rows, spec: { ...spec, aggregations: [{ kind, field: ["id"], name: "value" }] }, vectors: [] });
    assert.deepEqual((aggregated("max") as Record<string, unknown>).aggregations, { value: "9223372036854775807" });
    assert.throws(() => aggregated("sum"), /sum over the field id, which holds whole numbers beyond 9007199254740991/);
  });

  test("a BigInt goes to the SDK as its digits, for a bigint field alone", async () => {
    const sent: Record<string, unknown>[] = [];
    const client = {
      describeCollection: described,
      upsert: async (request: { data: Record<string, unknown>[] }) => (sent.push(...request.data), { status: OK, upsert_cnt: String(request.data.length) }),
      get: async (request: { ids: unknown[] }) => (sent.push({ ids: request.ids }), { status: OK, data: [] }),
      delete: async (request: { ids: unknown[] }) => (sent.push({ ids: request.ids }), { status: OK, delete_cnt: "1" }),
    };
    await rt.upsertRows(client, { collection_name: "items", rows: [{ id: 471396613845947751n, stock: 5, ranks: [1, -9223372036854775808n] }] });
    await rt.getRows(client, { collection_name: "items", ids: [471396613845947751n, 4] });
    await rt.deleteRows(client, { collection_name: "items", ids: [9223372036854775807n] });
    assert.deepEqual(sent, [{ id: "471396613845947751", stock: 5, ranks: [1, "-9223372036854775808"] },
      { ids: ["471396613845947751", 4] }, { ids: ["9223372036854775807"] }]);
    await assert.rejects(rt.upsertRows(client, { collection_name: "items", rows: [{ id: 1, meta: { n: 9007199254740993n } }] }),
      /a BigInt in the field meta of items; only bigint fields and arrays of bigint take one/);
  });

  test("a scroll reads the smallest key too and pages by the last one", async () => {
    const filters: string[] = [];
    const pages = [[...Array(1000).keys()].map((n) => ({ id: String(-9223372036854775808n + BigInt(n)) })), [{ id: "471396613845947751" }]];
    const client = { describeCollection: described, query: async (request: { filter: string }) => (filters.push(request.filter), { status: OK, data: pages.shift() }) };
    const rows = await rt.scroll(client, { collection_name: "items", filter: "stock > 1", output_fields: ["id"], integers: ["id"] }) as { id: unknown }[];
    assert.deepEqual([rows.length, rows[0].id, rows[1000].id], [1001, "-9223372036854775808", "471396613845947751"]);
    assert.deepEqual(filters, ["(stock > 1)", "id > -9223372036854774809 and (stock > 1)"]);
  });

  test("a limited deletion takes the smallest keys by value; array-remove finds INT64 elements, which the SDK reads as text", async () => {
    const calls: unknown[] = [];
    const client = {
      describeCollection: described,
      query: async () => ({ status: OK, data: ["10", "9", "471396613845947752", "471396613845947751", "-3"].map((id) => ({ id })) }),
      delete: async (request: { ids: unknown[] }) => (calls.push(request.ids), { status: OK, delete_cnt: String(request.ids.length) }),
      get: async () => ({ status: OK, data: [{ id: "1", ranks: ["7", "471396613845947751", "8"] }] }),
      upsert: async (request: { data: Record<string, unknown>[] }) => (calls.push(request.data[0].ranks), { status: OK, upsert_cnt: "1" }),
    };
    await rt.deleteMatching(client, { collection_name: "items", primary_key: "id", limit: 4 });
    await rt.updateRows(client, { collection_name: "items", primary_key: "id", ids: [1], values: { ranks: [7, 471396613845947751n] }, pull: ["ranks"] });
    assert.deepEqual(calls, [["-3", "9", "10", "471396613845947751"], ["8"]]);
  });
});

test("the declared length counts characters, before anything is written (MAPPING.md note 21)", async () => {
  let sent = 0;
  const client = { upsert: async (request: { data: unknown[] }) => ((sent += request.data.length), { status: OK, upsert_cnt: String(request.data.length) }) };
  const upsert = (...rows: unknown[]) => rt.upsertRows(client, { collection_name: "c", rows, lengths: { title: 4, tags: 2, passages: { tag: 3 } } });
  await upsert({ id: 1, title: "\u0161\u0111\u4e2d\u{1f600}", tags: ["ab", "c"], passages: [{ tag: "\u010d\u0107\u017e" }, { pages: 4 }] });
  await assert.rejects(upsert({ id: 1, title: "a" }, { id: 2, title: "abcde" }), /title is longer than 4 characters/);
  await assert.rejects(upsert({ id: 2, tags: ["ab", "abc"] }), /tags is longer than 2 characters/);
  await assert.rejects(upsert({ id: 2, passages: [{ tag: "a" }, { tag: "abcd" }] }), /passages\.tag is longer than 3 characters/);
  assert.equal(sent, 1);
});

test("a snapshot is dropped once its export has released it; any other refusal is raised at once (MAPPING.md note 13)", async () => {
  const reasons = ["active pins exist, unpin before dropping: snapshot is pinned[snapshot=s]", "", "no such snapshot"];
  let calls = 0;
  const client = { dropSnapshot: async () => {
    const reason = reasons[calls++];
    return { error_code: reason ? "UnexpectedError" : "Success", reason, code: reason ? 2601 : 0 };
  } };
  await rt.dropSnapshot(client, { snapshot_name: "s", collection_name: "items" });
  assert.equal(calls, 2);
  await assert.rejects(rt.dropSnapshot(client, { snapshot_name: "s", collection_name: "items" }), /no such snapshot/);
  assert.equal(calls, 3);
});
