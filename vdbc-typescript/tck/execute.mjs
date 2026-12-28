// The Execute half of the TypeScript host adapter of the VDBC TCK: the counterpart of the Execute part of
// vdbc-tck/tools/python_adapter.py (RESULT_CHECKS, EXECUTE_SELF and their handlers), for the vendors that have a
// TypeScript driver (vdbc-typescript/drivers/<vendor>, registered by adapter.mjs). The branches are the Python
// adapter's for the same vendors; where TypeScript differs (no entry points, native async, the npm SDK, the class
// names of vdbc.d.ts) the reason says so.
//
// The programs and constants of tcklib/execute.py (PROGRAMS, TRICKY, LITERAL and the target tuples) are read from that
// file, so the runner's module stays the one source; nothing else of the runner is read.
//
// Server targets (Qdrant and PostgreSQL with pgvector): a case against a shared server uses the run's URL
// itself, and the adapter takes the server's inventory before the case and drops what the case created after it with
// vdbc-tck/tcklib/servers.py, run unchanged by the helper ./server_reset.py (the Python adapter's own reset).
import { spawn, spawnSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import { pathToFileURL } from "node:url";
// The Chroma and Weaviate branches live in a file of their own; one hook line per place below
import * as chromaWeaviate from "./execute_chroma_weaviate.mjs";
// The MongoDB and Vespa branches live in a file of their own, one hook line per place below
import * as mongodbVespa from "./execute_mongodb_vespa.mjs";
// The OpenSearch and Redis branches (TS_DRIVER_OPENSEARCH, TS_DRIVER_REDIS) live in a file of their own
import * as opensearchRedis from "./execute_opensearch_redis.mjs";
// The Oracle and Pinecone branches (TS_DRIVER_ORACLEDB, TS_DRIVER_PINECONE) live in a file of their own
import * as oracledbPinecone from "./execute_oracledb_pinecone.mjs";
import * as deadlines from "./execute_deadlines.mjs"; // T-EXEC-8, T-CONN-6

export const RESULT_CHECKS = ["T-RS-1", "T-EXEC-1"];
export const EXECUTE_SELF = ["T-LVL-1", "T-VER-2", "T-VER-3", "T-REG-2", "T-REG-3", "T-CONN-1", "T-CONN-2", "T-CONN-3",
  "T-CONN-4", "T-CONN-5", "T-BIND-6", "T-EXEC-2", "T-EXEC-3", "T-EXEC-4", "T-EXEC-5", "T-EXEC-6", "T-RS-3", "T-RS-4",
  "T-RS-5", "T-CAP-4", "T-ERR-1", "T-SEC-2", "T-SEC-3", "T-SPI-1", "T-SPI-2", "T-SPI-3"];
EXECUTE_SELF.push(...deadlines.CHECKS);
// T-EXEC-7 (the steps of tck_visibility, answered by perform) and T-INS-5 (checkIns5), as in the Python adapter
EXECUTE_SELF.push("T-EXEC-7", "T-INS-5");
// T-SEM-1, the steps of tck_null_rule, judged by tcklib
EXECUTE_SELF.push("T-SEM-1");
export const REFUSALS = ["VC001", "VC002", "VC003", "VC006"];
/** The vendors with a TypeScript driver, and the folder of each. */
export const DRIVER_VENDORS = ["duckdb", "lancedb", "qdrant", "pgvector"];
DRIVER_VENDORS.push(...chromaWeaviate.VENDORS.filter((v) => !DRIVER_VENDORS.includes(v)));
// DRIVER_VENDORS gets the Milvus and Elasticsearch drivers (TS_DRIVER_MILVUS, TS_DRIVER_ELASTICSEARCH;
// servers of Tier 2, reset between cases like Qdrant and pgvector)
DRIVER_VENDORS.push("milvus", "elasticsearch");
DRIVER_VENDORS.push(...mongodbVespa.VENDORS.filter((v) => !DRIVER_VENDORS.includes(v)));
DRIVER_VENDORS.push(...opensearchRedis.VENDORS.filter((v) => !DRIVER_VENDORS.includes(v))); // Server targets as well
DRIVER_VENDORS.push(...oracledbPinecone.VENDORS.filter((v) => !DRIVER_VENDORS.includes(v))); // Server targets as well

let ctx = null;
/** adapter.mjs hands over what both halves share: vdbc, ROOT, log, RAISED, perform, withTargets, collector. */
export function install(context) {
  ctx = context;
}

// ---------------------------------------------------------------- tcklib/execute.py, read

let TCK = null;
function tck() {
  if (TCK !== null) return TCK;
  const text = readFileSync(join(ctx.ROOT, "vdbc-tck", "tcklib", "execute.py"), "utf8").replace(/\r\n/g, "\n");
  const programs = {};
  for (const m of text.matchAll(/^ {4}"(tck_[a-z_]+)": r"""([\s\S]*?)""",?$/gm)) programs[m[1]] = m[2];
  const string = (name) => {
    const m = new RegExp(`^${name} = (['"])((?:\\\\.|(?!\\1)[^\\\\])*)\\1`, "m").exec(text);
    if (!m) throw new Error(`tcklib/execute.py has no ${name}`);
    return m[2].replace(/\\(.)/g, "$1");
  };
  const tuple = (name) => {
    const m = new RegExp(`^${name} = \\(([^)]*)\\)`, "m").exec(text);
    return m ? [...m[1].matchAll(/"([^"]+)"/g)].map((x) => x[1]) : [];
  };
  TCK = {
    programs, TRICKY: string("TRICKY"), LITERAL: string("LITERAL"),
    NO_DATABASES: tuple("NO_DATABASES"), NO_DATABASES_NOR_ALIASES: tuple("NO_DATABASES_NOR_ALIASES"),
    FULL_TEXT_BY_MATCH_ONLY: tuple("FULL_TEXT_BY_MATCH_ONLY"), DOCUMENT_TARGETS: tuple("DOCUMENT_TARGETS"),
    READ_OF_MISSING_IS_EMPTY: tuple("READ_OF_MISSING_IS_EMPTY"),
    READ_WITHOUT_APPLICATION_IS_UNREACHABLE: tuple("READ_WITHOUT_APPLICATION_IS_UNREACHABLE"),
  };
  return TCK;
}

function program(name) {
  const text = tck().programs[name];
  if (text === undefined) throw new Error(`tcklib/execute.py has no program ${name}`);
  return text;
}

function readonlyProgram(target) {
  const t = tck();
  if (t.NO_DATABASES_NOR_ALIASES.includes(target)) return "tck_readonly_collections";
  return t.NO_DATABASES.includes(target) ? "tck_readonly_aliases" : "tck_readonly";
}

function execProgram(target) {
  const t = tck();
  return t.DOCUMENT_TARGETS.includes(target) || t.FULL_TEXT_BY_MATCH_ONLY.includes(target) ? "tck_exec_plain" : "tck_exec";
}

function orderProgram(target) {
  const t = tck();
  if (t.READ_OF_MISSING_IS_EMPTY.includes(target)) return program("tck_order_alter");
  return program(t.READ_WITHOUT_APPLICATION_IS_UNREACHABLE.includes(target) ? "tck_order_describe" : "tck_order");
}

// ---------------------------------------------------------------- server targets

/** The Python that runs ./server_reset.py: host option python=<interpreter>, else VECDSL_TCK_PYTHON, else the
 * repository's .venv-vdbc (the Python adapter's venv, which has qdrant-client and psycopg), else python. */
function resetPython(hostOption) {
  if (hostOption) return hostOption;
  if (process.env.VECDSL_TCK_PYTHON) return process.env.VECDSL_TCK_PYTHON;
  for (const candidate of [join(ctx.ROOT, ".venv-vdbc", "Scripts", "python.exe"), join(ctx.ROOT, ".venv-vdbc", "bin", "python")]) {
    if (existsSync(candidate)) return candidate;
  }
  return process.platform === "win32" ? "python" : "python3";
}

class ResetHelper {
  constructor(python) {
    this.python = python;
    this.child = null;
    this.lines = [];
    this.waiting = [];
    this.buffer = "";
    this.servers = new Map();
  }

  start() {
    if (this.child !== null) return;
    const env = { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8" };
    this.child = spawn(this.python, [join(ctx.ROOT, "vdbc-typescript", "tck", "server_reset.py")],
      { cwd: ctx.ROOT, env, stdio: ["pipe", "pipe", "pipe"], windowsHide: true });
    this.child.stdout.setEncoding("utf8");
    this.child.stdout.on("data", (chunk) => {
      this.buffer += chunk;
      let at;
      while ((at = this.buffer.indexOf("\n")) >= 0) {
        const line = this.buffer.slice(0, at);
        this.buffer = this.buffer.slice(at + 1);
        const next = this.waiting.shift();
        if (next) next.resolve(line);
      }
    });
    this.child.stderr.setEncoding("utf8");
    this.child.stderr.on("data", (chunk) => ctx.log(`server_reset.py: ${String(chunk).trimEnd()}`));
    const failed = (why) => {
      this.child = null;
      for (const pending of this.waiting.splice(0)) pending.reject(new Error(why));
    };
    this.child.on("error", (error) => failed(`server_reset.py could not start with ${this.python}: ${error.message}`));
    this.child.on("exit", (code) => failed(`server_reset.py ended with exit code ${code} (${this.python})`));
    this.child.unref();
    this.child.stdout.unref?.();
    this.child.stderr.unref?.();
    this.child.stdin.unref?.();
  }

  async request(message) {
    this.start();
    const line = await new Promise((resolve, reject) => {
      this.waiting.push({ resolve, reject });
      this.child.stdin.write(JSON.stringify(message) + "\n");
    });
    const reply = JSON.parse(line);
    if (!reply.ok) throw new Error(reply.error);
    return reply;
  }

  async isServer(url) {
    if (!this.servers.has(url)) this.servers.set(url, (await this.request({ op: "is_server", url })).server === true);
    return this.servers.get(url);
  }

  stop() {
    if (this.child !== null) this.child.stdin.end();
  }
}

let RESET = null;
/** The run's Python for the reset helper (adapter.mjs passes the host option at hello). */
export function configureServers(hostOptions) {
  RESET = new ResetHelper(resetPython(hostOptions.python));
}

/** True when the URL names a shared server (tcklib/servers.py `is_server`, through the helper; asked once per URL). */
function isServer(url) {
  return RESET !== null && RESET.servers.get(url) === true;
}

/** One case against a URL: when it names a server, the inventory before and the reset after (the Python adapter's
 * answer_case); a failing inventory or reset fails the case, never the run. Returns [reply, dropped]. */
export async function withServerReset(url, body) {
  if (RESET === null || url === "core" || !DRIVER_VENDORS.includes(vendorOf(url)) || !(await RESET.isServer(url).catch(() => false))) {
    return [await body(), []];
  }
  const before = (await RESET.request({ op: "inventory", url })).inventory;
  let reply;
  let dropped = [];
  try {
    reply = await body();
  } finally {
    dropped = (await RESET.request({ op: "reset", url, before })).dropped;
  }
  return [reply, dropped];
}

export function stopServers() {
  RESET?.stop();
}

// ---------------------------------------------------------------- helpers

export function vendorOf(url) {
  const match = /^vecdsl:([a-z][a-z0-9_-]*):/.exec(url);
  return match ? match[1] : "";
}

function sampleText(name, target) {
  const text = readFileSync(join(ctx.ROOT, "spec", "conformance", name, "program.vecDSL"), "utf8").replace(/\r\n/g, "\n");
  return ctx.withTargets(text, target === "duckdb" ? null : target);
}

/** A demo sample with no refused statement on the target: the target's own demo for DuckDB, vespa_demo for LanceDB
 * (lancedb_demo is refused there), as the Python adapter. */
function runnableSample(target) {
  return target === "lancedb" ? "vespa_demo" : `${target}_demo`;
}

function installedDriver(target) {
  return ctx.vdbc.driver(target);
}

/** The require of a driver's folder: the vendor SDK as the driver resolves it (one module instance with the driver's). */
function sdkRequire(target) {
  return createRequire(join(ctx.ROOT, "vdbc-typescript", "drivers", target, "package.json"));
}

function className(error) {
  return error?.constructor?.name ?? typeof error;
}

function record(error) {
  ctx.RAISED.push([error.code, className(error), error.transient, error.category]);
}

async function expectError(code, action) {
  try {
    await action();
  } catch (error) {
    if (!(error instanceof ctx.vdbc.VdbcError)) throw error;
    record(error);
    return [error.code === code, `${error.code}`];
  }
  return [false, "nothing raised"];
}

function removeFolder(folder) {
  // Windows: an embedded engine may still hold a file of the folder for a moment (LanceDB, DuckDB); Node retries
  // EBUSY and EPERM, and a folder that still cannot be removed is left in the temporary folder and logged
  try {
    rmSync(folder, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 });
  } catch (error) {
    ctx.log(`the folder ${folder} could not be removed: ${error}`);
  }
}

/** A fresh instance of the kind the case's URL names: `:memory:` stays; a file or folder moves to a fresh temporary
 * folder under the same base name; `{tmp}` is that folder. The folder is removed and the working folder restored by
 * close(). */
class Fresh {
  constructor(url) {
    this.url = url;
    this.folder = mkdtempSync(join(tmpdir(), "vdbc-tck-exec-"));
    this.cwd = process.cwd();
    this.connections = [];
  }

  instance(name = "db") {
    const vendor = vendorOf(this.url);
    let part = this.url.split(":").slice(2).join(":");
    const base = this.folder.replaceAll("\\", "/");
    // a fresh in-memory instance per connection, or the run's server (reset after the case)
    if (part === ":memory:" || isServer(this.url)) return this.url;
    const mode = /^([a-z]+:)(?!\/\/)/.exec(part);
    const prefix = mode && !/^[A-Za-z]:[/\\]/.test(part) ? mode[1] : "";
    part = part.slice(prefix.length);
    if (part.includes("{tmp}")) {
      mkdirSync(join(this.folder, name), { recursive: true });
      return `vecdsl:${vendor}:${prefix}` + part.replaceAll("{tmp}", `${base}/${name}`);
    }
    const leaf = basename(part) || "db";
    return `vecdsl:${vendor}:${prefix}${base}/${name}-${leaf}`;
  }

  async connect(name = "db", options = {}) {
    options = chromaWeaviate.connectOptions(this.url, options); // grpcPort as the Python adapter's Fresh
    const connection = await ctx.vdbc.connect(this.instance(name), options);
    this.connections.push(connection);
    return connection;
  }

  /** Files written into a fixture folder, its sub-folder `typescript` the working directory. */
  chdir(files) {
    const fixture = join(this.folder, "fixture");
    mkdirSync(join(fixture, "typescript"), { recursive: true });
    for (const [name, content] of Object.entries(files)) writeFileSync(join(fixture, name), content, "utf8");
    process.chdir(join(fixture, "typescript"));
  }

  async close() {
    for (const connection of this.connections) {
      try {
        await connection.close();
      } catch { /* closed */ }
    }
    process.chdir(this.cwd);
    removeFolder(this.folder);
  }
}

async function withFresh(url, body) {
  const fresh = new Fresh(url);
  try {
    return await body(fresh);
  } finally {
    await fresh.close();
  }
}

/** A proxy of the installed driver's implementation that records every plan handed to `execute`. */
async function counting(target, body) {
  const impl = installedDriver(target).impl;
  const plans = [];
  const original = impl.execute;
  impl.execute = function execute(session, plan, bindings, context) {
    plans.push(plan);
    return original.call(impl, session, plan, bindings, context);
  };
  try {
    await body(plans);
  } finally {
    impl.execute = original;
  }
  return plans;
}

async function runSteps(connection, text, binds = {}, statement = undefined, options = {}) {
  const prepared = await connection.prepare(text, options);
  for (const [name, value] of Object.entries(binds)) prepared.bind(name, value);
  const executed = statement === undefined ? await prepared.execute() : await prepared.execute(statement);
  return [prepared, executed];
}

/** An application's own client of the target (for wrap), a probe that uses it, and how the application closes it. The
 * DuckDB client gets the extension directory of VECDSL_DUCKDB_EXTENSIONS, as an application without network access
 * sets it. */
async function vendorClient(target, fresh) {
  const require = sdkRequire(target);
  if (target === "duckdb") {
    const api = require("@duckdb/node-api");
    const instance = await api.DuckDBInstance.create(":memory:");
    const client = await instance.connect();
    const extensions = process.env.VECDSL_DUCKDB_EXTENSIONS;
    if (extensions) await client.run(`SET extension_directory = '${extensions.replaceAll("'", "''")}'`);
    return {
      client,
      probe: async (c) => Number((await c.runAndReadAll("SELECT 42")).getRows()[0][0]) === 42,
      close: async (c) => c.closeSync(),
      release: () => { try { client.closeSync(); } catch { /* closed */ } try { instance.closeSync(); } catch { /* closed */ } },
    };
  }
  if (target === "lancedb") {
    const api = require("@lancedb/lancedb");
    const client = await api.connect(join(fresh.folder, "wrapped").replaceAll("\\", "/"));
    return {
      client,
      probe: async (c) => Array.isArray(await c.tableNames()),
      close: async (c) => c.close(),
      release: () => { try { client.close(); } catch { /* closed */ } },
    };
  }
  const part = fresh.url.split(":").slice(2).join(":");
  if (target === "qdrant") {
    // @qdrant/js-client-rest's QdrantClient has no close(): an application cannot close it, and a connection's close()
    // marks an owned client instead (as the Python Vespa driver does), which the probe honours
    const api = require("@qdrant/js-client-rest");
    const closed = Symbol.for("vecdsl.driver.closed");
    const client = new api.QdrantClient({ url: part, apiKey: process.env.VECDSL_QDRANT_API_KEY || undefined, checkCompatibility: false });
    return {
      client,
      probe: async (c) => {
        if (c[closed] === true) throw new Error("the Qdrant client is closed");
        return Array.isArray((await c.getCollections()).collections);
      },
      close: async () => { /* QdrantClient has no close() */ },
      release: () => { /* nothing to release */ },
      closable: false,
    };
  }
  if (target === "pgvector") {
    const api = require("pg");
    const url = new URL(part);
    const client = new api.Client({ host: url.hostname, port: Number(url.port || 5432), user: decodeURIComponent(url.username || "postgres"),
      database: decodeURIComponent(url.pathname.slice(1)) || undefined, password: process.env.VECDSL_PGVECTOR_PASSWORD });
    await client.connect();
    let ended = false;
    return {
      client,
      probe: async (c) => Number((await c.query("SELECT 42 AS v")).rows[0].v) === 42,
      close: async (c) => { ended = true; await c.end(); },
      release: () => { if (!ended) client.end().catch(() => undefined); ended = true; },
    };
  }
  // An application's MilvusClient of the server (the token from
  // VECDSL_MILVUS_TOKEN, unset: none), and an application's Client of @elastic/elasticsearch's CommonJS build with the
  // credential tcklib/servers.py uses (VECDSL_ELASTICSEARCH_API_KEY, else user elastic and VECDSL_ELASTICSEARCH_PASSWORD)
  if (target === "milvus") {
    const api = require("@zilliz/milvus2-sdk-node");
    const client = new api.MilvusClient({ address: part, token: process.env.VECDSL_MILVUS_TOKEN || undefined });
    await client.connectPromise;
    let closed = false;
    return {
      client,
      probe: async (c) => {
        const answer = await c.showCollections();
        const status = answer?.status ?? {};
        if ((status.error_code !== undefined && status.error_code !== "Success") || (status.code ?? 0) !== 0) {
          throw new Error(`showCollections: ${status.error_code}: ${status.reason}`);
        }
        return Array.isArray(answer.data);
      },
      close: async (c) => { closed = true; await c.closeConnection(); },
      release: () => { if (!closed) client.closeConnection().catch(() => undefined); closed = true; },
    };
  }
  if (target === "elasticsearch") {
    const api = require("@elastic/elasticsearch");
    const apiKey = process.env.VECDSL_ELASTICSEARCH_API_KEY;
    const password = process.env.VECDSL_ELASTICSEARCH_PASSWORD;
    const auth = apiKey ? { apiKey } : password !== undefined ? { username: "elastic", password } : undefined;
    const client = new api.Client({ node: part, maxRetries: 0, ...(auth ? { auth } : {}) });
    let closed = false;
    return {
      client,
      probe: async (c) => Boolean((await c.info())?.version?.number),
      close: async (c) => { closed = true; await c.close(); },
      release: () => { if (!closed) client.close().catch(() => undefined); closed = true; },
    };
  }
  if (mongodbVespa.VENDORS.includes(target)) return mongodbVespa.vendorClient(target, part, require, ctx.ROOT);
  if (chromaWeaviate.VENDORS.includes(target)) return chromaWeaviate.vendorClient(target, part, require);
  if (opensearchRedis.VENDORS.includes(target)) return opensearchRedis.vendorClient(target, part, require);
  if (oracledbPinecone.VENDORS.includes(target)) return oracledbPinecone.vendorClient(target, part, require);
  throw new Error(`no application client for ${target} in the TypeScript adapter`);
}

function slowRows(count = 100000) {
  // a fixed linear congruential sequence: the values do not matter, the count does
  let seed = 7;
  const next = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
  const lines = [];
  for (let i = 1; i <= count; i++) lines.push(JSON.stringify({ id: i, title: `t${i}`, embedding: [next(), next(), next(), next()] }));
  return lines.join("\n") + "\n";
}

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// ---------------------------------------------------------------- the checks

async function checkLvl1(url) {
  const target = vendorOf(url);
  const level = installedDriver(target).conformance();
  if (level === "VDBC Conformant" && !process.env.VECDSL_TCK_CI_RECORD) {
    return ["fail", `the ${target} driver reports ${level} without a recorded CI run of the TCK`];
  }
  return ["pass", `the ${target} driver reports ${level}; CONFORMANT needs a recorded CI run for the reported versions, `
    + "and none is recorded (checkable part only: no CI record exists for any driver yet)"];
}

/** An SDK version outside each driver's range (the npm counterparts of the Python adapter's OLD_SDK). */
const OLD_SDK = { duckdb: ["@duckdb/node-api", "1.5.6-r.2"], lancedb: ["@lancedb/lancedb", "0.40.0"],
  qdrant: ["@qdrant/js-client-rest", "1.19.0"], pgvector: ["pg", "8.22.0"] };
// OLD_SDK, the previous minor of each SDK (the generated pins are ~3.0.6 and ~9.5.1)
OLD_SDK.milvus = ["@zilliz/milvus2-sdk-node", "2.6.17"];
OLD_SDK.elasticsearch = ["@elastic/elasticsearch", "9.4.3"];

Object.assign(OLD_SDK, chromaWeaviate.OLD_SDK);
Object.assign(OLD_SDK, mongodbVespa.OLD_SDK); // mongodb 7.8.0; Vespa has no SDK (NO_SDK)

Object.assign(OLD_SDK, opensearchRedis.OLD_SDK);
Object.assign(OLD_SDK, oracledbPinecone.OLD_SDK); // oracledb 7.0.1, @pinecone-database/pinecone 9.1.0

async function checkVer2(url, evidence) {
  const target = vendorOf(url);
  if (mongodbVespa.NO_SDK.includes(target)) return mongodbVespa.checkVer2NoSdk(target); // Vespa, no vendor SDK
  const [name, version] = OLD_SDK[target];
  const folder = join(evidence, `old-sdk-typescript-${target}`);
  const how = `${name}@${version} installed with npm (no scripts, no optional native packages) into ${basename(folder)}/, `
    + "next to a copy of the driver and the core, and loaded in a child Node process";
  if (!existsSync(join(folder, ".complete"))) {
    removeFolder(folder);
    mkdirSync(folder, { recursive: true });
    writeFileSync(join(folder, "package.json"), JSON.stringify({ name: "old-sdk", private: true, type: "module" }) + "\n");
    const npm = spawnSync(process.platform === "win32" ? "npm.cmd" : "npm", ["install", "--no-save", "--ignore-scripts",
      "--omit=optional", "--legacy-peer-deps", "--no-audit", "--no-fund", `${name}@${version}`],
    { cwd: folder, encoding: "utf8", shell: process.platform === "win32", timeout: 900_000 });
    if (npm.status !== 0) {
      return ["skip", `${name}@${version} could not be installed for the check (npm: ${(npm.stderr ?? "").trim().split("\n").slice(-1)}); `
        + "needs network access to the npm registry"];
    }
    writeFileSync(join(folder, ".complete"), "ok");
  }
  // the driver and the core as an application installs them: in node_modules, next to the old SDK
  const modules = join(folder, "node_modules", "@vecdsl");
  removeFolder(modules);
  const driverFolder = join(ctx.ROOT, "vdbc-typescript", "drivers", target);
  for (const part of ["package.json", "dist", "runtime"]) cpSync(join(driverFolder, part), join(modules, `driver-${target}`, part), { recursive: true });
  const core = join(ctx.ROOT, "vdbc-typescript", "core");
  for (const part of ["package.json", "dist", "index"]) cpSync(join(core, part), join(modules, "driver", part), { recursive: true });
  const script = `import { readFileSync } from "node:fs";
import * as vdbc from "@vecdsl/driver";
import { driver } from "@vecdsl/driver-${target}";
const installed = JSON.parse(readFileSync(new URL("./node_modules/${name}/package.json", import.meta.url), "utf8")).version;
vdbc.registerDriver(driver);
try {
  await (await vdbc.connect(process.argv[2])).close();
  console.log(JSON.stringify({ installed, code: null }));
} catch (e) {
  console.log(JSON.stringify({ installed, code: e.code ?? null, class: e.constructor.name, message: String(e.message) }));
}
`;
  writeFileSync(join(folder, "check.mjs"), script, "utf8");
  return withFresh(url, async (fresh) => {
    const env = { ...process.env };
    delete env.NODE_OPTIONS;
    const child = spawnSync(process.execPath, [join(folder, "check.mjs"), fresh.instance()], { cwd: folder, encoding: "utf8", env, timeout: 600_000 });
    const lines = (child.stdout ?? "").split("\n").filter((l) => l.startsWith("{"));
    if (lines.length === 0) return ["fail", `child failed: ${(child.stderr ?? "").slice(-600)}`];
    const result = JSON.parse(lines[lines.length - 1]);
    const ok = result.code === "VN003" && result.class === "ConnectionError";
    return [ok ? "pass" : "fail", `${how}: the child saw ${name} ${result.installed}; connect raised ${result.code} `
      + `(${result.class}): ${String(result.message).slice(0, 160)}`];
  });
}

async function checkVer3(url) {
  const target = vendorOf(url);
  const sdk = installedDriver(target).sdk();
  const connection = ctx.vdbc._coreConnection(target);
  const prepared = await connection.prepare(sampleText(runnableSample(target), target));
  const state = prepared._state();
  const entry = state.module.manifest.files.find((e) => String(e.path).endsWith("package.json"));
  const manifest = JSON.parse(readFileSync(join(state.module.folder, entry.path), "utf8"));
  await connection.close();
  if (mongodbVespa.NO_SDK.includes(target)) return mongodbVespa.checkVer3NoSdk(target, sdk, manifest, state.toolchain);
  const pinned = (manifest.dependencies ?? {})[sdk.package] ?? null;
  const ok = pinned === sdk.supported;
  return [ok ? "pass" : "fail", `driver range ${JSON.stringify(sdk.supported)}; the generated package.json pins ${sdk.package} `
    + `${JSON.stringify(pinned)} (dependencies ${JSON.stringify(manifest.dependencies ?? {})}; toolchain ${state.toolchain})`];
}

async function checkReg2(url) {
  const target = vendorOf(url);
  const plain = url.replaceAll("{tmp}", tmpdir().replaceAll("\\", "/"));
  const cases = {
    userinfo: () => ctx.vdbc.connect(`vecdsl:${target}:s3://user:secret@bucket/data`),
    "password option": () => ctx.vdbc.connect(plain, { options: { password: "secret" } }),
    "apiKey option": () => ctx.vdbc.connect(plain, { options: { apiKey: "s" } }),
  };
  const outcomes = {};
  for (const [name, action] of Object.entries(cases)) outcomes[name] = await expectError("VN002", action);
  const ok = Object.values(outcomes).every((o) => o[0]);
  const naming = { duckdb: { extensionDirectoryEnv: "VDBC_TCK_NONE" }, lancedb: { readConsistencySeconds: 0 },
    qdrant: { apiKeyEnv: "VECDSL_QDRANT_API_KEY" }, pgvector: { passwordEnv: "VECDSL_PGVECTOR_PASSWORD" } };
  Object.assign(naming, chromaWeaviate.NAMING);
  Object.assign(naming, mongodbVespa.NAMING); // passwordEnv of MongoDB, tokenEnv of Vespa
  Object.assign(naming, opensearchRedis.NAMING);
  Object.assign(naming, oracledbPinecone.NAMING); // passwordEnv of Oracle, apiKeyEnv of Pinecone
  // T-REG-2, the options that name the variables of a Milvus token and of an Elasticsearch credential
  naming.milvus = { tokenEnv: "VECDSL_MILVUS_TOKEN" };
  naming.elasticsearch = { passwordEnv: "VECDSL_ELASTICSEARCH_PASSWORD", apiKeyEnv: "VECDSL_ELASTICSEARCH_API_KEY" };
  await withFresh(url, async (fresh) => {
    const named = await ctx.vdbc.connect(fresh.instance(), { options: naming[target] });
    await named.close();
  });
  return [ok ? "pass" : "fail", Object.entries(outcomes).map(([n, o]) => `${n}: ${o[1]}`).join("; ")
    + "; an option that names an environment variable is accepted"];
}

/** TypeScript has no plugin discovery (npm, D11): the driver is registered with registerDriver. */
async function checkReg3(url) {
  const target = vendorOf(url);
  const module = await import(pathToFileURL(join(ctx.ROOT, "vdbc-typescript", "drivers", target, "dist", "index.js")).href);
  const found = ctx.vdbc.drivers().map((d) => d.vendor());
  const registered = ctx.vdbc.driver(target);
  const level = await withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    const shown = String(connection);
    await connection.close();
    return shown;
  });
  const ok = found.includes(target) && registered.impl === module.driver && ctx.vdbc.driver(target) === registered
    && level.includes("VDBC Execute");
  return [ok ? "pass" : "fail", `registerDriver(driver) of @vecdsl/driver-${target}: drivers() ${JSON.stringify(found.sort())}; `
    + `driver(${JSON.stringify(target)}) is the package's exported driver ${registered.impl === module.driver}; connect gives ${level}`];
}

