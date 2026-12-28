// Unit tests of @vecdsl/driver-vespa: the SPI pieces on their own (descriptor, features, the URL forms,
// translate by status, the hit shapes, the shipped runtime), the driver through the core with the toolchain
// (VECDSL_CLI_JAR, else the repository's jar) against a small fake node of this file (plain HTTP on two ports of
// 127.0.0.1: the config server's health, application listing, services.xml and /ApplicationStatus, and the container's
// /status.html, as the Python driver's tests/fake_vespa.py answers them; it is not an engine and deploys nothing), and
// against a node when VECDSL_TEST_VESPA_URL names one (for example http://127.0.0.1:8090, config server on 19071 or
// VECDSL_TEST_VESPA_CONFIG_URL), the variable of the Python driver's tests.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { after, before, beforeEach, describe, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as vdbc from "@vecdsl/driver";
import { BRIDGE } from "@vecdsl/driver/internal";
import { DEFAULT_TOKEN_ENV, SDK_PACKAGE, SUPPORTED, VISIBILITY, adapt, base, driver, runtime } from "@vecdsl/driver-vespa";

const PACKAGE = resolve(fileURLToPath(new URL("../..", import.meta.url)));
const ROOT = resolve(PACKAGE, "../../..");
const candidate = process.env.VECDSL_CLI_JAR ? resolve(process.env.VECDSL_CLI_JAR) : join(ROOT, "vecdsl-cli", "target", "vecdsl-cli.jar");
const JAR = existsSync(candidate) ? candidate : null;
const NEEDS_JAR = JAR === null ? "the toolchain jar is needed: set VECDSL_CLI_JAR" : false;
const SERVER = process.env.VECDSL_TEST_VESPA_URL ?? "";
const SERVER_CONFIG = process.env.VECDSL_TEST_VESPA_CONFIG_URL ?? "";
const NEEDS_SERVER = NEEDS_JAR || (SERVER === "" ? "set VECDSL_TEST_VESPA_URL (and VECDSL_TEST_VESPA_CONFIG_URL when the config server is not on 19071)" : false);
const sample = (name: string): string =>
  readFileSync(join(ROOT, "spec", "conformance", name, "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
const INSTANCE = "/application/v2/tenant/default/application/default/environment/prod/region/default/instance/default";

/** The fake node: `application` is null (no application), "vecdsl" (a vecDSL package) or "foreign"; `health` the config
 * server's state code; every request's path and Authorization header is kept. */
const node = { application: null as string | null, health: "up", requests: [] as [string, string | undefined][] };
let config: Server;
let container: Server;
let CONFIG = "";
let QUERY = "";
function answer(response: ServerResponse, status: number, body: unknown, type = "application/json"): void {
  response.statusCode = status;
  response.setHeader("content-type", type);
  response.end(typeof body === "string" ? body : JSON.stringify(body));
}
function serve(handle: (path: string, response: ServerResponse) => void): Server {
  return createServer((request: IncomingMessage, response: ServerResponse) => {
    const path = (request.url ?? "/").split("?")[0] as string;
    node.requests.push([path, request.headers.authorization]);
    handle(path, response);
  });
}
async function listen(server: Server): Promise<string> {
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  return `http://127.0.0.1:${(server.address() as { port: number }).port}`;
}
before(async () => {
  config = serve((path, response) => {
    if (path === "/state/v1/health") return answer(response, 200, { status: { code: node.health } });
    if (path === "/application/v2/tenant/default/application/") {
      return answer(response, 200, node.application === null ? [] : [`${CONFIG}${INSTANCE}`]);
    }
    if (path === INSTANCE + "/content/services.xml" && node.application !== null) {
      const id = node.application === "vecdsl" ? "vecdsl" : "music";
      return answer(response, 200, `<services version="1.0">\n  <content id="${id}" version="1.0"/>\n</services>\n`, "application/xml");
    }
    if (path === "/ApplicationStatus") return answer(response, 200, { application: { vespa: { version: "8.781.11" } } });
    return answer(response, 404, { "error-code": "NOT_FOUND", message: `no ${path}` });
  });
  container = serve((path, response) => {
    if (path === "/status.html" && node.application !== null) return answer(response, 200, "<title>OK</title>", "text/html");
    return answer(response, 404, { message: `no ${path}` });
  });
  CONFIG = await listen(config);
  QUERY = await listen(container);
});
beforeEach(() => {
  node.application = null;
  node.health = "up";
  node.requests.length = 0;
});
after(async () => {
  await BRIDGE.shutdown();
  await new Promise<void>((done) => config.close(() => done()));
  await new Promise<void>((done) => container.close(() => done()));
});
const at = (options: Record<string, unknown> = {}) => ({ driver, options: { configUrl: CONFIG, ...options }, env: () => undefined });

describe("the SPI pieces", () => {
  test("descriptor: no vendor SDK, Node.js named with nothing pinned", () => {
    const descriptor = driver.descriptor();
    assert.equal(descriptor.vendor, "vespa");
    assert.equal(descriptor.driverVersion, "0.1.0");
    assert.equal(descriptor.conformance, "VDBC Execute");
    assert.deepEqual(descriptor.sdk, { package: "node", installed: process.versions.node, supported: SUPPORTED });
    assert.equal(SDK_PACKAGE, "node");
  });

  test("features: as the Python driver, no cancel, the timeout of the core, no windowed totals", () => {
    const features = driver.features();
    assert.equal(features.cancel, false);
    assert.equal(features.timeout, "core");
    assert.equal(features.transactions, "none");
    assert.equal(features.windowedTotals, false);
    assert.deepEqual(features.sessionSettings, []);
  });

  test("accepts and the URL forms: no path, query, fragment or user information", () => {
    assert.equal(driver.accepts("vecdsl:vespa:http://127.0.0.1:8090"), true);
    assert.equal(driver.accepts("vecdsl:vespa:https://vespa.example.org"), true);
    assert.equal(driver.accepts("vecdsl:vespa:http://"), false);
    assert.equal(driver.accepts("vecdsl:vespa:127.0.0.1:8090"), false);
    assert.deepEqual(base("http://127.0.0.1:8090", "URL"), ["http", "127.0.0.1", 8090]);
    assert.deepEqual(base("http://vespa", "URL"), ["http", "vespa", 8080]);
    assert.deepEqual(base("https://vespa/", "URL"), ["https", "vespa", 443]);
    assert.deepEqual(base("http://[::1]:8090", "URL"), ["http", "::1", 8090]);
    for (const [text, phrase] of [["http://u:p@vespa:8090", /user information/], ["http://vespa:8090/search/", /no path, query or fragment/],
      ["http://vespa:8090?x=1", /no path, query or fragment/], ["ftp://vespa", /not a Vespa URL/], ["nonsense", /not a Vespa URL/]] as const) {
      assert.throws(() => base(text, "URL"), (error: vdbc.VdbcError) => error.code === "VN000" && phrase.test(error.message), text);
    }
  });

  test("translate: the runtime's VespaError by status, transport errors, ConflictError, the runtime's waits", () => {
    const rt = runtime();
    const expected: [number, string, boolean][] = [[404, "VE003", false], [409, "VE002", false], [412, "VE002", false],
      [429, "VE001", true], [503, "VE001", true], [507, "VE001", true], [408, "VT000", true], [401, "VN000", true],
      [403, "VN000", true], [400, "VE000", false], [500, "VE000", false]];
    for (const [status, code, transient] of expected) {
      const error = new rt.VespaError(`querying failed with HTTP ${status}: something`, status);
      const failure = driver.translate(error);
      assert.deepEqual([failure.code, failure.transient, failure.vendorCode], [code, transient, `HTTP ${status}`], String(status));
      assert.equal(failure.vendorMessage, error.message);
    }
    const cases: [unknown, string, string][] = [
      [new rt.VespaError("querying failed with HTTP 400: Could not find document type 'items'", 400), "VE003", "HTTP 400"],
      [new rt.VespaError("GET http://127.0.0.1:9/state/v1/health failed: TypeError: fetch failed"), "VN000", "VespaError"],
      [new rt.VespaError("POST http://x/search/ failed: TimeoutError: The operation was aborted due to timeout"), "VT000", "VespaError"],
      [new rt.ConflictError("collection items already exists"), "VE002", "ConflictError"],
      [new Error("the application did not converge on session 3 within 600 s (serviceconverge: {})"), "VT000", VISIBILITY],
      [new Error("the application did not serve items within 300 s (last answer: null)"), "VT000", VISIBILITY],
      [new Error("reindexing items did not finish within 300 s (state running)"), "VT000", VISIBILITY],
      [new rt.VespaError("collection items does not exist"), "VE003", "VespaError"],
      [new TypeError("query parameter q must be a string, not 1"), "VE000", "TypeError"],
      [new Error("other"), "VE000", "Error"],
    ];
    for (const [error, code, vendorCode] of cases) {
      const failure = driver.translate(error);
      assert.deepEqual([failure.code, failure.vendorCode], [code, vendorCode], String(error));
    }
  });

  test("adapt: id, score, highlight and explanation out of each record; the key field when it repeats the id", () => {
    const collections = { books: { name: "books", keyField: "isbn", keyType: "string", vectorFields: { embedding: { metric: "cosine" } } } };
    const plan = (ir: vdbc.JsonValue, kind: vdbc.ResultKind) => ({
      index: 0, label: "s", construct: "VectorSearch", kind, ir, collections, parameters: [], provenance: [],
      compiled: async () => null,
    });
    const scored = { $type: "VectorSearch", collection: "books", $norm: { score: {} } };
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ id: "a", score: 0.5, title: "t" }]), [{ key: "a", score: 0.5, fields: { title: "t" } }]);
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ id: "a", score: 0.5, isbn: "a", title: "t" }]),
      [{ key: "a", score: 0.5, fields: { title: "t" } }]);
    assert.deepEqual(adapt(plan({ ...scored, highlighted: ["title"], explain: true }, "ROWS"),
      [{ id: "a", score: 1, title: "t", highlight: { title: ["<hi>t</hi>"] }, explanation: { value: 1 } }]),
    [{ key: "a", score: 1, fields: { title: "t" }, highlight: { title: ["<hi>t</hi>"] }, explanation: { value: 1 } }]);
    assert.deepEqual(adapt(plan({ ...scored, withVectors: true }, "ROWS"), [{ id: "a", score: 1, embedding: [1, 0] }]),
      [{ key: "a", score: 1, fields: {}, vectors: { embedding: [1, 0] } }]);
    assert.deepEqual(adapt(plan({ $type: "Get", collection: "books" }, "ROWS"), [{ isbn: "b", title: "u" }]),
      [{ key: "b", score: null, fields: { title: "u" } }]);
    assert.deepEqual(adapt(plan(scored, "ROWS"), [{ group: "g", hits: [{ id: "d", score: 1 }] }]),
      [{ group: "g", hits: [{ key: "d", score: 1, fields: {} }] }]);
  });

  test("runtime: the shipped runtime library is the generated one, and the generated package.json pins nothing", async () => {
    const sync = await import(pathToFileURL(join(PACKAGE, "..", "tools", "sync_runtime.mjs")).href) as {
      rendered(vendor: string, name: string): string;
    };
    const support = driver.runtime!();
    assert.equal(support.libraries.length, 2);
    assert.equal(support.libraries[0]!.file, "vecdslVespaRuntime.ts");
    assert.equal(support.libraries[0]!.source, sync.rendered("vespa", "vecdslVespaRuntime.ts"));
    assert.equal(typeof (support.libraries[0]!.module as { deploy?: unknown }).deploy, "function");
    // The shared result-shape module the runtime imports ships beside it
    assert.equal(support.libraries[1]!.file, "vecdslShapes.ts");
    assert.equal(support.libraries[1]!.source, sync.rendered("vespa", "vecdslShapes.ts"));
    assert.equal(typeof (support.libraries[1]!.module as { shape?: unknown }).shape, "function");
    // org.ftn.vecDSL.tests/generated is not in git (GitHub CI has none), so the generated
    // package.json is written here by the toolchain jar, as sync_runtime.mjs --jar writes the runtime
    if (JAR === null) return;
    const out = mkdtempSync(join(tmpdir(), "vdbc-ts-vespa-"));
    try {
      const run = spawnSync("java", ["-jar", JAR, "gen", join(ROOT, "spec", "conformance", "vespa_demo", "program.vecDSL"), "--target", "vespa",
        "--lang", "typescript", "-o", out], { encoding: "utf8" });
      assert.equal(run.status, 0, `vecdsl gen: ${run.stderr}`);
      const generated = JSON.parse(readFileSync(join(out, "vespa", "typescript", "package.json"), "utf8")) as
        { dependencies?: Record<string, string> };
      assert.deepEqual(generated.dependencies ?? {}, {});
    } finally {
      rmSync(out, { recursive: true, force: true });
    }
  });
});

