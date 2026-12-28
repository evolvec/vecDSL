// Unit tests of @vecdsl/driver-elasticsearch: the SPI pieces on their own, the driver through the core with
// the toolchain (VECDSL_CLI_JAR, else the repository's vecdsl-cli jar) against a small fake server of this file (plain
// HTTP on 127.0.0.1: GET / and an error body per status, as the Python driver's tests/fake_es.py; it is not an engine),
// and against a server when VECDSL_TEST_ELASTICSEARCH_URL names one (for example http://127.0.0.1:9200, with
// VECDSL_ELASTICSEARCH_PASSWORD or VECDSL_ELASTICSEARCH_API_KEY), the variable of the Python driver's tests.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { after, before, describe, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as vdbc from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/internal";
import {
  DEFAULT_API_KEY_ENV, DEFAULT_PASSWORD_ENV, SDK_PACKAGE, SUPPORTED, adapt, driver, inTildeRange, installedVersion,
} from "@vecdsl/driver-elasticsearch";

const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const ROOT = resolve(PACKAGE, "../../..");
const candidate = process.env.VECDSL_CLI_JAR ? resolve(process.env.VECDSL_CLI_JAR) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
const JAR = existsSync(candidate) ? candidate : null;
const NEEDS_JAR = JAR === null ? "the toolchain jar is needed: set VECDSL_CLI_JAR" : false;
const SERVER = process.env.VECDSL_TEST_ELASTICSEARCH_URL ?? "";
const NEEDS_SERVER = NEEDS_JAR || (SERVER === "" ? "set VECDSL_TEST_ELASTICSEARCH_URL (and VECDSL_ELASTICSEARCH_PASSWORD)" : false);
const sample = (name: string): string =>
  readFileSync(join(ROOT, "spec", "conformance", name, "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
const sdkRequire = createRequire(join(PACKAGE, "package.json"));
type EsClient = { info(): Promise<{ version: { number: string } }>; close(): Promise<void>; indices: { exists(a: { index: string }): Promise<boolean> } };
type EsClass = new (options: Record<string, unknown>) => EsClient;
const Client = (sdkRequire(SDK_PACKAGE) as { Client: EsClass }).Client;
const auth = (): Record<string, unknown> => {
  if (process.env.VECDSL_ELASTICSEARCH_API_KEY) return { auth: { apiKey: process.env.VECDSL_ELASTICSEARCH_API_KEY } };
  const password = process.env.VECDSL_ELASTICSEARCH_PASSWORD;
  return password !== undefined ? { auth: { username: "elastic", password } } : {};
};

/** The fake: `GET /` answers the version, `/_status/<code>/...` an Elasticsearch error body of that status; every answer
 * carries X-Elastic-Product (the client checks it). The Authorization header of each request is kept. */
let fake: Server;
let FAKE = "";
const seenAuth: (string | undefined)[] = [];
function errorBody(status: number, type: string, reason: string): unknown {
  const cause = { type, reason };
  return { error: { root_cause: [cause], ...cause }, status };
}
before(async () => {
  fake = createServer((request: IncomingMessage, response: ServerResponse) => {
    seenAuth.push(request.headers.authorization);
    response.setHeader("X-Elastic-Product", "Elasticsearch");
    response.setHeader("content-type", "application/json");
    const status = /^\/_status\/(\d{3})/.exec(request.url ?? "");
    if (status !== null) {
      const code = Number(status[1]);
      response.statusCode = code;
      const type = code === 404 ? "index_not_found_exception" : code === 400 ? "resource_already_exists_exception" : "status_exception";
      response.end(JSON.stringify(errorBody(code, type, `fake ${code}`)));
      return;
    }
    response.end(JSON.stringify({ name: "fake", cluster_name: "fake", version: { number: "9.5.6", build_flavor: "default" },
      tagline: "You Know, for Search" }));
  });
  await new Promise<void>((done) => fake.listen(0, "127.0.0.1", done));
  const address = fake.address() as { port: number };
  FAKE = `http://127.0.0.1:${address.port}`;
});
after(async () => {
  await BRIDGE.shutdown();
  await new Promise<void>((done) => fake.close(() => done()));
});

describe("the SPI pieces", () => {
  test("descriptor: vendor, version, the SDK in the generated pin", () => {
    const descriptor = driver.descriptor();
    assert.equal(descriptor.vendor, "elasticsearch");
    assert.equal(descriptor.driverVersion, "0.1.0");
    assert.equal(descriptor.vdbcVersion, "0.1");
    assert.equal(descriptor.conformance, "VDBC Execute");
    assert.deepEqual(descriptor.sdk, { package: "@elastic/elasticsearch", installed: installedVersion(SDK_PACKAGE), supported: "~9.5.1" });
    assert.ok(inTildeRange(String(installedVersion(SDK_PACKAGE)), SUPPORTED));
  });

  test("the tilde range of the generated pin", () => {
    assert.equal(inTildeRange("9.5.1", "~9.5.1"), true);
    assert.equal(inTildeRange("9.5.9", "~9.5.1"), true);
    assert.equal(inTildeRange("9.5.0", "~9.5.1"), false);
    assert.equal(inTildeRange("9.4.3", "~9.5.1"), false);
    assert.equal(inTildeRange("9.6.0", "~9.5.1"), false);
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

  test("accepts: a server URL only", () => {
    assert.equal(driver.accepts("vecdsl:elasticsearch:http://127.0.0.1:9200"), true);
    assert.equal(driver.accepts("vecdsl:elasticsearch:https://es.example.org"), true);
    assert.equal(driver.accepts("vecdsl:elasticsearch:http://"), false);
    assert.equal(driver.accepts("vecdsl:elasticsearch:localhost:9200"), false);
    assert.equal(driver.accepts("vecdsl:opensearch:http://127.0.0.1:9200"), false);
  });

  test("translate: the runtime's ElasticsearchFailure and the client's errors by status and error type", () => {
    class ElasticsearchFailure extends Error {}
    class ResponseError extends Error {}
    class ConnectionError extends Error {}
    class TimeoutError extends Error {}
    class NoLivingConnectionsError extends Error {}
    const failure = (text: string) => new ElasticsearchFailure(text);
    const response = (status: number, type: string) =>
      Object.assign(new ResponseError(type), { meta: { statusCode: status, body: errorBody(status, type, "r") } });
    const cases: [unknown, string, boolean, string | null][] = [
      [failure("POST /missing/_count failed with status 404: index_not_found_exception: no such index [missing]"), "VE003", false, "HTTP 404 index_not_found_exception"],
      [failure("PUT /items failed with status 400: resource_already_exists_exception: index [items/x] already exists"), "VE002", false, "HTTP 400 resource_already_exists_exception"],
      [failure("POST /items/_update/1 failed with status 409: version_conflict_engine_exception: [1]: version conflict"), "VE002", false, "HTTP 409 version_conflict_engine_exception"],
      [failure("POST /items/_search failed with status 400: search_phase_execution_exception: all shards failed"), "VE000", false, "HTTP 400 search_phase_execution_exception"],
      [failure("POST /_bulk failed with status 429: es_rejected_execution_exception: rejected"), "VE001", true, "HTTP 429 es_rejected_execution_exception"],
      [failure("GET / failed with status 401: security_exception: unable to authenticate user [elastic]"), "VN000", true, "HTTP 401 security_exception"],
      [failure("GET /x failed with status 502: \"Bad Gateway\""), "VE001", true, "HTTP 502"],
      [failure("cannot reach Elasticsearch at http://127.0.0.1:9 within the request timeout: connect ECONNREFUSED 127.0.0.1:9"), "VN000", true, "ConnectionError"],
      [failure("cannot reach Elasticsearch at http://10.0.0.1:9200 within the request timeout: Request timed out"), "VT000", true, "TimeoutError"],
      [response(404, "index_not_found_exception"), "VE003", false, "HTTP 404 index_not_found_exception"],
      [new ConnectionError("connect ECONNREFUSED 127.0.0.1:9"), "VN000", true, "ConnectionError"],
      [new TimeoutError("Request timed out"), "VT000", true, "TimeoutError"],
      [new NoLivingConnectionsError("There are no living connections"), "VN001", true, "NoLivingConnectionsError"],
      [new Error("record 9 not found"), "VE003", false, "Error"],
    ];
    for (const [error, code, transient, vendorCode] of cases) {
      const translated = driver.translate(error);
      assert.equal(translated.code, code, String(error));
      assert.equal(translated.transient, transient, String(error));
      assert.equal(translated.vendorCode, vendorCode, String(error));
      assert.equal(translated.vendorMessage, (error as Error).message);
    }
  });

  test("adapt: the key field, score, highlight and explanation out of each record; vectors only when asked for", () => {
    const collections = { books: { name: "books", keyField: "isbn", keyType: "string", vectorFields: { embedding: { metric: "cosine" } } } };
    const plan = (ir: vdbc.JsonValue, kind: vdbc.ResultKind) => ({
      index: 0, label: "s", construct: "VectorSearch", kind, ir, collections, parameters: [], provenance: [],
      compiled: async () => null,
    });
    const scored = { $type: "VectorSearch", collection: "books", $norm: { score: {} } };
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ isbn: "a", score: 0.5, title: "t" }]), [{ key: "a", score: 0.5, fields: { title: "t" } }]);
    assert.deepEqual(adapt(plan({ ...scored, highlighted: ["title"], explain: true }, "ROWS"),
      [{ isbn: "a", score: 0.5, title: "t", highlight: { title: ["<em>t</em>"] }, explanation: { value: 0.5 } }]),
    [{ key: "a", score: 0.5, fields: { title: "t" }, highlight: { title: ["<em>t</em>"] }, explanation: { value: 0.5 } }]);
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ isbn: "a", score: 1, highlight: "kept" }]),
      [{ key: "a", score: 1, fields: { highlight: "kept" } }], "highlight is a field when the statement asks for none");
    assert.deepEqual(adapt(plan({ ...scored, withVectors: true }, "ROWS"), [{ isbn: "a", score: 1, embedding: [1, 0] }]),
      [{ key: "a", score: 1, fields: {}, vectors: { embedding: [1, 0] } }]);
    assert.deepEqual(adapt(plan({ $type: "Get", collection: "books" }, "ROWS"), [{ isbn: "b", title: "u" }]),
      [{ key: "b", score: null, fields: { title: "u" } }]);
    assert.deepEqual(adapt(plan(scored, "ROWS"), { hits: [{ isbn: "c", score: 1 }], total: 1 }),
      { hits: [{ key: "c", score: 1, fields: {} }], total: 1 });
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ group: "g", hits: [{ isbn: "d", score: 1 }] }]),
      [{ group: "g", hits: [{ key: "d", score: 1, fields: {} }] }]);
  });

  test("runtime: the shipped runtime library is the generated one, and its compiled module is the one the driver hands the core", async () => {
    const sync = await import(pathToFileURL(join(PACKAGE, "..", "tools", "sync_runtime.mjs")).href) as {
      rendered(vendor: string, name: string): string;
    };
    const support = driver.runtime!();
    const library = support.libraries[0]!;
    assert.deepEqual(support.libraries.map((l) => l.file), ["vecdslElasticsearchRuntime.ts", "vecdslShapes.ts"]);
    assert.equal(support.libraries[1]!.source, sync.rendered("elasticsearch", "vecdslShapes.ts"));
    assert.equal(typeof (support.libraries[1]!.module as { shape?: unknown }).shape, "function");
    assert.equal(library.file, "vecdslElasticsearchRuntime.ts");
    assert.equal(library.source, sync.rendered("elasticsearch", "vecdslElasticsearchRuntime.ts"));
    assert.equal(typeof (library.module as { request?: unknown }).request, "function");
    assert.equal(support.require!(SDK_PACKAGE), sdkRequire(SDK_PACKAGE));
  });
});