async function checkConn1(url) {
  const target = vendorOf(url);
  return withFresh(url, async (fresh) => {
    const app = await vendorClient(target, fresh);
    try {
      const wrapped = await ctx.vdbc.wrap(app.client, target);
      const same = wrapped.unwrap() === app.client;
      await (await wrapped.prepare(program("tck_exec"))).execute("dropItems");
      await wrapped.close();
      const usable = await app.probe(app.client);
      const owned = await fresh.connect();
      const ownedClient = owned.unwrap();
      await owned.close();
      let closed;
      try {
        await app.probe(ownedClient);
        closed = false;
      } catch {
        closed = true;
      }
      const ok = same && usable && closed;
      return [ok ? "pass" : "fail", `wrap: unwrap() is the application's client ${same}, usable after close() ${usable}; owned: `
        + `the client is closed by close() ${closed}`];
    } finally {
      app.release();
    }
  });
}

async function checkConn2(url) {
  const target = vendorOf(url);
  const declared = [...installedDriver(target).features().sessionSettings];
  if (target === "duckdb") {
    return withFresh(url, async (fresh) => {
      const app = await vendorClient(target, fresh);
      const reference = await vendorClient(target, fresh);
      try {
        const client = app.client;
        const state = async (c) => {
          const settings = Object.fromEntries((await c.runAndReadAll("SELECT name, value FROM duckdb_settings()")).getRows()
            .map((r) => [String(r[0]), String(r[1])]));
          const loaded = new Set((await c.runAndReadAll("SELECT extension_name FROM duckdb_extensions() WHERE loaded")).getRows()
            .map((r) => String(r[0])));
          return [settings, loaded];
        };
        const before = await state(client);
        const wrapped = await ctx.vdbc.wrap(client, target);
        const after = await state(client);
        const loaded = [...after[1]].filter((n) => !before[1].has(n)).sort();
        // a reference connection with the same extensions loaded by hand: a setting an extension adds is compared with
        // its default there, so only what the driver set differs
        for (const name of loaded) await reference.client.run(`LOAD ${name}`);
        const defaults = (await state(reference.client))[0];
        const differing = Object.keys(after[0]).filter((k) => (k in defaults ? defaults[k] : before[0][k]) !== after[0][k]).sort();
        const setByDriver = declared.filter((s) => !s.startsWith("extension "));
        const values = Object.fromEntries(setByDriver.map((k) => [k, after[0][k]]));
        const observedExtensions = loaded.map((n) => `extension ${n} loaded`).sort();
        const declaredExtensions = declared.filter((s) => s.startsWith("extension ")).sort();
        const reported = [...wrapped.session.settings].sort();
        await wrapped.close();
        const ok = differing.every((k) => setByDriver.includes(k)) && Object.values(values).every((v) => String(v).toLowerCase() === "true")
          && JSON.stringify(observedExtensions) === JSON.stringify(declaredExtensions)
          && JSON.stringify(reported) === JSON.stringify([...declared].sort());
        return [ok ? "pass" : "fail", `features().sessionSettings ${JSON.stringify(declared)}; on a fresh wrapped client the driver `
          + `loaded ${JSON.stringify(loaded)}, and the settings that differ from a connection with the same extensions are `
          + `${JSON.stringify(differing)}; the declared settings hold ${JSON.stringify(values)}; the session reports ${JSON.stringify(reported)}`];
      } finally {
        app.release();
        reference.release();
      }
    });
  }
  if (target === "pgvector") {
    // as the Python adapter, without its autocommit half: node-postgres has no autocommit switch, a client outside BEGIN
    // is in autocommit already, so wrap changes nothing there
    return withFresh(url, async (fresh) => {
      const app = await vendorClient(target, fresh);
      try {
        const settings = async () => Object.fromEntries((await app.client.query("SELECT name, setting FROM pg_settings")).rows
          .map((r) => [String(r.name), String(r.setting)]));
        const before = await settings();
        const statusBefore = app.client.getTransactionStatus();
        const wrapped = await ctx.vdbc.wrap(app.client, target);
        const after = await settings();
        const reported = [...wrapped.session.settings].sort();
        const statusAfter = app.client.getTransactionStatus();
        await wrapped.close();
        const differing = Object.keys(after).filter((k) => k in before && before[k] !== after[k]).sort();
        // settings that did not exist before are the ones an extension adds when wrap creates it (pgvector's hnsw.* and
        // ivfflat.*); they count only when wrap did not report the extension
        const added = Object.keys(after).filter((k) => !(k in before)).sort();
        const unexplained = reported.includes("extension vector") ? [] : added;
        const ok = differing.length === 0 && unexplained.length === 0 && reported.every((s) => declared.includes(s))
          && statusBefore === "I" && statusAfter === "I";
        return [ok ? "pass" : "fail", `features().sessionSettings ${JSON.stringify(declared)}; on a fresh pg.Client (transaction status `
          + `${statusBefore}) wrap reported ${JSON.stringify(reported)}; the status is now ${statusAfter} (node-postgres has no autocommit `
          + `switch); server settings that differ after wrap: ${differing.length > 0 ? JSON.stringify(differing) : "none"}`
          + (added.length > 0 ? `; settings the created extension added: ${JSON.stringify(added)}` : "")];
      } finally {
        app.release();
      }
    });
  }
  return withFresh(url, async (fresh) => {
    const app = await vendorClient(target, fresh);
    try {
      const wrapped = await ctx.vdbc.wrap(app.client, target);
      const reported = [...wrapped.session.settings];
      await wrapped.close();
      const ok = declared.length === 0 && reported.length === 0;
      const kind = { lancedb: "LanceDB connections", qdrant: "Qdrant clients" }[target] ?? `${target} clients`;
      return [ok ? "pass" : "fail", `features().sessionSettings ${JSON.stringify(declared)}; the wrapped session changed `
        + `${JSON.stringify(reported)} (${kind} have no session settings)`];
    } finally {
      app.release();
    }
  });
}

