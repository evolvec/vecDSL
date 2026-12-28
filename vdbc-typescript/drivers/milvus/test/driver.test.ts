// Unit tests of @vecdsl/driver-milvus: the SPI pieces on their own, then the driver through the core with
// the toolchain (VECDSL_CLI_JAR, else the repository's vecdsl-cli jar), and against a server when
// VECDSL_TEST_MILVUS_URL names one (for example http://localhost:19530, with VECDSL_MILVUS_TOKEN when it needs a
// token), the variable of the Python driver's tests.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { after, describe, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as vdbc from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/internal";
import {
  DEFAULT_TOKEN_ENV, SDK_PACKAGE, SUPPORTED, adapt, driver, inTildeRange, installedVersion, liteMessage,
} from "@vecdsl/driver-milvus";

const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const ROOT = resolve(PACKAGE, "../../..");
const candidate = process.env.VECDSL_CLI_JAR ? resolve(process.env.VECDSL_CLI_JAR) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
const JAR = existsSync(candidate) ? candidate : null;
const NEEDS_JAR = JAR === null ? "the toolchain jar is needed: set VECDSL_CLI_JAR" : false;
const SERVER = process.env.VECDSL_TEST_MILVUS_URL ?? "";
const NEEDS_SERVER = NEEDS_JAR || (SERVER === "" ? "set VECDSL_TEST_MILVUS_URL (and VECDSL_MILVUS_TOKEN when the server needs it)" : false);
const sample = (name: string): string =>
  readFileSync(join(ROOT, "spec", "conformance", name, "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
const sdkRequire = createRequire(join(PACKAGE, "package.json"));
type Status = { error_code?: string; code?: number };
type Client = {
  connectPromise: Promise<unknown>;
  hasCollection(args: { collection_name: string }): Promise<{ value: boolean; status: Status }>;
  showCollections(): Promise<{ status: Status; data: unknown[] }>;
  closeConnection(): Promise<unknown>;
};
const MilvusClient = (sdkRequire(SDK_PACKAGE) as { MilvusClient: new (config: Record<string, unknown>) => Client }).MilvusClient;
const token = (): string | undefined => process.env.VECDSL_MILVUS_TOKEN || undefined;

after(async () => {
  await BRIDGE.shutdown();
});

describe("the SPI pieces", () => {
  test("descriptor: vendor, version, the SDK in the generated pin", () => {
    const descriptor = driver.descriptor();
    assert.equal(descriptor.vendor, "milvus");
    assert.equal(descriptor.driverVersion, "0.1.0");
    assert.equal(descriptor.vdbcVersion, "0.1");
    assert.equal(descriptor.conformance, "VDBC Execute");
    assert.deepEqual(descriptor.sdk, { package: "@zilliz/milvus2-sdk-node", installed: installedVersion(SDK_PACKAGE), supported: "~3.0.6" });
    assert.ok(inTildeRange(String(installedVersion(SDK_PACKAGE)), SUPPORTED));
  });

  test("the tilde range of the generated pin", () => {
    assert.equal(inTildeRange("3.0.6", "~3.0.6"), true);
    assert.equal(inTildeRange("3.0.11", "~3.0.6"), true);
    assert.equal(inTildeRange("3.0.5", "~3.0.6"), false);
    assert.equal(inTildeRange("2.6.17", "~3.0.6"), false);
    assert.equal(inTildeRange("3.1.0", "~3.0.6"), false);
    assert.equal(inTildeRange("3.0.7-beta.1", "~3.0.6"), false);
  });

  test("features: as the Python driver, no cancel, the timeout of the core, no session settings", () => {
    const features = driver.features();
    assert.equal(features.cancel, false);
    assert.equal(features.timeout, "core");
    assert.equal(features.transactions, "none");
    assert.equal(features.async, "native");
    assert.equal(features.nativeScore, false);
    assert.deepEqual(features.sessionSettings, []);
  });

  test("accepts: the URL forms of the Python driver (Milvus Lite is accepted, then refused by open)", () => {
    assert.equal(driver.accepts("vecdsl:milvus:http://localhost:19530"), true);
    assert.equal(driver.accepts("vecdsl:milvus:https://in01.api.zillizcloud.com"), true);
    assert.equal(driver.accepts("vecdsl:milvus:lite:./milvus.db"), true);
    assert.equal(driver.accepts("vecdsl:milvus:lite:.db"), false);
    assert.equal(driver.accepts("vecdsl:milvus:lite:./milvus"), false);
    assert.equal(driver.accepts("vecdsl:milvus:http://"), false);
    assert.equal(driver.accepts("vecdsl:milvus:tcp://localhost:19530"), false);
    assert.equal(driver.accepts("vecdsl:qdrant:http://localhost:6333"), false);
  });

  test("open: a Milvus Lite URL is VC007 with the exact message", async () => {
    const url = "vecdsl:milvus:lite:/tmp/milvus.db";
    await assert.rejects(driver.open(url, {}, () => undefined), (error: vdbc.VdbcError) => {
      assert.equal(error.code, "VC007");
      assert.equal(error.message, liteMessage(url));
      assert.equal(error.message, "vecdsl:milvus:lite:/tmp/milvus.db names Milvus Lite, which only the Python driver offers: "
        + "pymilvus starts Milvus Lite (the milvus-lite package) for a .db file, and @zilliz/milvus2-sdk-node has no embedded "
        + "mode; connect to a Milvus server (vecdsl:milvus:http://<host>:19530)");
      return true;
    });
  });

  test("translate: the runtime's status errors by code and name, gRPC errors by status, a closed pool", () => {
    const grpc = (code: number, text: string) => Object.assign(new Error(`${code} ${text}`), { code, details: text, metadata: {} });
    const cases: [unknown, string, boolean, string | null][] = [
      [new Error("Milvus error CollectionNotExists: collection not found[database=default][collection=x]"), "VE003", false, "CollectionNotExists"],
      [new Error("Milvus error 100: collection not found[collection=x]"), "VE003", false, "100"],
      [new Error("Milvus error IndexNotExist: index not found[indexName=i]"), "VE003", false, "IndexNotExist"],
      [new Error("Milvus error UnexpectedError: database not found[database=d]"), "VE003", false, "UnexpectedError"],
      [new Error("Milvus error UnexpectedError: collection already exists[collection=x]"), "VE002", false, "UnexpectedError"],
      [new Error("Milvus error 8: rate limit exceeded[rate=0.1]"), "VE001", true, "8"],
      [new Error("Milvus error RateLimit: request is rejected by grpc RateLimiter middleware"), "VE001", true, "RateLimit"],
      [new Error("Milvus error UnexpectedError: invalid parameter[expected=dim 4][actual=3]"), "VE000", false, "UnexpectedError"],
      [grpc(14, "UNAVAILABLE: No connection established. Last error: connect ECONNREFUSED 127.0.0.1:9"), "VN000", true, "gRPC UNAVAILABLE"],
      [grpc(4, "Deadline exceeded"), "VT000", true, "gRPC DEADLINE_EXCEEDED"],
      [grpc(12, "unknown method ListSnapshots for service milvus.proto.milvus.MilvusService"), "VE000", false, "gRPC UNIMPLEMENTED"],
      [new Error("pool is draining and cannot accept work"), "VN001", true, "Error"],
      [new Error("3 records already exist in items: 1, 2, 3"), "VE002", false, "Error"],
      [new Error("record 9 not found in items"), "VE003", false, "Error"],
    ];
    for (const [error, code, transient, vendorCode] of cases) {
      const failure = driver.translate(error);
      assert.equal(failure.code, code, String(error));
      assert.equal(failure.transient, transient, String(error));
      assert.equal(failure.vendorCode, vendorCode, String(error));
      assert.equal(failure.vendorMessage, (error as Error).message);
    }
  });

  test("adapt: id and score out of each hit, the key field out of each record, Int64 keys as numbers, vectors only when asked for", () => {
    const collections = { items: { name: "items", keyField: "sku", keyType: "int", vectorFields: { embedding: { metric: "cosine" } } } };
    const plan = (ir: vdbc.JsonValue, kind: vdbc.ResultKind) => ({
      index: 0, label: "s", construct: "VectorSearch", kind, ir, collections, parameters: [], provenance: [],
      compiled: async () => null,
    });
    const scored = { $type: "VectorSearch", collection: "items", $norm: { score: {} } };
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ id: "1", score: 0.5, title: "a" }]), [{ key: 1, score: 0.5, fields: { title: "a" } }]);
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ id: "9007199254740993", score: 0.5 }]), [{ key: "9007199254740993", score: 0.5, fields: {} }]);
    assert.deepEqual(adapt(plan({ ...scored, withVectors: true }, "ROWS"), [{ id: 1, score: 0.5, embedding: [1, 0] }]),
      [{ key: 1, score: 0.5, fields: {}, vectors: { embedding: [1, 0] } }]);
    assert.deepEqual(adapt(plan({ $type: "Get", collection: "items" }, "ROWS"), [{ sku: "2", title: "b" }]),
      [{ key: 2, score: null, fields: { title: "b" } }]);
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ group: "books", hits: [{ id: 3, score: 1 }] }]),
      [{ group: "books", hits: [{ key: 3, score: 1, fields: {} }] }]);
    const batch = { $type: "BatchQuery", queries: [scored, { $type: "Count", collection: "items" }] };
    assert.deepEqual(adapt(plan(batch, "BATCH"), [[{ id: 4, score: 0.1 }], 7]), [[{ key: 4, score: 0.1, fields: {} }], 7]);
    const strings = { items: { ...collections.items, keyType: "string" } };
    assert.deepEqual(adapt({ ...plan(scored, "ROWS"), collections: strings }, [{ id: "7", score: 1 }]), [{ key: "7", score: 1, fields: {} }]);
    // the keys of a bigint field are numbers too, and text beyond the safe integers
    const big = { ...plan({ $type: "Get", collection: "items" }, "ROWS"), collections: { items: { ...collections.items, keyType: "bigint" } } };
    assert.deepEqual(adapt(big, [{ sku: "4" }, { sku: "471396613845947751" }]),
      [{ key: 4, score: null, fields: {} }, { key: "471396613845947751", score: null, fields: {} }]);
    // A highlighting statement's fragments are a member of the hit, not a field (MAPPING.md note 12)
    const marked = { ...scored, highlighted: ["title"] };
    assert.deepEqual(adapt(plan(marked, "ROWS"), [{ id: 1, score: 0.5, title: "a", highlight: { title: ["<em>a</em>"] } }]),
      [{ key: 1, score: 0.5, fields: { title: "a" }, highlight: { title: ["<em>a</em>"] } }]);
  });

  test("runtime: the shipped runtime library is the generated one, and its compiled module is the one the driver hands the core", async () => {
    const sync = await import(pathToFileURL(join(PACKAGE, "..", "tools", "sync_runtime.mjs")).href) as {
      rendered(vendor: string, name: string): string;
    };
    const support = driver.runtime!();
    assert.equal(support.libraries.length, 2);
    const library = support.libraries[0]!;
    assert.equal(library.file, "vecdslMilvusRuntime.ts");
    assert.equal(library.source, sync.rendered("milvus", "vecdslMilvusRuntime.ts"));
    assert.equal(typeof (library.module as { connect?: unknown }).connect, "function");
    // The shared result-shape module the runtime imports ships beside it
    const shapes = support.libraries[1]!;
    assert.equal(shapes.file, "vecdslShapes.ts");
    assert.equal(shapes.source, sync.rendered("milvus", "vecdslShapes.ts"));
    assert.equal(typeof (shapes.module as { shape?: unknown }).shape, "function");
    // the INT64 fields the spec names reach the module as numbers (the SDK reads 64-bit integers as text),
    // each element of an INT64 array too; a value beyond the safe integers stays text, a varchar that looks like a number too
    const runtime = library.module as { shape(args: unknown): unknown };
    const candidates = [{ id: "1", score: 0.9, stock: "5", ranks: ["2", "9007199254740993"], title: "12" },
      { id: "2", score: 0.8, stock: "12", ranks: [], title: "7" }];
    const spec = { keyField: "id", sort: [{ field: ["stock"], direction: "desc" }], output: ["stock", "ranks", "title"],
      integers: ["id", "stock", "ranks"] };
    assert.deepEqual(runtime.shape({ candidates, spec, vectors: [] }), [
      { id: 2, score: 0.8, stock: 12, ranks: [], title: "7" },
      { id: 1, score: 0.9, stock: 5, ranks: [2, "9007199254740993"], title: "12" }]);
    // On the native path hits take the INT64 field names too, the key is left to adapt;
    // a highlighting search's fragments go under highlight and a field only the highlighter returned is dropped
    const native = runtime as unknown as { hits(args: unknown): unknown; lexicalHighlighter(args: unknown): unknown };
    const results = { status: { error_code: "Success", code: 0 }, results: [
      { id: "1", score: 0.5, stock: "5", blurb: "b", highlight: { blurb: { fragments: ["<em>b</em>"], scores: [] } } },
      { id: "2", score: 0.4, stock: "9007199254740993", blurb: "c" }] };
    assert.deepEqual(native.hits({ results, metric: "BM25", integers: ["stock"], highlight: ["blurb"], hidden: ["blurb"] }), [
      { id: "1", score: 0.5, stock: 5, highlight: { blurb: ["<em>b</em>"] } },
      { id: "2", score: 0.4, stock: "9007199254740993", highlight: { blurb: [] } }]);
    assert.deepEqual(native.lexicalHighlighter({ fields: ["title"], texts: ["db"] }),
      { type: 0, highlight_query: [{ type: "TextMatch", field: "title", text: "db" }] });
    assert.equal(support.require!(SDK_PACKAGE), sdkRequire(SDK_PACKAGE));
  });

  test("wrap: anything but a MilvusClient is VN004; the ES-module import is the same class", async () => {
    await assert.rejects(driver.wrap({}, {}), { code: "VN004" });
    const esm = (await import(SDK_PACKAGE)) as { MilvusClient: unknown };
    assert.equal(esm.MilvusClient, MilvusClient, "the package is CommonJS only: one class");
  });
});

