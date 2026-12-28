// @vecdsl/driver-milvus: the VDBC 0.1 vendor driver for Milvus (a server over gRPC), through @zilliz/milvus2-sdk-node.
// The TypeScript counterpart of vdbc-python/drivers/milvus.
//
// The driver implements the Driver SPI of @vecdsl/driver (SPEC 9.1). It runs the generated statement
// methods the core hands it in each plan; it holds no mapping from vecDSL to Milvus requests. The generated runtime
// library `vecdslMilvusRuntime.ts` ships in this package byte for byte as `vecdsl gen --target milvus --lang typescript`
// writes it (runtime/, checked by vdbc-typescript/drivers/tools/sync_runtime.mjs), compiled with the generated
// tsconfig's options into dist/runtime/; the core refuses to load a program whose generated runtime differs.
//
// Where the driver adds code, and why (everything else is the generated code and its runtime):
//
// | code | why |
// |---|---|
// | URL `vecdsl:milvus:<http or https URL>` and the options `tokenEnv`, `database`, `timeoutSeconds` | the generated program reads VECDSL_MILVUS_URI from the environment; a VDBC connection takes the endpoint from the URL, the token from the variable `tokenEnv` names (through the connection's resolver) and the logical database from `database` (SPEC 6.1, item 4; 6.3, item 1; 10) |
// | `vecdsl:milvus:lite:<file.db>` refused with VC007 | Milvus Lite is a process pymilvus starts for a `.db` URI; @zilliz/milvus2-sdk-node has no embedded mode |
// | the client is opened through the runtime's `connect`, with one attempt | the runtime records the endpoint, token and database there for its REST calls (server-side bulk import); its wait for a server that is still starting (VECDSL_CONNECT_TIMEOUT, 120 s by default) is not a connection's behaviour, so the driver makes one attempt and reports the failure |
// | `wrap`: the application's `MilvusClient` used as the runtime's client | the runtime's client is `MilvusClient`; nothing is changed on it (no session settings). A wrapped client was not opened through the runtime's `connect`, so a server-side bulk import (REST) on it raises the runtime's own error, as in Python |
// | hits: `id` and `score` taken out of each scored row; the key field out of each unscored row | the runtime returns `{id, score, <output fields>}` per search hit and `{<key field>: <key>, <output fields>}` per record of get, query and sample; the SPI wants `{key, score, fields}` (SPEC 9.3) |
// | `translate` | the runtime's `Milvus error <code>: <reason>` (its `ok()`: the status' error_code, else its numeric code) and the SDK's gRPC errors to VDBC codes, with that code or `gRPC <status>` as the vendor code, the message and the error unchanged (SPEC 8.3) |
// | `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
//
// Not offered, as in Python: cancellation (`features().cancel` false) and a vendor-enforced statement timeout
// (`features().timeout` "core"). Milvus has no operation that stops a running request; the SDK's per-call gRPC deadline
// is not passed by the generated runtime (its data calls run with the SDK's default, 24 hours), and closing the
// client's channel pool does not stop a call already sent: an insert of 50000 rows was applied in full both under a
// 30 ms client timeout and when the pool was closed 20 ms into the call.
// `timeoutSeconds` sets the SDK's `timeout` (its connect timeout and the default of the calls that take one), which
// bounds a request, not a statement.
import { AsyncLocalStorage } from "node:async_hooks";
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  RuntimeRefusal, driverError, driverFeatures, kindOf,
  type CandidateHit, type CollectionInfo, type CoreVendorDriver, type Descriptor, type DriverFeatures,
  type JsonValue, type RawResult, type RuntimeSupport, type SdkInfo, type Session, type StatementPlan, type VendorFailure,
} from "@vecdsl/driver";

