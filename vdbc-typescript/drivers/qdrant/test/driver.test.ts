// Unit tests of @vecdsl/driver-qdrant: the SPI pieces on their own, then the driver through the core with
// the toolchain (VECDSL_CLI_JAR, else the repository's vecdsl-cli jar), and against a server when
// VECDSL_TEST_QDRANT_URL names one (for example http://localhost:6333, with VECDSL_QDRANT_API_KEY when it needs a key),
// the variable of the Python driver's tests.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { after, describe, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as vdbc from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/internal";
import {
  CLOSED, DEFAULT_API_KEY_ENV, SDK_PACKAGE, SUPPORTED, adapt, driver, inTildeRange, installedVersion, localModeMessage,
} from "@vecdsl/driver-qdrant";

const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const ROOT = resolve(PACKAGE, "../../..");
const candidate = process.env.VECDSL_CLI_JAR ? resolve(process.env.VECDSL_CLI_JAR) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
const JAR = existsSync(candidate) ? candidate : null;
const NEEDS_JAR = JAR === null ? "the toolchain jar is needed: set VECDSL_CLI_JAR" : false;
const SERVER = process.env.VECDSL_TEST_QDRANT_URL ?? "";
const NEEDS_SERVER = NEEDS_JAR || (SERVER === "" ? "set VECDSL_TEST_QDRANT_URL (and VECDSL_QDRANT_API_KEY when the server needs it)" : false);
const sample = (name: string): string =>
  readFileSync(join(ROOT, "spec", "conformance", name, "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
const sdkRequire = createRequire(join(PACKAGE, "package.json"));
type Client = { getCollections(): Promise<{ collections: unknown[] }>; collectionExists(name: string): Promise<{ exists: boolean }> };
const QdrantClient = (sdkRequire(SDK_PACKAGE) as { QdrantClient: new (options: Record<string, unknown>) => Client }).QdrantClient;

after(async () => {
  await BRIDGE.shutdown();
});

describe("the SPI pieces", () => {
  test("descriptor: vendor, version, the SDK in the generated pin", () => {
    const descriptor = driver.descriptor();
    assert.equal(descriptor.vendor, "qdrant");
    assert.equal(descriptor.driverVersion, "0.1.0");
    assert.equal(descriptor.vdbcVersion, "0.1");
    assert.equal(descriptor.conformance, "VDBC Execute");
    assert.deepEqual(descriptor.sdk, { package: "@qdrant/js-client-rest", installed: installedVersion(SDK_PACKAGE), supported: "~1.20.0" });
    assert.ok(inTildeRange(String(installedVersion(SDK_PACKAGE)), SUPPORTED));
  });

  test("the tilde range of the generated pin", () => {
    assert.equal(inTildeRange("1.20.0", "~1.20.0"), true);
    assert.equal(inTildeRange("1.20.7", "~1.20.0"), true);
    assert.equal(inTildeRange("1.19.0", "~1.20.0"), false);
    assert.equal(inTildeRange("1.21.0", "~1.20.0"), false);
    assert.equal(inTildeRange("1.20.1-rc.1", "~1.20.0"), false);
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

  test("accepts: the URL forms of the Python driver (local mode is accepted, then refused by open)", () => {
    assert.equal(driver.accepts("vecdsl:qdrant:http://localhost:6333"), true);
    assert.equal(driver.accepts("vecdsl:qdrant:https://example.cloud.qdrant.io"), true);
    assert.equal(driver.accepts("vecdsl:qdrant::memory:"), true);
    assert.equal(driver.accepts("vecdsl:qdrant:local:./data"), true);
    assert.equal(driver.accepts("vecdsl:qdrant:local:"), false);
    assert.equal(driver.accepts("vecdsl:qdrant:ftp://x"), false);
    assert.equal(driver.accepts("vecdsl:duckdb::memory:"), false);
  });

  test("open: the local-mode URLs are VC007 with the exact message", async () => {
    for (const url of ["vecdsl:qdrant::memory:", "vecdsl:qdrant:local:/tmp/qdrant"]) {
      await assert.rejects(driver.open(url, {}, () => undefined), (error: vdbc.VdbcError) => {
        assert.equal(error.code, "VC007");
        assert.equal(error.message, localModeMessage(url));
        assert.match(error.message, /@qdrant\/js-client-rest has no local mode/);
        return true;
      });
    }
  });

  test("translate: HTTP status first, the server's text kept in the message, network and timeout errors", () => {
    const api = (status: number, statusText: string, error: string) =>
      Object.assign(new Error(statusText), { status, statusText, data: { status: { error }, time: 0 } });
    const cases: [unknown, string, boolean, string | null][] = [
      [api(404, "Not Found", "Not found: Collection `x` doesn't exist!"), "VE003", false, "HTTP 404"],
      [api(409, "Conflict", "Wrong input: Collection `x` already exists!"), "VE002", false, "HTTP 409"],
      [api(400, "Bad Request", "Wrong input: Vector dimension error: expected dim: 2, got 3"), "VE000", false, "HTTP 400"],
      [api(503, "Service Unavailable", "busy"), "VE001", true, "HTTP 503"],
      [new Error("Unexpected Response: 404 (Not Found)\nRaw response content:\n{}"), "VE003", false, "HTTP 404"],
      [Object.assign(new TypeError("fetch failed"), { cause: Object.assign(new Error("connect ECONNREFUSED 127.0.0.1:9"), { code: "ECONNREFUSED" }) }),
        "VN000", true, "TypeError (ECONNREFUSED)"],
      [Object.assign(new TypeError("fetch failed"), { cause: Object.assign(new Error("Connect Timeout Error"), { code: "UND_ERR_CONNECT_TIMEOUT" }) }),
        "VT001", true, "TypeError (UND_ERR_CONNECT_TIMEOUT)"],
    ];
    for (const [error, code, transient, vendorCode] of cases) {
      const failure = driver.translate(error);
      assert.equal(failure.code, code, String(error));
      assert.equal(failure.transient, transient, String(error));
      assert.equal(failure.vendorCode, vendorCode, String(error));
      assert.equal(failure.vendorMessage, (error as Error).message);
    }
    const missing = api(404, "Not Found", "Not found: Collection `x` doesn't exist!");
    assert.equal(driver.translate(missing).vendorMessage, "Not Found: Not found: Collection `x` doesn't exist!");
    assert.equal(missing.message, "Not Found: Not found: Collection `x` doesn't exist!", "the same error object carries the text");
    class QdrantClientTimeoutError extends Error {}
    assert.equal(driver.translate(new QdrantClientTimeoutError("This operation was aborted")).code, "VT000");
  });

  test("adapt: id and score out of each hit, the key field out of each record, vectors only when asked for", () => {
    const collections = { items: { name: "items", keyField: "sku", keyType: "int", vectorFields: { embedding: { metric: "cosine" } } } };
    const plan = (ir: vdbc.JsonValue, kind: vdbc.ResultKind) => ({
      index: 0, label: "s", construct: "VectorSearch", kind, ir, collections, parameters: [], provenance: [],
      compiled: async () => null,
    });
    const scored = { $type: "VectorSearch", collection: "items", $norm: { score: {} } };
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ id: 1, score: 0.5, title: "a" }]), [{ key: 1, score: 0.5, fields: { title: "a" } }]);
    assert.deepEqual(adapt(plan({ ...scored, withVectors: true }, "ROWS"), [{ id: 1, score: 0.5, embedding: [1, 0] }]),
      [{ key: 1, score: 0.5, fields: {}, vectors: { embedding: [1, 0] } }]);
    assert.deepEqual(adapt(plan({ $type: "Get", collection: "items" }, "ROWS"), [{ sku: 2, title: "b" }]),
      [{ key: 2, score: null, fields: { title: "b" } }]);
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ group: "books", hits: [{ id: 3, score: 1 }] }]),
      [{ group: "books", hits: [{ key: 3, score: 1, fields: {} }] }]);
    const batch = { $type: "BatchQuery", queries: [scored, { $type: "Count", collection: "items" }] };
    assert.deepEqual(adapt(plan(batch, "BATCH"), [[{ id: 4, score: 0.1 }], 7]), [[{ key: 4, score: 0.1, fields: {} }], 7]);
  });

  test("runtime: the shipped runtime library is the generated one, and its compiled module is the one the driver hands the core", async () => {
    const sync = await import(pathToFileURL(join(PACKAGE, "..", "tools", "sync_runtime.mjs")).href) as {
      rendered(vendor: string, name: string): string;
    };
    const support = driver.runtime!();
    assert.deepEqual(support.libraries.map((l) => l.file), ["vecdslQdrantRuntime.ts", "vecdslShapes.ts"]);
    assert.equal(support.libraries[1]!.source, sync.rendered("qdrant", "vecdslShapes.ts"));
    assert.equal(typeof (support.libraries[1]!.module as { shape?: unknown }).shape, "function");
    const library = support.libraries[0]!;
    assert.equal(library.file, "vecdslQdrantRuntime.ts");
    assert.equal(library.source, sync.rendered("qdrant", "vecdslQdrantRuntime.ts"));
    assert.equal(typeof (library.module as { connect?: unknown }).connect, "function");
    assert.equal(support.require!(SDK_PACKAGE), sdkRequire(SDK_PACKAGE));
  });
});

