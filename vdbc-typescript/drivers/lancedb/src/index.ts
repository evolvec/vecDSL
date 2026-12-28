// @vecdsl/driver-lancedb: the VDBC 0.1 vendor driver for LanceDB OSS (embedded: a database folder or an object-store
// URI), through @lancedb/lancedb. The TypeScript counterpart of vdbc-python/drivers/lancedb.
//
// The driver implements the Driver SPI of @vecdsl/driver (SPEC 9.1). It runs the generated statement
// methods the core hands it in each plan; it holds no mapping from vecDSL to LanceDB calls. The generated runtime
// library `vecdslLancedbRuntime.ts` ships in this package byte for byte as `vecdsl gen --target lancedb --lang
// typescript` writes it (runtime/, checked by vdbc-typescript/drivers/tools/sync_runtime.mjs), compiled with the
// generated tsconfig's options into dist/runtime/; the core refuses to load a program whose generated runtime
// differs (SPEC 9.1).
//
// Where the driver adds code, and why (everything else is the generated code and its runtime):
//
// | code | why |
// |---|---|
// | URL `vecdsl:lancedb:<folder or URI>` and the option `readConsistencySeconds` | the generated program reads VECDSL_LANCEDB_URI from the environment and passes `interval` 0; a VDBC connection takes both from the URL and the options (SPEC 6.1, item 4; 6.3) |
// | `wrap`: the runtime's `Client` built over the application's `Connection` | the runtime has no constructor that adopts a connection; the adopted connection serves the root database (its URI read from `display()`), and the runtime opens the logical databases (sub-folders) itself; no session setting is changed (SPEC 6.3, item 3) |
// | hits: `id` and `score` taken out of each row | the runtime returns `{id: <key>, score, <output fields>}` per hit (the key under `id` whatever the key field is called); the SPI wants `{key, score, fields}` (SPEC 9.3) |
// | `translate` | LanceDB's errors to VDBC codes, the message and the error unchanged (SPEC 8.3) |
// | `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
//
// Not offered, as in the Python driver: cancellation (`features().cancel` false: a LanceDB call cannot be stopped once
// it runs) and a vendor-enforced timeout (`features().timeout` is "core": the core stops waiting at the deadline,
// rejects with VT000 and lets the call finish in the background before the connection runs anything else).
import { AsyncLocalStorage } from "node:async_hooks";
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  RuntimeRefusal, driverError, driverFeatures, kindOf,
  type CandidateHit, type CollectionInfo, type CoreVendorDriver, type Descriptor, type DriverFeatures,
  type JsonValue, type RawResult, type SdkInfo, type RuntimeSupport, type Session, type StatementPlan, type VendorFailure,
} from "@vecdsl/driver";

