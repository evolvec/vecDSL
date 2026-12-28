// @vecdsl/driver-duckdb: the VDBC 0.1 vendor driver for DuckDB (embedded, with the vss and fts extensions), through
// @duckdb/node-api. The TypeScript counterpart of vdbc-python/drivers/duckdb.
//
// The driver implements the Driver SPI of @vecdsl/driver (SPEC 9.1). It runs the generated statement
// methods the core hands it in each plan; it holds no mapping from vecDSL to SQL. The generated runtime library
// `vecdslDuckdbRuntime.ts` ships in this package byte for byte as `vecdsl gen --target duckdb --lang typescript` writes
// it (runtime/, checked by vdbc-typescript/drivers/tools/sync_runtime.mjs), compiled with the generated tsconfig's
// options into dist/runtime/; the core refuses to load a program whose generated runtime differs (SPEC 9.1).
//
// Where the driver adds code, and why (everything else is the generated code and its runtime):
//
// | code | why |
// |---|---|
// | URL `vecdsl:duckdb:<path>` and the options `readOnly`, `extensionDirectory`, `extensionDirectoryEnv` | the generated program reads VECDSL_DUCKDB_PATH and its siblings from the environment; a VDBC connection takes them from the URL and the options (SPEC 6.1, item 4; 6.3). When neither extension option gives a directory the driver reads VECDSL_DUCKDB_EXTENSIONS through the connection's resolver, as the generated program does: npm has no package of the extensions, unlike PyPI's duckdb-core-ext wheels the Python driver depends on |
// | `wrap`: the runtime's `Client` built over the application's `DuckDBConnection` | the runtime has no constructor that adopts a connection; the driver replays the session steps of `Client.open` (load vss and fts, the two HNSW settings) on it and reports them (SPEC 6.3, item 3) |
// | hits: the key field and `score` taken out of each row's JSON object | the runtime returns one JSON object per hit with the key, `score` and the output fields side by side; the SPI wants `{key, score, fields}` (SPEC 9.3) |
// | timeout and `cancel()` with `DuckDBConnection.interrupt()` | SPEC 6.4, Execution, item 6: DuckDB stops a running query on `interrupt()` |
// | `translate` | DuckDB's error types (the `<Type> Error:` prefix of the message) to VDBC codes, the message and the error unchanged (SPEC 8.3) |
// | `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
import { AsyncLocalStorage } from "node:async_hooks";
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  RuntimeRefusal, driverError, driverFeatures, kindOf,
  type CandidateHit, type CollectionInfo, type CoreVendorDriver, type Descriptor, type DriverFeatures,
  type ExecutionContext, type JsonValue, type RawResult, type SdkInfo, type RuntimeSupport, type Session, type StatementPlan,
  type VendorFailure,
} from "@vecdsl/driver";

