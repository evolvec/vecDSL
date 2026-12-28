// Unit tests of @vecdsl/driver-chroma: the SPI pieces on their own, then the driver through the core with
// the toolchain (VECDSL_CLI_JAR, else the repository's vecdsl-cli jar), and against a server when
// VECDSL_TEST_CHROMA_URL names one (for example http://localhost:8000), the variable of the Python driver's tests.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { after, describe, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as vdbc from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/internal";
import {
  CLOSED, DEFAULT_TOKEN_ENV, SDK_PACKAGE, SUPPORTED, adapt, driver, inTildeRange, installedVersion, uriOf,
} from "@vecdsl/driver-chroma";

const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const ROOT = resolve(PACKAGE, "../../..");
const candidate = process.env.VECDSL_CLI_JAR ? resolve(process.env.VECDSL_CLI_JAR) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
const JAR = existsSync(candidate) ? candidate : null;
const NEEDS_JAR = JAR === null ? "the toolchain jar is needed: set VECDSL_CLI_JAR" : false;
const SERVER = process.env.VECDSL_TEST_CHROMA_URL ?? "";
const NEEDS_SERVER = NEEDS_JAR || (SERVER === "" ? "set VECDSL_TEST_CHROMA_URL (for example http://localhost:8000)" : false);
const sample = (name: string): string =>
  readFileSync(join(ROOT, "spec", "conformance", name, "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
const sdkRequire = createRequire(join(PACKAGE, "package.json"));
type Client = { heartbeat(): Promise<number>; listCollections(): Promise<{ name: string }[]> };
type ClientClass = new (options: Record<string, unknown>) => Client;
const ChromaClient = (sdkRequire(SDK_PACKAGE) as { ChromaClient: ClientClass }).ChromaClient;
const endpoint = (): { host: string; port: number; ssl: boolean } => {
  const url = new URL(SERVER);
  return { host: url.hostname, port: Number(url.port || 8000), ssl: url.protocol === "https:" };
};

after(async () => {
  await BRIDGE.shutdown();
});

describe("the SPI pieces", () => {
  test("descriptor: vendor, version, the SDK in the generated pin", () => {
    const descriptor = driver.descriptor();
    assert.equal(descriptor.vendor, "chroma");
    assert.equal(descriptor.driverVersion, "0.1.0");
    assert.equal(descriptor.vdbcVersion, "0.1");
    assert.equal(descriptor.conformance, "VDBC Execute");
    assert.deepEqual(descriptor.sdk, { package: "chromadb", installed: installedVersion(SDK_PACKAGE), supported: "~3.5.0" });
    assert.ok(inTildeRange(String(installedVersion(SDK_PACKAGE)), SUPPORTED));
    assert.equal(inTildeRange("3.4.3", SUPPORTED), false);
    assert.equal(inTildeRange("3.6.0", SUPPORTED), false);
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

  test("accepts: http and https server URLs only", () => {
    assert.equal(driver.accepts("vecdsl:chroma:http://localhost:8000"), true);
    assert.equal(driver.accepts("vecdsl:chroma:https://chroma.example.org"), true);
    assert.equal(driver.accepts("vecdsl:chroma:http://"), false);
    assert.equal(driver.accepts("vecdsl:chroma:./data"), false);
    assert.equal(driver.accepts("vecdsl:qdrant:http://localhost:6333"), false);
  });

  test("open: unknown options, a bad tokenHeader and user information are VN000 before any request", async () => {
    const cases: [string, Record<string, unknown>, RegExp][] = [
      ["vecdsl:chroma:http://127.0.0.1:9", { timeoutSeconds: 2 }, /unknown Chroma connection options \["timeoutSeconds"\]/],
      ["vecdsl:chroma:http://127.0.0.1:9", { tokenHeader: "X-Api-Key" }, /tokenHeader must be one of/],
      ["vecdsl:chroma:http://user:secret@127.0.0.1:9", {}, /must not contain user information/],
    ];
    for (const [url, options, message] of cases) {
      await assert.rejects(driver.open(url, options, () => undefined), (error: vdbc.VdbcError) => {
        assert.equal(error.code, "VN000");
        assert.match(error.message, message);
        return true;
      });
    }
  });

  test("translate: chromadb's classes by name with their HTTP status, network errors, the runtime's own errors", () => {
    const named = (name: string, message: string): Error => {
      const klass = { [name]: class extends Error {} }[name]!;
      return new klass(message);
    };
    const cases: [unknown, string, boolean, string][] = [
      [named("ChromaNotFoundError", "The requested resource could not be found"), "VE003", false, "HTTP 404 ChromaNotFoundError"],
      [named("ChromaUniqueError", "The resource already exists"), "VE002", false, "HTTP 409 ChromaUniqueError"],
      [named("ChromaClientError", "Bad request to Chroma with status: dimension mismatch"), "VE000", false, "HTTP 400 ChromaClientError"],
      [named("ChromaRateLimitError", "Rate limit exceeded"), "VE001", true, "HTTP 429 ChromaRateLimitError"],
      [named("ChromaUnauthorizedError", "Unauthorized"), "VN000", true, "HTTP 401 ChromaUnauthorizedError"],
      [named("ChromaServerError", "Internal error"), "VE000", false, "HTTP 500 ChromaServerError"],
      [named("ChromaConnectionError", "Failed to connect to chromadb."), "VN000", true, "ChromaConnectionError"],
      [Object.assign(new TypeError("fetch failed"), { cause: Object.assign(new Error("connect ECONNREFUSED"), { code: "ECONNREFUSED" }) }),
        "VN000", true, "TypeError (ECONNREFUSED)"],
      [new Error("collection products does not exist"), "VE003", false, "Error"],
      [new TypeError("cannot use 1.5 as a Chroma primary key"), "VE000", false, "TypeError"],
    ];
    for (const [error, code, transient, vendorCode] of cases) {
      const failure = driver.translate(error);
      assert.equal(failure.code, code, String(error));
      assert.equal(failure.transient, transient, String(error));
      assert.equal(failure.vendorCode, vendorCode, String(error));
      assert.equal(failure.vendorMessage, (error as Error).message);
    }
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
    const batch = { $type: "BatchQuery", queries: [scored, { $type: "Count", collection: "items" }] };
    assert.deepEqual(adapt(plan(batch, "BATCH"), [[{ id: 4, score: 0.1 }], 7]), [[{ key: 4, score: 0.1, fields: {} }], 7]);
  });

  test("uriOf: the base URL of an application's ChromaClient", () => {
    assert.equal(uriOf(new ChromaClient({ host: "chroma.example.org", port: 8443, ssl: true }) as never), "https://chroma.example.org:8443");
  });

  test("runtime: the shipped runtime library is the generated one, and its compiled module is the one the driver hands the core", async () => {
    const sync = await import(pathToFileURL(join(PACKAGE, "..", "tools", "sync_runtime.mjs")).href) as {
      rendered(vendor: string, name: string): string;
    };
    const support = driver.runtime!();
    assert.equal(support.libraries.length, 1);
    const library = support.libraries[0]!;
    assert.equal(library.file, "vecdslChromaRuntime.ts");
    assert.equal(library.source, sync.rendered("chroma", "vecdslChromaRuntime.ts"));
    assert.equal(typeof (library.module as { connect?: unknown }).connect, "function");
    assert.equal(support.require!(SDK_PACKAGE), sdkRequire(SDK_PACKAGE));
  });
});

describe("the driver through the core", { skip: NEEDS_JAR }, () => {
  test("connect: unknown options are VN000, a token option VN002 (the core), an unreachable server VN000 from one attempt", async () => {
    await assert.rejects(vdbc.connect("vecdsl:chroma:http://127.0.0.1:9", { driver, options: { unknown: 1 } }), { code: "VN000" });
    await assert.rejects(vdbc.connect("vecdsl:chroma:http://127.0.0.1:9", { driver, options: { token: "x" } }), { code: "VN002" });
    const started = Date.now();
    await assert.rejects(vdbc.connect("vecdsl:chroma:http://127.0.0.1:9", { driver, options: { tokenEnv: "VDBC_TEST_UNSET" },
      env: () => undefined }), { code: "VN000", name: "ConnectionError" });
    assert.ok(Date.now() - started < 10_000, "one attempt");
    assert.equal(DEFAULT_TOKEN_ENV, "VECDSL_CHROMA_TOKEN");
  });
});

describe("the driver against a server", { skip: NEEDS_SERVER }, () => {
  test("execute: chroma_demo end to end, each statement in its result kind", async () => {
    const connection = await vdbc.connect(`vecdsl:chroma:${SERVER}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(sample("chroma_demo"));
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
  });

  test("connect: a missing database is a connection failure at connect", async () => {
    await assert.rejects(vdbc.connect(`vecdsl:chroma:${SERVER}`, { driver, options: { database: "vdbc_no_such_database" } }),
      { code: "VN000", name: "ConnectionError" });
  });

  test("close: an owned client gets the closed mark; a wrapped one is left as it was", async () => {
    const owned = await vdbc.connect(`vecdsl:chroma:${SERVER}`, { driver });
    const client = owned.unwrap() as Client & { [CLOSED]?: boolean };
    await owned.close();
    assert.equal(client[CLOSED], true);
    const mine = new ChromaClient(endpoint());
    const wrapped = await vdbc.wrap(mine, "chroma", { driver });
    assert.equal(wrapped.unwrap(), mine);
    await wrapped.close();
    assert.equal((mine as { [CLOSED]?: boolean })[CLOSED], undefined);
    assert.equal(typeof (await mine.heartbeat()), "number");
  });

  test("wrap: the CommonJS and the ES module ChromaClient, anything else VN004", async () => {
    await assert.rejects(vdbc.wrap({}, "chroma", { driver }), { code: "VN004" });
    const esm = (await import(SDK_PACKAGE)) as { ChromaClient: ClientClass };
    assert.notEqual(esm.ChromaClient, ChromaClient, "two classes of one version");
    for (const Klass of [ChromaClient, esm.ChromaClient]) {
      const client = new Klass(endpoint());
      const wrapped = await vdbc.wrap(client, "chroma", { driver, toolchain: { jar: JAR as string } });
      const prepared = await wrapped.prepare(sample("chroma_demo"));
      await prepared.execute("dropOld");
      await prepared.execute("createProducts");
      const seeded = await prepared.execute("seed");
      assert.deepEqual(seeded.kind === "COUNT" ? seeded.counts : null, { insert_count: 4, skipped: 0 });
      await prepared.execute("dropOld");
      await wrapped.close();
      assert.equal((await client.listCollections()).some((c) => c.name === "products"), false);
    }
  });

  test("errors: a missing collection is VE003 with chromadb's class and status, the message kept", async () => {
    const connection = await vdbc.connect(`vecdsl:chroma:${SERVER}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(sample("chroma_demo"));
      await prepared.execute("dropOld");
      await assert.rejects(prepared.execute("remaining"), (error: vdbc.VdbcError) => {
        assert.equal(error.code, "VE003");
        assert.equal(error.diagnostics[0]?.vendor?.code, "HTTP 404 ChromaNotFoundError");
        assert.equal(error.message, (error.cause as Error).message);
        return true;
      });
    } finally {
      await connection.close();
    }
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
    const library = driver.runtime!().libraries.find((item) => item.file === "vecdslChromaRuntime.ts")!;
    const rt = library.module as { checkLimits(client: unknown, args: Record<string, unknown>): Promise<unknown> };
    for (const [limits, value, message] of cases) {
      const outcome = rt.checkLimits(undefined, { limits, record: { body: value } });
      if (message === null) {
        assert.equal(await outcome, null);
      } else {
        await assert.rejects(outcome, { message });
      }
    }
  });
});

describe("A filter list of integers and other numbers", () => {
  test("is sent as one list of each kind", async () => {
    const sent: unknown[] = [];
    const handle = { get: async (body: { where?: unknown }) => { sent.push(body.where); return { ids: [], embeddings: [], metadatas: [], documents: [] }; } };
    const client = { db: () => ({ getCollection: async () => handle }) };
    const library = driver.runtime!().libraries.find((item) => item.file === "vecdslChromaRuntime.ts")!;
    const rt = library.module as { count(client: unknown, args: Record<string, unknown>): Promise<unknown> };
    const where = { $and: [{ f: { $in: [2, 3.5] } }, { f: { $nin: [1.5, 4] } }, { n: { $in: [1, 2] } }] };
    await rt.count(client, { collection: { name: "floats", key: "id" }, filter: { where } });
    assert.deepEqual(sent[0], { $and: [{ $or: [{ f: { $in: [2] } }, { f: { $in: [3.5] } }] },
      { $and: [{ f: { $nin: [4] } }, { f: { $nin: [1.5] } }] }, { n: { $in: [1, 2] } }] });
  });
});