describe("the driver through the core", { skip: NEEDS_JAR }, () => {
  test("connect: unknown options are VN000, Milvus Lite VC007, a token option VN002 (the core)", async () => {
    await assert.rejects(vdbc.connect("vecdsl:milvus:http://127.0.0.1:9", { driver, options: { unknown: 1 } }), { code: "VN000" });
    await assert.rejects(vdbc.connect("vecdsl:milvus:lite:./x.db", { driver }), { code: "VC007", name: "CapabilityError" });
    await assert.rejects(vdbc.connect("vecdsl:milvus:http://127.0.0.1:9", { driver, options: { token: "x" } }), { code: "VN002" });
  });

  test("connect: one attempt; a server that does not answer is VN000 at once, not after the runtime's 120 s wait", async () => {
    const started = Date.now();
    await assert.rejects(vdbc.connect("vecdsl:milvus:http://127.0.0.1:9", { driver, options: { tokenEnv: "VDBC_TEST_UNSET", timeoutSeconds: 5 },
      env: () => undefined }), (error: vdbc.VdbcError) => {
      assert.equal(error.code, "VN000");
      assert.equal(error.diagnostics[0]?.vendor?.code, "gRPC UNAVAILABLE");
      return true;
    });
    assert.ok(Date.now() - started < 30000, `${Date.now() - started} ms`);
    assert.equal(process.env.VECDSL_CONNECT_TIMEOUT, undefined, "the process environment is restored");
    assert.equal(DEFAULT_TOKEN_ENV, "VECDSL_MILVUS_TOKEN");
  });
});