/** An object node of the IR: plan.ir and the children of a BATCH plan are JSON (SPEC 9.3, D40). */
type IrNode = { [key: string]: JsonValue };
function isIrNode(value: unknown): value is IrNode {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export const VERSION = "0.1.0";
export const VENDOR = "duckdb";
export const SDK_PACKAGE = "@duckdb/node-api";
/** The range the generated TypeScript pins (package.json of the generated project): exactly 2.0.0-r.1. */
export const SUPPORTED = "2.0.0-r.1";
export const EXTENSIONS = ["vss", "fts"] as const;
/** What `wrap` changes on the application's connection (SPEC 6.3, item 3): it loads the two extensions when they are
 * not loaded yet, and sets the two settings the runtime sets on its own connections (`true` both, as `Client.open`). */
export const SESSION_SETTINGS = ["extension vss loaded", "extension fts loaded", "hnsw_enable_experimental_persistence",
  "hnsw_prefilter"] as const;
const SETTINGS = ["hnsw_enable_experimental_persistence", "hnsw_prefilter"] as const;
const PREFIX = "vecdsl:duckdb:";
const OPTIONS = ["readOnly", "extensionDirectory", "extensionDirectoryEnv"] as const;
/** The variable the generated program reads for a directory that holds the extensions. */
export const EXTENSIONS_VARIABLE = "VECDSL_DUCKDB_EXTENSIONS";
const RUNTIME_FILE = "vecdslDuckdbRuntime.ts";

const require = createRequire(import.meta.url);
const SOURCE_PATH = fileURLToPath(new URL(`../runtime/${RUNTIME_FILE}`, import.meta.url));
const COMPILED = "./runtime/vecdslDuckdbRuntime.js";

// ---------------------------------------------------------------- the runtime library
/** The installed version of an npm package, resolved from the driver's folder. The core's `sdkInfo` resolves
 * `<package>/package.json`, which a package whose `exports` omit it (@lancedb/lancedb) refuses; this lookup falls back
 * to the package's main entry and the nearest package.json of that name above it. */
export function installedVersion(name: string): string | null {
  try {
    return (require(`${name}/package.json`) as { version?: string }).version ?? null;
  } catch {
    // exports without ./package.json
  }
  let folder: string;
  try {
    folder = dirname(require.resolve(name));
  } catch {
    return null;
  }
  for (;;) {
    const file = join(folder, "package.json");
    if (existsSync(file)) {
      const document = JSON.parse(readFileSync(file, "utf8")) as { name?: string; version?: string };
      if (document.name === name) return document.version ?? null;
    }
    const parent = dirname(folder);
    if (parent === folder) return null;
    folder = parent;
  }
}

function sdk(name: string, supported: string): SdkInfo {
  return { package: name, installed: installedVersion(name), supported };
}


/** The parts of the generated runtime the driver uses (vecdslDuckdbRuntime.ts). */
interface DuckDBConnectionLike {
  run(sql: string): Promise<unknown>;
  runAndReadAll(sql: string): Promise<{ getRows(): unknown[][] }>;
  interrupt(): void;
  closeSync(): void;
}
interface RuntimeClient {
  readonly path: string | null;
  readonly connection: DuckDBConnectionLike;
  close(): Promise<void>;
}
interface Runtime {
  UnsupportedFeature: new (message?: string) => Error;
  Client: { new (path: string | null, instance: unknown, connection: unknown): RuntimeClient; prototype: object };
  connect(options: { path: string; readOnly?: boolean; extensionDirectory?: string }): Promise<RuntimeClient>;
  env(name: string): string;
}

const ENV = new AsyncLocalStorage<(name: string) => string | undefined>();
let runtimeModule: Runtime | null = null;
let runtimeSource: string | null = null;

function normalized(text: string): string {
  return text.replace(/\r\n/g, "\n");
}

/** The installed SDK is checked before the runtime is loaded: outside the generated pin it is VN003 (SPEC 7.1). */
function checkSdk(): void {
  const installed = sdk(SDK_PACKAGE, SUPPORTED).installed;
  if (installed === null) {
    throw driverError("VN003", `${SDK_PACKAGE} is not installed (the driver supports ${SDK_PACKAGE} ${SUPPORTED})`);
  }
  if (installed !== SUPPORTED) {
    throw driverError("VN003", `${SDK_PACKAGE} ${installed} is not supported (the driver supports ${SDK_PACKAGE} ${SUPPORTED})`);
  }
}

/** The runtime library as the driver compiled it, with `env` read through the resolver of the executing connection. */
export function runtime(): Runtime {
  if (runtimeModule !== null) return runtimeModule;
  checkSdk();
  const source = readFileSync(SOURCE_PATH, "utf8");
  const stamp = JSON.parse(readFileSync(fileURLToPath(new URL("./runtime/SOURCES.json", import.meta.url)), "utf8")) as Record<string, string>;
  const digest = createHash("sha256").update(normalized(source), "utf8").digest("hex");
  if (stamp[RUNTIME_FILE] !== digest) {
    throw driverError("VI000", `the compiled runtime in dist/runtime was not built from runtime/${RUNTIME_FILE}; run npm run build`);
  }
  const loaded = require(COMPILED) as Runtime;
  const processEnv = loaded.env;
  loaded.env = (name: string): string => {
    const resolver = ENV.getStore();
    if (resolver === undefined) return processEnv(name);
    const value = resolver(name);
    if (value === undefined) throw new Error(`environment variable ${name} is not set`);
    return value;
  };
  runtimeModule = loaded;
  runtimeSource = source;
  return loaded;
}

// ---------------------------------------------------------------- the driver

function optionsCheck(options: Readonly<Record<string, unknown>>): void {
  const unknown = Object.keys(options).filter((k) => !(OPTIONS as readonly string[]).includes(k)).sort();
  if (unknown.length > 0) {
    throw driverError("VN000", `unknown DuckDB connection options ${JSON.stringify(unknown)}; known: ${JSON.stringify(OPTIONS)}`);
  }
}

function isDuckDBConnection(client: unknown): client is DuckDBConnectionLike {
  const api = require(SDK_PACKAGE) as { DuckDBConnection: new (...args: never[]) => unknown };
  return client instanceof api.DuckDBConnection;
}

function typeName(value: unknown): string {
  if (value === null) return "null";
  if (typeof value === "object") return (value as object).constructor?.name ?? "Object";
  return typeof value;
}

/** The session steps of the runtime's `Client.open` on an adopted connection, and what they changed. */
async function adopt(rt: Runtime, connection: DuckDBConnectionLike): Promise<string[]> {
  const changed: string[] = [];
  const reader = await connection.runAndReadAll("SELECT extension_name FROM duckdb_extensions() WHERE loaded");
  const loaded = new Set(reader.getRows().map((row) => String(row[0])));
  const probe = new rt.Client(null, null, connection) as unknown as { load(name: string): Promise<void> };
  for (const name of EXTENSIONS) {
    if (loaded.has(name)) continue;
    // the runtime's own loader: LOAD, else INSTALL (from the connection's extension_directory) and LOAD
    await (rt.Client.prototype as { load(this: unknown, name: string): Promise<void> }).load.call(probe, name);
    changed.push(`extension ${name} loaded`);
  }
  for (const setting of SETTINGS) {
    await connection.run(`SET ${setting} = true`);
    changed.push(setting);
  }
  return changed;
}

/** Stops a running statement with `interrupt()` at the deadline or on `cancel()`. The interrupt is repeated every 10 ms
 * until the call ends, as the Python driver's Watch does: a statement made of several DuckDB calls (a batched import) is
 * stopped at the next call when an interrupt arrives between two of them. */
class Watch {
  reason: "timeout" | "cancel" | null = null;
  private timer: NodeJS.Timeout | null = null;
  private repeat: NodeJS.Timeout | null = null;
  private readonly onAbort: () => void;

  constructor(private readonly context: ExecutionContext, private readonly connection: DuckDBConnectionLike) {
    this.onAbort = () => this.stop("cancel");
    if (context.timeoutMs !== null && context.timeoutMs !== undefined) {
      this.timer = setTimeout(() => this.stop("timeout"), context.timeoutMs);
    }
    if (context.signal.aborted) this.stop("cancel");
    else context.signal.addEventListener("abort", this.onAbort, { once: true });
  }

  private interrupt(): void {
    try {
      this.connection.interrupt();
    } catch {
      // the connection ended already
    }
  }

  private stop(reason: "timeout" | "cancel"): void {
    if (this.reason !== null) return;
    this.reason = reason;
    this.interrupt();
    this.repeat = setInterval(() => this.interrupt(), 10);
  }

  end(): void {
    if (this.timer !== null) clearTimeout(this.timer);
    if (this.repeat !== null) clearInterval(this.repeat);
    this.context.signal.removeEventListener("abort", this.onAbort);
  }
}

/** ROLLBACK after a stopped call. "no transaction is active" is the expected answer when
 * the runtime ended its transaction; an interrupt still pending on the connection fails the ROLLBACK itself, which is
 * tried again, three times at most (as DuckdbDriver.endAborted of the Java driver). Exported for the unit test. */
export async function endAborted(connection: DuckDBConnectionLike): Promise<void> {
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      await connection.run("ROLLBACK");
      return;
    } catch (error) {
      const lowered = String((error as Error)?.message ?? error).toLowerCase();
      if (lowered.includes("no transaction") || lowered.includes("not active") || lowered.includes("closed")) return;
    }
  }
}

