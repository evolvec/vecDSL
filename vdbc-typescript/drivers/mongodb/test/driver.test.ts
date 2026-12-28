// Unit tests of @vecdsl/driver-mongodb: the SPI pieces on their own (descriptor, features, the URL forms,
// translate by server code and code name, the hit shapes, the shipped runtime and shared module), the connect errors that
// need no server (an unreachable port), and, when VECDSL_TEST_MONGODB_URL names a server (for example
// mongodb://127.0.0.1:27017/?directConnection=true, the compose file's port, with VECDSL_MONGODB_USER and
// VECDSL_MONGODB_PASSWORD), the driver through the core with the toolchain (VECDSL_CLI_JAR, else the repository's jar):
// connect, server version, isValid and close, wrap, a server error with its code; with mongot (the Atlas Local image) the
// demo end to end. The Python driver's tests use a fake MongoClient; here the server tests run against a server only.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { after, describe, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as vdbc from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/internal";
import {
  CODE_NAMES, DEFAULT_PASSWORD_ENV, DEFAULT_USER_ENV, SDK_PACKAGE, SUPPORTED, VISIBILITY, adapt, driver, endpoint,
  inTildeRange, installedVersion,
} from "@vecdsl/driver-mongodb";

const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const ROOT = resolve(PACKAGE, "../../..");
const candidate = process.env.VECDSL_CLI_JAR ? resolve(process.env.VECDSL_CLI_JAR) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
const JAR = existsSync(candidate) ? candidate : null;
const NEEDS_JAR = JAR === null ? "the toolchain jar is needed: set VECDSL_CLI_JAR" : false;
const SERVER = process.env.VECDSL_TEST_MONGODB_URL ?? "";
const NEEDS_SERVER = NEEDS_JAR || (SERVER === "" ? "set VECDSL_TEST_MONGODB_URL (and VECDSL_MONGODB_USER, VECDSL_MONGODB_PASSWORD)" : false);
const sample = (name: string): string =>
  readFileSync(join(ROOT, "spec", "conformance", name, "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
const sdkRequire = createRequire(join(PACKAGE, "package.json"));
type Db = { command(document: Record<string, unknown>): Promise<Record<string, unknown>>; dropDatabase(): Promise<unknown> };
type MongoClient = { db(name: string): Db; close(): Promise<void> };
type MongoClass = new (url: string, options?: Record<string, unknown>) => MongoClient;
const MongoClient = (sdkRequire(SDK_PACKAGE) as { MongoClient: MongoClass }).MongoClient;
const credentials = (): Record<string, unknown> => {
  const user = process.env[DEFAULT_USER_ENV];
  return user ? { auth: { username: user, password: process.env[DEFAULT_PASSWORD_ENV] }, authSource: "admin" } : {};
};

after(async () => {
  await BRIDGE.shutdown();
});

describe("the SPI pieces", () => {
  test("descriptor: vendor, version, the SDK in the generated pin", () => {
    const descriptor = driver.descriptor();
    assert.equal(descriptor.vendor, "mongodb");
    assert.equal(descriptor.driverVersion, "0.1.0");
    assert.equal(descriptor.vdbcVersion, "0.1");
    assert.equal(descriptor.conformance, "VDBC Execute");
    assert.deepEqual(descriptor.sdk, { package: "mongodb", installed: installedVersion(SDK_PACKAGE), supported: "~7.9.0" });
    assert.ok(inTildeRange(String(installedVersion(SDK_PACKAGE)), SUPPORTED));
    assert.equal(inTildeRange("7.8.2", SUPPORTED), false);
    assert.equal(inTildeRange("7.10.0", SUPPORTED), false);
  });

  test("features: as the Python driver, no cancel, the timeout of the core, windowed totals", () => {
    const features = driver.features();
    assert.equal(features.cancel, false);
    assert.equal(features.timeout, "core");
    assert.equal(features.transactions, "none");
    assert.equal(features.windowedTotals, true);
    assert.deepEqual(features.sessionSettings, []);
  });

  test("accepts and the URL forms: user information, mongodb+srv and a database in the path are VN000", () => {
    assert.equal(driver.accepts("vecdsl:mongodb:mongodb://127.0.0.1:27017/?directConnection=true"), true);
    assert.equal(driver.accepts("vecdsl:mongodb:mongodb+srv://cluster0.example.net"), true);
    assert.equal(driver.accepts("vecdsl:mongodb:mongodb://"), false);
    assert.equal(driver.accepts("vecdsl:mongodb:http://127.0.0.1:27017"), false);
    assert.equal(endpoint("mongodb://127.0.0.1:27017/?directConnection=true"), "mongodb://127.0.0.1:27017/?directConnection=true");
    assert.equal(endpoint("mongodb://a:1,b:2"), "mongodb://a:1,b:2");
    for (const [part, phrase] of [["mongodb+srv://c.example.net", /Atlas cluster/], ["mongodb://u:p@127.0.0.1:27017/", /user information/],
      ["mongodb://127.0.0.1:27017/catalog", /names the database "catalog"/], ["mongodb://127.0.0.1:x/", /not a number/],
      ["mongodb:///", /no host/]] as const) {
      assert.throws(() => endpoint(part), (error: vdbc.VdbcError) => error.code === "VN000" && phrase.test(error.message), part);
    }
  });

  test("translate: the runtime's MongodbFailure by code name or code, the Node driver's errors, the runtime's waits", () => {
    class MongodbFailure extends Error {}
    class MongoServerError extends Error {
      constructor(message: string, readonly code: number, readonly codeName: string, readonly errorLabelSet = new Set<string>()) {
        super(message);
      }
    }
    class MongoServerSelectionError extends Error {}
    class MongoNetworkTimeoutError extends Error {}
    class MongoNotConnectedError extends Error {}
    class MongoClientClosedError extends Error {}
    const cases: [unknown, string, boolean, string | null][] = [
      [new MongodbFailure("collMod on vecdsl failed: NamespaceNotFound: ns does not exist"), "VE003", false, "26 NamespaceNotFound"],
      [new MongodbFailure("dropIndexes on vecdsl failed: IndexNotFound: index not found with name [x]"), "VE003", false, "27 IndexNotFound"],
      [new MongodbFailure("create on vecdsl failed: NamespaceExists: Collection vecdsl.items already exists."), "VE002", false, "48 NamespaceExists"],
      [new MongodbFailure("insert into vecdsl.items failed: 11000: E11000 duplicate key error collection: vecdsl.items index: _id_ dup key: { _id: 1 }"), "VE002", false, "11000 DuplicateKey"],
      [new MongodbFailure("aggregate on vecdsl.items failed: Unauthorized: not authorized on vecdsl"), "VN000", true, "13 Unauthorized"],
      [new MongodbFailure("find on vecdsl failed: MaxTimeMSExpired: operation exceeded time limit"), "VT000", true, "50 MaxTimeMSExpired"],
      [new MongodbFailure("insert on vecdsl failed: PrimarySteppedDown: stepped down"), "VE001", true, "189 PrimarySteppedDown"],
      [new MongodbFailure("insert into vecdsl.items failed: 121: Document failed validation"), "VE000", false, "121 DocumentValidationFailure"],
      [new MongodbFailure("aggregate on vecdsl.items failed: SearchNotEnabled: Using $search and $vectorSearch aggregation stages requires additional configuration."), "VE000", false, "31082 SearchNotEnabled"],
      [new MongodbFailure("insert on vecdsl failed: SomeFutureCode: x"), "VE000", false, "SomeFutureCode"],
      [new MongoServerError("ns does not exist", 26, "NamespaceNotFound"), "VE003", false, "26 NamespaceNotFound"],
      [new MongoServerError("write conflict", 112, "WriteConflict", new Set(["TransientTransactionError"])), "VE002", false, "112 WriteConflict"],
      [new MongoServerError("bad", 2, "BadValue", new Set(["RetryableWriteError"])), "VE001", true, "2 BadValue"],
      [new MongodbFailure("ping on admin failed (MongoServerSelectionError): connect ECONNREFUSED 127.0.0.1:9"), "VN000", true, "MongoServerSelectionError"],
      [new MongoServerSelectionError("connect ECONNREFUSED 127.0.0.1:9"), "VN000", true, "MongoServerSelectionError"],
      [new MongoNetworkTimeoutError("connection 3 to 127.0.0.1:27017 timed out"), "VT000", true, "MongoNetworkTimeoutError"],
      [new MongoNotConnectedError("Client must be connected before running operations"), "VN001", true, "MongoNotConnectedError"],
      [new MongoClientClosedError("Operation interrupted because client was closed"), "VN001", true, "MongoClientClosedError"],
      [new MongodbFailure("insert on vecdsl failed (MongoClientClosedError): Operation interrupted because client was closed"), "VN001", true, "MongoClientClosedError"],
      [new Error("search index embeddingIndex of vecdsl.items did not show the write within 30 seconds"), "VT000", true, VISIBILITY],
      [new Error("search index embeddingIndex on vecdsl.items was not queryable within 300 seconds (status BUILDING)"), "VT000", true, VISIBILITY],
      [new MongodbFailure("2 records of the insert into vecdsl.items already exist"), "VE002", false, "MongodbFailure"],
      [new Error("environment variable X does not exist"), "VE003", false, "Error"],
      [new Error("other"), "VE000", false, "Error"],
    ];
    for (const [error, code, transient, vendorCode] of cases) {
      const translated = driver.translate(error);
      assert.equal(translated.code, code, String(error));
      assert.equal(translated.transient, transient, String(error));
      assert.equal(translated.vendorCode, vendorCode, String(error));
      assert.equal(translated.vendorMessage, (error as Error).message);
    }
    assert.equal(CODE_NAMES[11000], "DuplicateKey");
  });

  test("adapt: the key field, score, highlights and explanation out of each record; vectors only when asked for", () => {
    const collections = { books: { name: "books", keyField: "isbn", keyType: "string", vectorFields: { embedding: { metric: "cosine" } } } };
    const plan = (ir: vdbc.JsonValue, kind: vdbc.ResultKind) => ({
      index: 0, label: "s", construct: "VectorSearch", kind, ir, collections, parameters: [], provenance: [],
      compiled: async () => null,
    });
    const scored = { $type: "VectorSearch", collection: "books", $norm: { score: {} } };
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ isbn: "a", score: 0.5, title: "t" }]), [{ key: "a", score: 0.5, fields: { title: "t" } }]);
    assert.deepEqual(adapt(plan({ ...scored, highlighted: ["title"], explain: true }, "ROWS"),
      [{ isbn: "a", score: 0.5, title: "t", highlights: [{ path: "title" }], explanation: { value: 0.5 } }]),
    [{ key: "a", score: 0.5, fields: { title: "t" }, highlight: [{ path: "title" }], explanation: { value: 0.5 } }]);
    assert.deepEqual(adapt(plan({ ...scored, highlighted: ["title"] }, "ROWS"), [{ isbn: "a", score: 1, highlight: { title: ["x"] } }]),
      [{ key: "a", score: 1, fields: {}, highlight: { title: ["x"] } }], "the shared module's highlight");
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ isbn: "a", score: 1, highlights: "kept" }]),
      [{ key: "a", score: 1, fields: { highlights: "kept" } }], "highlights is a field when the statement asks for none");
    assert.deepEqual(adapt(plan({ ...scored, withVectors: true }, "ROWS"), [{ isbn: "a", score: 1, embedding: [1, 0] }]),
      [{ key: "a", score: 1, fields: {}, vectors: { embedding: [1, 0] } }]);
    assert.deepEqual(adapt(plan({ $type: "Get", collection: "books" }, "ROWS"), [{ isbn: "b", title: "u" }]),
      [{ key: "b", score: null, fields: { title: "u" } }]);
    assert.deepEqual(adapt(plan({ $type: "Get", collection: "books" }, "ROWS"), [{ _id: 7, id: 3, title: "u" }]),
      [{ key: 7, score: null, fields: { title: "u" } }], "without the key field: _id, and id goes too (as Python)");
    assert.deepEqual(adapt(plan(scored, "ROWS"), { hits: [{ isbn: "c", score: 1 }], total: 1 }),
      { hits: [{ key: "c", score: 1, fields: {} }], total: 1 });
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ group: "g", hits: [{ isbn: "d", score: 1 }] }]),
      [{ group: "g", hits: [{ key: "d", score: 1, fields: {} }] }]);
  });

  test("runtime: the shipped runtime and shared module are the generated ones, and their compiled modules the ones the driver hands the core", async () => {
    const sync = await import(pathToFileURL(join(PACKAGE, "..", "tools", "sync_runtime.mjs")).href) as {
      rendered(vendor: string, name: string): string;
    };
    const support = driver.runtime!();
    assert.deepEqual(support.libraries.map((l) => l.file), ["vecdslMongodbRuntime.ts", "vecdslShapes.ts"]);
    for (const library of support.libraries) assert.equal(library.source, sync.rendered("mongodb", library.file));
    assert.equal(typeof (support.libraries[0]!.module as { aggregate?: unknown }).aggregate, "function");
    assert.equal(typeof (support.libraries[1]!.module as { shape?: unknown }).shape, "function");
    assert.equal(support.require!(SDK_PACKAGE), sdkRequire(SDK_PACKAGE));
    const esm = (await import(SDK_PACKAGE)) as { MongoClient: unknown };
    assert.equal(esm.MongoClient, MongoClient, "the package's ES module entry re-exports the CommonJS class");
  });
});