describe("the driver against a server", { skip: NEEDS_SERVER }, () => {
  test("execute: milvus_demo end to end, each statement in its result kind", async () => {
    const connection = await vdbc.connect(`vecdsl:milvus:${SERVER}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(sample("milvus_demo"));
      const results = await (await prepared.execute()).results();
      const byLabel = new Map(results.map((r) => [r.label, r]));
      const similar = byLabel.get("similar");
      assert.equal(similar?.kind, "ROWS");
      if (similar?.kind === "ROWS") {
        const hits = await similar.rows.fetchAll();
        assert.deepEqual(hits.map((h) => h.key), [1, 2, 4]);
        // the Milvus runtime does not round (its scores are the server's floats); the recording rounds to six digits
        assert.deepEqual(hits.map((h) => Number((h.score ?? NaN).toFixed(6))), [1, 0.977841, 0.754831]);
      }
      const remaining = byLabel.get("remaining");
      assert.equal(remaining?.kind === "VALUE" ? remaining.value : null, 3);
      assert.equal(await connection.isValid(), true);
      assert.match(String(await driver.serverVersion((connection as unknown as { session: vdbc.Session }).session)), /^v?\d+\.\d+\.\d+/);
      await prepared.execute("dropOld");
    } finally {
      await connection.close();
    }
    assert.equal(await connection.isValid(), false);
  });

  test("close: an owned client is closed; a wrapped one is left as it was", async () => {
    const owned = await vdbc.connect(`vecdsl:milvus:${SERVER}`, { driver });
    const client = owned.unwrap() as Client;
    await owned.close();
    await assert.rejects(client.showCollections(), /pool is draining/);
    const mine = new MilvusClient({ address: SERVER, token: token() });
    await mine.connectPromise;
    const wrapped = await vdbc.wrap(mine, "milvus", { driver, toolchain: { jar: JAR as string } });
    assert.equal(wrapped.unwrap(), mine);
    const prepared = await wrapped.prepare(sample("milvus_demo"));
    await prepared.execute("dropOld");
    await prepared.execute("createProducts");
    const seeded = await prepared.execute("seed");
    assert.deepEqual(seeded.kind === "COUNT" ? seeded.counts : null, { insert_count: 4, skipped: 0 });
    await prepared.execute("dropOld");
    await wrapped.close();
    assert.equal((await mine.hasCollection({ collection_name: "products" })).value, false);
    assert.ok(Array.isArray((await mine.showCollections()).data));
    await mine.closeConnection();
  });

  test("errors: a missing collection is VE003 with the Milvus status name and the runtime's message", async () => {
    const connection = await vdbc.connect(`vecdsl:milvus:${SERVER}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(sample("milvus_demo"));
      await prepared.execute("dropOld");
      await assert.rejects(prepared.execute("remaining"), (error: vdbc.VdbcError) => {
        assert.equal(error.code, "VE003");
        assert.equal(error.diagnostics[0]?.vendor?.code, "CollectionNotExists");
        assert.match(error.message, /^Milvus error CollectionNotExists: collection not found/);
        assert.equal(error.message, (error.cause as Error).message);
        return true;
      });
    } finally {
      await connection.close();
    }
  });
});