async function checkConn3(url) {
  const target = vendorOf(url);
  return withFresh(url, async (fresh) => {
    const app = await vendorClient(target, fresh);
    try {
      const wrapped = await ctx.vdbc.wrap(app.client, target);
      const validBefore = await wrapped.isValid();
      await app.close(app.client);
      const validAfter = await wrapped.isValid();
      await wrapped.close();
      const owned = await fresh.connect();
      const ownedValid = await owned.isValid();
      await owned.close();
      const ownedClosed = await owned.isValid();
      // Qdrant: QdrantClient has no close(), so an application cannot close it and a wrapped client stays valid while
      // the server answers, as the Python adapter says of Vespa; the owned half is checked as on every target
      const unclosable = app.closable === false;
      const note = unclosable ? `; ${target}: @qdrant/js-client-rest's QdrantClient has no close(), so the wrapped client stays `
        + "valid after the application is done with it while the server answers" : "";
      const ok = validBefore && (unclosable ? validAfter : !validAfter) && ownedValid && !ownedClosed;
      return [ok ? "pass" : "fail", `wrapped: isValid ${validBefore} before and ${validAfter} after the application closed the `
        + `client; owned: ${ownedValid} open, ${ownedClosed} closed${note} (`
        + (isServer(url) ? "server target: the kit does not stop the server" : "embedded target: no server to stop") + ")"];
    } finally {
      app.release();
    }
  });
}