export const driver: CoreVendorDriver = {
  descriptor(): Descriptor {
    return {
      vendor: VENDOR, driverVersion: VERSION, vdbcVersion: "0.1", vecdslRange: ">=1.0,<2.0",
      sdk: sdk(SDK_PACKAGE, SUPPORTED), conformance: "VDBC Execute",
    };
  },

  features(): DriverFeatures {
    return driverFeatures({ cancel: true, timeout: "vendor", windowedTotals: false, sessionSettings: SESSION_SETTINGS });
  },

  accepts(url: string): boolean {
    return url.startsWith(PREFIX) && url.length > PREFIX.length;
  },

  async open(url, options, env): Promise<Session> {
    if (!this.accepts(url)) {
      throw driverError("VN000", `not a DuckDB URL: ${JSON.stringify(url)} (vecdsl:duckdb::memory: or vecdsl:duckdb:<path>)`);
    }
    optionsCheck(options);
    // as the Python driver: the variable extensionDirectoryEnv names, else extensionDirectory; then the
    // variable of the generated program, where npm has no packaged extensions; else the runtime INSTALLs them
    let directory = options.extensionDirectory === undefined || options.extensionDirectory === null
      ? undefined : String(options.extensionDirectory);
    if (options.extensionDirectoryEnv) directory = env(String(options.extensionDirectoryEnv)) || directory;
    if (directory === undefined) directory = env(EXTENSIONS_VARIABLE) || undefined;
    const rt = runtime();
    const client = await rt.connect({ path: url.slice(PREFIX.length), readOnly: Boolean(options.readOnly ?? false), extensionDirectory: directory });
    return { owned: true, client: client.connection, runtimeClient: client, settings: [] };
  },

  async wrap(client, options): Promise<Session> {
    const rt = runtime();
    if (!isDuckDBConnection(client)) {
      throw driverError("VN004", `a DuckDB connection wraps a DuckDBConnection of ${SDK_PACKAGE}, not ${typeName(client)}`);
    }
    if (Object.keys(options).length > 0) {
      throw driverError("VN000", `a wrapped DuckDB connection takes no options, got ${JSON.stringify(Object.keys(options).sort())}`);
    }
    const changed = await adopt(rt, client);
    const adopted = new rt.Client(null, null, client);
    return { owned: false, client, runtimeClient: adopted, settings: changed };
  },

  async execute(session, plan, bindings, context): Promise<RawResult> {
    const rt = runtime();
    const connection = (session.runtimeClient as RuntimeClient).connection;
    const watch = new Watch(context, connection);
    let raw: unknown;
    try {
      raw = await ENV.run(context.env, () => plan.compiled(session.runtimeClient, bindings));
    } catch (failure) {
      if (failure instanceof rt.UnsupportedFeature) throw new RuntimeRefusal(failure.message, { cause: failure });
      if (watch.reason === "timeout") {
        throw driverError("VT000", `the statement exceeded its timeout of ${context.timeoutMs} ms (DuckDB: ${String((failure as Error)?.message ?? failure)})`, failure);
      }
      throw failure;
    } finally {
      watch.end();
      // After a call stopped at its deadline or by cancel(), roll back the transaction
      // the stopped runtime call may have left open (the race with the interrupt; endAborted in the Java driver); the
      // watch has ended, so no interrupt reaches this ROLLBACK.
      if (watch.reason !== null) await endAborted(connection);
    }
    return adapt(plan, raw);
  },

  translate(error: unknown): VendorFailure {
    const message = error instanceof Error ? error.message : String(error);
    const type = /^([A-Za-z ]+?) Error: /.exec(message)?.[1] ?? null;
    const lowered = message.toLowerCase();
    const vendorCode = type === null ? null : type.replace(/ /g, "");
    if (type === "Constraint" || lowered.includes("already exists") || lowered.includes("duplicate key")) {
      return { code: "VE002", transient: false, vendorCode, vendorMessage: message };
    }
    if (type === "Catalog" && (lowered.includes("does not exist") || lowered.includes("not found"))) {
      return { code: "VE003", transient: false, vendorCode, vendorMessage: message };
    }
    if (type === "Connection" || lowered.includes("connection disconnected") || lowered.includes("connection closed")) {
      return { code: "VN001", transient: true, vendorCode, vendorMessage: message };
    }
    return { code: "VE000", transient: false, vendorCode, vendorMessage: message };
  },

  /** A positive check of the client (SPEC 6.3, item 4): a trivial query answers. */
  async isValid(session): Promise<boolean> {
    try {
      await (session.client as DuckDBConnectionLike).runAndReadAll("SELECT 1");
      return true;
    } catch {
      return false;
    }
  },

  /** null: DuckDB is embedded, the SDK is the database (SPEC 7.1). */
  async serverVersion(): Promise<string | null> {
    return null;
  },

  async close(session): Promise<void> {
    if (session.owned) await (session.runtimeClient as RuntimeClient).close();
  },

  runtime(): RuntimeSupport {
    const module = runtime();
    return {
      libraries: [{ file: RUNTIME_FILE, source: runtimeSource as string, module }],
      require: (specifier: string) => require(specifier),
    };
  },
};