/** An object node of the IR: plan.ir and the children of a BATCH plan are JSON (SPEC 9.3, D40). */
type IrNode = { [key: string]: JsonValue };
function isIrNode(value: unknown): value is IrNode {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export const VERSION = "0.1.0";
export const VENDOR = "lancedb";
export const SDK_PACKAGE = "@lancedb/lancedb";
/** The range the generated TypeScript pins (package.json of the generated project). */
export const SUPPORTED = "~0.41.0";
/** The Arrow package the generated runtime builds its schemas with, in the generated pin. */
export const ARROW_PACKAGE = "apache-arrow";
export const ARROW_SUPPORTED = "~21.2.0";
const PREFIX = "vecdsl:lancedb:";
const OPTIONS = ["readConsistencySeconds"] as const;
const RUNTIME_FILE = "vecdslLancedbRuntime.ts";

const require = createRequire(import.meta.url);
const SOURCE_PATH = fileURLToPath(new URL(`../runtime/${RUNTIME_FILE}`, import.meta.url));
const COMPILED = "./runtime/vecdslLancedbRuntime.js";
// The runtime imports the shared result-shape module, which ships beside it (generator/common/shapes)
const SHAPES_FILE = "vecdslShapes.ts";
const SHAPES_PATH = fileURLToPath(new URL(`../runtime/${SHAPES_FILE}`, import.meta.url));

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


/** The parts of @lancedb/lancedb's Connection the driver uses. */
interface ConnectionLike {
  display(): string;
  tableNames(): Promise<string[]>;
  isOpen(): boolean;
  close(): void;
}
/** The parts of the generated runtime the driver uses (vecdslLancedbRuntime.ts). */
interface RuntimeClient {
  readonly uri: string;
  db(database?: string | null): Promise<ConnectionLike>;
  forget(database: string): void;
  close(): Promise<void>;
}
interface Runtime {
  UnsupportedFeature: new (message?: string) => Error;
  Client: new (uri: string, interval: number) => RuntimeClient;
  connect(options: { uri: string; interval?: number }): Promise<RuntimeClient>;
  env(name: string): string;
}

const ENV = new AsyncLocalStorage<(name: string) => string | undefined>();
let runtimeModule: Runtime | null = null;
let runtimeSource: string | null = null;

function normalized(text: string): string {
  return text.replace(/\r\n/g, "\n");
}

/** True when `version` is in the tilde range `~major.minor.patch` (npm's semantics, no prerelease). */
export function inTilde(version: string, range: string): boolean {
  const want = /^~(\d+)\.(\d+)\.(\d+)$/.exec(range);
  const have = /^(\d+)\.(\d+)\.(\d+)$/.exec(version);
  if (want === null || have === null) return false;
  return have[1] === want[1] && have[2] === want[2] && Number(have[3]) >= Number(want[3]);
}

/** The installed SDK and Arrow are checked before the runtime is loaded: outside the generated pins it is VN003 (SPEC
 * 7.1). */
function checkSdk(): void {
  for (const [name, range] of [[SDK_PACKAGE, SUPPORTED], [ARROW_PACKAGE, ARROW_SUPPORTED]] as const) {
    const installed = installedVersion(name);
    if (installed === null) throw driverError("VN003", `${name} is not installed (the driver supports ${name} ${range})`);
    if (!inTilde(installed, range)) {
      throw driverError("VN003", `${name} ${installed} is not supported (the driver supports ${name} ${range})`);
    }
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
  if (stamp[SHAPES_FILE] !== createHash("sha256").update(normalized(readFileSync(SHAPES_PATH, "utf8")), "utf8").digest("hex")) {
    throw driverError("VI000", `the compiled runtime in dist/runtime was not built from runtime/${SHAPES_FILE}; run npm run build`);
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
    throw driverError("VN000", `unknown LanceDB connection options ${JSON.stringify(unknown)}; known: ${JSON.stringify(OPTIONS)}`);
  }
}

function interval(options: Readonly<Record<string, unknown>>): number {
  return Number(options.readConsistencySeconds ?? 0);
}

function isConnection(client: unknown): client is ConnectionLike {
  const api = require(SDK_PACKAGE) as { Connection: abstract new (...args: never[]) => unknown };
  return client instanceof api.Connection;
}

function typeName(value: unknown): string {
  if (value === null) return "null";
  if (typeof value === "object") return (value as object).constructor?.name ?? "Object";
  return typeof value;
}

/** The URI of an application's connection: @lancedb/lancedb has no `uri` property, `display()` names it
 * (`ListingDatabase(uri=<uri>, read_consistency_interval=...)`). */
export function uriOf(connection: ConnectionLike): string {
  const shown = connection.display();
  const match = /\buri=(.*?)(?:, read_consistency_interval=|\)$)/.exec(shown);
  if (match === null) throw driverError("VN004", `the URI of the LanceDB connection cannot be read from ${JSON.stringify(shown)}`);
  return match[1] as string;
}

/** The logical databases the runtime client opened (its private map; "" is the root database). */
function connections(client: RuntimeClient): Map<string, ConnectionLike> {
  return (client as unknown as { connections: Map<string, ConnectionLike> }).connections;
}

export const driver: CoreVendorDriver = {
  descriptor(): Descriptor {
    return {
      vendor: VENDOR, driverVersion: VERSION, vdbcVersion: "0.1", vecdslRange: ">=1.0,<2.0",
      sdk: sdk(SDK_PACKAGE, SUPPORTED), conformance: "VDBC Execute", nodeMin: "22",
    };
  },

  features(): DriverFeatures {
    return driverFeatures({ cancel: false, timeout: "core", windowedTotals: false, sessionSettings: [] });
  },

  accepts(url: string): boolean {
    return url.startsWith(PREFIX) && url.length > PREFIX.length;
  },

  async open(url, options): Promise<Session> {
    if (!this.accepts(url)) throw driverError("VN000", `not a LanceDB URL: ${JSON.stringify(url)} (vecdsl:lancedb:<folder or URI>)`);
    optionsCheck(options);
    const rt = runtime();
    const client = await rt.connect({ uri: url.slice(PREFIX.length), interval: interval(options) });
    return { owned: true, client: await client.db(), runtimeClient: client, settings: [] };
  },

  async wrap(client, options): Promise<Session> {
    const rt = runtime();
    if (!isConnection(client)) {
      throw driverError("VN004", `a LanceDB connection wraps a Connection of ${SDK_PACKAGE}, not ${typeName(client)}`);
    }
    optionsCheck(options);
    const adopted = await rt.connect({ uri: uriOf(client), interval: interval(options) });
    connections(adopted).set("", client);
    return { owned: false, client, runtimeClient: adopted, settings: [] };
  },

  async execute(session, plan, bindings, context): Promise<RawResult> {
    const rt = runtime();
    let raw: unknown;
    try {
      raw = await ENV.run(context.env, () => plan.compiled(session.runtimeClient, bindings));
    } catch (failure) {
      if (failure instanceof rt.UnsupportedFeature) throw new RuntimeRefusal(failure.message, { cause: failure });
      throw failure;
    }
    return adapt(plan, raw);
  },

  translate(error: unknown): VendorFailure {
    const message = error instanceof Error ? error.message : String(error);
    const lowered = message.toLowerCase();
    const code = (error as { code?: unknown } | null)?.code;
    const vendorCode = typeof code === "string" ? code : null;
    if (lowered.includes("already exists") || lowered.includes("duplicate")) {
      return { code: "VE002", transient: false, vendorCode, vendorMessage: message };
    }
    if (code === "ENOENT" || lowered.includes("not found") || lowered.includes("does not exist")) {
      return { code: "VE003", transient: false, vendorCode, vendorMessage: message };
    }
    if (lowered.includes("connection is closed")) return { code: "VN001", transient: true, vendorCode, vendorMessage: message };
    return { code: "VE000", transient: false, vendorCode, vendorMessage: message };
  },

  /** A positive check of the client (SPEC 6.3, item 4): the database lists its tables. */
  async isValid(session): Promise<boolean> {
    try {
      await (session.client as ConnectionLike).tableNames();
      return true;
    } catch {
      return false;
    }
  },

  /** null: LanceDB OSS is embedded, the SDK is the database (SPEC 7.1). */
  async serverVersion(): Promise<string | null> {
    return null;
  },

  async close(session): Promise<void> {
    const client = session.runtimeClient as RuntimeClient;
    if (session.owned) {
      await client.close();
      return;
    }
    for (const name of [...connections(client).keys()].filter((n) => n !== "")) client.forget(name);
  },

  runtime(): RuntimeSupport {
    const module = runtime();
    return {
      libraries: [{ file: RUNTIME_FILE, source: runtimeSource as string, module },
        { file: SHAPES_FILE, source: readFileSync(SHAPES_PATH, "utf8"), module: require("./runtime/vecdslShapes.js") as unknown }],
      require: (specifier: string) => require(specifier),
    };
  },
};

// ---------------------------------------------------------------- results

/** The runtime's return value in the shapes of SPEC 9.3. Only hits change (each row holds the key under `id` whatever the key
 * field is called, `score` (statements with a score) and the output fields; the vector fields are vectors when the statement asks for them), at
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
  const vectorNames = new Set(collection !== undefined ? Object.keys(collection.vectorFields) : []);
  const norm = node.$norm;
  const scored = isIrNode(norm) && "score" in norm;
  const withVectors = Boolean(node.withVectors);
  const candidate = (row: unknown): CandidateHit => {
    const fields: Record<string, JsonValue> = { ...(row as Record<string, JsonValue>) };
    const key = (fields.id ?? null) as string | number;
    delete fields.id;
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