async function checkConn4(url) {
  return withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    const prepared = await connection.prepare(program("tck_exec"));
    await connection.close();
    const operations = {
      target: () => connection.target(), capabilities: () => connection.capabilities(),
      prepare: () => connection.prepare(program("tck_exec")), prepareIr: () => connection.prepareIr(prepared.ir()),
      execute: () => connection.execute(program("tck_exec")), commit: () => connection.commit(),
      rollback: () => connection.rollback(), unwrap: () => connection.unwrap(),
      "statement.execute": () => prepared.execute("total"), "statement.bind": () => prepared.bind("title", "x"),
    };
    const bad = {};
    for (const [name, action] of Object.entries(operations)) {
      const outcome = await expectError("VS000", action);
      if (!outcome[0]) bad[name] = outcome[1];
    }
    await connection.close();
    const valid = await connection.isValid();
    if (Object.keys(bad).length > 0 || valid) return ["fail", `not VS000: ${JSON.stringify(bad)}; isValid ${valid}`];
    return ["pass", `${Object.keys(operations).length} operations on a closed connection raised VS000; close() again does nothing; `
      + "isValid() is false"];
  });
}

async function checkConn5(url) {
  const target = vendorOf(url);
  return withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    await connection.commit();
    const [okRollback, raised] = await expectError("VC007", () => connection.rollback());
    const transactions = connection.capabilities().features().transactions;
    const ok = okRollback && transactions === "none";
    return [ok ? "pass" : "fail", `${target}: features().transactions ${JSON.stringify(transactions)}; commit() did nothing; `
      + `rollback() raised ${raised}`];
  });
}

async function checkBind6(url) {
  const processValue = process.env.VDBC_TCK_NOTE;
  process.env.VDBC_TCK_NOTE = "from-process";
  try {
    return await withFresh(url, async (fresh) => {
      const connection = await fresh.connect("db", { env: (name) => (name === "VDBC_TCK_NOTE" ? "from-resolver" : process.env[name]) });
      const [, executed] = await runSteps(connection, program("tck_env"));
      const note = (await (await executed.get("readBack")).rows.fetchAll())[0]?.fields.note;
      await connection.close();
      const missing = await fresh.connect("other", { env: (name) => (name === "VDBC_TCK_NOTE" ? undefined : process.env[name]) });
      const [okMissing, raised] = await expectError("VB004", async () => (await missing.prepare(program("tck_env"))).execute());
      await missing.close();
      const ok = note === "from-resolver" && okMissing;
      return [ok ? "pass" : "fail", `env("VDBC_TCK_NOTE") stored ${JSON.stringify(note)} (the process has 'from-process', the `
        + `resolver 'from-resolver'); a resolver without the variable: ${raised}`];
    });
  } finally {
    if (processValue === undefined) delete process.env.VDBC_TCK_NOTE;
    else process.env.VDBC_TCK_NOTE = processValue;
  }
}

async function checkExec2(url) {
  const target = vendorOf(url);
  return withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    const listener = ctx.collector();
    connection.addListener(listener);
    const prepared = await connection.prepare(sampleText(runnableSample(target), target), { concealed: "deny" });
    const refused = prepared.statements().filter((s) => s.findings.some((d) => d.code === "VC006")).map((s) => s.label);
    let outcome;
    const plans = await counting(target, async () => {
      outcome = await expectError("VC006", () => prepared.execute());
    });
    const names = listener.events.map((e) => e.name);
    const ok = refused.length > 0 && outcome[0] && plans.length === 0 && !names.includes("statement.end");
    return [ok ? "pass" : "fail", `${runnableSample(target)} under concealed=deny: statements ${JSON.stringify(refused)} refused `
      + `(VC006); execute raised ${outcome[1]}; plans the driver received ${plans.length}; statement.end events `
      + `${names.filter((n) => n === "statement.end").length}`];
  });
}

async function checkExec3(url) {
  return withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    const prepared = await connection.prepare(orderProgram(vendorOf(url)));
    try {
      await prepared.execute();
      return ["fail", "the program did not fail"];
    } catch (error) {
      if (!(error instanceof ctx.vdbc.ExecutionError)) throw error;
      const cause = error.cause;
      if (cause instanceof ctx.vdbc.VdbcError) record(cause);
      const completed = error.completed.map((r) => r.label);
      const ok = error.failedIndex === 1 && error.failedLabel === "countMissing" && JSON.stringify(completed) === '["dropItems"]'
        && cause instanceof ctx.vdbc.VdbcError && cause.code === error.code;
      return [ok ? "pass" : "fail", (`statement 1 (countMissing) failed: ExecutionError ${error.code}, failed index `
        + `${error.failedIndex}, completed ${JSON.stringify(completed)}, cause ${className(cause)} ${cause?.message}`).slice(0, 400)];
    }
  });
}

async function checkExec4(url) {
  const target = vendorOf(url);
  return withFresh(url, async (fresh) => {
    fresh.chdir({ "big.jsonl": slowRows() });
    const connection = await fresh.connect();
    const prepared = await connection.prepare(program("tck_slow"));
    await prepared.execute("dropItems");
    await prepared.execute("createItems");
    prepared.setTimeout(100);
    const started = performance.now();
    let code, transient, cls, elapsed;
    try {
      await prepared.execute("bulkLoad");
      return ["fail", "the import finished within 100 ms; the check needs a slower statement"];
    } catch (error) {
      if (!(error instanceof ctx.vdbc.VdbcError)) throw error;
      record(error);
      elapsed = performance.now() - started;
      [code, transient, cls] = [error.code, error.transient, className(error)];
    }
    prepared.setTimeout(null);
    const after = (await prepared.execute("total")).value;
    const mode = connection.capabilities().features().timeout;
    const ok = code === "VT000" && transient === true && cls === "TimeoutError";
    return [ok ? "pass" : "fail", `${target} (timeout enforced by the ${mode}): a bulk import of 100000 rows with a 100 ms timeout `
      + `raised ${code} (${cls}, transient ${transient}) after ${elapsed.toFixed(0)} ms; the connection then counted ${after} rows`];
  });
}

