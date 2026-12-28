// Unit tests of @vecdsl/driver-weaviate: the SPI pieces on their own, then the driver through the core with
// the toolchain (VECDSL_CLI_JAR, else the repository's vecdsl-cli jar), and against a server when
// VECDSL_TEST_WEAVIATE_URL names one (for example http://127.0.0.1:8080, gRPC on 50051 or VECDSL_WEAVIATE_GRPC_PORT),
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
  CLOSED, DEFAULT_API_KEY_ENV, DEFAULT_GRPC_PORT, SDK_PACKAGE, SUPPORTED, adapt, baseOf, driver, inTildeRange, installedVersion, port,
} from "@vecdsl/driver-weaviate";

const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const ROOT = resolve(PACKAGE, "../../..");
const candidate = process.env.VECDSL_CLI_JAR ? resolve(process.env.VECDSL_CLI_JAR) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
const JAR = existsSync(candidate) ? candidate : null;
const NEEDS_JAR = JAR === null ? "the toolchain jar is needed: set VECDSL_CLI_JAR" : false;
const SERVER = process.env.VECDSL_TEST_WEAVIATE_URL ?? "";
const GRPC = Number(process.env.VECDSL_WEAVIATE_GRPC_PORT || DEFAULT_GRPC_PORT);
const NEEDS_SERVER = NEEDS_JAR || (SERVER === "" ? "set VECDSL_TEST_WEAVIATE_URL (for example http://127.0.0.1:8080)" : false);
const sample = (name: string): string =>
  readFileSync(join(ROOT, "spec", "conformance", name, "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
const sdkRequire = createRequire(join(PACKAGE, "package.json"));
type Client = { close(): Promise<void>; collections: { exists(name: string): Promise<boolean> } };
type Api = { default: { connectToCustom(options: Record<string, unknown>): Promise<Client> } };
const api = sdkRequire(SDK_PACKAGE) as Api;
const options = (): Record<string, unknown> => {
  const url = new URL(SERVER);
  return { httpHost: url.hostname, httpPort: Number(url.port || 8080), grpcHost: url.hostname, grpcPort: GRPC };
};

after(async () => {
  await BRIDGE.shutdown();
});

describe("the SPI pieces", () => {
  test("descriptor: vendor, version, the SDK in the generated pin", () => {
    const descriptor = driver.descriptor();
    assert.equal(descriptor.vendor, "weaviate");
    assert.equal(descriptor.driverVersion, "0.1.0");
    assert.equal(descriptor.vdbcVersion, "0.1");
    assert.equal(descriptor.conformance, "VDBC Execute");
    assert.deepEqual(descriptor.sdk, { package: "@weaviate/node", installed: installedVersion(SDK_PACKAGE), supported: "~3.15.3" });
    assert.ok(inTildeRange(String(installedVersion(SDK_PACKAGE)), SUPPORTED));
    assert.equal(inTildeRange("3.15.2", SUPPORTED), false);
    assert.equal(inTildeRange("3.16.0", SUPPORTED), false);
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

  test("accepts: http and https server URLs only; grpcPort a TCP port", () => {
    assert.equal(driver.accepts("vecdsl:weaviate:http://localhost:8080"), true);
    assert.equal(driver.accepts("vecdsl:weaviate:https://cluster.weaviate.cloud"), true);
    assert.equal(driver.accepts("vecdsl:weaviate:http://"), false);
    assert.equal(driver.accepts("vecdsl:weaviate:localhost:8080"), false);
    assert.equal(port("50052", "grpcPort"), 50052);
    assert.throws(() => port(70000, "grpcPort"), { code: "VN000" });
    assert.throws(() => port("x", "grpcPort"), { code: "VN000" });
  });

  test("open: unknown options and user information are VN000 before any request", async () => {
    await assert.rejects(driver.open("vecdsl:weaviate:http://127.0.0.1:9", { database: "x" }, () => undefined),
      { code: "VN000", message: /unknown Weaviate connection options \["database"\]/ });
    await assert.rejects(driver.open("vecdsl:weaviate:http://u:p@127.0.0.1:9", {}, () => undefined),
      { code: "VN000", message: /must not contain user information/ });
    await assert.rejects(driver.open("vecdsl:weaviate:http://127.0.0.1:9", { grpcPort: 0 }, () => undefined),
      { code: "VN000", message: /grpcPort must be a TCP port/ });
  });

  test("translate: HTTP status, gRPC status, the runtime's REST failures, start-up, timeout and a shut-down channel", () => {
    const named = (name: string, message: string, extra: Record<string, unknown> = {}): Error => {
      const klass = { [name]: class extends Error {} }[name]!;
      return Object.assign(new klass(message), extra);
    };
    const cases: [unknown, string, boolean, string][] = [
      [named("WeaviateUnexpectedStatusCodeError", "The request to Weaviate failed with status code: 404 and message:  404", { code: 404 }),
        "VE003", false, "HTTP 404"],
      [named("WeaviateUnexpectedStatusCodeError", "status code: 422 and message: class name \"Products\" already exists", { code: 422 }),
        "VE002", false, "HTTP 422"],
      [named("WeaviateUnexpectedStatusCodeError", "status code: 503", { code: 503 }), "VE001", true, "HTTP 503"],
      [new Error("PUT /schema/Products failed with 404: {\"error\":[]}"), "VE003", false, "HTTP 404"],
      [named("WeaviateQueryError", "Query call with protocol gRPC failed with message: /weaviate.v1.Weaviate/Aggregate UNKNOWN: parse params: could not find class Products in schema"),
        "VE003", false, "gRPC UNKNOWN"],
      [named("WeaviateQueryError", "Query call with protocol gRPC failed with message: /weaviate.v1.Weaviate/Search UNAVAILABLE: No connection established"),
        "VN000", true, "gRPC UNAVAILABLE"],
      [named("WeaviateQueryError", "Query call with protocol gRPC failed with message: Channel has been shut down"), "VN001", true, "WeaviateQueryError"],
      [named("WeaviateQueryError", "Query call with protocol gRPC failed with message: /weaviate.v1.Weaviate/Search DEADLINE_EXCEEDED: Deadline exceeded"),
        "VT000", true, "gRPC DEADLINE_EXCEEDED"],
      [named("WeaviateRequestTimeoutError", "Weaviate request timed out"), "VT000", true, "WeaviateRequestTimeoutError"],
      [named("WeaviateStartUpError", "Weaviate startup failed with message: Weaviate failed to startup with message: fetch failed"),
        "VN000", true, "WeaviateStartUpError (fetch failed)"],
      [new TypeError("cannot use null as a Weaviate primary key"), "VE000", false, "TypeError"],
    ];
    for (const [error, code, transient, vendorCode] of cases) {
      const failure = driver.translate(error);
      assert.equal(failure.code, code, String(error));
      assert.equal(failure.transient, transient, String(error));
      assert.equal(failure.vendorCode, vendorCode, String(error));
      assert.equal(failure.vendorMessage, (error as Error).message);
    }
  });

  test("baseOf: the REST base of a client's endpoint (no scheme in getConnectionDetails)", () => {
    assert.equal(baseOf("localhost:8080"), "http://localhost:8080");
    assert.equal(baseOf("cluster.example.org:443"), "https://cluster.example.org:443");
  });

  test("adapt: id and score out of each hit, the key field out of each object, vectors only when asked for", () => {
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
  });

  test("adapt: the explanation of an explained search, the total and aggregations of a shaped one", () => {
    const collections = { items: { name: "items", keyField: "sku", keyType: "int", vectorFields: { embedding: { metric: "cosine" } } } };
    const plan = (ir: vdbc.JsonValue) => ({
      index: 0, label: "s", construct: "KeywordSearch", kind: "ROWS" as vdbc.ResultKind, ir, collections, parameters: [],
      provenance: [], compiled: async () => null,
    });
    const explained = { $type: "KeywordSearch", collection: "items", explain: true, $norm: { score: {} } };
    assert.deepEqual(adapt(plan(explained), [{ id: 1, score: 0.4, title: "a", explanation: ", BM25F_a_frequency:1" }]),
      [{ key: 1, score: 0.4, fields: { title: "a" }, explanation: ", BM25F_a_frequency:1" }]);
    const counted = { $type: "KeywordSearch", collection: "items", explain: false, $norm: { score: {} } };
    assert.deepEqual(adapt(plan(counted), { hits: [{ id: 2, score: 0.1 }], total: 3, aggregations: { top: 9 } }),
      { hits: [{ key: 2, score: 0.1, fields: {} }], total: 3, aggregations: { top: 9 } });
  });

  test("runtime: the shipped runtime library is the generated one, and its compiled module is the one the driver hands the core", async () => {
    const sync = await import(pathToFileURL(join(PACKAGE, "..", "tools", "sync_runtime.mjs")).href) as {
      rendered(vendor: string, name: string): string;
    };
    const support = driver.runtime!();
    assert.equal(support.libraries.length, 2);
    const library = support.libraries[0]!;
    assert.equal(library.file, "vecdslWeaviateRuntime.ts");
    assert.equal(library.source, sync.rendered("weaviate", "vecdslWeaviateRuntime.ts"));
    assert.equal(typeof (library.module as { connect?: unknown }).connect, "function");
    // The shared result-shape module the runtime imports ships beside it
    const shapes = support.libraries[1]!;
    assert.equal(shapes.file, "vecdslShapes.ts");
    assert.equal(shapes.source, sync.rendered("weaviate", "vecdslShapes.ts"));
    assert.equal(typeof (shapes.module as { shape?: unknown }).shape, "function");
    assert.equal(support.require!(SDK_PACKAGE), sdkRequire(SDK_PACKAGE));
  });

  test("stop: a statement's signal reaches the runtime, and an import sends no batch after the core aborts it", async () => {
    type Batch = { hasErrors: boolean; errors: Record<string, { message: string }> };
    type Module = { STOP: { run<T>(signal: AbortSignal, work: () => T): T; getStore(): AbortSignal | undefined };
      insertRows(client: unknown, args: Record<string, unknown>): Promise<Record<string, number>> };
    const module = driver.runtime!().libraries[0]!.module as Module;
    const rows = Array.from({ length: 2500 }, (_, i) => ({ id: i + 1 }));
    const collection = { name: "Items", key: "id", key_property: "itemId" };
    const importing = (stop: AbortController | null) => {
      const sent: number[] = [];
      const target = {
        query: { fetchObjects: async () => ({ objects: [] }) },
        filter: { byId: () => ({ containsAny: () => ({}) }) },
        data: { insertMany: async (chunk: unknown[]): Promise<Batch> => {
          sent.push(chunk.length);
          if (sent.length === 2) stop?.abort(new Error("the core abandoned the call"));
          return { hasErrors: false, errors: {} };
        } },
      };
      return { sent, client: { collections: { use: () => target } } };
    };
    // a generated program sets no signal: every batch is sent
    const plain = importing(null);
    assert.deepEqual(await module.insertRows(plain.client, { collection, rows, batch_size: 1000 }), { insert_count: 2500, skipped: 0 });
    assert.deepEqual(plain.sent, [1000, 1000, 500]);
    // aborted after the second batch: the third is not sent
    const stop = new AbortController();
    const stopped = importing(stop);
    await assert.rejects(module.STOP.run(stop.signal, () => module.insertRows(stopped.client, { collection, rows, batch_size: 1000 })),
      /the core abandoned the call/);
    assert.deepEqual(stopped.sent, [1000, 1000]);
    // the driver runs the plan inside STOP with the execution's signal
    const signal = new AbortController().signal;
    const plan = { kind: "VALUE", ir: { $type: "CountQuery" }, compiled: async () => module.STOP.getStore() === signal };
    const seen = await driver.execute({ runtimeClient: {} } as never, plan as never, {}, { env: () => undefined, signal } as never);
    assert.equal(seen, true);
  });
});

describe("the driver through the core", { skip: NEEDS_JAR }, () => {
  test("connect: an API key option is VN002 (the core); an unreachable server is VN000 from one attempt, not the runtime's 120 s wait", async () => {
    await assert.rejects(vdbc.connect("vecdsl:weaviate:http://127.0.0.1:9", { driver, options: { apiKey: "x" } }), { code: "VN002" });
    const started = Date.now();
    await assert.rejects(vdbc.connect("vecdsl:weaviate:http://127.0.0.1:9", { driver, options: { apiKeyEnv: "VDBC_TEST_UNSET", grpcPort: 9 },
      env: () => undefined }), { code: "VN000", name: "ConnectionError" });
    assert.ok(Date.now() - started < 15_000, "one attempt");
    assert.equal(process.env.VECDSL_CONNECT_TIMEOUT, undefined, "the process's variable is restored");
    assert.equal(DEFAULT_API_KEY_ENV, "VECDSL_WEAVIATE_API_KEY");
  });
});

describe("the driver against a server", { skip: NEEDS_SERVER }, () => {
  const url = `vecdsl:weaviate:${SERVER}`;
  const connectOptions = { grpcPort: GRPC };

  test("execute: weaviate_demo end to end, each statement in its result kind", async () => {
    const connection = await vdbc.connect(url, { driver, options: connectOptions, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(sample("weaviate_demo"));
      const results = await (await prepared.execute()).results();
      const byLabel = new Map(results.map((r) => [r.label, r]));
      const similar = byLabel.get("similar");
      assert.equal(similar?.kind, "ROWS");
      if (similar?.kind === "ROWS") {
        const hits = await similar.rows.fetchAll();
        assert.deepEqual(hits.map((h) => h.key), [1, 2, 4]);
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

  test("close: an owned client is closed and marked; a wrapped one is left open; isValid sees an application's close", async () => {
    const owned = await vdbc.connect(url, { driver, options: connectOptions });
    const client = owned.unwrap() as Client & { [CLOSED]?: boolean };
    await owned.close();
    assert.equal(client[CLOSED], true);
    const mine = await api.default.connectToCustom(options());
    const wrapped = await vdbc.wrap(mine, "weaviate", { driver });
    assert.equal(wrapped.unwrap(), mine);
    assert.equal(await wrapped.isValid(), true);
    await wrapped.close();
    assert.equal(await mine.collections.exists("VdbcNoSuchCollection"), false, "still usable");
    const other = await api.default.connectToCustom(options());
    const second = await vdbc.wrap(other, "weaviate", { driver });
    await other.close();
    assert.equal(await second.isValid(), false, "the gRPC channel is shut down");
    await second.close();
  });

  test("wrap: the runtime's REST calls work on an application's client (its endpoint is recorded), anything else is VN004", async () => {
    await assert.rejects(vdbc.wrap({}, "weaviate", { driver }), { code: "VN004" });
    const esm = (await import(SDK_PACKAGE)) as Api;
    for (const factory of [api.default, esm.default]) {
      const client = await factory.connectToCustom(options());
      try {
        const wrapped = await vdbc.wrap(client, "weaviate", { driver, toolchain: { jar: JAR as string } });
        const prepared = await wrapped.prepare(sample("weaviate_demo"));
        await prepared.execute("dropOld");
        await prepared.execute("createProducts");
        const seeded = await prepared.execute("seed");
        assert.deepEqual(seeded.kind === "COUNT" ? seeded.counts : null, { insert_count: 4, skipped: 0 });
        // a REST operation of the runtime on the wrapped client: the server answers (404 for a vector that does not
        // exist), the runtime does not refuse with "REST operations need a client opened with connect()"
        const module = driver.runtime!().libraries[0]!.module as { dropVector(c: unknown, a: { name: string; vector: string }): Promise<void> };
        await assert.rejects(module.dropVector(client, { name: "Products", vector: "vdbcNoSuchVector" }), /failed with \d{3}/);
        await prepared.execute("dropOld");
        await wrapped.close();
        assert.equal(await client.collections.exists("Products"), false);
      } finally {
        await client.close();
      }
    }
  });

  test("errors: a missing collection is VE003 with the gRPC status, the message kept", async () => {
    const connection = await vdbc.connect(url, { driver, options: connectOptions, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(sample("weaviate_demo"));
      await prepared.execute("dropOld");
      await assert.rejects(prepared.execute("remaining"), (error: vdbc.VdbcError) => {
        assert.equal(error.code, "VE003");
        assert.equal(error.diagnostics[0]?.vendor?.code, "gRPC UNKNOWN");
        assert.match(error.message, /could not find class Products/);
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
    const library = driver.runtime!().libraries.find((item) => item.file === "vecdslWeaviateRuntime.ts")!;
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

// A varchar without full-text compares whole values on Weaviate; the program and keys of the
// Python and Java drivers' tests (Definition 7.20 gives the keys any SQL target returns)
const WV1_PROGRAM = `script wv1TextEquality

dropTexts: drop texts if-exists

createTexts: create collection texts {
    primary id
    field id type int
    field tag type varchar
    vector-field embedding type float_vector dim 2 metric cosine
} if-not-exists

seed: insert into texts values [
    { id: 1, tag: "a", embedding: [1.0, 0.0] },
    { id: 2, tag: "the", embedding: [0.0, 1.0] },
    { id: 3, tag: "new york", embedding: [1.0, 1.0] },
    { id: 4, tag: "york new", embedding: [1.0, 0.5] },
    { id: 5, tag: "a new york city", embedding: [0.5, 1.0] },
    { id: 6, tag: "New York", embedding: [0.2, 1.0] }
] wait

stopword: scroll in texts limit 10 output [tag] where tag eq "a"

article: count in texts where tag eq "the"

words: scroll in texts limit 10 output [tag] where tag eq "new york"

listed: scroll in texts limit 10 output [tag] where tag in ["york new", "the"]

others: scroll in texts limit 10 output [tag] where tag neq "new york"

cased: scroll in texts limit 10 output [tag] where tag eq "New York"

starts: scroll in texts limit 10 output [tag] where tag like "new%"

edged: insert into texts values [ { id: 7, tag: " a", embedding: [1.0, 0.0] } ]
`;
const WV1_KEYS: Record<string, number[]> = { stopword: [1], words: [3], listed: [2, 4], others: [1, 2, 4, 5, 6], cased: [6], starts: [3] };
const EDGED = /starts or ends with whitespace/;

describe("Equality on text fields", () => {
  type Module = { insertRows(client: unknown, args: Record<string, unknown>): Promise<unknown>;
    count(client: unknown, args: Record<string, unknown>): Promise<number> };
  const module = (): Module => driver.runtime!().libraries.find((item) => item.file === "vecdslWeaviateRuntime.ts")!.module as Module;
  // a client whose every call fails (property access passes): the checks below must refuse before any request
  const refusing: unknown = new Proxy(() => undefined, {
    get: () => refusing,
    apply: () => { throw new Error("no request may be sent"); },
  });
  const silent = { collections: { use: () => refusing } };

  test("a value with whitespace at an end is refused before the write and before the comparison (note 30)", async () => {
    const collection = { name: "Texts", key: "id", key_property: "id_key", exact_text: ["tag", "tags"] };
    for (const record of [{ tag: " a" }, { tag: "a\n" }, { tag: "a\u00a0" }, { tags: ["x", "\u3000y"] }]) {
      await assert.rejects(module().insertRows(silent, { collection, rows: [{ id: 1, ...record }] }), EDGED);
    }
    for (const value of [" a", ["x", "y "]]) {
      await assert.rejects(module().count(silent, { collection, filter: { path: "tag", op: "eq", value, exact: true } }),
        /the value compared with tag starts or ends with whitespace/);
    }
    // inner whitespace passes the check and reaches the client
    await assert.rejects(module().insertRows(silent, { collection, rows: [{ id: 1, tag: "new york" }] }), /no request may be sent/);
    await assert.rejects(module().count(silent, { collection, filter: { path: "tag", op: "eq", value: " a" } }), /no request may be sent/);
  });

});

describe("Equality on text fields against a server", { skip: NEEDS_SERVER }, () => {
  test("stopword values, multi-word values and case are whole values", async () => {
    const connection = await vdbc.connect(`vecdsl:weaviate:${SERVER}`, { driver, options: { grpcPort: GRPC }, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(WV1_PROGRAM);
      try {
        for (const label of ["dropTexts", "createTexts", "seed"]) await prepared.execute(label);
        for (const [label, keys] of Object.entries(WV1_KEYS)) {
          const result = await prepared.execute(label);
          assert.equal(result.kind, "ROWS", label);
          if (result.kind === "ROWS") {
            const found = (await result.rows.fetchAll()).map((row) => Number(row.key)).sort((a, b) => a - b);
            assert.deepEqual(found, keys, label);
          }
        }
        const article = await prepared.execute("article");
        assert.equal(article.kind === "VALUE" ? article.value : null, 1);
        await assert.rejects(prepared.execute("edged"), /tag starts or ends with whitespace/);
      } finally {
        await prepared.execute("dropTexts");
      }
    } finally {
      await connection.close();
    }
  });
});

describe("Integers that a 64-bit float does not hold", () => {
  test("are refused before the write", async () => {
    const library = driver.runtime!().libraries.find((item) => item.file === "vecdslWeaviateRuntime.ts")!;
    const rt = library.module as { insertRows(client: unknown, args: Record<string, unknown>): Promise<unknown> };
    const unsent = { collections: { use: () => ({ data: new Proxy({}, { get: () => { throw new Error("sent"); } }) }) } };
    const outcome = (record: Record<string, unknown>) => rt.insertRows(unsent,
      { collection: { name: "Counters", key: "id", key_property: "id_key", integers: ["n", "parts.size"] }, rows: [{ id: 1, ...record }] });
    for (const record of [{ n: 2n ** 53n + 1n }, { n: [1, -(2 ** 53)] }, { parts: [{ size: 1 }, { size: 2n ** 63n - 1n }] }]) {
      await assert.rejects(outcome(record), /Store such integers as text in a varchar field/);
    }
    await assert.rejects(outcome({ n: Number.MAX_SAFE_INTEGER, price: 1e300 }), (error: Error) => !/varchar/.test(error.message));
  });
});

describe("A field named score", () => {
  test("a scroll may sort by it: its records have no score of their own", async () => {
    const library = driver.runtime!().libraries.find((item) => item.file === "vecdslWeaviateRuntime.ts")!;
    const rt = library.module as { shape(...args: unknown[]): unknown };
    const records = [{ id: 1, score: 5, explanation: "x" }, { id: 2, score: 1, explanation: "y" }];
    const spec = { keyField: "id", score: null, sort: [{ field: ["score"], direction: "asc" }], output: ["score", "explanation"] };
    assert.deepEqual(await rt.shape(undefined, { candidates: records, spec, vectors: [] }), [records[1], records[0]]);
  });
});

describe("Writes and restores that Weaviate does not do in one request", () => {
  type Runtime = {
    deleteLimited(client: unknown, args: unknown): Promise<unknown>;
    restoreBackup(client: unknown, args: unknown): Promise<unknown>;
  };
  const rt = driver.runtime!().libraries.find((item) => item.file === "vecdslWeaviateRuntime.ts")!.module as Runtime;

  test("a delete with a limit above 10,000 objects sends several requests (note 32)", async () => {
    for (const [limit, expected, sent] of [[12000, 12000, [10000, 2000]], [40000, 12500, [10000, 10000]]] as const) {
      const requests: number[] = [];
      let left = Array.from({ length: 12500 }, (_, i) => ({ uuid: `00000000-0000-0000-0000-${String(i).padStart(12, "0")}` }));
      const target = {
        filter: { byId: () => ({ containsAny: (ids: string[]) => ids }) }, sort: { byProperty: () => undefined },
        query: { fetchObjects: async (options: { limit: number }) => {
          assert.ok(options.limit <= 10000);
          requests.push(options.limit);
          return { objects: left.slice(0, options.limit) };
        } },
        data: { deleteMany: async (ids: string[]) => {
          left = left.slice(ids.length);
          return { matches: ids.length, successful: ids.length, failed: 0 };
        } },
      };
      const client = { collections: { use: () => target } };
      const answer = await rt.deleteLimited(client, { collection: { name: "Crowd", key: "id", key_property: "id_key" }, limit });
      assert.deepEqual([answer, requests, left.length], [{ delete_count: expected }, sent, 12500 - expected]);
    }
  });

  test("a restore replaces a collection only when the backend lists a finished backup of it (note 31)", async () => {
    const attempt = async (listed: unknown[]): Promise<{ existing: Set<string>; error?: string }> => {
      const existing = new Set(["Items"]);
      const client = {
        collections: { exists: async (name: string) => existing.has(name), delete: async (name: string) => { existing.delete(name); } },
        backup: { list: async () => listed, restore: async () => ({ id: "nightly", status: "SUCCESS" }) },
      };
      try {
        await rt.restoreBackup(client, { backup_id: "nightly", backend: "filesystem", collections: ["Items"], wait: true });
        return { existing };
      } catch (error) {
        return { existing, error: (error as Error).message };
      }
    };
    const done = await attempt([{ id: "nightly", status: "SUCCESS", classes: ["Items"] }]);
    assert.deepEqual([done.error, done.existing.size], [undefined, 0]);
    for (const listed of [[], [{ id: "nightly", status: "FAILED", classes: ["Items"] }], [{ id: "nightly", status: "SUCCESS", classes: ["Others"] }]]) {
      const kept = await attempt(listed);
      assert.match(kept.error ?? "", /collection Items exists and was left as it is/);
      assert.equal(kept.existing.size, 1);
    }
  });
});

describe("The keys of an auto-id collection", () => {
  type Args = Record<string, any>;
  const library = driver.runtime!().libraries.find((item) => item.file === "vecdslWeaviateRuntime.ts")!;
  const rt = library.module as Record<"insertRows", (client: unknown, args: Args) => Promise<Args>>;
  const own = /a record with the key id for an auto-id collection/;

  test("an insert returns them in the order of its records, and a record that brings one stops it before the first request", async () => {
    const sent: Args[] = [];
    const insertMany = async (objects: Args[]): Promise<Args> => {
      sent.push(...objects);
      return { hasErrors: false, errors: {}, uuids: {} };
    };
    const handle = { data: { insertMany }, query: { fetchObjects: async () => ({ objects: [] }) },
      filter: { byId: () => ({ containsAny: () => ({}) }) } };
    const client = { collections: { get: () => handle, use: () => handle } };
    const args = { collection: { name: "Notes", key: "id", key_property: "id_key" }, auto_id: true };
    const result = await rt.insertRows(client, { ...args, rows: [{ title: "t0" }, { title: "t1" }, { title: "t2" }] });
    const keys = result.generated_keys as string[];
    assert.equal(result.insert_count, 3);
    assert.ok(new Set(keys).size === 3 && keys.every((key) => /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(key)));
    assert.deepEqual(sent.map((object) => [object.properties.id_key, object.properties.title]), keys.map((key, index) => [key, `t${index}`]));
    await assert.rejects(rt.insertRows(client, { ...args, rows: [{ title: "a" }, { id: "own" }] }), own);
    assert.equal(sent.length, 3);
  });
});