describe("the driver through the core, against the fake server", { skip: NEEDS_JAR }, () => {
  test("connect: unknown options VN000, user information in the URL VN000, a password option VN002 (the core)", async () => {
    await assert.rejects(vdbc.connect(`vecdsl:elasticsearch:${FAKE}`, { driver, options: { unknown: 1 } }), { code: "VN000" });
    await assert.rejects(vdbc.connect(`vecdsl:elasticsearch:http://elastic@127.0.0.1:9200`, { driver }), { code: "VN000" });
    await assert.rejects(vdbc.connect(`vecdsl:elasticsearch:${FAKE}`, { driver, options: { password: "x" } }), { code: "VN002" });
  });

  test("credentials: the API key first, then user and password through the resolver, an unset variable none", async () => {
    const encoded = (text: string) => Buffer.from(text).toString("base64");
    const variables: Record<string, string> = { K: "key-1", P: "pw-1" };
    const env = (name: string) => variables[name];
    const runs: [Record<string, unknown>, string | undefined][] = [
      [{ apiKeyEnv: "K", passwordEnv: "P" }, "ApiKey key-1"],
      [{ apiKeyEnv: "UNSET", passwordEnv: "P", user: "reader" }, `Basic ${encoded("reader:pw-1")}`],
      [{ apiKeyEnv: "UNSET", passwordEnv: "UNSET" }, undefined],
    ];
    for (const [options, wanted] of runs) {
      seenAuth.length = 0;
      const connection = await vdbc.connect(`vecdsl:elasticsearch:${FAKE}`, { driver, options, env });
      assert.equal(await connection.isValid(), true);
      await connection.close();
      assert.equal(seenAuth[0], wanted, JSON.stringify(options));
    }
    assert.equal(DEFAULT_PASSWORD_ENV, "VECDSL_ELASTICSEARCH_PASSWORD");
    assert.equal(DEFAULT_API_KEY_ENV, "VECDSL_ELASTICSEARCH_API_KEY");
  });

  test("isValid, serverVersion and close: an owned client is closed, a wrapped one is left as it was", async () => {
    const owned = await vdbc.connect(`vecdsl:elasticsearch:${FAKE}`, { driver, env: () => undefined });
    const client = owned.unwrap() as EsClient;
    assert.equal(await driver.serverVersion((owned as unknown as { session: vdbc.Session }).session), "9.5.6");
    await owned.close();
    await assert.rejects(client.info(), /no living connections/i);
    assert.equal(await owned.isValid(), false);
    const mine = new Client({ node: FAKE, maxRetries: 0 });
    const wrapped = await vdbc.wrap(mine, "elasticsearch", { driver });
    assert.equal(wrapped.unwrap(), mine);
    assert.equal(await wrapped.isValid(), true);
    await wrapped.close();
    assert.equal((await mine.info()).version.number, "9.5.6", "the application's client still answers");
    await mine.close();
  });

  test("wrap: the CommonJS and the ES module Client, anything else VN004", async () => {
    await assert.rejects(vdbc.wrap({}, "elasticsearch", { driver }), { code: "VN004" });
    const esm = (await import(SDK_PACKAGE)) as { Client: EsClass };
    assert.notEqual(esm.Client, Client, "the package's two builds are two classes");
    for (const Klass of [Client, esm.Client]) {
      const client = new Klass({ node: FAKE, maxRetries: 0 });
      const wrapped = await vdbc.wrap(client, "elasticsearch", { driver });
      assert.equal(await wrapped.isValid(), true);
      await wrapped.close();
      await client.close();
    }
  });

  test("a runtime error from the fake keeps the status and the error type in the vendor code", async () => {
    const rt = driver.runtime!().libraries[0]!.module as {
      request(client: unknown, args: Record<string, unknown>): Promise<unknown>;
    };
    const connection = await vdbc.connect(`vecdsl:elasticsearch:${FAKE}`, { driver, env: () => undefined });
    try {
      const session = (connection as unknown as { session: vdbc.Session }).session;
      await assert.rejects(rt.request(session.runtimeClient, { method: "GET", path: "/_status/404/x" }), (error: Error) => {
        const translated = driver.translate(error);
        assert.equal(translated.code, "VE003");
        assert.equal(translated.vendorCode, "HTTP 404 index_not_found_exception");
        assert.equal(error.constructor.name, "ElasticsearchFailure");
        return true;
      });
    } finally {
      await connection.close();
    }
  });
});

