// @vecdsl/driver-qdrant: the VDBC 0.1 vendor driver for Qdrant (a server over REST), through @qdrant/js-client-rest.
// The TypeScript counterpart of vdbc-python/drivers/qdrant.
//
// The driver implements the Driver SPI of @vecdsl/driver (SPEC 9.1). It runs the generated statement
// methods the core hands it in each plan; it holds no mapping from vecDSL to Qdrant requests. The generated runtime
// library `vecdslQdrantRuntime.ts` ships in this package byte for byte as `vecdsl gen --target qdrant --lang typescript`
// writes it (runtime/, checked by vdbc-typescript/drivers/tools/sync_runtime.mjs), compiled with the generated
// tsconfig's options into dist/runtime/; the core refuses to load a program whose generated runtime differs.
//
// Where the driver adds code, and why (everything else is the generated code and its runtime):
//
// | code | why |
// |---|---|
// | URL `vecdsl:qdrant:<http or https URL>` and the options `apiKeyEnv`, `timeoutSeconds` | the generated program reads VECDSL_QDRANT_URI and VECDSL_QDRANT_API_KEY from the environment; a VDBC connection takes the endpoint from the URL and the key from the variable `apiKeyEnv` names, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10) |
// | `vecdsl:qdrant::memory:` and `vecdsl:qdrant:local:<folder>` refused with VC007 | they are qdrant-client's local mode, which exists in Python only: @qdrant/js-client-rest has no local mode |
// | `wrap`: the application's `QdrantClient` used as the runtime's client | the runtime's `Client` holds a `QdrantClient`; nothing is changed on it (no session settings) |
// | a closed mark on an owned client at `close` | QdrantClient has no close() and the runtime's `Client.close()` is a no-op; the mark makes a closed connection's client refuse `isValid` and the TCK probe, as the Vespa driver does |
// | hits: `id` and `score` taken out of each scored row; the key field out of each unscored row | the runtime returns `{id, score, <output fields>}` per search hit and `{<key field>: <key>, <output fields>}` per record of get, scroll and sample; the SPI wants `{key, score, fields}` (SPEC 9.3) |
// | `translate` | @qdrant/js-client-rest's errors to VDBC codes, with the HTTP status as the vendor code, the message (with the server's own error text) and the error unchanged (SPEC 8.3) |
// | `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
//
// Not offered, as in Python: cancellation (`features().cancel` false) and a vendor-enforced statement timeout
// (`features().timeout` "core"). Qdrant has no cancel operation, the client takes no AbortSignal per call, and an
// aborted request whose body reached the server is still applied. What the
// client offers is its per-request timeout (`timeoutSeconds`), which bounds each request of a statement, not the
// statement: a request that times out is VT000, a refused connection VN000, a connect timeout VT001 (SPEC 8.2).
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
export const VENDOR = "qdrant";
export const SDK_PACKAGE = "@qdrant/js-client-rest";
/** The range the generated TypeScript pins (package.json of the generated project). */
export const SUPPORTED = "~1.20.0";
/** The variable the generated programs read the API key from; `apiKeyEnv` names another one. */
export const DEFAULT_API_KEY_ENV = "VECDSL_QDRANT_API_KEY";
/** The mark an owned client gets when its connection is closed: `client[CLOSED] === true`. */
export const CLOSED: unique symbol = Symbol.for("vecdsl.driver.closed");
const PREFIX = "vecdsl:qdrant:";
const LOCAL = "local:";
const OPTIONS = ["apiKeyEnv", "timeoutSeconds"] as const;
const RUNTIME_FILE = "vecdslQdrantRuntime.ts";

const require = createRequire(import.meta.url);
const SOURCE_PATH = fileURLToPath(new URL(`../runtime/${RUNTIME_FILE}`, import.meta.url));
const COMPILED = "./runtime/vecdslQdrantRuntime.js";
// the shared result-shape module the runtime imports ships in this package too (SPEC 9.1), as in MongoDB
const SHAPES_FILE = "vecdslShapes.ts";
const SHAPES_PATH = fileURLToPath(new URL(`../runtime/${SHAPES_FILE}`, import.meta.url));
const COMPILED_SHAPES = "./runtime/vecdslShapes.js";