async function checkExec6(url, caseId) {
  const target = vendorOf(url);
  const features = installedDriver(target).features();
  const running = caseId.startsWith("running");
  return withFresh(url, async (fresh) => {
    fresh.chdir({ "big.jsonl": slowRows() });
    const connection = await fresh.connect();
    const prepared = await connection.prepare(program("tck_slow"));
    const labels = prepared.statements().map((s) => s.label);
    const refusals = [];
    const pending = [];
    const cancel = () => {
      pending.push(prepared.cancel().then(() => refusals.push("none"), (refused) => {
        record(refused);
        refusals.push(refused.code);
      }));
    };
    if (running) {
      await prepared.execute("dropItems");
      await prepared.execute("createItems");
      const timer = setTimeout(cancel, 200);
      const started = performance.now();
      let failure = null;
      try {
        await prepared.execute("bulkLoad");
      } catch (error) {
        if (!(error instanceof ctx.vdbc.VdbcError)) throw error;
        record(error);
        failure = error;
      }
      const elapsed = performance.now() - started;
      clearTimeout(timer);
      await Promise.all(pending);
      const after = (await prepared.execute("total")).value;
      if (!features.cancel) {
        const ok = JSON.stringify(refusals) === '["VC007"]' && failure === null && after === 100000;
        return [ok ? "pass" : "fail", `${target}: features().cancel false; cancel() during a running import raised `
          + `${JSON.stringify(refusals.slice(0, 1))} and the import ran to its end (${after} rows, ${failure === null ? "no error" : failure.code})`];
      }
      if (failure === null) return ["fail", `the import finished in ${elapsed.toFixed(0)} ms before cancel() stopped it`];
      const cause = failure.cause;
      const detail = failure.diagnostics[0]?.detail ?? null;
      const vendorCause = cause !== undefined && cause !== null && !(cause instanceof ctx.vdbc.VdbcError);
      const ok = failure.code === "VT002" && failure.transient === true && className(failure) === "TimeoutError" && vendorCause
        && detail === "vecdsl.cancelled";
      return [ok ? "pass" : "fail", `${target}: cancel() 200 ms into a bulk import of 100000 rows: ${failure.code} `
        + `(${className(failure)}, transient ${failure.transient}, detail ${detail}) after ${elapsed.toFixed(0)} ms; cause `
        + `${className(cause)}: ${JSON.stringify(String(cause?.message ?? cause).slice(0, 60))}; the connection then counted ${after} rows`];
    }
    const listener = ctx.collector();
    connection.addListener(listener);
    connection.addListener({ includeProgramText: false, onEvent(event) {
      if (event.name === "statement.end" && event.statementIndex === 1) cancel(); // createItems has ended; bulkLoad has not started
    } });
    let stopped = null;
    const plans = await counting(target, async () => {
      try {
        await prepared.execute();
      } catch (error) {
        if (!(error instanceof ctx.vdbc.ExecutionError)) throw error;
        if (error.cause instanceof ctx.vdbc.VdbcError) record(error.cause);
        stopped = error;
      }
    });
    await Promise.all(pending);
    const received = plans.map((p) => p.label);
    const after = (await prepared.execute("total")).value;
    if (!features.cancel) {
      const ok = JSON.stringify(refusals) === '["VC007"]' && stopped === null && JSON.stringify(received) === JSON.stringify(labels);
      return [ok ? "pass" : "fail", `${target}: features().cancel false; cancel() between two statements raised `
        + `${JSON.stringify(refusals.slice(0, 1))} and the execution ran ${JSON.stringify(received)} (${after} rows)`];
    }
    if (stopped === null) return ["fail", `the execution was not stopped; the driver received ${JSON.stringify(received)}`];
    const inner = stopped.cause;
    const ok = stopped.code === "VT002" && stopped.transient === true && stopped.failedLabel === "bulkLoad"
      && JSON.stringify(stopped.completed.map((r) => r.label)) === '["dropItems","createItems"]'
      && inner instanceof ctx.vdbc.VdbcError && inner.code === "VT002" && (inner.cause === undefined || inner.cause === null)
      && JSON.stringify(received) === '["dropItems","createItems"]' && after === 0;
    return [ok ? "pass" : "fail", `${target}: cancel() after createItems ended, in one execution of ${JSON.stringify(labels)}: `
      + `ExecutionError ${stopped.code} (transient ${stopped.transient}) at ${stopped.failedLabel}, completed `
      + `${JSON.stringify(stopped.completed.map((r) => r.label))}; the statement's error ${inner?.code ?? inner} `
      + `(${JSON.stringify(String(inner?.message ?? "").slice(0, 70))}) has no vendor cause; plans the driver received `
      + `${JSON.stringify(received)}; then ${after} rows`];
  });
}

async function checkExec5(url) {
  const target = vendorOf(url);
  return withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    const [refused, raised] = await expectError("VC007", async () =>
      (await connection.prepare(program(execProgram(target)))).execute({ onError: "continue" }));
    const readonly = readonlyProgram(target);
    const executed = await (await connection.prepare(program(readonly))).execute({ onError: "continue" });
    const entries = await executed.entries();
    const kinds = entries.filter((e) => e.result).map((e) => e.result.kind);
    const ok = refused && entries.length === 3 && entries.every((e) => e.result);
    return [ok ? "pass" : "fail", `onError continue on ${execProgram(target)} (writes, schema changes): ${raised}; on ${readonly} `
      + `(three list statements): ${entries.length} positions, kinds ${JSON.stringify(kinds)}. Not checkable: a read-only program `
      + "with an AwaitIndex, or with a statement that fails, because a program must declare every collection and index it names "
      + "in a create statement (D3), which is not read-only"];
  });
}

/** The lines of a recorder's file as objects ([] when it was not written). */
function recorded(path) {
  if (!existsSync(path)) return [];
  return readFileSync(path, "utf8").split("\n").filter((line) => line.trim() !== "").map((line) => JSON.parse(line));
}

/** T-INS-5 (SPEC 13, item 5; check_ins5 of the Python adapter): one statement.end per statement
 * run with label, construct, kind, outcome and duration; a failing statement with outcome failed, its VDBC code and the
 * vendor's error type, never its message; a refused program (onError continue on a writing program, VC007) writes no
 * statement.end. */
async function checkIns5(url) {
  const target = vendorOf(url);
  const folder = mkdtempSync(join(tmpdir(), "vdbc-tck-ins5-"));
  const path = join(folder, "events.jsonl");
  const problems = [];
  let labels = [];
  try {
    await withFresh(url, async (fresh) => {
      const connection = await fresh.connect();
      connection.addListener(new ctx.vdbc.JsonLinesRecorder(path));
      const prepared = await connection.prepare(program(execProgram(target)));
      labels = prepared.statements().map((s) => s.label);
      await prepared.execute();
      const ends = recorded(path).filter((l) => l.name === "statement.end");
      if (JSON.stringify(ends.map((l) => l.label)) !== JSON.stringify(labels)) {
        problems.push(`statement.end labels ${JSON.stringify(ends.map((l) => l.label))}, ran ${JSON.stringify(labels)}`);
      }
      const incomplete = ends.find((l) => !["ok", "skipped"].includes(l.outcome) || l.duration_ms === undefined
        || l.duration_ms === null || !l.construct || !l.kind);
      if (incomplete !== undefined) problems.push(`statement.end ${incomplete.label}: ${JSON.stringify(incomplete)}`);
      let before = recorded(path).length;
      let message = "";
      try {
        await (await connection.prepare(orderProgram(target))).execute();
        problems.push("the order program did not fail");
      } catch (error) {
        if (!(error instanceof ctx.vdbc.ExecutionError)) throw error;
        const vendor = (error.cause?.diagnostics ?? []).find((d) => d.vendor !== null)?.vendor ?? null;
        message = vendor !== null ? String(vendor.message ?? "") : "";
      }
      const failed = recorded(path).slice(before).filter((l) => l.name === "statement.end" && l.label === "countMissing");
      if (failed.length !== 1 || failed[0].outcome !== "failed" || (failed[0].codes ?? []).length < 2
        || !String(failed[0].codes[1]).startsWith("VE") || !failed[0].vendor_error_type) {
        problems.push(`the failing statement's line: ${JSON.stringify(failed)}`);
      }
      if (message.length > 8 && readFileSync(path, "utf8").includes(message)) problems.push("the vendor's error message is in the file");
      before = recorded(path).length;
      const [refused, raised] = await expectError("VC007", async () =>
        (await connection.prepare(program(execProgram(target)))).execute({ onError: "continue" }));
      if (!refused) problems.push(`the writing program under onError continue: ${raised}`);
      const after = recorded(path).slice(before).filter((l) => l.name === "statement.end");
      if (after.length > 0) problems.push(`a refused program wrote ${after.length} statement.end lines`);
    });
  } finally {
    removeFolder(folder);
  }
  return problems.length > 0 ? ["fail", problems.slice(0, 4).join("; ").slice(0, 400)]
    : ["pass", `${labels.length} statement.end lines with label, construct, kind, outcome and duration; the failing statement `
      + "failed with its VE code and the vendor's error type, not its message; the refused program wrote none"];
}

async function checkRs3(url) {
  const target = vendorOf(url);
  const source = { duckdb: "SQL", pgvector: "SQL", lancedb: "the runtime's own grouping",
    qdrant: "Qdrant's point groups and the runtime" }[target] ?? "the generated code";
  return ["skip", `${target} is not wired to the shared result-shape module (SHAPES): its groups, totals and aggregations come `
    + `from the generated code (${source}), so the module's fixture does not apply; T-RS-1 compares the grouped and totalled `
    + "statements of the full samples instead"];
}

// T-RS-3's reason names the vendor's mechanism for the server drivers as the
// Python adapter's check_rs3 does; checkRs3's own table is an inline literal, so its result is completed here.
// A vendor that the table already names is left as it is.
const RS3_SOURCES = {
  milvus: "Milvus's grouping search and the runtime",
  elasticsearch: "Elasticsearch's collapse and aggregations",
  chroma: "the runtime; Chroma has no grouping or aggregation",
  weaviate: "Weaviate's aggregate and the runtime",
};
{
  const plain = checkRs3;
  checkRs3 = async (url) => {
    const [status, reason] = await plain(url);
    const source = RS3_SOURCES[vendorOf(url)];
    return [status, source ? reason.replace("(the generated code)", `(${source})`) : reason];
  };
}