describe("the driver through the core, against the fake node", { skip: NEEDS_JAR }, () => {
  test("connect: an empty node; the token from the resolver; unknown options VN000; a token option VN002 (the core)", async () => {
    await assert.rejects(vdbc.connect(`vecdsl:vespa:${QUERY}`, at({ unknown: 1 })), { code: "VN000" });
    await assert.rejects(vdbc.connect(`vecdsl:vespa:${QUERY}`, at({ token: "x" })), { code: "VN002" });
    await assert.rejects(vdbc.connect(`vecdsl:vespa:${QUERY}`, at({ allowReplace: "maybe" })), { code: "VN000" });
    const variables: Record<string, string> = { T: "secret-1" };
    const connection = await vdbc.connect(`vecdsl:vespa:${QUERY}`, { driver, options: { configUrl: CONFIG, tokenEnv: "T" }, env: (n) => variables[n] });
    assert.equal(await connection.isValid(), true);
    assert.equal(await driver.serverVersion((connection as unknown as { session: vdbc.Session }).session), "8.781.11");
    assert.ok(node.requests.some(([path, auth]) => path === "/state/v1/health" && auth === "Bearer secret-1"));
    assert.equal(node.requests.some(([path]) => path === "/status.html"), false, "no query endpoint before an application");
    await connection.close();
    assert.equal(await connection.isValid(), false, "an owned client that was closed is not valid");
    assert.equal(DEFAULT_TOKEN_ENV, "VECDSL_VESPA_TOKEN");
  });

  test("a config server that is not up, or none, is VN000 at connect", async () => {
    node.health = "initializing";
    await assert.rejects(vdbc.connect(`vecdsl:vespa:${QUERY}`, at()), (error: vdbc.VdbcError) =>
      error.code === "VN000" && /is not up: HTTP 200/.test(error.message));
    // a host name that never resolves (RFC 6761, ".invalid"): the result does not depend on a free or busy port of this machine
    await assert.rejects(vdbc.connect("vecdsl:vespa:http://vespa.invalid:9", { driver, options: { configUrl: "http://vespa.invalid:9" }, env: () => undefined }),
      (error: vdbc.VdbcError) => error.code === "VN000" && /fetch failed/.test(error.message));
    // without configUrl the config server is the URL's host on port 19071, whatever listens on 19071 of this machine
    await assert.rejects(vdbc.connect("vecdsl:vespa:http://vespa.invalid:8090", { driver, options: {}, env: () => undefined }),
      (error: vdbc.VdbcError) => error.code === "VN000" && error.message.includes("config server at http://vespa.invalid:19071 is not up"));
  });

  test("a foreign application is refused unless replacing is allowed; a vecDSL one needs the query endpoint", async () => {
    node.application = "foreign";
    await assert.rejects(vdbc.connect(`vecdsl:vespa:${QUERY}`, at()), (error: vdbc.VdbcError) =>
      error.code === "VN000" && /not a vecDSL package/.test(error.message));
    const replacing = await vdbc.connect(`vecdsl:vespa:${QUERY}`, at({ allowReplace: true }));
    await replacing.close();
    node.application = "vecdsl";
    const ours = await vdbc.connect(`vecdsl:vespa:${QUERY}`, at());
    assert.equal(await ours.isValid(), true);
    assert.ok(node.requests.some(([path]) => path === "/status.html"));
    await ours.close();
    await assert.rejects(vdbc.connect("vecdsl:vespa:http://vespa.invalid:9", at()), (error: vdbc.VdbcError) =>
      error.code === "VN000" && /query endpoint http:\/\/vespa\.invalid:9 does not answer/.test(error.message));
  });

  test("wrap: the runtime's Client as it is, a client of another copy of the runtime adopted, anything else VN004", async () => {
    await assert.rejects(vdbc.wrap({}, "vespa", { driver }), { code: "VN004" });
    await assert.rejects(vdbc.wrap(fetch, "vespa", { driver }), { code: "VN004" });
    const rt = runtime();
    const mine = new rt.Client(QUERY, CONFIG, undefined, 30);
    const wrapped = await vdbc.wrap(mine, "vespa", { driver });
    assert.equal(wrapped.unwrap(), mine);
    assert.equal((wrapped as unknown as { session: vdbc.Session }).session.runtimeClient, mine);
    assert.equal(await wrapped.isValid(), true);
    await wrapped.close();
    assert.equal((await mine.request("GET", CONFIG, "/state/v1/health"))[0], 200, "the application's client still answers");
    assert.equal((mine as unknown as Record<symbol, unknown>)[Symbol.for("vecdsl.driver.closed")], undefined,
      "a wrapped client gets no closed mark");
    // a generated project's own copy of the runtime: the same shape, another class
    const other = { url: QUERY, configUrl: CONFIG, token: "t", timeout: 5, request: mine.request, close: async () => undefined };
    const adopted = await vdbc.wrap(other, "vespa", { driver });
    const runtimeClient = (adopted as unknown as { session: vdbc.Session }).session.runtimeClient as { url: string; token: string; timeout: number };
    assert.ok(runtimeClient instanceof rt.Client);
    assert.deepEqual([runtimeClient.url, runtimeClient.token, runtimeClient.timeout], [QUERY, "t", 5]);
    assert.equal(adopted.unwrap(), other);
    await adopted.close();
  });
});