describe("the driver through the core, without a server", { skip: NEEDS_JAR }, () => {
  test("connect: unknown options VN000, a password option VN002, an unreachable server VN000 at connect, a user without a password VN000", async () => {
    const url = "vecdsl:mongodb:mongodb://127.0.0.1:9/?directConnection=true";
    await assert.rejects(vdbc.connect(url, { driver, options: { unknown: 1 } }), { code: "VN000" });
    await assert.rejects(vdbc.connect(url, { driver, options: { password: "x" } }), { code: "VN002" });
    await assert.rejects(vdbc.connect(url, { driver, options: { timeoutSeconds: 1 }, env: () => undefined }), (error: vdbc.VdbcError) => {
      assert.equal(error.code, "VN000");
      assert.match(error.message, /^cannot connect to MongoDB: MongoServerSelectionError: /);
      return true;
    });
    await assert.rejects(vdbc.connect(url, { driver, options: { user: "reader", passwordEnv: "UNSET" }, env: () => undefined }),
      (error: vdbc.VdbcError) => error.code === "VN000" && /UNSET is not set/.test(error.message));
    await assert.rejects(vdbc.wrap({}, "mongodb", { driver }), { code: "VN004" });
  });
});

describe("the driver against a server", { skip: NEEDS_SERVER }, () => {
  test("connect, serverVersion, isValid and close: an owned client is closed, a wrapped one is left as it was", async () => {
    const owned = await vdbc.connect(`vecdsl:mongodb:${SERVER}`, { driver, toolchain: { jar: JAR as string } });
    const session = (owned as unknown as { session: vdbc.Session }).session;
    assert.match(String(await driver.serverVersion(session)), /^\d+\.\d+\.\d+/);
    assert.equal(await owned.isValid(), true);
    await owned.close();
    assert.equal(await owned.isValid(), false);
    const mine = new MongoClient(SERVER, credentials());
    const wrapped = await vdbc.wrap(mine, "mongodb", { driver });
    assert.equal(wrapped.unwrap(), mine);
    assert.equal(await wrapped.isValid(), true);
    await wrapped.close();
    assert.equal(Number((await mine.db("admin").command({ ping: 1 })).ok), 1, "the application's client still answers");
    await mine.close();
  });

  test("a server error through the runtime keeps the code and the code name in the vendor code", async () => {
    const rt = driver.runtime!().libraries[0]!.module as {
      command(client: unknown, args: Record<string, unknown>): Promise<unknown>;
    };
    const connection = await vdbc.connect(`vecdsl:mongodb:${SERVER}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const session = (connection as unknown as { session: vdbc.Session }).session;
      await assert.rejects(rt.command(session.runtimeClient, { database: "vecdsl_driver_test", command: { collMod: "missing" } }),
        (error: Error) => {
          const translated = driver.translate(error);
          assert.equal(translated.code, "VE003");
          assert.equal(translated.vendorCode, "26 NamespaceNotFound");
          assert.equal(error.constructor.name, "MongodbFailure");
          return true;
        });
    } finally {
      await connection.close();
    }
  });

  test("execute: mongodb_demo end to end on a server with mongot (Atlas Local)", async (t) => {
    const probe = new MongoClient(SERVER, credentials());
    let search = true;
    try {
      await probe.db("vecdsl_driver_test").command({ aggregate: "missing", pipeline: [{ $listSearchIndexes: {} }], cursor: {} });
    } catch (error) {
      search = !/SearchNotEnabled|31082/.test(String((error as Error).message) + String((error as { code?: unknown }).code));
    } finally {
      await probe.db("vecdsl_driver_test").dropDatabase().catch(() => undefined);
      await probe.close();
    }
    if (!search) {
      t.skip("the server has no mongot (SearchNotEnabled): the demo needs the Atlas Local image");
      return;
    }
    const text = sample("mongodb_demo");
    const cleanup = text.split("\nseed:")[0] + "\n\ndropProducts: drop products if-exists\n";
    const connection = await vdbc.connect(`vecdsl:mongodb:${SERVER}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const executed = await (await connection.prepare(text)).execute();
      const similar = await executed.get("similar");
      assert.equal(similar.kind, "ROWS");
      const rows = similar.kind === "ROWS" ? await similar.rows.fetchAll() : [];
      assert.deepEqual(rows.map((h) => h.key).slice(0, 1), [1]);
    } finally {
      await (await connection.prepare(cleanup)).execute();
      await connection.close();
    }
  });
});