describe("the driver through the core", { skip: NEEDS_JAR }, () => {
  test("connect: unknown options are VN000, local mode VC007, a key option VN002 (the core)", async () => {
    await assert.rejects(vdbc.connect("vecdsl:qdrant:http://127.0.0.1:9", { driver, options: { unknown: 1 } }), { code: "VN000" });
    await assert.rejects(vdbc.connect("vecdsl:qdrant::memory:", { driver }), { code: "VC007", name: "CapabilityError" });
    await assert.rejects(vdbc.connect("vecdsl:qdrant:http://127.0.0.1:9", { driver, options: { apiKey: "x" } }), { code: "VN002" });
  });

  test("connect: apiKeyEnv names a variable, an unset one means no key; the client connects lazily", async () => {
    const connection = await vdbc.connect("vecdsl:qdrant:http://127.0.0.1:9", { driver, options: { apiKeyEnv: "VDBC_TEST_UNSET_KEY", timeoutSeconds: 2 },
      env: () => undefined });
    assert.equal(await connection.isValid(), false, "nothing listens on port 9");
    await connection.close();
    assert.equal(DEFAULT_API_KEY_ENV, "VECDSL_QDRANT_API_KEY");
  });
});

describe("the driver against a server", { skip: NEEDS_SERVER }, () => {
  test("execute: qdrant_demo end to end, each statement in its result kind", async () => {
    const connection = await vdbc.connect(`vecdsl:qdrant:${SERVER}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(sample("qdrant_demo"));
      const results = await (await prepared.execute()).results();
      const byLabel = new Map(results.map((r) => [r.label, r]));
      const similar = byLabel.get("similar");
      assert.equal(similar?.kind, "ROWS");
      if (similar?.kind === "ROWS") {
        const hits = await similar.rows.fetchAll();
        assert.deepEqual(hits.map((h) => h.key), [1, 2, 4]);
        assert.deepEqual(hits.map((h) => h.score), [1, 0.977841, 0.754831]);
      }
      const remaining = byLabel.get("remaining");
      assert.equal(remaining?.kind === "VALUE" ? remaining.value : null, 3);
      assert.equal(await connection.isValid(), true);
      assert.match(String(await driver.serverVersion((connection as unknown as { session: vdbc.Session }).session)), /^\d+\.\d+\.\d+/);
      await prepared.execute("dropOld");
    } finally {
      await connection.close();
    }
    assert.equal(await connection.isValid(), false);
    assert.equal((connection.unwrap as unknown) !== undefined, true);
  });

  test("close: an owned client gets the closed mark; a wrapped one is left as it was", async () => {
    const owned = await vdbc.connect(`vecdsl:qdrant:${SERVER}`, { driver });
    const client = owned.unwrap() as Client & { [CLOSED]?: boolean };
    await owned.close();
    assert.equal(client[CLOSED], true);
    const mine = new QdrantClient({ url: SERVER, apiKey: process.env.VECDSL_QDRANT_API_KEY || undefined, checkCompatibility: false });
    const wrapped = await vdbc.wrap(mine, "qdrant", { driver });
    assert.equal(wrapped.unwrap(), mine);
    await wrapped.close();
    assert.equal((mine as { [CLOSED]?: boolean })[CLOSED], undefined);
    assert.ok(Array.isArray((await mine.getCollections()).collections));
  });

  test("wrap: the CommonJS and the ES module QdrantClient, anything else VN004", async () => {
    await assert.rejects(vdbc.wrap({}, "qdrant", { driver }), { code: "VN004" });
    const esm = (await import(SDK_PACKAGE)) as { QdrantClient: new (options: Record<string, unknown>) => Client };
    for (const Klass of [QdrantClient, esm.QdrantClient]) {
      const client = new Klass({ url: SERVER, apiKey: process.env.VECDSL_QDRANT_API_KEY || undefined, checkCompatibility: false });
      const wrapped = await vdbc.wrap(client, "qdrant", { driver, toolchain: { jar: JAR as string } });
      const prepared = await wrapped.prepare(sample("qdrant_demo"));
      await prepared.execute("dropOld");
      await prepared.execute("createProducts");
      const seeded = await prepared.execute("seed");
      assert.deepEqual(seeded.kind === "COUNT" ? seeded.counts : null, { insert_count: 4, skipped: 0 });
      await prepared.execute("dropOld");
      await wrapped.close();
      assert.equal((await client.collectionExists("products")).exists, false);
    }
  });

  test("errors: a missing collection is VE003 with the HTTP status and the server's text", async () => {
    const connection = await vdbc.connect(`vecdsl:qdrant:${SERVER}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(sample("qdrant_demo"));
      await prepared.execute("dropOld");
      await assert.rejects(prepared.execute("remaining"), (error: vdbc.VdbcError) => {
        assert.equal(error.code, "VE003");
        assert.equal(error.diagnostics[0]?.vendor?.code, "HTTP 404");
        assert.match(error.message, /doesn't exist/);
        assert.equal(error.message, (error.cause as Error).message);
        return true;
      });
    } finally {
      await connection.close();
    }
  });
});

describe("A JWT as the connection's api-key, shard snapshots", () => {
  const runtimeModule = (): Record<string, (client: unknown, args: Record<string, unknown>) => Promise<unknown>> =>
    driver.runtime!().libraries.find((item) => item.file === "vecdslQdrantRuntime.ts")!.module as never;

  test("a JWT signed outside the program is sent unchanged as the api-key header of every request", async () => {
    const { createHmac } = await import("node:crypto");
    const { createServer } = await import("node:http");
    const part = (data: string | Buffer): string => Buffer.from(data).toString("base64url");
    const unsigned = `${part(JSON.stringify({ alg: "HS256", typ: "JWT" }))}.${part(JSON.stringify({ access: [{ collection: "books", access: "r" }] }))}`;
    const token = `${unsigned}.${part(createHmac("sha256", "vecdsl-local-key").update(unsigned).digest())}`;
    const seen: (string | undefined)[] = [];
    const server = createServer((request, response) => {
      seen.push(request.headers["api-key"] as string | undefined);
      const body = request.url?.startsWith("/collections") ? { result: { collections: [] }, status: "ok", time: 0 } : { title: "qdrant", version: "1.20.0" };
      response.writeHead(200, { "Content-Type": "application/json" });
      response.end(JSON.stringify(body));
    });
    await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
    try {
      const port = (server.address() as { port: number }).port;
      const rt = runtimeModule() as unknown as { connect(args: Record<string, unknown>): Promise<{ qdrant: { getCollections(): Promise<{ collections: unknown[] }> } }> };
      const client = await rt.connect({ uri: `http://127.0.0.1:${port}`, api_key: token });
      assert.deepEqual((await client.qdrant.getCollections()).collections, []);
    } finally {
      await new Promise((done) => server.close(done));
    }
    assert.ok(seen.length > 0 && seen.every((value) => value === token), "every request carries the JWT");
  });

  test("scope shard: one snapshot per shard under the vecDSL name; listed, dropped shard by shard; restore and remote shards refused", async () => {
    const rt = runtimeModule();
    const files = new Map<number, string[]>([[0, []], [1, []]]);
    let metadata: Record<string, unknown> = {};
    const calls: string[] = [];
    const fake = (remote: number[] = []): unknown => ({
      qdrant: {
        getCollection: async () => ({ config: { metadata: { ...metadata } }, update_queue: { length: 0 }, status: "green" }),
        getCollections: async () => ({ collections: [{ name: "items" }] }),
        updateCollection: async (_name: string, body: { metadata: Record<string, unknown> }) => { metadata = { ...metadata, ...body.metadata }; return true; },
        collectionClusterInfo: async () => ({ local_shards: [{ shard_id: 0 }, { shard_id: 1 }].filter((s) => !remote.includes(s.shard_id) || s.shard_id === 0),
          remote_shards: remote.map((shard_id) => ({ shard_id })) }),
        createShardSnapshot: async (name: string, shard: number) => {
          calls.push(`create ${shard}`);
          const file = `${name}-shard-${shard}-${files.get(shard)!.length}.snapshot`;
          files.get(shard)!.push(file);
          return { name: file };
        },
        listShardSnapshots: async (_name: string, shard: number) => (files.get(shard) ?? []).map((name) => ({ name })),
        deleteShardSnapshot: async (_name: string, shard: number, file: string) => { files.set(shard, files.get(shard)!.filter((f) => f !== file)); return true; },
        listSnapshots: async () => [],
      },
    });
    const client = fake();
    const made = await rt.createSnapshot!(client, { name: "items", snapshot: "byShard", scope: "shard" });
    assert.deepEqual(made, { snapshot: "byShard", shards: { 0: "items-shard-0-0.snapshot", 1: "items-shard-1-0.snapshot" } });
    assert.deepEqual(metadata.vecdsl_snapshots, { byShard: { shards: { 0: "items-shard-0-0.snapshot", 1: "items-shard-1-0.snapshot" } } });
    assert.deepEqual(await rt.listObjects!(client, { kind: "snapshots", scope: "items" }), ["byShard"]);
    await assert.rejects(rt.restoreSnapshot!(client, { name: "items", snapshot: "byShard", source: "items" }),
      { message: /^restoring a shard snapshot; a Qdrant restore recovers a collection snapshot/ });
    await rt.dropSnapshot!(client, { snapshot: "byShard" });
    assert.deepEqual([files.get(0), files.get(1), metadata.vecdsl_snapshots], [[], [], {}]);
    calls.length = 0;
    await assert.rejects(rt.createSnapshot!(fake([1]), { name: "items", snapshot: "byShard", scope: "shard" }),
      { message: /^shard snapshots of shards \[1\] of items, which have no replica on this peer/ });
    assert.deepEqual(calls, []);
  });
});

describe("The field limit helper at a multi-byte boundary", () => {
  test("max_size counts UTF-8 bytes, max-length characters; the Qdrant runtime's messages", async () => {
    // "\u00e9\u00e9" is 2 characters in 4 bytes: within max_size 4; "\u00e9\u00e9\u00e9" is 3 characters in 6 bytes: refused
    const cases: [Record<string, unknown>, string, string | null][] = [
      [{ body: { max_size: 4 } }, "\u00e9\u00e9", null],
      [{ body: { max_size: 4 } }, "\u00e9\u00e9\u00e9", "body is larger than 4 bytes"],
      [{ body: { max_size: 4 } }, "abc\u00e9", "body is larger than 4 bytes"],
      [{ body: { max_size: 4 } }, "abcd", null],
      [{ body: { max_length: 3 } }, "\u00e9\u00e9\u00e9", null],
      [{ body: { max_length: 3 } }, "\u00e9\u00e9\u00e9\u00e9", "body is longer than 3 characters"],
    ];
    const library = driver.runtime!().libraries.find((item) => item.file === "vecdslQdrantRuntime.ts")!;
    const rt = library.module as { insertRows(client: unknown, args: Record<string, unknown>): Promise<unknown> };
    // the check runs on every point before the first request; a record within its limits reaches the client, which refuses
    const unsent = new Proxy({}, { get: () => { throw new Error("sent"); } });
    const outcome = (limits: Record<string, unknown>, value: string) =>
      rt.insertRows(unsent, { collection: { name: "notes", key: "id", limits }, rows: [{ id: 1, body: value }] });
    for (const [limits, value, message] of cases) {
      await assert.rejects(outcome(limits, value), { message: message ?? "sent" });
    }
  });
});

describe("An update with null values", () => {
  test("payload fields and named vectors set to null are deleted; the primary key cannot be null", async () => {
    const calls: [string, unknown, unknown][] = [];
    const record = (name: string, member: string) => async (_collection: string, body: Record<string, unknown>) => {
      calls.push([name, body[member], body["points"]]);
      return { status: "completed" };
    };
    const client = { qdrant: { deleteVectors: record("deleteVectors", "vector"), deletePayload: record("deletePayload", "keys"),
      setPayload: record("setPayload", "payload"), updateVectors: record("updateVectors", "points"),
      retrieve: async (_name: string, body: { ids: unknown[] }) => body.ids.map((id) => ({ id })) } };
    const library = driver.runtime!().libraries.find((item) => item.file === "vecdslQdrantRuntime.ts")!;
    const rt = library.module as { updateRows(client: unknown, args: Record<string, unknown>): Promise<unknown> };
    const collection = { name: "marks", key: "id", vectors: ["v", "w"] };
    await rt.updateRows(client, { collection, ids: [1], values: { a: null, b: 7, w: null } });
    assert.deepEqual(calls.filter(([name]) => name.startsWith("delete")).map(([name, names]) => [name, names]),
      [["deleteVectors", ["w"]], ["deletePayload", ["a"]]]);
    await assert.rejects(rt.updateRows(client, { collection, ids: [1], values: { id: null } }), /cannot change the primary key id/);
  });

  const wide = (): Record<string, (client: unknown, args: Record<string, unknown>) => Promise<unknown>> =>
    driver.runtime!().libraries.find((item) => item.file === "vecdslQdrantRuntime.ts")!.module as never;

  test("the result-shape clauses keep whole numbers beyond 2^53: two neighbours stay two groups, keys and terms; a sum is refused", async () => {
    const base = 471396613845947751n;
    const candidates = [0n, 1n, 2n, 3n].map((i) => ({ id: base + i, score: 1 - Number(i) / 10, n: base + i / 2n }));
    const spec = { offset: null, limit: 10, score: "similarity", keyField: "id", output: ["n"] };
    const shaped = async (clause: Record<string, unknown>): Promise<never> =>
      await wide().shape!(null, { candidates, spec: { ...spec, ...clause }, vectors: [] }) as never;
    const groups: { group: bigint; hits: { id: bigint }[] }[] = await shaped({ group: { field: ["n"], size: 2 } });
    assert.deepEqual(groups.map((group) => [group.group, group.hits.map((hit) => hit.id)]), [[base, [base, base + 1n]], [base + 1n, [base + 2n, base + 3n]]]);
    const { aggregations }: { aggregations: unknown } = await shaped({ aggregations: [{ name: "t", kind: "terms", field: ["n"] }, { name: "m", kind: "max", field: ["n"] }] });
    assert.deepEqual({ ...aggregations as object }, { t: [{ key: base, count: 2 }, { key: base + 1n, count: 2 }], m: base + 1n });
    await assert.rejects(shaped({ aggregations: [{ name: "s", kind: "sum", field: ["n"] }] }), /sum over the field n, which holds whole numbers beyond 9007199254740991/);
  });

  test("a range over whole numbers refuses a bound that Qdrant would round", async () => {
    const sent: unknown[] = [];
    const client = { qdrant: { count: async (_name: string, args: { filter: unknown }) => (sent.push(args.filter), { count: 1 }) } };
    const count = (bound: unknown): Promise<unknown> =>
      wide().count!(client, { collection: { name: "c" }, filter: { must: [{ key: "n", range: { gte: bound }, whole: true }] } });
    await count(9007199254740991);
    assert.deepEqual(sent, [{ must: [{ key: "n", range: { gte: 9007199254740991 } }] }]);
    await assert.rejects(count(9007199254740993n), /a range over n with the bound 9007199254740993; .* compare with eq or in, or .* varchar field/);
  });
});