describe("the driver against a node", { skip: NEEDS_SERVER }, () => {
  test("execute: vespa_demo end to end, each statement in its result kind", async () => {
    const options = SERVER_CONFIG ? { configUrl: SERVER_CONFIG } : {};
    const connection = await vdbc.connect(`vecdsl:vespa:${SERVER}`, { driver, options, toolchain: { jar: JAR as string } });
    const text = sample("vespa_demo");
    try {
      const executed = await (await connection.prepare(text)).execute();
      const kinds = (await executed.results()).map((r) => r.kind);
      assert.ok(kinds.includes("ROWS"), JSON.stringify(kinds));
      assert.match(String(await driver.serverVersion((connection as unknown as { session: vdbc.Session }).session)), /^8\.\d+\.\d+/);
      assert.equal(await connection.isValid(), true);
    } finally {
      await (await connection.prepare(text)).execute("dropOld").catch(() => undefined);
      // the drop parks the application (D39); a deploy without files and without a drop removes it
      const client = (connection as unknown as { session: vdbc.Session }).session.runtimeClient;
      await (runtime() as unknown as { deploy(c: unknown, a: unknown): Promise<void> }).deploy(client, { files: {} }).catch(() => undefined);
      await connection.close();
    }
  });

  test("errors: a query of a missing document type keeps the HTTP status in the vendor code", async () => {
    const options = SERVER_CONFIG ? { configUrl: SERVER_CONFIG } : {};
    const connection = await vdbc.connect(`vecdsl:vespa:${SERVER}`, { driver, options, toolchain: { jar: JAR as string } });
    const rt = runtime();
    try {
      const session = (connection as unknown as { session: vdbc.Session }).session;
      const client = session.runtimeClient as { url: string; request(m: string, b: string, p: string): Promise<[number, unknown]> };
      const [status] = await client.request("GET", client.url, "/document/v1/vecdsl/vecdslDriverTestMissing/docid/1");
      assert.ok(status === 400 || status === 404 || status === 503, String(status));
      const error = new rt.VespaError(`reading failed with HTTP ${status}: x`, status);
      assert.equal(driver.translate(error).vendorCode, `HTTP ${status}`);
    } finally {
      await connection.close();
    }
  });
});