/** An object node of the IR: plan.ir and the children of a BATCH plan are JSON (SPEC 9.3, D40). */
type IrNode = { [key: string]: JsonValue };
function isIrNode(value: unknown): value is IrNode {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export const VERSION = "0.1.0";
export const VENDOR = "milvus";
export const SDK_PACKAGE = "@zilliz/milvus2-sdk-node";
/** The range the generated TypeScript pins (package.json of the generated project). */
export const SUPPORTED = "~3.0.6";
/** The variable the driver reads the token from (`user:password` or an API key); `tokenEnv` names another one. The
 * generated programs of the repository connect without a token (the docker-compose server has no authentication). */
export const DEFAULT_TOKEN_ENV = "VECDSL_MILVUS_TOKEN";
/** Milvus error codes (merr): collection, partition, index and database not found (as the Python driver). */
export const MISSING_CODES = [100, 200, 700, 800];
/** Milvus error codes (merr): memory limit, request limit, rate limit and quota exceeded. */
export const TRANSIENT_CODES = [3, 4, 8, 9];
/** The status names (`error_code`) of the same failures, which the Node SDK puts first in the runtime's message. */
const MISSING_NAMES = ["CollectionNotExists", "IndexNotExist", "PartitionNotExists", "DatabaseNotExist", "DataNotExists"];
const TRANSIENT_NAMES = ["RateLimit", "ForceDeny", "MemoryQuotaExhausted", "DiskQuotaExhausted", "TimeTickLongDelay"];
/** gRPC status codes by number (grpc-js `status`). */
const GRPC_STATUS = ["OK", "CANCELLED", "UNKNOWN", "INVALID_ARGUMENT", "DEADLINE_EXCEEDED", "NOT_FOUND", "ALREADY_EXISTS",
  "PERMISSION_DENIED", "RESOURCE_EXHAUSTED", "FAILED_PRECONDITION", "ABORTED", "OUT_OF_RANGE", "UNIMPLEMENTED", "INTERNAL",
  "UNAVAILABLE", "DATA_LOSS", "UNAUTHENTICATED"];
/** The key types of the plan (CollectionInfo.keyType) that are integers. */
const INTEGRAL_KEY = /^(int|bigint|int64|integer|long)$/i;
const PREFIX = "vecdsl:milvus:";
const LITE = "lite:";
const OPTIONS = ["tokenEnv", "database", "timeoutSeconds"] as const;
const RUNTIME_FILE = "vecdslMilvusRuntime.ts";

const require = createRequire(import.meta.url);
const SOURCE_PATH = fileURLToPath(new URL(`../runtime/${RUNTIME_FILE}`, import.meta.url));
const COMPILED = "./runtime/vecdslMilvusRuntime.js";
// The runtime imports the shared result-shape module, which ships beside it (generator/common/shapes)
const SHAPES_FILE = "vecdslShapes.ts";
const SHAPES_PATH = fileURLToPath(new URL(`../runtime/${SHAPES_FILE}`, import.meta.url));
const COMPILED_SHAPES = "./runtime/vecdslShapes.js";

// ---------------------------------------------------------------- the SDK and the runtime library

/** The installed version of an npm package, resolved from the driver's folder (the core's lookup needs
 * `<package>/package.json` in the package's exports; @zilliz/milvus2-sdk-node has no exports map). */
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

/** npm's tilde range (`~3.0.6`: 3.0.6 up to, not including, 3.1.0); a pre-release is outside it. */
export function inTildeRange(version: string, range: string): boolean {
  const want = /^~(\d+)\.(\d+)\.(\d+)$/.exec(range);
  const have = /^(\d+)\.(\d+)\.(\d+)$/.exec(version);
  if (want === null || have === null) return false;
  return have[1] === want[1] && have[2] === want[2] && Number(have[3]) >= Number(want[3]);
}

function sdk(): SdkInfo {
  return { package: SDK_PACKAGE, installed: installedVersion(SDK_PACKAGE), supported: SUPPORTED };
}

/** The status object the Node SDK returns in each response (it reports most failures there, not by throwing). */
interface Status { error_code?: string | number; code?: number; reason?: string }
/** The parts of MilvusClient the driver uses. */
export interface MilvusClientLike {
  connectPromise?: Promise<unknown>;
  getVersion(): Promise<{ status?: Status; version?: string }>;
  showCollections(): Promise<{ status?: Status }>;
  closeConnection(): Promise<unknown>;
}
interface ClientConfig { address: string; token?: string; database?: string; timeout?: number }
interface Runtime {
  UnsupportedFeature: new (message?: string) => Error;
  connect(config: ClientConfig): Promise<MilvusClientLike>;
  env(name: string): string;
}

const ENV = new AsyncLocalStorage<(name: string) => string | undefined>();
let runtimeModule: Runtime | null = null;
let runtimeSource: string | null = null;
let shapesModule: unknown = null;

function normalized(text: string): string {
  return text.replace(/\r\n/g, "\n");
}

/** The installed SDK is checked before the runtime is loaded: outside the generated pin it is VN003 (SPEC 7.1). */
function checkSdk(): void {
  const installed = sdk().installed;
  if (installed === null) {
    throw driverError("VN003", `${SDK_PACKAGE} is not installed (the driver supports ${SDK_PACKAGE} ${SUPPORTED})`);
  }
  if (!inTildeRange(installed, SUPPORTED)) {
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
  const shapes = readFileSync(SHAPES_PATH, "utf8");
  if (stamp[SHAPES_FILE] !== createHash("sha256").update(normalized(shapes), "utf8").digest("hex")) {
    throw driverError("VI000", `the compiled runtime in dist/runtime was not built from runtime/${SHAPES_FILE}; run npm run build`);
  }
  const loaded = require(COMPILED) as Runtime;
  shapesModule = require(COMPILED_SHAPES);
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

/** The MilvusClient class. The package is CommonJS only (no exports map), so `import` gives the same class as `require`
 * and one instanceof check covers both. */
function milvusClass(): Function {
  return (require(SDK_PACKAGE) as { MilvusClient: Function }).MilvusClient;
}

/** The runtime's `connect` with one attempt: the runtime computes its deadline from VECDSL_CONNECT_TIMEOUT when it is
 * called, before its first await, so the variable is "0" for exactly that synchronous part of the call. The
 * process environment is restored before anything else runs. */
function connectOnce(rt: Runtime, config: ClientConfig): Promise<MilvusClientLike> {
  const had = Object.prototype.hasOwnProperty.call(process.env, "VECDSL_CONNECT_TIMEOUT");
  const previous = process.env.VECDSL_CONNECT_TIMEOUT;
  process.env.VECDSL_CONNECT_TIMEOUT = "0";
  try {
    return rt.connect(config);
  } finally {
    if (had) process.env.VECDSL_CONNECT_TIMEOUT = previous;
    else delete process.env.VECDSL_CONNECT_TIMEOUT;
  }
}

// ---------------------------------------------------------------- the driver

function optionsCheck(options: Readonly<Record<string, unknown>>): void {
  const unknown = Object.keys(options).filter((k) => !(OPTIONS as readonly string[]).includes(k)).sort();
  if (unknown.length > 0) {
    throw driverError("VN000", `unknown Milvus connection options ${JSON.stringify(unknown)}; known: ${JSON.stringify(OPTIONS)}`);
  }
}

function typeName(value: unknown): string {
  if (value === null) return "null";
  if (typeof value === "object") return (value as object).constructor?.name ?? "Object";
  return typeof value;
}

/** The message the driver refuses a Milvus Lite URL with (VC007). */
export function liteMessage(url: string): string {
  return `${url} names Milvus Lite, which only the Python driver offers: pymilvus starts Milvus Lite (the milvus-lite `
    + `package) for a .db file, and ${SDK_PACKAGE} has no embedded mode; connect to a Milvus server `
    + "(vecdsl:milvus:http://<host>:19530)";
}

/** True when a status says success (the runtime's `ok()` reads it the same way). */
function succeeded(status: Status | undefined): boolean {
  if (status === undefined || status === null) return true;
  const failed = (status.error_code !== undefined && status.error_code !== "Success" && status.error_code !== 0)
    || (status.code !== undefined && status.code !== 0);
  return !failed;
}

export const driver: CoreVendorDriver = {
  descriptor(): Descriptor {
    return {
      vendor: VENDOR, driverVersion: VERSION, vdbcVersion: "0.1", vecdslRange: ">=1.0,<2.0", sdk: sdk(),
      conformance: "VDBC Execute",
    };
  },

  features(): DriverFeatures {
    return driverFeatures({ cancel: false, timeout: "core", windowedTotals: false, sessionSettings: [], wideIntegers: "fields" });
  },

  /** The URL forms of the Python driver: a server URL, and Milvus Lite's `lite:<file.db>`, which `open` refuses. */
  accepts(url: string): boolean {
    const part = url.startsWith(PREFIX) ? url.slice(PREFIX.length) : "";
    if (part.startsWith(LITE)) return part.endsWith(".db") && part.length > LITE.length + ".db".length;
    return (part.startsWith("http://") || part.startsWith("https://")) && part.split("//", 2)[1] !== "";
  },

  async open(url, options, env): Promise<Session> {
    if (!this.accepts(url)) {
      throw driverError("VN000", `not a Milvus URL: ${JSON.stringify(url)} (vecdsl:milvus:http://<host>:19530)`);
    }
    optionsCheck(options);
    const part = url.slice(PREFIX.length);
    if (part.startsWith(LITE)) throw driverError("VC007", liteMessage(url));
    const rt = runtime();
    const config: ClientConfig = { address: part };
    if (options.database) config.database = String(options.database);
    const timeout = options.timeoutSeconds;
    if (timeout !== undefined && timeout !== null) config.timeout = Number(timeout) * 1000;
    // An unset variable means no token, as for the other drivers.
    const token = env(String(options.tokenEnv || DEFAULT_TOKEN_ENV));
    if (token) config.token = token;
    const client = await connectOnce(rt, config);
    return { owned: true, client, runtimeClient: client, settings: [] };
  },

  async wrap(client, options): Promise<Session> {
    runtime();
    if (!(client instanceof milvusClass())) {
      throw driverError("VN004", `a Milvus connection wraps a MilvusClient of ${SDK_PACKAGE}, not ${typeName(client)}`);
    }
    if (Object.keys(options).length > 0) {
      throw driverError("VN000", `a wrapped Milvus connection takes no options, got ${JSON.stringify(Object.keys(options).sort())}`);
    }
    return { owned: false, client, runtimeClient: client, settings: [] };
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
    const failure = (code: VendorFailure["code"], transient: boolean, vendorCode: string | null): VendorFailure =>
      ({ code, transient, vendorCode, vendorMessage: message });
    // the runtime's ok(): "Milvus error <error_code or code>: <reason>"
    const status = /^Milvus error ([^:\s]+): /.exec(message);
    if (status !== null) {
      const vendor = status[1] as string;
      const numeric = /^-?\d+$/.test(vendor) ? Number(vendor) : null;
      if (lowered.includes("should create connection first") || lowered.includes("closed channel")) return failure("VN001", true, vendor);
      if (numeric === 2 || vendor === "ConnectFailed" || lowered.includes("fail connecting") || lowered.includes("unavailable")) {
        return failure("VN000", true, vendor);
      }
      if (lowered.includes("deadline exceeded") || lowered.includes("timed out")) return failure("VT000", true, vendor);
      if ((numeric !== null && MISSING_CODES.includes(numeric)) || MISSING_NAMES.includes(vendor) || saysMissing(lowered)) {
        return failure("VE003", false, vendor);
      }
      if (lowered.includes("already exist") || lowered.includes("duplicate")) return failure("VE002", false, vendor);
      if ((numeric !== null && TRANSIENT_CODES.includes(numeric)) || TRANSIENT_NAMES.includes(vendor)
        || lowered.includes("rate limit") || lowered.includes("quota exceeded")) {
        return failure("VE001", true, vendor);
      }
      return failure("VE000", false, vendor);
    }
    const grpc = grpcStatus(error);
    if (grpc !== null) {
      // grpc-js's ServiceError ("14 UNAVAILABLE: No connection established ...")
      const vendor = `gRPC ${grpc}`;
      if (grpc === "UNAVAILABLE" || grpc === "CANCELLED") return failure("VN000", true, vendor);
      if (grpc === "DEADLINE_EXCEEDED") return failure("VT000", true, vendor);
      if (grpc === "NOT_FOUND") return failure("VE003", false, vendor);
      if (grpc === "ALREADY_EXISTS") return failure("VE002", false, vendor);
      if (grpc === "RESOURCE_EXHAUSTED" || grpc === "ABORTED") return failure("VE001", true, vendor);
      return failure("VE000", false, vendor);
    }
    const name = typeName(error);
    // generic-pool's refusal after closeConnection(): the client's channels are closed
    if (lowered.includes("pool is draining") || lowered.includes("channel has been shut down")) return failure("VN001", true, name);
    if (lowered.includes("already exist")) return failure("VE002", false, name);
    if (saysMissing(lowered)) return failure("VE003", false, name);
    return failure("VE000", false, name);
  },

  /** A positive check of the client (SPEC 6.3, item 4): the instance lists its collections. */
  async isValid(session): Promise<boolean> {
    try {
      return succeeded((await (session.client as MilvusClientLike).showCollections()).status);
    } catch {
      return false;
    }
  },

  /** The version the server reports (`getVersion()`, for example "2.6.15" or "v3.0.4", SPEC 7.1). */
  async serverVersion(session): Promise<string | null> {
    const response = await (session.client as MilvusClientLike).getVersion();
    return response.version === undefined || response.version === null ? null : String(response.version);
  },

  async close(session): Promise<void> {
    // the runtime keys its endpoint and server-version caches with WeakMaps, so nothing outlives the client (the
    // Python driver forgets them by id(), which a later client could reuse)
    if (session.owned) await (session.client as MilvusClientLike).closeConnection();
  },

  runtime(): RuntimeSupport {
    const module = runtime();
    return {
      libraries: [
        { file: RUNTIME_FILE, source: runtimeSource as string, module },
        { file: SHAPES_FILE, source: readFileSync(SHAPES_PATH, "utf8"), module: shapesModule },
      ],
      require: (specifier: string) => require(specifier),
    };
  },
};

// ---------------------------------------------------------------- errors

function saysMissing(lowered: string): boolean {
  return ["not found", "does not exist", "doesn't exist", "not exist"].some((words) => lowered.includes(words));
}

/** The status name of a grpc-js ServiceError (numeric `code` with `details` and `metadata`), or null. */
function grpcStatus(error: unknown): string | null {
  if (error === null || typeof error !== "object") return null;
  const { code, details } = error as { code?: unknown; details?: unknown };
  if (typeof code !== "number" || typeof details !== "string" || !Number.isInteger(code)) return null;
  return GRPC_STATUS[code] ?? String(code);
}

// ---------------------------------------------------------------- results

/** The runtime's return value in the shapes of SPEC 9.3. Only hits change, at the top level of a ROWS statement and in
 * the ROWS items of a BATCH statement. */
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
  const integral = collection !== undefined && INTEGRAL_KEY.test(collection.keyType);
  const vectorNames = new Set(collection !== undefined ? Object.keys(collection.vectorFields) : []);
  const norm = node.$norm;
  const scored = isIrNode(norm) && "score" in norm;
  const withVectors = Boolean(node.withVectors);
  const highlighted = Array.isArray(node.highlighted) && node.highlighted.length > 0;
  // a search hit carries the key under "id" (the runtime's hits()), a record of get, query and sample under the key field
  const [first, second] = scored ? ["id", keyField] : [keyField, "id"];
  const candidate = (row: unknown): CandidateHit => {
    const fields: Record<string, JsonValue> = { ...(row as Record<string, JsonValue>) };
    let key: string | number;
    if (first in fields) {
      key = fields[first] as string | number;
      delete fields[first];
    } else {
      key = (fields[second] ?? null) as string | number;
      delete fields[second];
    }
    // the Node SDK returns an Int64 primary key as a decimal string (int64 does not fit a JavaScript number); an Int64
    // key within Number.MAX_SAFE_INTEGER is the number pymilvus returns, a larger one stays a string
    if (integral && typeof key === "string" && /^-?\d+$/.test(key) && Number.isSafeInteger(Number(key))) key = Number(key);
    let score: number | null = null;
    if (scored) {
      score = (fields.score ?? null) as number | null;
      delete fields.score;
    }
    // the runtime puts a highlighting statement's fragments under "highlight" (MAPPING.md note 12)
    const highlight = highlighted ? fields.highlight : undefined;
    if (highlighted) delete fields.highlight;
    const marked = highlight === undefined ? {} : { highlight };
    if (!withVectors) return { key, score, fields, ...marked };
    const vectors: Record<string, number[]> = {};
    for (const name of Object.keys(fields)) {
      if (vectorNames.has(name)) {
        vectors[name] = fields[name] as number[];
        delete fields[name];
      }
    }
    return { key, score, fields, vectors, ...marked };
  };
  if (raw.length > 0 && raw.every((item) => item !== null && typeof item === "object" && "group" in item && "hits" in item)) {
    return raw.map((item: { group: JsonValue; hits: unknown[] }) => ({ group: item.group, hits: item.hits.map(candidate) }));
  }
  return raw.map(candidate);
}