describe("A field named score", () => {
  test("a scroll may sort by it: its records have no score of their own", async () => {
    const library = driver.runtime!().libraries.find((item) => item.file === "vecdslMilvusRuntime.ts")!;
    const rt = library.module as { shape(...args: unknown[]): unknown };
    const records = [{ id: 1, score: 5, highlight: "x" }, { id: 2, score: 1, highlight: "y" }];
    const spec = { keyField: "id", score: null, sort: [{ field: ["score"], direction: "asc" }], output: ["score", "highlight"] };
    assert.deepEqual(await rt.shape({ candidates: records, spec, vectors: [] }), [records[1], records[0]]);
  });
});

describe("The keys of an auto-id collection", () => {
  type Args = Record<string, any>;
  const library = driver.runtime!().libraries.find((item) => item.file === "vecdslMilvusRuntime.ts")!;
  const rt = library.module as Record<"insertRows", (client: unknown, args: Args) => Promise<Args>>;
  const own = /a record with the key id for an auto-id collection/;

  test("an insert returns the keys of the server's answer, over the batches; a record that brings one stops it before the first request", async () => {
    const sent: Args[] = [];
    const insert = async ({ data }: Args): Promise<Args> => {
      const first = 100 + sent.length;
      sent.push(...(data as Args[]));
      return { status: { error_code: "Success", code: 0 }, insert_cnt: String(data.length),
        IDs: { id_field: "int_id", int_id: { data: (data as Args[]).map((_, index) => String(first + index)) } } };
    };
    const args = { collection_name: "notes", primary_key: "id", batch_size: 2, auto_id: true };
    const result = await rt.insertRows({ insert }, { ...args, rows: [{ title: "t0" }, { title: "t1" }, { title: "t2" }] });
    assert.deepEqual([result.insert_count, (result.generated_keys as unknown[]).map(Number)], [3, [100, 101, 102]]);
    await assert.rejects(rt.insertRows({ insert }, { ...args, rows: [{ id: 7 }] }), own);
    assert.equal(sent.length, 3);
  });
});