// ---------------------------------------------------------------- results

/** The runtime's return value in the shapes of SPEC 9.3. Only hits change (each JSON object holds the key field, `score`
 * (statements with a score) and the output fields; the vector fields are vectors when the statement asks for them), at
 * the top level of a ROWS statement and in the ROWS items of a BATCH statement. */
export function adapt(plan: StatementPlan, raw: unknown): RawResult {
  const node = plan.ir as IrNode;
  if (plan.kind === "ROWS") return hits(node, plan.collections, raw) as RawResult;
  if (plan.kind === "BATCH" && Array.isArray(raw)) {
    const children = ((node.$type === "BatchQuery" ? node.queries : node.methods) ?? []) as JsonValue[];
    return raw.map((item: unknown, i: number) => {
      const child = children[i];
      return i < children.length && isIrNode(child) && kindOf(child) === "ROWS" ? hits(child, plan.collections, item) : item;
    }) as RawResult;
  }
  return raw as RawResult;
}

function hits(node: IrNode, collections: Readonly<Record<string, CollectionInfo>>, raw: unknown): unknown {
  if (raw !== null && typeof raw === "object" && !Array.isArray(raw) && ("hits" in raw || "groups" in raw)) {
    const adapted: Record<string, unknown> = { ...(raw as Record<string, unknown>) };
    for (const member of ["hits", "groups"]) {
      if (Array.isArray(adapted[member])) adapted[member] = hits(node, collections, adapted[member]);
    }
    return adapted;
  }
  if (!Array.isArray(raw)) return raw;
  const own = node.collection;
  let collection = typeof own === "string" ? collections[own] : undefined;
  if (collection === undefined) collection = Object.values(collections)[0];
  const keyField = collection !== undefined ? collection.keyField : "id";
  const vectorNames = new Set(collection !== undefined ? Object.keys(collection.vectorFields) : []);
  const norm = node.$norm;
  const scored = isIrNode(norm) && "score" in norm;
  const withVectors = Boolean(node.withVectors);
  const candidate = (row: unknown): CandidateHit => {
    const fields: Record<string, JsonValue> = { ...(row as Record<string, JsonValue>) };
    // a search hit carries the key under "id", a record of get, scroll and sample under the key field
    const carried = scored ? "id" : keyField;
    const key = (fields[carried] ?? null) as string | number;
    delete fields[carried];
    let score: number | null = null;
    if (scored) {
      score = (fields.score ?? null) as number | null;
      delete fields.score;
    }
    if (!withVectors) return { key, score, fields };
    const vectors: Record<string, number[]> = {};
    for (const name of Object.keys(fields)) {
      if (vectorNames.has(name)) {
        vectors[name] = fields[name] as number[];
        delete fields[name];
      }
    }
    return { key, score, fields, vectors };
  };
  if (raw.length > 0 && raw.every((item) => item !== null && typeof item === "object" && "group" in item && "hits" in item)) {
    return raw.map((item: { group: JsonValue; hits: unknown[] }) => ({ group: item.group, hits: item.hits.map(candidate) }));
  }
  return raw.map(candidate);
}