async function checkRs4(url) {
  const target = vendorOf(url);
  return withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    const declared = connection.capabilities().features().nativeScore;
    const [okRequest, raised] = await expectError("VC007", () =>
      connection.prepare(sampleText(runnableSample(target), target), { nativeScore: true }));
    const [, executed] = await runSteps(connection, sampleText(runnableSample(target), target));
    const natives = [];
    for (const result of await executed.results()) {
      if (result.kind === "ROWS") for (const hit of result.rows._all()) natives.push(hit.nativeScore);
    }
    const ok = declared === false && okRequest && natives.every((n) => n === null);
    return [ok ? "pass" : "fail", `features().nativeScore ${declared}; prepare({ nativeScore: true }) raised ${raised}; `
      + `${natives.length} hits without a native score`];
  });
}

async function checkRs5(url) {
  const target = vendorOf(url);
  return withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    const [prepared, executed] = await runSteps(connection, sampleText(runnableSample(target), target));
    const problems = [];
    let compared = 0;
    for (const result of await executed.results()) {
      if (result.kind !== "ROWS") continue;
      const declared = prepared.columns(result.index).map((c) => [c.name, c.type]);
      const got = result.rows.columns().map((c) => [c.name, c.type]);
      const fields = new Set();
      for (const hit of result.rows._all()) for (const name of Object.keys(hit.fields)) fields.add(name);
      compared++;
      const names = new Set(declared.map(([n]) => n));
      if (JSON.stringify(declared) !== JSON.stringify(got) || ![...fields].every((f) => names.has(f))) {
        problems.push(`${result.label}: prepared ${JSON.stringify(declared)}, result ${JSON.stringify(got)}, fields ${JSON.stringify([...fields].sort())}`);
      }
    }
    if (problems.length > 0 || compared === 0) return ["fail", problems.slice(0, 3).join("; ")];
    return ["pass", `${compared} ROWS statements of ${runnableSample(target)}: columns() before execution equal the result's `
      + "columns, and every hit's fields are among them"];
  });
}

/** As the Python adapter, except `async`: TypeScript's API is asynchronous throughout (D4), so the driver declares
 * "native", where a Python driver declares "executor" (vecdsl.aio). */
async function checkCap4(url) {
  const target = vendorOf(url);
  const features = installedDriver(target).features();
  const notes = [];
  const problems = [];
  if (features.transactions !== "none") problems.push(`transactions ${features.transactions}`);
  if (features.streaming !== false) problems.push("streaming is not false");
  if (features.async !== "native") problems.push(`async ${features.async}`);
  await withFresh(url, async (fresh) => {
    fresh.chdir({ "big.jsonl": slowRows() });
    const connection = await fresh.connect();
    const prepared = await connection.prepare(program("tck_slow"));
    await prepared.execute("dropItems");
    await prepared.execute("createItems");
    if (features.cancel) {
      const timer = setTimeout(() => { prepared.cancel().catch(() => undefined); }, 200);
      try {
        await prepared.execute("bulkLoad");
        problems.push("cancel() did not stop the import");
      } catch (error) {
        if (!(error instanceof ctx.vdbc.VdbcError)) throw error;
        record(error);
        notes.push(`cancel() stopped a running import (${error.code}: ${error.message.slice(0, 60)})`);
      }
      clearTimeout(timer);
    } else {
      const [ok, raised] = await expectError("VC007", () => prepared.cancel());
      notes.push(`cancel() raised ${raised}`);
      if (!ok) problems.push("cancel() did not raise VC007");
    }
    const [ok, raised] = await expectError("VC007", () => connection.prepare(program("tck_exec"), { nativeScore: true }));
    if (features.nativeScore === false && !ok) problems.push("native score requested without the feature did not raise VC007");
    notes.push(`nativeScore ${features.nativeScore} (prepare with it: ${raised})`);
  });
  const count = await withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    const executed = await (await connection.prepare(program(readonlyProgram(target)))).execute();
    const results = await executed.results();
    return results.length;
  });
  notes.push(`async native: two connections in one event loop, ${count} statements of ${readonlyProgram(target)} awaited`);
  notes.push(`timeout ${features.timeout} (T-EXEC-4 exercises it), streaming false, transactions none, windowedTotals `
    + `${features.windowedTotals} (totals over every match, as the target's coverage rows of withTotal and aggregations describe)`);
  return problems.length > 0 ? ["fail", problems.join("; ")] : ["pass", notes.join("; ")];
}

async function checkErr1(url) {
  const target = vendorOf(url);
  return withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    const prepared = await connection.prepare(orderProgram(target));
    try {
      await prepared.execute("countMissing");
      return ["fail", "counting a missing table did not fail"];
    } catch (error) {
      if (!(error instanceof ctx.vdbc.VdbcError)) throw error;
      record(error);
      const cause = error.cause;
      const vendor = error.diagnostics[0]?.vendor ?? null;
      const causeMessage = cause instanceof Error ? cause.message : String(cause);
      const ok = cause !== undefined && cause !== null && vendor !== null && vendor.message === causeMessage
        && causeMessage === error.message && String(vendor.exceptionType).endsWith(className(cause))
        && error.diagnostics[0].source === "vendor" && error.code.startsWith("VE");
      return [ok ? "pass" : "fail", `${target}: ${error.code} (${className(error)}); cause ${className(cause)}; vendor code `
        + `${vendor ? vendor.code : null}; message kept verbatim: ${vendor !== null && vendor.message === causeMessage}: `
        + `${JSON.stringify(causeMessage.slice(0, 80))}`];
    }
  });
}

async function checkSec2(url) {
  const target = vendorOf(url);
  const TRICKY = tck().TRICKY;
  return withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    const prepared = await connection.prepare(program(execProgram(target)));
    prepared.bind("title", TRICKY);
    const executed = await prepared.execute();
    const found = await (await executed.get("findBound")).rows.fetchAll();
    prepared.bind("title", "' OR '1'='1");
    const none = await (await prepared.execute("findBound")).rows.fetchAll();
    const total = (await executed.get("total")).value;
    const ok = JSON.stringify(found.map((h) => h.fields.title)) === JSON.stringify([TRICKY])
      && JSON.stringify(found.map((h) => h.key)) === "[3]" && none.length === 0 && total === 3;
    return [ok ? "pass" : "fail", `bound ${JSON.stringify(TRICKY)}: stored and matched ${found.length} row(s), title equal ${ok}; `
      + `an injection attempt matched ${none.length} rows; count ${total}`];
  });
}

async function checkSec3(url) {
  const LITERAL = tck().LITERAL;
  return withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    const [, executed] = await runSteps(connection, program("tck_literals"));
    const found = await (await executed.get("findLiteral")).rows.fetchAll();
    const stored = (await (await executed.get("everything")).rows.fetchAll()).map((h) => h.fields.title);
    const ok = JSON.stringify(found.map((h) => h.fields.title)) === JSON.stringify([LITERAL]) && stored.includes(LITERAL);
    return [ok ? "pass" : "fail", `the program literal ${JSON.stringify(LITERAL)} (quotes, backslash, braces, $1, %s) was stored `
      + `and matched literally: ${ok}`];
  });
}

/** The runtime module the driver hands the core (the object a loaded program calls its functions on). */
function runtimeModule(target) {
  return installedDriver(target).impl.runtime().libraries[0].module;
}

/** The plan's collections against what the generated code passes to the runtime: the runtime's functions are wrapped
 * during one execution and their `table` arguments (LanceDB) or SQL texts (DuckDB) recorded, as the Python adapter
 * does; the TypeScript runtimes name the functions in camel case. */
const QDRANT_DISTANCE = { cosine: "Cosine", dot: "Dot", euclidean: "Euclid", l2: "Euclid", manhattan: "Manhattan" };

/** The plan's collection against the Qdrant runtime calls of one statement (the Python adapter's qdrant_spi1): the
 * `collection` layout (name, key, vector field names), the `field` and `metric` of a search, and the vectors of a
 * created collection. */
function qdrantSpi1(label, info, calls) {
  const problems = [];
  const planned = Object.keys(info.vectorFields);
  for (const call of calls) {
    const collection = call.collection;
    if (collection !== null && typeof collection === "object" && collection.name === info.name) {
      if (collection.key !== info.keyField) problems.push(`${label}: key ${collection.key} vs plan ${info.keyField}`);
      // the runtime's `vectors` are the stored named vectors; a sparse field Qdrant computes from a text index (BM25) is
      // a vector field of the plan that Qdrant does not store: it may be absent, nothing else may
      const passed = Array.isArray(collection.vectors) ? collection.vectors : null;
      if (passed !== null && !passed.every((v) => planned.includes(v))) {
        problems.push(`${label}: vectors ${JSON.stringify(passed)} vs plan ${JSON.stringify(planned.sort())}`);
      }
      const missing = planned.filter((v) => !(passed ?? planned).includes(v));
      const dense = missing.filter((f) => !String(info.vectorFields[f]?.type ?? "").toLowerCase().includes("sparse"));
      if (dense.length > 0) problems.push(`${label}: dense vector fields ${JSON.stringify(dense.sort())} of the plan not passed`);
      if (call.field !== undefined && call.field !== null && call.metric !== undefined && call.metric !== null) {
        const metric = String(info.vectorFields[call.field]?.metric ?? "").toLowerCase();
        if (metric !== String(call.metric).toLowerCase()) problems.push(`${label}: metric ${call.metric} of ${call.field} vs plan ${metric}`);
      }
    }
    if (call.call === "createCollection" && call.name === info.name) {
      for (const [created, params] of Object.entries(call.vectors ?? {})) {
        const field = info.vectorFields[created] ?? {};
        if (params?.size !== field.dimension) problems.push(`${label}: size of ${created} ${params?.size} vs plan ${field.dimension}`);
        const wanted = QDRANT_DISTANCE[String(field.metric ?? "").toLowerCase()];
        if (wanted !== undefined && params?.distance !== wanted) {
          problems.push(`${label}: distance of ${created} ${params?.distance} vs plan ${wanted}`);
        }
      }
    }
  }
  return problems;
}