describe("vectors that are not dense (MAPPING.md note 51)", () => {
  type Kinds = {
    encoded(name: string, value: unknown, form: [string, number]): unknown; decoded(value: unknown, form: [string, number]): unknown;
    search(client: unknown, args: unknown): Promise<unknown>; termPatterns(text: string, mode: string): string[];
  };
  const rt = runtime() as unknown as Kinds;
  const bits = [1, 0, 1, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 1];

  test("each kind is stored as a tensor and read back; a value that does not fit its kind is refused", () => {
    const kinds: Array<[[string, number], unknown, unknown, unknown]> = [
      [["sparse", 0], { indices: [7, 0], values: [0.5, 1] }, { 0: 1, 7: 0.5 }, { indices: [0, 7], values: [1, 0.5] }],
      [["sparse", 0], { 7: 0.5, 0: 1 }, { 0: 1, 7: 0.5 }, { indices: [0, 7], values: [1, 0.5] }],
      [["multi", 2], [[1, 0], [0, 2]], { 0: [1, 0], 1: [0, 2] }, [[1, 0], [0, 2]]],
      [["multi", 2], new Float32Array([1, 0]), { 0: [1, 0] }, [[1, 0]]],
      [["binary", 16], bits, [-78, 1], bits],
    ];
    for (const [form, value, tensor, read] of kinds) {
      assert.deepEqual(rt.encoded("f", value, form), tensor);
      assert.deepEqual(rt.decoded(tensor, form), read);
    }
    assert.throws(() => rt.encoded("f", { indices: [8], values: [1] }, ["sparse", 8]), /has no dimension 8/);
    assert.throws(() => rt.encoded("f", { indices: [1, 1], values: [1, 2] }, ["sparse", 0]), /dimension 1 twice/);
    assert.throws(() => rt.encoded("f", [[1, 2, 3]], ["multi", 2]), /has 3 dimensions, the schema expects 2/);
    assert.throws(() => rt.encoded("f", [1, 0, 2, 0, 0, 0, 0, 0], ["binary", 8]), /the values 0 and 1/);
  });

  test("a term-level query binds one expression per word, and every hit scores 1", async () => {
    const found = (text: string, mode: string, value: string) => rt.termPatterns(text, mode).map((expression) =>
      new RegExp(expression.slice(4).replace(/\\p([LMN])/g, "\\p{$1}"), "iu").test(value));
    assert.deepEqual(found("vect sto", "prefix", "Storing vectors."), [true, true]);
    assert.deepEqual(found("vector", "term", "vectors"), [false]);
    assert.deepEqual(found("vector", "term", "database-VECTOR"), [true]);
    assert.deepEqual(found("searching vec", "phrase_prefix", "Storing; searching, vectors"), [true]);
    assert.deepEqual(found("dat*s?", "wildcard", "the database"), [true]);
    assert.deepEqual(found("éc", "prefix", "Éclair"), [true]);
    assert.throws(() => rt.termPatterns("a b*", "wildcard"), /one word/);
    assert.throws(() => rt.termPatterns("...", "prefix"), /at least one word/);
    const sent: Array<Record<string, unknown>> = [];
    const client = {
      url: "", stopped: () => false,
      request: (_method: string, _base: string, _path: string, _query: unknown, body: string) => {
        sent.push(JSON.parse(body) as Record<string, unknown>);
        return Promise.resolve([200, { root: { fields: { totalCount: 1 }, children: [{ id: "id:1", relevance: 0, fields: { id: 1 } }] } }]);
      },
    };
    const body = { yql: "select * from t where {vecdsl_terms q vecdsl_exact_body}" };
    const terms = { q: { text: "a\" b", mode: "prefix", any: true } };
    const result = await rt.search(client, { body, key: "id", output: [], terms, constant: true, total: { body, terms } });
    assert.deepEqual(result, { hits: [{ id: 1, score: 1 }], total: 1 });
    assert.deepEqual(sent.map((request) => request["yql"]),
      Array(2).fill("select * from t where (vecdsl_exact_body matches @vecdsl_q_0 or vecdsl_exact_body matches @vecdsl_q_1)"));
    assert.ok(String(sent[0]["vecdsl_q_1"]).endsWith(")b"));
  });

  test("a sparse search and its count name the dimensions of the query; the hit has the similarity of the profile", async () => {
    const sent: Array<Record<string, unknown>> = [];
    const client = {
      url: "", stopped: () => false,
      request: (_method: string, _base: string, _path: string, _query: unknown, body: string) => {
        sent.push(JSON.parse(body) as Record<string, unknown>);
        const fields = { id: 1, words: { 0: 1, 7: 0.5 }, matchfeatures: { vecdsl_similarity: 1.25 } };
        return Promise.resolve([200, { root: { fields: { totalCount: 4 }, children: [{ id: "id:1", relevance: 1.25, fields }] } }]);
      },
    };
    const yql = "select * from t where vecdsl_dims_words in ({vecdsl_shared})";
    const result = await rt.search(client, {
      body: { yql, input: { "query(vecdsl_q)": { indices: [7, 0], values: [0.5, 1] } } }, key: "id", output: [], vectors: ["words"], metric: "dot",
      feature: "vecdsl_similarity", form: ["sparse", 0], forms: { words: ["sparse", 0] }, total: { body: { yql } },
    });
    assert.deepEqual(result, { hits: [{ id: 1, score: 1.25, words: { indices: [0, 7], values: [1, 0.5] } }], total: 4 });
    assert.deepEqual(sent.map((body) => body["yql"]), Array(2).fill("select * from t where vecdsl_dims_words in (0L, 7L)"));
  });
});