describe("The field limit helper at a multi-byte boundary", () => {
  test("max_size counts UTF-8 bytes; the Qdrant runtime's messages", async () => {
    // "\u00e9\u00e9" is 2 characters in 4 bytes: within max_size 4; "\u00e9\u00e9\u00e9" is 3 characters in 6 bytes: refused
    const cases: [Record<string, unknown>, string, string | null][] = [
      [{ body: { max_size: 4 } }, "\u00e9\u00e9", null],
      [{ body: { max_size: 4 } }, "\u00e9\u00e9\u00e9", "body is larger than 4 bytes"],
      [{ body: { max_size: 4 } }, "abc\u00e9", "body is larger than 4 bytes"],
      [{ body: { max_size: 4 } }, "abcd", null],
    ];
    const library = driver.runtime!().libraries.find((item) => item.file === "vecdslMongodbRuntime.ts")!;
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

describe("The keys of an auto-id collection", () => {
  type Args = Record<string, any>;
  const library = driver.runtime!().libraries.find((item) => item.file === "vecdslMongodbRuntime.ts")!;
  const rt = library.module as Record<"write", (client: unknown, args: Args) => Promise<Args>>;
  const own = /a record with the key id for an auto-id collection/;

  test("an insert returns them in the order of its records, and a record that brings one stops it before the first request", async () => {
    const sent: Args[] = [];
    const command = async (document: Args): Promise<Args> => {
      sent.push(...(document.documents as Args[]));
      return { ok: 1, n: (document.documents as Args[]).length };
    };
    const client = { mongo: { db: () => ({ command }) } };
    const args = { database: "shop", collection: "notes", key: "id", op: "insert", counter: "insert_count", auto_id: true };
    const result = await rt.write(client, { ...args, records: [{ title: "t0" }, { title: "t1" }, { title: "t2" }] });
    const keys = result.generated_keys as string[];
    assert.equal(result.insert_count, 3);
    assert.ok(new Set(keys).size === 3 && keys.every((key) => /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(key)));
    assert.deepEqual(sent.map((document) => [document._id, document.title]), keys.map((key, index) => [key, `t${index}`]));
    await assert.rejects(rt.write(client, { ...args, records: [{ title: "a" }, { id: "own" }] }), own);
    assert.equal(sent.length, 3);
  });
});