async function checkSpi1(url) {
  if (mongodbVespa.VENDORS.includes(vendorOf(url))) { // _mongo_call and _vespa_call of the Python adapter
    return mongodbVespa.checkSpi1(url, { withFresh, counting, sampleText, runnableSample, runtimeModule });
  }
  if (opensearchRedis.VENDORS.includes(vendorOf(url))) { // check_spi1_calls of the Python adapter for OpenSearch and Redis
    return opensearchRedis.checkSpi1(url, { withFresh, counting, sampleText, runnableSample, runtimeModule });
  }
  if (oracledbPinecone.VENDORS.includes(vendorOf(url))) { // The SQL branch (Oracle) and _pinecone_call of the Python adapter
    return oracledbPinecone.checkSpi1(url, { withFresh, counting, sampleText, runnableSample, runtimeModule });
  }
  if (chromaWeaviate.VENDORS.includes(vendorOf(url))) { // chroma_spi1 and weaviate_spi1 of the Python adapter
    return chromaWeaviate.checkSpi1(url, { withFresh, counting, sampleText, runnableSample, runtimeModule });
  }
  const target = vendorOf(url);
  const runtime = runtimeModule(target);
  // T-SPI-1 on Milvus and Elasticsearch as the Python adapter's check_spi1_calls
  if (target === "milvus" || target === "elasticsearch") return checkSpi1Calls(url, target, runtime);
  const sql = target === "duckdb" || target === "pgvector";
  const qdrant = target === "qdrant";
  const names = {
    duckdb: ["query", "value", "change", "execute"],
    pgvector: ["query", "value", "exists", "execute", "transaction", "autocommit", "importFile"],
    qdrant: ["vectorSearch", "keywordSearch", "hybridSearch", "getRows", "count", "scroll", "insertRows", "upsertRows",
      "updateRows", "deleteRows", "recommend", "createCollection", "sampleRows", "importFile"],
  }[target] ?? ["vectorSearch", "keywordSearch", "hybridSearch", "getRows", "count", "scroll", "insert", "update", "delete", "recommend", "createTable"];
  const seen = [];
  const originals = {};
  for (const name of names) {
    const fn = runtime[name];
    if (typeof fn !== "function") continue;
    originals[name] = fn;
    runtime[name] = function recorder(client, args, ...rest) {
      if (sql) seen.push(args?.sql ?? args?.steps);
      else if (qdrant) {
        seen.push({ call: name, collection: args?.collection, name: args?.name, vectors: args?.vectors, field: args?.field,
          metric: args?.metric });
      } else seen.push(args?.table);
      return fn.call(this, client, args, ...rest);
    };
  }
  const problems = [];
  let executed = 0;
  try {
    await withFresh(url, async (fresh) => {
      const connection = await fresh.connect();
      const prepared = await connection.prepare(sampleText(runnableSample(target), target));
      const plans = await counting(target, async (plansSoFar) => {
        for (const statement of prepared.statements()) {
          if (statement.kind === "SKIPPED") continue;
          const before = seen.length;
          await prepared.execute(statement.index);
          executed++;
          const plan = plansSoFar[plansSoFar.length - 1];
          const calls = seen.slice(before);
          for (const info of Object.values(plan.collections)) {
            if (sql) {
              const text = JSON.stringify(calls);
              if (!text.includes(`\\"${info.name}\\"`) && !text.includes(info.name)) {
                problems.push(`${plan.label}: collection ${info.name} not in the generated SQL`);
              }
              continue;
            }
            if (qdrant) {
              problems.push(...qdrantSpi1(plan.label, info, calls));
              continue;
            }
            for (const table of calls.filter((t) => t !== null && typeof t === "object")) {
              if (table.name !== info.name) continue;
              if ("key" in table && table.key !== info.keyField) problems.push(`${plan.label}: key ${table.key} vs plan ${info.keyField}`);
              if ("vectors" in table && JSON.stringify(Object.keys(table.vectors ?? {}).sort()) !== JSON.stringify(Object.keys(info.vectorFields).sort())) {
                problems.push(`${plan.label}: vectors ${JSON.stringify(table.vectors)} vs plan ${JSON.stringify(Object.keys(info.vectorFields).sort())}`);
              }
              for (const [field, metric] of Object.entries(table.vectors ?? {})) {
                if ((info.vectorFields[field] ?? {}).metric !== metric) problems.push(`${plan.label}: metric of ${field}`);
              }
            }
          }
        }
      });
      void plans;
    });
  } finally {
    for (const [name, fn] of Object.entries(originals)) runtime[name] = fn;
  }
  const how = sql ? "the collection's quoted name in every generated SQL text"
    : qdrant ? "name, key, vector fields, metrics and dimensions of every `collection` argument and created collection"
      : "name, key and vector fields with their metrics of every `table` argument";
  if (seen.length === 0) problems.push("no runtime call was recorded");
  return problems.length > 0 ? ["fail", problems.slice(0, 4).join("; ")]
    : ["pass", `${executed} statements of ${runnableSample(target)} (${seen.length} runtime calls recorded): the plans' collections match ${how}`];
}

// ---------------------------------------------------------------- Milvus and Elasticsearch
// TS_DRIVER_MILVUS, TS_DRIVER_ELASTICSEARCH: T-SPI-1 and T-SPI-2 as the Python adapter's check_spi1_calls and
// named_calls_spi1 (the same tables, the TypeScript runtimes' camel-case function names and the Node SDK's arguments).

const MILVUS_METRIC = { cosine: "COSINE", dot: "IP", ip: "IP", euclidean: "L2", l2: "L2", hamming: "HAMMING",
  jaccard: "JACCARD", bm25: "BM25" };
const ES_SIMILARITY = { cosine: ["cosine"], dot: ["dot_product", "max_inner_product"], ip: ["dot_product", "max_inner_product"],
  euclidean: ["l2_norm"], l2: ["l2_norm"], manhattan: ["l1_norm"], hamming: ["hamming"] };
const MILVUS_CALLS = ["insertRows", "upsertRows", "updateRows", "deleteRows", "getRows", "count", "scroll",
  "recommendVector", "lookupVector", "sampleRows", "deleteMatching", "distanceMatrix", "describe"];
const MILVUS_CLIENT_CALLS = ["search", "hybridSearch", "createCollection"];
const ES_CALLS = ["search", "fetch", "write", "recommend", "hybrid", "distanceMatrix", "importFile", "request"];

/** What one Milvus call of a statement says about its collection: the runtime's helpers name it (collection_name,
 * primary_key, field, metric); the client's search and create calls carry the searched field and its metric, and the
 * created fields with their index parameters (the Node SDK's createCollection takes `fields`, not a schema object). */
function milvusCall(name, args, api) {
  const seen = { call: name, collection: args?.collection_name ?? null, key: args?.primary_key ?? null,
    field: args?.field ?? args?.anns_field ?? null, metric: args?.metric ?? args?.metric_type ?? null };
  if (name === "hybridSearch") seen.legs = (args?.data ?? []).map((leg) => [leg?.anns_field ?? null, leg?.metric_type ?? null]);
  if (name === "createCollection" && Array.isArray(args?.fields)) {
    const typeOf = (field) => String(typeof field.data_type === "number" ? api.DataType?.[field.data_type] : field.data_type);
    seen.key = args.fields.find((f) => f.is_primary_key)?.name ?? null;
    seen.vectors = Object.fromEntries(args.fields.filter((f) => /vector/i.test(typeOf(f))).map((f) => [f.name, f.dim ?? null]));
    const indexes = Array.isArray(args.index_params) ? args.index_params : args.index_params ? [args.index_params] : [];
    seen.metrics = Object.fromEntries(indexes.map((i) => [i.field_name, i.metric_type ?? null]));
  }
  return seen;
}

/** What one Elasticsearch runtime call says about its index: the index and key the runtime functions take, and the
 * mapping of an index the statement creates (a PUT of `/<index>` with `mappings`). */
function esCall(name, args) {
  const seen = { call: name, collection: args?.index ?? null, key: args?.key ?? null, field: args?.field ?? null };
  const body = args?.body;
  if (name === "request" && args?.method === "PUT" && body !== null && typeof body === "object" && "mappings" in body) {
    seen.collection = String(args.path ?? "").replace(/^\/+|\/+$/g, "").split("/")[0];
    const properties = body.mappings?.properties ?? {};
    seen.vectors = Object.fromEntries(Object.entries(properties).filter(([, p]) => p?.type === "dense_vector")
      .map(([n, p]) => [n, [p.dims ?? null, p.similarity ?? null]]));
  }
  return seen;
}

function namedCallsSpi1(target, label, info, calls) {
  const problems = [];
  const fields = info.vectorFields ?? {};
  const plannedMetric = Object.fromEntries(Object.entries(fields).map(([n, s]) => [n, String(s?.metric ?? "").toLowerCase()]));
  const plannedDim = Object.fromEntries(Object.entries(fields).map(([n, s]) => [n, s?.dimension ?? null]));
  for (const call of calls) {
    if (call.collection !== info.name) continue;
    if (call.key !== null && call.key !== undefined && call.key !== info.keyField) {
      problems.push(`${label}: ${call.call} key ${call.key} vs plan ${info.keyField}`);
    }
    const legs = call.legs ?? (call.field ? [[call.field, call.metric]] : []);
    for (const [field, metric] of legs) {
      if (!(field in fields)) {
        if (target === "milvus" || call.call !== "search") problems.push(`${label}: searched field ${field} is not a vector field of the plan`);
        continue;
      }
      const wanted = target === "milvus" ? MILVUS_METRIC[plannedMetric[field]] : undefined;
      if (wanted !== undefined && metric !== null && metric !== undefined && String(metric).toUpperCase() !== wanted) {
        problems.push(`${label}: metric ${metric} of ${field} vs plan ${plannedMetric[field]}`);
      }
    }
    for (const [field, created] of Object.entries(call.vectors ?? {})) {
      if (!(field in fields)) {
        problems.push(`${label}: created vector field ${field} is not in the plan`);
        continue;
      }
      const dims = target === "milvus" ? created : created[0];
      const planned = plannedDim[field];
      if (planned !== null && planned !== undefined && dims !== null && dims !== undefined && Number(dims) !== Number(planned)) {
        problems.push(`${label}: dimension of ${field} ${dims} vs plan ${planned}`);
      }
      if (target === "elasticsearch" && plannedMetric[field] in ES_SIMILARITY && !ES_SIMILARITY[plannedMetric[field]].includes(created[1])) {
        problems.push(`${label}: similarity of ${field} ${created[1]} vs plan ${plannedMetric[field]}`);
      }
    }
    for (const [field, metric] of Object.entries(call.metrics ?? {})) {
      const wanted = MILVUS_METRIC[plannedMetric[field] ?? ""];
      if (wanted !== undefined && metric !== null && metric !== undefined && String(metric).toUpperCase() !== wanted) {
        problems.push(`${label}: index metric ${metric} of ${field} vs plan ${plannedMetric[field]}`);
      }
    }
    if (call.call === "createCollection") {
      const dense = Object.keys(fields).filter((f) => !String(fields[f]?.type ?? "").toLowerCase().includes("sparse"));
      const missing = dense.filter((f) => !(f in (call.vectors ?? {})));
      if (missing.length > 0) problems.push(`${label}: dense vector fields ${JSON.stringify(missing.sort())} of the plan not created`);
    }
  }
  return problems;
}

/** T-SPI-1 on Milvus and Elasticsearch: the runtime's functions (and Milvus's client methods the generated code calls
 * directly) are wrapped during one execution, and the collection they name is compared with the plan's. */