describe("the driver against a server", { skip: NEEDS_SERVER }, () => {
  test("execute: elasticsearch_demo end to end, each statement in its result kind", async () => {
    const connection = await vdbc.connect(`vecdsl:elasticsearch:${SERVER}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(sample("elasticsearch_demo"));
      const results = await (await prepared.execute()).results();
      const kinds = results.map((r) => r.kind);
      assert.ok(kinds.includes("ROWS"), JSON.stringify(kinds));
      assert.equal(await connection.isValid(), true);
      assert.match(String(await driver.serverVersion((connection as unknown as { session: vdbc.Session }).session)), /^\d+\.\d+\.\d+/);
      await prepared.execute("dropOld");
    } finally {
      await connection.close();
    }
    assert.equal(await connection.isValid(), false);
  });

  test("errors: a missing index is VE003 with the HTTP status and the error type", async () => {
    const connection = await vdbc.connect(`vecdsl:elasticsearch:${SERVER}`, { driver, toolchain: { jar: JAR as string } });
    try {
      const prepared = await connection.prepare(sample("elasticsearch_demo"));
      await prepared.execute("dropOld");
      await assert.rejects(prepared.execute("remaining"), (error: vdbc.VdbcError) => {
        assert.equal(error.code, "VE003");
        assert.equal(error.diagnostics[0]?.vendor?.code, "HTTP 404 index_not_found_exception");
        assert.equal(error.message, (error.cause as Error).message);
        return true;
      });
    } finally {
      await connection.close();
    }
  });

  test("wrap: an application's Client runs a statement and stays open", async () => {
    const mine = new Client({ node: SERVER, maxRetries: 0, ...auth() });
    const wrapped = await vdbc.wrap(mine, "elasticsearch", { driver, toolchain: { jar: JAR as string } });
    const prepared = await wrapped.prepare(sample("elasticsearch_demo"));
    await prepared.execute("dropOld");
    await wrapped.close();
    assert.equal(await mine.indices.exists({ index: "products" }), false);
    await mine.close();
  });
});

describe("Field limits checked by the runtime", () => {
  test("every record before the first request, defaults included, and the values of an update with set; the Qdrant messages", async () => {
    const library = driver.runtime!().libraries.find((item) => item.file === "vecdslElasticsearchRuntime.ts")!;
    const rt = library.module as {
      write(client: unknown, args: Record<string, unknown>): Promise<unknown>;
      importFile(client: unknown, args: Record<string, unknown>): Promise<unknown>;
      checkLimits(client: unknown, args: Record<string, unknown>): Promise<unknown>;
    };
    const unused = new Proxy({}, { get: () => { throw new Error("a write that breaks a limit sends nothing"); } });
    const limits = { tags: { max_items: 2 }, body: { max_size: 4 } };
    const base = { index: "notes", key: "id", op: "create", counter: "insert_count", limits };
    await assert.rejects(rt.write(unused, { ...base, records: [{ id: 2, tags: ["a"] }, { id: 3, tags: ["a", "b", "c"] }] }),
      { name: "RangeError", message: "tags has 3 items; at most 2 are allowed" });
    await assert.rejects(rt.write(unused, { ...base, op: "patch", counter: "update_count", records: [{ id: 1, body: "abc\u00e9" }] }),
      { name: "RangeError", message: "body is larger than 4 bytes" });
    await assert.rejects(rt.write(unused, { ...base, op: "index", records: [{ id: 5 }], defaults: { body: "longer" } }),
      { name: "RangeError", message: "body is larger than 4 bytes" });
    const { mkdtempSync, writeFileSync } = await import("node:fs");
    const { tmpdir } = await import("node:os");
    const file = join(mkdtempSync(join(tmpdir(), "qd3-")), "notes.jsonl");
    writeFileSync(file, '{"id": 6, "tags": ["a", "b", "c"]}\n');
    await assert.rejects(rt.importFile(unused, { index: "notes", key: "id", op: "create", counter: "insert_count", limits, location: file }),
      { name: "RangeError", message: "tags has 3 items; at most 2 are allowed" });
    await assert.rejects(rt.checkLimits(unused, { limits: { body: { max_size: 4 } }, record: { body: "abcde" } }),
      { name: "RangeError", message: "body is larger than 4 bytes" });
    assert.equal(await rt.checkLimits(unused, { limits: { body: { max_size: 4 } }, record: { body: "abcd" } }), null);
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
    const library = driver.runtime!().libraries.find((item) => item.file === "vecdslElasticsearchRuntime.ts")!;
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

describe("Which hits a search returns, and in which order", () => {
  type Sent = Record<string, any>;
  const hits = [1, 2, 3].map((id) => ({ _id: String(id), _score: 1 / id, _source: { id } }));
  const library = driver.runtime!().libraries.find((item) => item.file === "vecdslElasticsearchRuntime.ts")!;
  const rt = library.module as Record<"search" | "hybrid", (client: unknown, args: Record<string, unknown>) => Promise<{ id: number }[]>>;
  function stub(sent: Sent[], second = hits, first = hits): unknown {
    const answer = (body: Sent) => ({ hits: { hits: "sort" in body ? second : first } });
    return { url: "stub", es: { transport: { request: async ({ body }: { body: Sent }) => { sent.push(body); const found = answer(body); return found; } } } };
  }

  test("the sort clauses order the hits of the page, which the score selects", async () => {
    const args = { index: "items", body: { query: {}, size: 3 }, key: "id", score: { kind: "relevance" } };
    const sent: Sent[] = [];
    const found = await rt.search(stub(sent, [hits[2]!, hits[0]!]), { ...args, sort: [{ n: { order: "asc" } }] });
    assert.deepEqual(found.map((hit) => hit.id), [3, 1, 2], "a hit that the second request does not return stays, at the end");
    assert.deepEqual(sent, [{ query: {}, size: 3 },
      { query: { ids: { values: ["1", "2", "3"] } }, sort: [{ n: { order: "asc" } }], size: 3, _source: false }]);
    const other: Sent[] = [];
    await rt.search(stub(other), { ...args, sort: [{ _score: { order: "asc" } }] });
    assert.deepEqual(other[1]!.query.bool.should.map((clause: Sent) => clause.constant_score.boost), [1, 0.5, 1 / 3]);
  });

  test("the records without a value form the group null", async () => {
    const grouped = [1, 2].map((id) => {
      const hit = { ...hits[id - 1]!, ...(id === 1 ? { fields: { g: ["x"] } } : {}) };
      return { ...hit, inner_hits: { group: { hits: { hits: [hit] } } } };
    });
    const seen = (found: unknown) => (found as { group: unknown; hits: { id: number }[] }[]).map((entry) => [entry.group, entry.hits.map((hit) => hit.id)]);
    const args = { index: "items", key: "id", score: { kind: "relevance" }, group: "g" };
    assert.deepEqual(seen(await rt.search(stub([], grouped, grouped), { ...args, body: { query: {} } })), [["x", [1]], [null, [2]]]);
    const leg = { body: {}, score: { kind: "relevance" }, weight: 1 };
    assert.deepEqual(seen(await rt.hybrid(stub([], grouped, grouped), { ...args, legs: [leg, leg], fusion: "rrf", k: 60, size: 2, offset: 0, groupSize: 1 })), [["x", [1]], [null, [2]]]);
  });

  test("the bounds of a hybrid search drop hits of the page; no later record moves up", async () => {
    const leg = { body: {}, score: { kind: "relevance" }, weight: 1 };
    const keys = async (size: number, offset: number, bounds: Record<string, number>) => (await rt.hybrid(stub([]), { index: "items", legs: [leg, leg],
      fusion: "rrf", k: 60, size, offset, key: "id", bounds })).map((hit) => hit.id);
    assert.deepEqual(await keys(2, 0, {}), [1, 2]);
    assert.deepEqual(await keys(2, 0, { max: 0.0325 }), [2]); // the fused scores are 0.0328, 0.0323 and 0.0317
    assert.deepEqual(await keys(2, 1, { max: 0.0325 }), [2, 3]);
    assert.deepEqual(await keys(1, 1, { min: 0.0325 }), []);
  });
});

describe("The keys of an auto-id collection", () => {
  type Args = Record<string, any>;
  const library = driver.runtime!().libraries.find((item) => item.file === "vecdslElasticsearchRuntime.ts")!;
  const rt = library.module as Record<"write", (client: unknown, args: Args) => Promise<Args>>;
  const own = /a record with the key id for an auto-id collection/;

  test("an insert returns them in the order of its records, and a record that brings one stops it before the first request", async () => {
    const sent: Args[] = [];
    const request = async (call: Args): Promise<Args> => {
      const lines = call.bulkBody as Args[];
      sent.push(...lines);
      const answer = { errors: false, items: lines.filter((_, index) => index % 2 === 0).map(() => ({ create: { status: 201 } })) };
      return { ...answer };
    };
    const client = { url: "stub", es: { transport: { request } } };
    const args = { index: "notes", key: "id", op: "create", counter: "insert_count", batch_size: 2, auto_id: true };
    const result = await rt.write(client, { ...args, records: [{ title: "t0" }, { title: "t1" }, { title: "t2" }] });
    const keys = result.generated_keys as string[];
    assert.equal(result.insert_count, 3);
    assert.ok(new Set(keys).size === 3 && keys.every((key) => /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(key)));
    assert.deepEqual(sent, keys.flatMap((id, index) => [{ create: { _index: "notes", _id: id } }, { id, title: `t${index}` }]));
    await assert.rejects(rt.write(client, { ...args, records: [{ title: "a" }, { id: "own" }] }), own);
    assert.equal(sent.length, 6);
  });
});