describe("The keys of an auto-id collection", () => {
  type Args = Record<string, any>;
  const library = driver.runtime!().libraries.find((item) => item.file === "vecdslVespaRuntime.ts")!;
  const rt = library.module as Record<"writeKeyed", (client: unknown, args: Args) => Promise<Args>>;
  const own = /a record with the key id for an auto-id collection/;

  test("an insert returns them in the order of its records, and a record that brings one stops it before the first request", async () => {
    const sent: [string, Args][] = [];
    const client = {
      url: "stub", stopped: () => false, feeding: (work: () => unknown) => work(),
      request: async (method: string, _base: string, path: string, _query: unknown, body: string): Promise<[number, unknown]> => {
        if (method === "POST") {
          sent.push([path, JSON.parse(String(body)) as Args]);
        }
        return method === "POST" ? [200, {}] : [404, {}];
      },
    };
    const args = { document_type: "notes", key: "id", policy: "error", counter: "insert_count" };
    const result = await rt.writeKeyed(client, { ...args, records: [{ title: "t0" }, { title: "t1" }, { title: "t2" }] });
    const keys = result.generated_keys as string[];
    assert.equal(result.insert_count, 3);
    assert.ok(new Set(keys).size === 3 && keys.every((key) => /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(key)));
    assert.deepEqual(sent.map(([path, body]) => [path.split("/").at(-1), body.fields.title]), keys.map((key, index) => [key, `t${index}`]));
    await assert.rejects(rt.writeKeyed(client, { ...args, records: [{ title: "a" }, { id: "own" }] }), own);
    assert.equal(sent.length, 3);
  });
});