// ---------------------------------------------------------------- the SDK and the runtime library

/** The installed version of an npm package, resolved from the driver's folder (the core's lookup needs
 * `<package>/package.json` in the package's exports, which @qdrant/js-client-rest does not list). */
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

/** npm's tilde range (`~1.20.0`: 1.20.0 up to, not including, 1.21.0); a pre-release is outside it. */
export function inTildeRange(version: string, range: string): boolean {
  const want = /^~(\d+)\.(\d+)\.(\d+)$/.exec(range);
  const have = /^(\d+)\.(\d+)\.(\d+)$/.exec(version);
  if (want === null || have === null) return false;
  return have[1] === want[1] && have[2] === want[2] && Number(have[3]) >= Number(want[3]);
}

function sdk(): SdkInfo {
  return { package: SDK_PACKAGE, installed: installedVersion(SDK_PACKAGE), supported: SUPPORTED };
}

/** The parts of the generated runtime the driver uses (vecdslQdrantRuntime.ts). */
interface QdrantClientLike {
  getCollections(): Promise<{ collections: unknown[] }>;
  versionInfo(): Promise<{ version?: string }>;
  [CLOSED]?: boolean;
}
interface RuntimeClient {
  readonly qdrant: QdrantClientLike;
  close(): Promise<void>;
}
interface Runtime {
  UnsupportedFeature: new (message?: string) => Error;
  Client: new (qdrant: unknown) => RuntimeClient;
  connect(args: { uri: string; api_key?: string; timeout?: number }): Promise<RuntimeClient>;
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

/** The QdrantClient classes an application may hold: the package is published as CommonJS (`require`, what the
 * compiled runtime loads) and as an ES module (`import`), two distinct classes of one version. */
let clientClasses: Promise<Function[]> | null = null;
function qdrantClasses(): Promise<Function[]> {
  if (clientClasses === null) {
    clientClasses = (async () => {
      const classes: Function[] = [(require(SDK_PACKAGE) as { QdrantClient: Function }).QdrantClient];
      try {
        const esm = (await import(SDK_PACKAGE)) as { QdrantClient?: Function };
        if (esm.QdrantClient !== undefined && !classes.includes(esm.QdrantClient)) classes.push(esm.QdrantClient);
      } catch {
        // the CommonJS class alone
      }
      return classes;
    })();
  }
  return clientClasses;
}

// ---------------------------------------------------------------- the driver

function optionsCheck(options: Readonly<Record<string, unknown>>): void {
  const unknown = Object.keys(options).filter((k) => !(OPTIONS as readonly string[]).includes(k)).sort();
  if (unknown.length > 0) {
    throw driverError("VN000", `unknown Qdrant connection options ${JSON.stringify(unknown)}; known: ${JSON.stringify(OPTIONS)}`);
  }
}

function typeName(value: unknown): string {
  if (value === null) return "null";
  if (typeof value === "object") return (value as object).constructor?.name ?? "Object";
  return typeof value;
}

/** The message the driver refuses qdrant-client's local-mode URLs with (VC007). */
export function localModeMessage(url: string): string {
  return `${url} names qdrant-client's local mode, which only the Python driver offers: ${SDK_PACKAGE} has no local mode; `
    + "connect to a Qdrant server (vecdsl:qdrant:http://<host>:6333)";
}

export const driver: CoreVendorDriver = {
  descriptor(): Descriptor {
    return {
      vendor: VENDOR, driverVersion: VERSION, vdbcVersion: "0.1", vecdslRange: ">=1.0,<2.0", sdk: sdk(),
      conformance: "VDBC Execute",
    };
  },

  features(): DriverFeatures {
    return driverFeatures({ cancel: false, timeout: "core", windowedTotals: false, sessionSettings: [], wideIntegers: "all" });
  },

  /** The URL forms of the Python driver: a server URL, and the two local-mode forms, which `open` refuses. */
  accepts(url: string): boolean {
    const part = url.startsWith(PREFIX) ? url.slice(PREFIX.length) : "";
    return part === ":memory:" || part.startsWith("http://") || part.startsWith("https://")
      || (part.startsWith(LOCAL) && part.length > LOCAL.length);
  },

  async open(url, options, env): Promise<Session> {
    if (!this.accepts(url)) {
      throw driverError("VN000", `not a Qdrant URL: ${JSON.stringify(url)} (vecdsl:qdrant:http://<host>:6333)`);
    }
    optionsCheck(options);
    const part = url.slice(PREFIX.length);
    if (part === ":memory:" || part.startsWith(LOCAL)) throw driverError("VC007", localModeMessage(url));
    const rt = runtime();
    const timeout = options.timeoutSeconds;
    // An unset variable means no key, as in the generated programs (process.env) and in the Python driver.
    const apiKey = env(String(options.apiKeyEnv || DEFAULT_API_KEY_ENV)) || undefined;
    const args: { uri: string; api_key?: string; timeout?: number } = { uri: part };
    if (apiKey !== undefined) args.api_key = apiKey;
    if (timeout !== undefined && timeout !== null) args.timeout = Number(timeout);
    const client = await rt.connect(args);
    return { owned: true, client: client.qdrant, runtimeClient: client, settings: [] };
  },

  async wrap(client, options): Promise<Session> {
    const rt = runtime();
    const classes = await qdrantClasses();
    if (!classes.some((klass) => client instanceof klass)) {
      throw driverError("VN004", `a Qdrant connection wraps a QdrantClient of ${SDK_PACKAGE}, not ${typeName(client)}`);
    }
    if (Object.keys(options).length > 0) {
      throw driverError("VN000", `a wrapped Qdrant connection takes no options, got ${JSON.stringify(Object.keys(options).sort())}`);
    }
    return { owned: false, client, runtimeClient: new rt.Client(client), settings: [] };
  },

  async execute(session, plan, bindings, context): Promise<RawResult> {
    const rt = runtime();
    let raw: unknown;
    try {
      raw = await ENV.run(context.env, () => plan.compiled(session.runtimeClient, bindings));
    } catch (failure) {
      if (failure instanceof rt.UnsupportedFeature) throw new RuntimeRefusal(failure.message, { cause: failure });
      throw withServerText(failure);
    }
    return adapt(plan, raw);
  },

  translate(error: unknown): VendorFailure {
    const failure = withServerText(error);
    const message = failure instanceof Error ? failure.message : String(failure);
    const lowered = message.toLowerCase();
    const status = httpStatus(failure);
    if (status !== null) {
      const vendorCode = `HTTP ${status}`;
      if (status === 404) return { code: "VE003", transient: false, vendorCode, vendorMessage: message };
      if (status === 409 || (status === 400 && lowered.includes("already exists"))) {
        return { code: "VE002", transient: false, vendorCode, vendorMessage: message };
      }
      if ([429, 502, 503, 504].includes(status)) return { code: "VE001", transient: true, vendorCode, vendorMessage: message };
      if (status === 408) return { code: "VT000", transient: true, vendorCode, vendorMessage: message };
      return { code: "VE000", transient: false, vendorCode, vendorMessage: message };
    }
    const name = typeName(failure);
    if (name === "QdrantClientTimeoutError") {
      // the client's per-request timeout (an AbortSignal): the request was sent and got no answer in time
      return { code: "VT000", transient: true, vendorCode: name, vendorMessage: message };
    }
    const network = networkCode(failure);
    if (network !== null) {
      const vendorCode = `${name} (${network})`;
      if (network === "UND_ERR_CONNECT_TIMEOUT" || network === "ETIMEDOUT") {
        return { code: "VT001", transient: true, vendorCode, vendorMessage: message };
      }
      if (network === "ECONNRESET" || network === "UND_ERR_SOCKET" || network === "EPIPE") {
        return { code: "VN001", transient: true, vendorCode, vendorMessage: message };
      }
      return { code: "VN000", transient: true, vendorCode, vendorMessage: message };
    }
    if (lowered.includes("already exists")) return { code: "VE002", transient: false, vendorCode: name, vendorMessage: message };
    if (lowered.includes("not found") || lowered.includes("does not exist") || lowered.includes("doesn't exist")) {
      return { code: "VE003", transient: false, vendorCode: name, vendorMessage: message };
    }
    return { code: "VE000", transient: false, vendorCode: name, vendorMessage: message };
  },

  /** A positive check of the client (SPEC 6.3, item 4): the server lists collections. */
  async isValid(session): Promise<boolean> {
    const client = session.client as QdrantClientLike;
    if (client[CLOSED] === true) return false;
    try {
      await client.getCollections();
      return true;
    } catch {
      return false;
    }
  },

  /** The server's version (`GET /`, SPEC 7.1). */
  async serverVersion(session): Promise<string | null> {
    const info = await (session.client as QdrantClientLike).versionInfo();
    return info.version === undefined ? null : String(info.version);
  },

  async close(session): Promise<void> {
    if (!session.owned) return;
    await (session.runtimeClient as RuntimeClient).close();
    // QdrantClient has no close() (its keep-alive sockets close after 10 s idle); the mark makes a closed connection's
    // client invalid (as for Vespa)
    (session.client as QdrantClientLike)[CLOSED] = true;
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

interface ApiErrorLike extends Error {
  status?: number;
  data?: { status?: { error?: string } | string } | null;
}

const ENRICHED = new WeakSet<object>();

/** @qdrant/js-client-rest's ApiError carries only the HTTP status text as its message ("Not Found"); the server's own
 * explanation is in `data.status.error`. The driver appends it to the message once, on the same error object, so the
 * message VDBC keeps verbatim (SPEC 8.3) says what the server said. */
export function withServerText(error: unknown): unknown {
  if (!(error instanceof Error) || ENRICHED.has(error)) return error;
  const data = (error as ApiErrorLike).data;
  const text = data !== null && typeof data === "object"
    ? (typeof data.status === "object" && data.status !== null ? data.status.error : typeof data.status === "string" ? data.status : undefined)
    : undefined;
  if (typeof text === "string" && text !== "" && !error.message.includes(text)) {
    error.message = `${error.message}: ${text}`;
  }
  ENRICHED.add(error);
  return error;
}

/** The HTTP status of an ApiError (`status`), or of a QdrantClientUnexpectedResponseError ("Unexpected Response: 404
 * (Not Found)" in its message); null for anything else. */
function httpStatus(error: unknown): number | null {
  if (error === null || typeof error !== "object") return null;
  const status = (error as ApiErrorLike).status;
  if (typeof status === "number" && Number.isInteger(status)) return status;
  const name = typeName(error);
  if (name === "QdrantClientResourceExhaustedError") return 429;
  const match = /^Unexpected Response: (\d{3})/.exec(String((error as Error).message ?? ""));
  return match ? Number(match[1]) : null;
}

/** The network error code under a failed fetch (undici's `TypeError: fetch failed` with `cause`, possibly an
 * AggregateError of one error per address), or null. */
function networkCode(error: unknown): string | null {
  const seen = new Set<unknown>();
  const pending: unknown[] = [error];
  while (pending.length > 0 && seen.size < 12) {
    const current = pending.shift();
    if (current === null || typeof current !== "object" || seen.has(current)) continue;
    seen.add(current);
    const code = (current as { code?: unknown }).code;
    if (typeof code === "string" && /^(E[A-Z]+|UND_ERR_[A-Z_]+)$/.test(code)) return code;
    pending.push((current as { cause?: unknown }).cause);
    const errors = (current as { errors?: unknown }).errors;
    if (Array.isArray(errors)) pending.push(...errors);
  }
  if (error instanceof TypeError && error.message === "fetch failed") return "fetch failed";
  return null;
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
  const vectorNames = new Set(collection !== undefined ? Object.keys(collection.vectorFields) : []);
  const norm = node.$norm;
  const scored = isIrNode(norm) && "score" in norm;
  const withVectors = Boolean(node.withVectors);
  // a search hit carries the key under "id" (the runtime's hits()), a record of get, scroll and sample under the key field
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
