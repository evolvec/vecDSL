// Unit tests of @vecdsl/driver-pinecone: the SPI pieces on their own (descriptor, features, the URL forms,
// translate by HTTP status and the runtime's waits, the hit shapes, the shipped runtime), the connect errors that need no
// server (an unreachable control plane), and the driver against the Python driver's in-memory stub of API 2026-07
// (vdbc-python/drivers/pinecone/tests/pinecone_stub.py, started with VECDSL_TCK_PYTHON, else python3 or python; skipped
// with the reason when no Python or no stub is found): connect through the resolver, wrap, the D26 waits, the demo
// through the core with the toolchain (VECDSL_CLI_JAR, else the repository's jar). With VECDSL_TEST_PINECONE_MOCK
// (<control>,<data> of the Prism API mock) the demo's requests are checked against the OpenAPI specification; with
// VECDSL_TEST_PINECONE_URL (a project's control plane, the key in VECDSL_PINECONE_API_KEY) one index of its own name is
// created, written, counted and deleted.
import assert from "node:assert/strict";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { createServer, type AddressInfo } from "node:net";
import { join, resolve } from "node:path";
import { after, before, describe, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as vdbc from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/testing";
import { DEFAULT_API_KEY_ENV, SDK_PACKAGE, SUPPORTED, VISIBILITY, driver } from "@vecdsl/driver-pinecone";

const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const ROOT = resolve(PACKAGE, "../../..");
const candidate = process.env.VECDSL_CLI_JAR ? resolve(process.env.VECDSL_CLI_JAR) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
const JAR = existsSync(candidate) ? candidate : null;
const NEEDS_JAR = JAR === null ? "the toolchain jar is needed: set VECDSL_CLI_JAR" : false;
const STUB = join(ROOT, "vdbc-python", "drivers", "pinecone", "tests", "pinecone_stub.py");
const MOCK = process.env.VECDSL_TEST_PINECONE_MOCK ?? "";
const SERVER = process.env.VECDSL_TEST_PINECONE_URL ?? "";
const SECRET = "pcsk_s3cr3t-Pinecone-value";
const sdkRequire = createRequire(join(PACKAGE, "package.json"));
type PineconeClass = new (config: Record<string, unknown>) => { getConfig(): Record<string, unknown>; listIndexes(): Promise<unknown> };
const Pinecone = (sdkRequire(SDK_PACKAGE) as { Pinecone: PineconeClass }).Pinecone;
const resolver = (values: Record<string, string>) => (name: string): string | undefined => values[name];
const KEY = resolver({ [DEFAULT_API_KEY_ENV]: SECRET });
/** The compiled runtime the driver hands the core (the package exports the driver and literal constants only, D38). */
const runtime = (): unknown => driver.runtime!().libraries[0]!.module;
const context = { timeoutMs: null, nativeScore: false, signal: new AbortController().signal, env: () => undefined };
/** The hit shapes of a raw result, through driver.execute with a plan whose compiled method returns it. */
async function adapt(made: { kind: vdbc.ResultKind; ir: vdbc.JsonValue; collections: Record<string, unknown> }, raw: unknown): Promise<unknown> {
  const plan = { index: 0, label: "s", construct: "VectorSearch", parameters: [], provenance: [], ...made, compiled: async () => raw };
  return driver.execute({ owned: false, client: null, runtimeClient: {}, settings: [] }, plan as never, {}, context);
}
type Layout = Record<string, unknown>;
type Rt = {
  connect(args: Record<string, unknown>): Promise<unknown>;
  createCollection(client: unknown, args: Record<string, unknown>): Promise<unknown>;
  dropCollection(client: unknown, args: Record<string, unknown>): Promise<unknown>;
  insertRows(client: unknown, args: Record<string, unknown>): Promise<unknown>;
  updateRows(client: unknown, args: Record<string, unknown>): Promise<unknown>;
  upsertRows(client: unknown, args: Record<string, unknown>): Promise<unknown>;
  count(client: unknown, args: Record<string, unknown>): Promise<number>;
};
const layout = (name: string): Layout => ({ name, namespace: "__default__", key: "id", key_type: "int",
  probe: { type: "dense_vector", field: "embedding", dim: 2 } });
const dense = { embedding: { type: "dense_vector", dimension: 2, metric: "cosine" } };

/** The Python that runs the stub: VECDSL_TCK_PYTHON, else python3, else python (the first that answers). */
function python(): string | null {
  for (const name of [process.env.VECDSL_TCK_PYTHON, "python3", "python"]) {
    if (!name) continue;
    const probe = spawnSync(name, ["-c", "import sys; print(sys.version_info[0])"], { encoding: "utf8", windowsHide: true });
    if (probe.status === 0 && probe.stdout.trim() === "3") return name;
  }
  return null;
}
const PYTHON = existsSync(STUB) ? python() : null;
const NEEDS_STUB = !existsSync(STUB) ? `the Python driver's stub is not in the repository (${STUB})`
  : PYTHON === null ? "no Python 3 to run the Pinecone stub (set VECDSL_TCK_PYTHON)" : false;

/** A free port with 19 free ports after it (the stub gives every index a port of its own). */
async function freePorts(): Promise<number> {
  for (let attempt = 0; attempt < 50; attempt++) {
    const port = await new Promise<number>((done) => {
      const server = createServer().listen(0, "127.0.0.1", () => {
        const found = (server.address() as AddressInfo).port;
        server.close(() => done(found));
      });
    });
    if (port + 20 >= 65535) continue;
    let free = true;
    for (let offset = 1; offset < 20 && free; offset++) {
      free = await new Promise<boolean>((done) => {
        const server = createServer().once("error", () => done(false)).listen(port + offset, "127.0.0.1", () => server.close(() => done(true)));
      });
    }
    if (free) return port;
  }
  throw new Error("no free block of ports");
}

let stub: ChildProcess | null = null;
let STUB_URL = "";
const saved: Record<string, string | undefined> = {};
function setEnv(name: string, value: string | undefined): void {
  if (!(name in saved)) saved[name] = process.env[name];
  if (value === undefined) delete process.env[name];
  else process.env[name] = value;
}

after(async () => {
  for (const [name, value] of Object.entries(saved)) {
    if (value === undefined) delete process.env[name];
    else process.env[name] = value;
  }
  stub?.kill();
  await BRIDGE.shutdown();
});

describe("the SPI pieces", () => {
  test("descriptor: vendor, version, the SDK in the generated pin", () => {
    const descriptor = driver.descriptor();
    assert.equal(descriptor.vendor, "pinecone");
    assert.equal(descriptor.driverVersion, "0.1.0");
    assert.equal(descriptor.vdbcVersion, "0.1");
    assert.equal(descriptor.conformance, "VDBC Execute");
    assert.deepEqual(descriptor.sdk, { package: SDK_PACKAGE, installed: sdkRequire(`${SDK_PACKAGE}/package.json`).version, supported: "~9.2.0" });
    assert.equal(SUPPORTED, "~9.2.0");
    assert.match(String(descriptor.sdk.installed), /^9\.2\.\d+$/);
  });

  test("features: as the Python driver, no cancel, the timeout of the core, no windowed totals", () => {
    const features = driver.features();
    assert.equal(features.cancel, false);
    assert.equal(features.timeout, "core");
    assert.equal(features.transactions, "none");
    assert.equal(features.windowedTotals, false);
    assert.deepEqual(features.sessionSettings, []);
  });

  test("accepts and the URL forms: user information, a path, a query and http to a host that is not the loopback are VN000", async () => {
    assert.equal(driver.accepts("vecdsl:pinecone:https://api.pinecone.io"), true);
    assert.equal(driver.accepts("vecdsl:pinecone:http://127.0.0.1:4010"), true);
    assert.equal(driver.accepts("vecdsl:pinecone:https://"), false);
    assert.equal(driver.accepts("vecdsl:pinecone:api.pinecone.io"), false);
    for (const [text, phrase] of [["https://key@api.pinecone.io", /user information/], ["https://api.pinecone.io/v1", /no path/],
      ["https://api.pinecone.io?x=1", /no path, query/], ["http://api.pinecone.io", /plain http/],
      ["https://api.pinecone.io:x", /not a Pinecone URL/]] as const) {
      await assert.rejects(driver.open(`vecdsl:pinecone:${text}`, {}, KEY),
        (error: vdbc.VdbcError) => error.code === "VN000" && phrase.test(error.message), text);
      await assert.rejects(driver.open("vecdsl:pinecone:https://api.pinecone.io", { indexHost: text }, KEY),
        (error: vdbc.VdbcError) => error.code === "VN000" && /index host \(option indexHost\)/.test(error.message), text);
    }
  });

  test("translate: the runtime's PineconeError by status and body code, the SDK's error classes, the runtime's waits", () => {
    const rt = runtime() as { PineconeError: new (status: number, message: string) => Error };
    const sdk = sdkRequire(SDK_PACKAGE) as { Errors: Record<string, new (...args: unknown[]) => Error> };
    const E = sdk.Errors;
    const failed = { status: 0, url: "https://api.pinecone.io/indexes", message: "m" };
    const timeout = Object.assign(new Error("The operation was aborted due to timeout"), { name: "TimeoutError" });
    const cases: [unknown, string, boolean, string][] = [
      [new rt.PineconeError(404, 'GET https://h/indexes/x returned 404: {"error":{"code":"NOT_FOUND","message":"x"},"status":404}'), "VE003", false, "HTTP 404 NOT_FOUND"],
      [new rt.PineconeError(409, 'POST https://h/indexes returned 409: {"error":{"code":"ALREADY_EXISTS"}}'), "VE002", false, "HTTP 409 ALREADY_EXISTS"],
      [new rt.PineconeError(401, "GET https://h/indexes returned 401: "), "VN000", true, "HTTP 401"],
      [new rt.PineconeError(429, 'POST https://h/x returned 429: {"code":"RESOURCE_EXHAUSTED"}'), "VE001", true, "HTTP 429 RESOURCE_EXHAUSTED"],
      [new rt.PineconeError(400, "POST https://h/x returned 400: bad"), "VE000", false, "HTTP 400"],
      [new E.PineconeNotFoundError!(failed), "VE003", false, "HTTP 404"],
      [new E.PineconeConflictError!(failed), "VE002", false, "HTTP 409"],
      [new E.PineconeAuthorizationError!(failed), "VN000", true, "HTTP 401"],
      [new E.PineconeInternalServerError!(failed), "VE001", true, "HTTP 500"],
      [new E.PineconeUnavailableError!(failed), "VE001", true, "HTTP 503"],
      [new E.PineconeBadRequestError!(failed), "VE000", false, "HTTP 400"],
      // the label the runtime's fetch puts on an error body's message (the stub's recorded 403 body below)
      [new E.PineconeBadRequestError!({ ...failed, message: "deletion protection is enabled (HTTP 403 FORBIDDEN)" }), "VN000", true, "HTTP 403 FORBIDDEN"],
      [new E.PineconeBadRequestError!({ ...failed, message: "bad filter (HTTP 400 INVALID_ARGUMENT)" }), "VE000", false, "HTTP 400 INVALID_ARGUMENT"],
      [new E.PineconeConnectionError!(new TypeError("fetch failed"), "https://h"), "VN000", true, "PineconeConnectionError"],
      [new E.PineconeTimeoutError!("items", 1000), "VT000", true, VISIBILITY],
      [new Error("fetch failed", { cause: Object.assign(new Error("connect ECONNREFUSED"), { code: "ECONNREFUSED" }) }), "VN000", true, "ECONNREFUSED"],
      [timeout, "VT000", true, "TimeoutError"],
      [new Error("index items is not ready after 300 s"), "VT000", true, VISIBILITY],
      [new Error("index items still exists after 300 s"), "VT000", true, VISIBILITY],
      [new Error("items did not reach log position 12"), "VT000", true, VISIBILITY],
      [new Error("filtered reads of items do not see the last write yet"), "VT000", true, VISIBILITY],
      [new Error("2 records already exist in items"), "VE002", false, "Error"],
      [new Error("record 7 not found in items"), "VE003", false, "Error"],
      [new Error("other"), "VE000", false, "Error"],
    ];
    for (const [error, code, transient, vendorCode] of cases) {
      const translated = driver.translate(error);
      assert.equal(translated.code, code, String(error));
      assert.equal(translated.transient, transient, String(error));
      assert.equal(translated.vendorCode, vendorCode, String(error));
      assert.equal(translated.vendorMessage, (error as Error).message);
    }
  });

  test("adapt: id (search hits) or the key field (rows), score; vectors only when asked for", async () => {
    const collections = { products: { name: "products", keyField: "sku", keyType: "int", vectorFields: { embedding: { metric: "cosine" } } } };
    const make = (ir: vdbc.JsonValue, kind: vdbc.ResultKind) => ({ kind, ir, collections });
    const scored = { $type: "VectorSearch", collection: "products", $norm: { score: {} } };
    assert.deepEqual(await adapt(make(scored, "ROWS"), [{ id: 1, score: 0.9, title: "a" }]), [{ key: 1, score: 0.9, fields: { title: "a" } }]);
    assert.deepEqual(await adapt(make({ $type: "Get", collection: "products" }, "ROWS"), [{ sku: 2, title: "b" }]),
      [{ key: 2, score: null, fields: { title: "b" } }]);
    assert.deepEqual(await adapt(make({ $type: "Get", collection: "products" }, "ROWS"), [{ id: 3, title: "c" }]),
      [{ key: 3, score: null, fields: { title: "c" } }], "rows without the key field: id");
    assert.deepEqual(await adapt(make({ $type: "Get", collection: "products" }, "ROWS"), [{ sku: 3, score: 4, id: "x" }]),
      [{ key: 3, score: null, fields: { score: 4, id: "x" } }], "a record may have fields of these names");
    assert.deepEqual(await adapt(make({ ...scored, withVectors: true }, "ROWS"), [{ id: 1, score: 1, embedding: [1, 0] }]),
      [{ key: 1, score: 1, fields: {}, vectors: { embedding: [1, 0] } }]);
    assert.deepEqual(await adapt(make(scored, "ROWS"), [{ group: "g", hits: [{ id: 4, score: 1 }] }]),
      [{ group: "g", hits: [{ key: 4, score: 1, fields: {} }] }]);
  });

  test("runtime: the shipped runtime is the generated one, and its compiled module the one the driver hands the core", async () => {
    const sync = await import(pathToFileURL(join(PACKAGE, "..", "tools", "sync_runtime.mjs")).href) as {
      rendered(vendor: string, name: string): string;
    };
    const support = driver.runtime!();
    assert.deepEqual(support.libraries.map((l) => l.file), ["vecdslPineconeRuntime.ts"]);
    assert.equal(support.libraries[0]!.source, sync.rendered("pinecone", "vecdslPineconeRuntime.ts"));
    assert.equal(typeof (support.libraries[0]!.module as { vectorSearch?: unknown }).vectorSearch, "function");
    assert.equal(support.require!(SDK_PACKAGE), sdkRequire(SDK_PACKAGE));
    const esm = (await import(SDK_PACKAGE)) as { Pinecone: unknown };
    assert.equal(esm.Pinecone, Pinecone, "the SDK is CommonJS: import gives the class require gives");
  });

  test("open: unknown options VN000, a key variable that is not set VN000 (the key never echoed), a closed port VN000", async () => {
    await assert.rejects(driver.open("vecdsl:pinecone:https://api.pinecone.io", { unknown: 1 }, KEY), { code: "VN000" });
    await assert.rejects(driver.open("vecdsl:pinecone:https://api.pinecone.io", {}, resolver({})),
      (error: vdbc.VdbcError) => error.code === "VN000" && /VECDSL_PINECONE_API_KEY is not set/.test(error.message));
    await assert.rejects(driver.open("vecdsl:pinecone:https://api.pinecone.io", { indexHost: "http://h.example.org" }, KEY),
      (error: vdbc.VdbcError) => error.code === "VN000" && /index host \(option indexHost\)/.test(error.message));
    await assert.rejects(driver.open("vecdsl:pinecone:http://127.0.0.1:9", { timeoutSeconds: 2 }, KEY), (error: vdbc.VdbcError) => {
      assert.equal(error.code, "VN000");
      assert.match(error.message, /^cannot reach the Pinecone control plane at http:\/\/127\.0\.0\.1:9: /);
      assert.equal(error.message.includes(SECRET), false);
      return true;
    });
    await assert.rejects(driver.wrap({}, {}), { code: "VN004" });
    await assert.rejects(driver.wrap(new Pinecone({ apiKey: "k" }), { apiKeyEnv: "X" }), { code: "VN000" });
  });
});

describe("the driver on the Pinecone stub", { skip: NEEDS_STUB }, () => {
  before(async () => {
    const port = await freePorts();
    stub = spawn(PYTHON as string, ["-I", STUB, String(port)], { env: { ...process.env, STUB_FILTER_LAG: "0.6" }, stdio: "ignore", windowsHide: true });
    STUB_URL = `http://127.0.0.1:${port}`;
    for (let attempt = 0; ; attempt++) {
      try {
        const answer = await fetch(`${STUB_URL}/indexes`, { headers: { "Api-Key": "probe" } });
        if (answer.ok) break;
      } catch {
        // not listening yet
      }
      if (attempt > 100) throw new Error("the Pinecone stub did not start");
      await new Promise((done) => setTimeout(done, 100));
    }
    setEnv("VECDSL_PINECONE_WAIT_SECONDS", "20");
    setEnv("VECDSL_PINECONE_INDEX_TIMEOUT", "20");
  });

  test("open reads the key through the resolver and lists the control plane; isValid; close marks the client closed", async () => {
    const session = await driver.open(`vecdsl:pinecone:${STUB_URL}`, {}, KEY);
    assert.equal(session.owned, true);
    assert.equal(await driver.serverVersion(session), "API 2026-07");
    assert.equal(await driver.isValid(session), true);
    await driver.close(session);
    assert.equal(await driver.isValid(session), false);
  });

  test("wrap adopts the application's Pinecone and leaves it usable", async () => {
    const mine = new Pinecone({ apiKey: SECRET, controllerHostUrl: STUB_URL });
    const session = await driver.wrap(mine, {});
    assert.equal(session.client, mine);
    assert.equal((session.runtimeClient as { control: string }).control, STUB_URL);
    assert.equal(await driver.isValid(session), true);
    await driver.close(session);
    assert.ok(await mine.listIndexes(), "the application's client still answers");
  });

  test("a write through a wrapped client waits on the log position, and the application's client is not changed", async () => {
    const rt = runtime() as Rt;
    // the application's own fetch: the adopted client sends through it, so it sees the wait's searches (none
    // before, since a wrapped client recorded no log position and waited for filtered reads only)
    const searches: string[] = [];
    const own = async (input: string | URL | Request, init?: RequestInit): Promise<Response> => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.endsWith("/documents/search")) searches.push(url);
      return fetch(input, init);
    };
    const mine = new Pinecone({ apiKey: SECRET, controllerHostUrl: STUB_URL, fetchApi: own });
    const session = await driver.wrap(mine, {});
    const adopted = session.runtimeClient;
    try {
      await rt.createCollection(adopted, { name: "items-wrapped", fields: dense });
      const rows = [{ id: 1, kind: "a", embedding: [1, 0] }, { id: 2, kind: "b", embedding: [0, 1] }];
      assert.deepEqual(await rt.insertRows(adopted, { collection: layout("items-wrapped"), rows, wait: true }), { insert_count: 2, skipped: 0 });
      assert.ok(searches.length >= 1, "the write waited on its log position: the wait searched until the index reconciled it");
      assert.equal(mine.getConfig().fetchApi, own, "the application's configuration keeps its own fetch");
      assert.equal(await rt.count(adopted, { collection: layout("items-wrapped"), filter: { kind: { $eq: "b" } } }), 1);
    } finally {
      await rt.dropCollection(adopted, { name: "items-wrapped" });
      await driver.close(session);
    }
  });

  test("every write waits until searches and filtered reads see it (D26); 0 seconds disables the wait", async () => {
    const rt = runtime() as Rt;
    const client = await rt.connect({ uri: STUB_URL, api_key: SECRET });
    try {
      await rt.createCollection(client, { name: "items-wait", fields: dense });
      const items = layout("items-wait");
      const rows = [{ id: 1, kind: "a", embedding: [1, 0] }, { id: 2, kind: "a", embedding: [0, 1] }];
      assert.deepEqual(await rt.insertRows(client, { collection: items, rows, wait: true }), { insert_count: 2, skipped: 0 });
      assert.equal(await rt.count(client, { collection: items, filter: { kind: { $eq: "a" } } }), 2);
      setEnv("VECDSL_PINECONE_WAIT_SECONDS", "0");
      const started = Date.now();
      await rt.upsertRows(client, { collection: items, rows: [{ id: 4, kind: "d", embedding: [1, 1] }], wait: true });
      assert.ok(Date.now() - started < 500, "disabled: no polling (the API mock's setting)");
    } finally {
      setEnv("VECDSL_PINECONE_WAIT_SECONDS", "20");
      await rt.dropCollection(client, { name: "items-wait" });
    }
  });

  test("a wait past its limit is VT000 with the vendor code vecdsl.visibility", async () => {
    const rt = runtime() as Rt;
    const client = await rt.connect({ uri: STUB_URL, api_key: SECRET });
    try {
      await rt.createCollection(client, { name: "items-late", fields: dense });
      setEnv("VECDSL_PINECONE_WAIT_SECONDS", "0.2");
      await assert.rejects(rt.insertRows(client, { collection: layout("items-late"), rows: [{ id: 1, kind: "a", embedding: [1, 0] }], wait: true }),
        (error: Error) => {
          const failure = driver.translate(error);
          assert.deepEqual([failure.code, failure.vendorCode, failure.transient], ["VT000", VISIBILITY, true]);
          return true;
        });
    } finally {
      setEnv("VECDSL_PINECONE_WAIT_SECONDS", "20");
      await rt.dropCollection(client, { name: "items-late" });
    }
  });

  test("a 403 of the SDK is VN000 with the body's code, as in Python and Java", async () => {
    const rt = runtime() as Rt & { configureCollection(client: unknown, args: Record<string, unknown>): Promise<unknown> };
    const client = await rt.connect({ uri: STUB_URL, api_key: SECRET });
    try {
      await rt.createCollection(client, { name: "items-protected", fields: dense, deletion_protection: "enabled" });
      // the stub answers 403 {"error":{"code":"FORBIDDEN","message":"deletion protection is enabled"}}, recorded from
      // the API (vdbc-python/drivers/pinecone/tests/pinecone_stub.py); the SDK raises a PineconeBadRequestError for it
      await assert.rejects(rt.dropCollection(client, { name: "items-protected" }), (error: Error) => {
        assert.equal(error.constructor.name, "PineconeBadRequestError");
        const failure = driver.translate(error);
        assert.deepEqual([failure.code, failure.vendorCode, failure.transient], ["VN000", "HTTP 403 FORBIDDEN", true]);
        assert.match(failure.vendorMessage, /deletion protection is enabled/);
        return true;
      });
    } finally {
      await rt.configureCollection(client, { name: "items-protected", deletion_protection: "disabled" });
      await rt.dropCollection(client, { name: "items-protected" });
    }
  });

  test("an index another process deleted is not found (VE003) on a new connection, not reached through a cached host", async () => {
    const rt = runtime() as Rt;
    const first = await rt.connect({ uri: STUB_URL, api_key: SECRET, timeout: 5 });
    await rt.createCollection(first, { name: "items-gone", fields: dense });
    assert.equal(await rt.count(first, { collection: layout("items-gone") }), 0);
    const gone = await fetch(`${STUB_URL}/indexes/items-gone`, { method: "DELETE", headers: { "Api-Key": SECRET, "X-Pinecone-Api-Version": "2026-07" } });
    assert.ok(gone.ok, "deleted by another client, as the TCK's reset does");
    const second = await rt.connect({ uri: STUB_URL, api_key: SECRET, timeout: 5 });
    await assert.rejects(rt.count(second, { collection: layout("items-gone") }), (error: Error) => {
      const failure = driver.translate(error);
      assert.equal(failure.code, "VE003", `${failure.vendorCode}: ${failure.vendorMessage}`);
      return true;
    });
  });

  test("execute: pinecone_demo end to end through the core", { skip: NEEDS_JAR }, async () => {
    const text = readFileSync(join(ROOT, "spec", "conformance", "pinecone_demo", "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
    const connection = await vdbc.connect(`vecdsl:pinecone:${STUB_URL}`, { driver, env: KEY, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(text);
      for (const statement of prepared.statements()) {
        if (statement.kind === "SKIPPED") continue;
        await prepared.execute(statement.index);
      }
      const similar = await prepared.execute("similar");
      assert.equal(similar.kind, "ROWS");
      const rows = similar.kind === "ROWS" ? await similar.rows.fetchAll() : [];
      assert.deepEqual(rows.map((h) => h.key).slice(0, 1), [1]);
    } finally {
      await connection.close();
    }
  });
});

describe("the driver against the Prism API mock", { skip: NEEDS_JAR || (MOCK === "" ? "set VECDSL_TEST_PINECONE_MOCK=<control>,<data> (Prism of API 2026-07)" : false) }, () => {
  test("request shapes: every statement of pinecone_demo sends requests the specification allows (no 422)", async (t) => {
    const [control, data] = MOCK.split(",");
    setEnv("VECDSL_PINECONE_WAIT_SECONDS", "0");
    setEnv("VECDSL_PINECONE_INDEX_TIMEOUT", "0");
    const text = readFileSync(join(ROOT, "spec", "conformance", "pinecone_demo", "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
    const rejected: string[] = [];
    const ran: string[] = [];
    const connection = await vdbc.connect(`vecdsl:pinecone:${control}`, { driver, env: KEY, options: { indexHost: data as string },
      toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(text);
      for (const statement of prepared.statements()) {
        if (statement.kind === "SKIPPED") continue;
        try {
          await prepared.execute(statement.index);
          ran.push(String(statement.label));
        } catch (error) {
          const cause = (error as { cause?: unknown }).cause;
          const message = `${(error as Error).message} ${(cause as Error | undefined)?.message ?? ""}`;
          if (/\b422\b|PineconeUnprocessableEntityError/.test(message) || (cause as { constructor?: { name?: string } } | undefined)?.constructor?.name === "PineconeUnprocessableEntityError") {
            rejected.push(`${String(statement.label)}: ${message.slice(0, 300)}`);
          } else {
            ran.push(`${String(statement.label)} (after the request: ${(error as vdbc.VdbcError).code})`);
          }
        }
      }
    } finally {
      await connection.close();
      setEnv("VECDSL_PINECONE_WAIT_SECONDS", undefined);
      setEnv("VECDSL_PINECONE_INDEX_TIMEOUT", undefined);
    }
    t.diagnostic(`ran: ${JSON.stringify(ran)}`);
    assert.deepEqual(rejected, []);
    assert.ok(ran.length >= 10, JSON.stringify(ran));
  });
});

describe("the driver against a Pinecone project", { skip: NEEDS_JAR || (SERVER === "" ? "set VECDSL_TEST_PINECONE_URL (and VECDSL_PINECONE_API_KEY)" : false) }, () => {
  test("one index of its own name: created, a waited write, a filtered count, deleted in a finally block", async () => {
    // the stub suite leaves 20 s limits in this process; a real project gets the runtime's own (180 s since the first
    // filtered read of a new index lagged a write by about 62 s, and 300 s)
    setEnv("VECDSL_PINECONE_WAIT_SECONDS", undefined);
    setEnv("VECDSL_PINECONE_INDEX_TIMEOUT", undefined);
    const name = `vecdsl-tck-${Math.random().toString(16).slice(2, 10)}`;
    const connection = await vdbc.connect(`vecdsl:pinecone:${SERVER}`, { driver, toolchain: { jar: JAR as string } });
    const session = (connection as unknown as { session: vdbc.Session }).session;
    const rt = runtime() as Rt;
    try {
      await rt.createCollection(session.runtimeClient, { name, fields: dense });
      await rt.insertRows(session.runtimeClient, { collection: layout(name), rows: [{ id: 1, kind: "a", embedding: [1, 0] }], wait: true });
      assert.equal(await rt.count(session.runtimeClient, { collection: layout(name), filter: { kind: { $eq: "a" } } }), 1);
    } finally {
      await rt.dropCollection(session.runtimeClient, { name });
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
    const library = driver.runtime!().libraries.find((item) => item.file === "vecdslPineconeRuntime.ts")!;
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