async function checkSpi1Calls(url, target, runtime) {
  const seen = [];
  const patched = [];
  const patch = (owner, name, describe) => {
    const fn = owner[name];
    if (typeof fn !== "function") return;
    patched.push([owner, name, fn]);
    owner[name] = function recorder(...args) {
      try {
        seen.push(describe(name, owner === runtime ? args[1] : args[0]));
      } catch (error) {
        seen.push({ call: name, collection: null, unreadable: `${className(error)}: ${error?.message ?? error}` });
      }
      return fn.apply(this, args);
    };
  };
  if (target === "milvus") {
    const api = sdkRequire(target)("@zilliz/milvus2-sdk-node");
    for (const name of MILVUS_CALLS) patch(runtime, name, (n, a) => milvusCall(n, a, api));
    for (const name of MILVUS_CLIENT_CALLS) patch(api.MilvusClient.prototype, name, (n, a) => milvusCall(n, a, api));
  } else {
    for (const name of ES_CALLS) patch(runtime, name, esCall);
  }
  const problems = [];
  let executed = 0;
  try {
    await withFresh(url, async (fresh) => {
      const connection = await fresh.connect();
      const prepared = await connection.prepare(sampleText(runnableSample(target), target));
      await counting(target, async (plans) => {
        for (const statement of prepared.statements()) {
          if (statement.kind === "SKIPPED") continue;
          const before = seen.length;
          await prepared.execute(statement.index);
          executed++;
          const plan = plans[plans.length - 1];
          for (const info of Object.values(plan.collections)) problems.push(...namedCallsSpi1(target, plan.label, info, seen.slice(before)));
        }
      });
    });
  } finally {
    for (const [owner, name, fn] of patched.reverse()) owner[name] = fn;
  }
  const how = target === "milvus"
    ? "name, key, searched field and metric of every runtime and client call, and the created schema's vector fields, dimensions and metrics"
    : "index and key of every runtime call, and the created mapping's dense vector fields, dimensions and similarities";
  if (seen.length === 0) problems.push("no runtime call was recorded");
  return problems.length > 0 ? ["fail", problems.slice(0, 4).join("; ")]
    : ["pass", `${executed} statements of ${runnableSample(target)} (${seen.length} calls recorded): the plans' collections match the ${how}`];
}

/** T-SPI-2 on Elasticsearch: the injected refusal goes into `request`, the runtime function the generated count calls
 * (the Python adapter's choice for Elasticsearch; the runtime has no `count`). */
async function checkSpi2Request(url, runtime) {
  const target = vendorOf(url);
  const name = "request";
  const original = runtime[name];
  const message = `a value the generator could not see is not supported for target ${target}`;
  return withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    const prepared = await connection.prepare(program("tck_exec"));
    await prepared.execute("dropItems");
    await prepared.execute("createItems");
    runtime[name] = async () => { throw new runtime.UnsupportedFeature(message); };
    let same = false;
    let outcome;
    try {
      outcome = await expectError("VC003", () => prepared.execute("total"));
      try {
        await prepared.execute("total");
      } catch (error) {
        same = error.message === message && error.cause instanceof runtime.UnsupportedFeature;
      }
    } finally {
      runtime[name] = original;
    }
    return [outcome[0] && same ? "pass" : "fail", `injected runtime refusal in ${name}(): execute raised ${outcome[1]}, the `
      + `runtime's message and exception kept: ${same}`];
  });
}

async function checkSpi2(url) {
  const target = vendorOf(url);
  const runtime = runtimeModule(target);
  // T-SPI-2 on Elasticsearch injects the refusal into request() (the runtime has no count())
  if (target === "elasticsearch") return checkSpi2Request(url, runtime);
  // T-SPI-2 on MongoDB injects the refusal into aggregate(), as the Python adapter does
  if (target in mongodbVespa.SPI2_FUNCTION) {
    return mongodbVespa.checkSpi2(url, runtime, { withFresh, expectError, program });
  }
  if (target === "opensearch") return checkSpi2Request(url, runtime); // request(), as the Python adapter
  // T-SPI-2 on Oracle injects the refusal into value(), on Pinecone into count(), as the Python adapter
  if (target in oracledbPinecone.SPI2_FUNCTION) {
    return oracledbPinecone.checkSpi2(url, runtime, { withFresh, expectError, program });
  }
  const name = target === "duckdb" || target === "pgvector" ? "value" : "count";
  const original = runtime[name];
  const message = `a value the generator could not see is not supported for target ${target}`;
  return withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    const prepared = await connection.prepare(program("tck_exec"));
    await prepared.execute("dropItems");
    await prepared.execute("createItems");
    runtime[name] = async () => { throw new runtime.UnsupportedFeature(message); };
    let same = false;
    let outcome;
    try {
      outcome = await expectError("VC003", () => prepared.execute("total"));
      try {
        await prepared.execute("total");
      } catch (error) {
        same = error.message === message && error.cause instanceof runtime.UnsupportedFeature;
      }
    } finally {
      runtime[name] = original;
    }
    return [outcome[0] && same ? "pass" : "fail", `injected runtime refusal in ${name}(): execute raised ${outcome[1]}, the `
      + `runtime's message and exception kept: ${same}`];
  });
}

async function checkSpi3(url) {
  const target = vendorOf(url);
  return withFresh(url, async (fresh) => {
    const connection = await fresh.connect();
    const prepared = await connection.prepare(sampleText(runnableSample(target), target), { concealed: "deny" });
    const refused = prepared.statements().filter((s) => s.findings.some((d) => REFUSALS.includes(d.code))).map((s) => s.index);
    const allowed = prepared.statements().filter((s) => !refused.includes(s.index) && s.kind !== "SKIPPED").map((s) => s.index);
    const plans = await counting(target, async () => {
      for (const statement of prepared.statements()) {
        try {
          await prepared.execute(statement.index);
        } catch (error) {
          if (!(error instanceof ctx.vdbc.VdbcError)) throw error;
          record(error);
        }
      }
    });
    const received = [...new Set(plans.map((p) => p.index))].sort((a, b) => a - b);
    const ok = refused.length > 0 && !received.some((i) => refused.includes(i)) && received.every((i) => allowed.includes(i));
    return [ok ? "pass" : "fail", `every statement of ${runnableSample(target)} executed one by one under concealed=deny: refused `
      + `${JSON.stringify(refused)}, plans the driver received ${JSON.stringify(received)}`];
  });
}

/** The Execute part of T-ERR-2: errors raised through a driver have the code, class and transient flag of SPEC 8.2 and
 * 11, with the class names of vdbc.d.ts (one VendorError class for every VE code, TimeoutError, ConnectionError). */
export async function checkErr2Execute(url) {
  const target = vendorOf(url);
  const expected = {
    VT001: ["TimeoutError", true], // T-CONN-6 (D33) raises it through a driver
    VE000: ["VendorError", false], VE001: ["VendorError", true], VE002: ["VendorError", false], VE003: ["VendorError", false],
    VN000: ["ConnectionError", true], VN001: ["ConnectionError", true], VN002: ["ConnectionError", false],
    VN003: ["ConnectionError", false], VN004: ["ConnectionError", false], VT000: ["TimeoutError", true],
    VT002: ["TimeoutError", true], VS000: ["StateError", false], VC003: ["CapabilityError", false], VC007: ["CapabilityError", false],
  };
  await withFresh(url, async (fresh) => {
    await expectError("VN004", () => ctx.vdbc.wrap({}, target));
    await expectError("VN000", () => ctx.vdbc.connect(`vecdsl:${target}:`, { options: { unknownOption: 1 } }));
    const connection = await fresh.connect();
    const prepared = await connection.prepare(orderProgram(target));
    await expectError("VE003", () => prepared.execute("countMissing"));
    await connection.close();
    await expectError("VS000", () => connection.target());
  });
  const problems = [];
  const seen = new Map();
  for (const r of ctx.RAISED) {
    if (["VE", "VN", "VT", "VS"].includes(String(r[0]).slice(0, 2)) || ["VC003", "VC007"].includes(r[0])) seen.set(JSON.stringify(r), r);
  }
  for (const [code, cls, transient] of [...seen.values()].sort()) {
    const want = expected[code];
    if (want === undefined) problems.push(`${code} is not expected from a driver`);
    else if ((cls !== want[0] || transient !== want[1]) && !(code.startsWith("VE") && cls === "ExecutionError")) {
      problems.push(`${code}: ${cls} transient ${transient}, expected ${JSON.stringify(want)}`);
    }
  }
  const codes = [...new Set([...seen.values()].map((r) => r[0]))].sort();
  return problems.length > 0 ? ["fail", problems.slice(0, 5).join("; ")]
    : ["pass", `Execute part: codes ${codes.join(", ")} raised through the ${target} driver, each with its class and transient flag`];
}

export async function executeSelfCheck(check, url, evidence, caseId = "") {
  const handlers = {
    "T-EXEC-6": (u) => checkExec6(u, caseId),
    "T-LVL-1": checkLvl1, "T-VER-2": (u) => checkVer2(u, evidence), "T-VER-3": checkVer3, "T-REG-2": checkReg2,
    "T-REG-3": checkReg3, "T-CONN-1": checkConn1, "T-CONN-2": checkConn2, "T-CONN-3": checkConn3, "T-CONN-4": checkConn4,
    "T-CONN-5": checkConn5, "T-BIND-6": checkBind6, "T-EXEC-2": checkExec2, "T-EXEC-3": checkExec3, "T-EXEC-4": checkExec4,
    "T-EXEC-5": checkExec5, "T-RS-3": checkRs3, "T-RS-4": checkRs4, "T-RS-5": checkRs5, "T-CAP-4": checkCap4,
    "T-ERR-1": checkErr1, "T-SEC-2": checkSec2, "T-SEC-3": checkSec3, "T-SPI-1": checkSpi1, "T-SPI-2": checkSpi2,
    "T-SPI-3": checkSpi3, "T-INS-5": checkIns5,
    "T-EXEC-8": (u) => deadlines.checkExec8(u, caseId, deadlineHelpers()),
    "T-CONN-6": (u) => deadlines.checkConn6(u, caseId, deadlineHelpers()),
  };
  return handlers[check](url);
}

/** Register every TypeScript driver that is built (dist/index.js); returns the vendors and the reasons of the others. */
export async function registerDrivers(vdbc, root) {
  const registered = [];
  const missing = {};
  for (const vendor of DRIVER_VENDORS) {
    const entry = join(root, "vdbc-typescript", "drivers", vendor, "dist", "index.js");
    if (!existsSync(entry)) {
      missing[vendor] = `vdbc-typescript/drivers/${vendor} is not built (npm ci && npm run build there)`;
      continue;
    }
    try {
      const module = await import(pathToFileURL(entry).href);
      vdbc.registerDriver(module.driver);
      registered.push(vendor);
    } catch (error) {
      missing[vendor] = `@vecdsl/driver-${vendor} cannot be loaded: ${error?.message ?? error}`;
    }
  }
  return { registered, missing };
}

export { wait };

/** What ./execute_deadlines.mjs needs from this file (D33). */
function deadlineHelpers() {
  return { ctx, withFresh, program, readonlyProgram, slowRows, vendorOf, isServer, python: RESET?.python ?? resetPython(),
    connectOptions: (url, options) => chromaWeaviate.connectOptions(url, options) };
}
