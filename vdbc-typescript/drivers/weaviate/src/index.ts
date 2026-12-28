// @vecdsl/driver-weaviate: the VDBC 0.1 vendor driver for Weaviate (a server over HTTP and gRPC), through
// @weaviate/node, the package the generated TypeScript imports. The TypeScript counterpart of
// vdbc-python/drivers/weaviate.
//
// The driver implements the Driver SPI of @vecdsl/driver (SPEC 9.1). It runs the generated statement
// methods the core hands it in each plan; it holds no mapping from vecDSL to Weaviate requests. The generated runtime
// library `vecdslWeaviateRuntime.ts` ships in this package byte for byte as `vecdsl gen --target weaviate --lang
// typescript` writes it (runtime/, checked by vdbc-typescript/drivers/tools/sync_runtime.mjs), compiled with the
// generated tsconfig's options into dist/runtime/; the core refuses to load a program whose generated runtime
// differs.
//
// Where the driver adds code, and why (everything else is the generated code and its runtime):
//
// | code | why |
// |---|---|
// | URL `vecdsl:weaviate:<http or https URL>` and the options `grpcPort`, `apiKeyEnv`, `timeoutSeconds` | the generated program reads VECDSL_WEAVIATE_URI and VECDSL_WEAVIATE_GRPC_PORT from the environment; a VDBC connection takes the HTTP endpoint from the URL, the gRPC port from `grpcPort` (default 50051, on the URL's host) and an API key from the variable `apiKeyEnv` names, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10), as the Python driver |
// | `connect` with one attempt | the runtime's `connect` retries for up to 120 s (`VECDSL_CONNECT_TIMEOUT`) to wait for a server that is still starting, which is not a connection's behaviour; the driver calls it with that variable at 0 for the one synchronous step in which the runtime reads it, so the runtime makes its `connectToCustom` call once and records the endpoint in its own table for its REST calls |
// | `wrap`: the application's `WeaviateClient` used as the runtime's client | the runtime's client type is `WeaviateClient`; nothing is changed on it (no session settings). The runtime's REST calls need the client's endpoint in the runtime's table, which the runtime keeps private and fills only in `connect`: the driver runs the runtime's `connect` once with `connectToCustom` answering the application's client, so the table gets the client's HTTP endpoint (`getConnectionDetails()`) and bearer token |
// | a closed mark on an owned client at `close`, and a gRPC probe in `isValid` | after `close()` a WeaviateClient still answers over REST (only its gRPC channel is shut down), so `isValid` asks both: the meta endpoint over REST and an aggregate over gRPC whose class does not exist (the server's "could not find class" is an answer, a shut-down channel is not) |
// | hits: `id` and `score` taken out of each scored row; the key field out of each unscored row | the runtime returns `{id, score, <output fields>}` per search hit and `{<key field>: <key>, <output fields>}` per object of get, scroll and sample; the SPI wants `{key, score, fields}` (SPEC 9.3) |
// | `translate` | @weaviate/node's errors (HTTP status, gRPC query errors with their status, start-up, timeout, a shut-down channel), the runtime's REST failures (`<method> <path> failed with <status>`) and fetch's network errors to VDBC codes, the message and the error unchanged (SPEC 8.3) |
// | `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
//
// Not offered, as in Python: cancellation (`features().cancel` false) and a vendor-enforced statement timeout
// (`features().timeout` "core"). Weaviate has no operation that stops a running query or batch, and the runtime passes no
// AbortSignal to the SDK. What Weaviate offers is the client's per-request timeout (`timeoutSeconds`, the runtime's
// `timeout: { query, insert }`), which bounds each request of a statement, not the statement. The driver runs each
// statement inside the runtime's STOP with the execution's signal: when the core abandons or
// cancels a statement, the runtime's batch loops (insert, import, upsert, the existence check) send no further request,
// so a long import ends at its next batch instead of holding the connection to its end.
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
export const VENDOR = "weaviate";
export const SDK_PACKAGE = "@weaviate/node";
/** The range the generated TypeScript pins (package.json of the generated project). */
export const SUPPORTED = "~3.15.3";
/** The gRPC port of the generated programs (VECDSL_WEAVIATE_GRPC_PORT) and of the docker-compose file. */
export const DEFAULT_GRPC_PORT = 50051;
/** The variable the driver reads an API key from; `apiKeyEnv` names another one. An unset variable means no key. */
export const DEFAULT_API_KEY_ENV = "VECDSL_WEAVIATE_API_KEY";
/** The mark an owned client gets when its connection is closed: `client[CLOSED] === true`. */
export const CLOSED: unique symbol = Symbol.for("vecdsl.driver.closed");
/** The class the gRPC probe of `isValid` aggregates over; Weaviate answers that it does not exist. */
export const PROBE_CLASS = "VecdslVdbcValidityProbe";
const PREFIX = "vecdsl:weaviate:";
const OPTIONS = ["grpcPort", "apiKeyEnv", "timeoutSeconds"] as const;
const RUNTIME_FILE = "vecdslWeaviateRuntime.ts";
const REST_FAILURE = /^[A-Z]+ \S+ failed with (\d{3}):/;

const require = createRequire(import.meta.url);
const SOURCE_PATH = fileURLToPath(new URL(`../runtime/${RUNTIME_FILE}`, import.meta.url));
const COMPILED = "./runtime/vecdslWeaviateRuntime.js";
// The runtime imports the shared result-shape module, which ships beside it (generator/common/shapes)
const SHAPES_FILE = "vecdslShapes.ts";
const SHAPES_PATH = fileURLToPath(new URL(`../runtime/${SHAPES_FILE}`, import.meta.url));
const COMPILED_SHAPES = "./runtime/vecdslShapes.js";

// ---------------------------------------------------------------- the SDK and the runtime library

/** The installed version of an npm package, resolved from the driver's folder. */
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

/** npm's tilde range (`~3.15.3`: 3.15.3 up to, not including, 3.16.0); a pre-release is outside it. */
export function inTildeRange(version: string, range: string): boolean {
  const want = /^~(\d+)\.(\d+)\.(\d+)$/.exec(range);
  const have = /^(\d+)\.(\d+)\.(\d+)$/.exec(version);
  if (want === null || have === null) return false;
  return have[1] === want[1] && have[2] === want[2] && Number(have[3]) >= Number(want[3]);
}

function sdk(): SdkInfo {
  return { package: SDK_PACKAGE, installed: installedVersion(SDK_PACKAGE), supported: SUPPORTED };
}

/** The parts of @weaviate/node's WeaviateClient the driver uses (an interface: the client is a plain object). */
interface WeaviateClientLike {
  close(): Promise<void>;
  getMeta(): Promise<{ version?: string }>;
  getConnectionDetails(): Promise<{ host: string; bearerToken?: string }>;
  collections: { use(name: string): { aggregate: { overAll(): Promise<unknown> } } };
  [CLOSED]?: boolean;
}
interface ConnectArgs { uri: string; grpc_port: number; api_key?: string; timeout?: number }
interface Runtime {
  UnsupportedFeature: new (message?: string) => Error;
  connect(args: ConnectArgs): Promise<WeaviateClientLike>;
  env(name: string): string;
  STOP?: AsyncLocalStorage<AbortSignal>;
}
interface Sdk { default: { connectToCustom: (options: unknown) => Promise<unknown> } }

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

/** The runtime's `connect` with one attempt: VECDSL_CONNECT_TIMEOUT is 0 while the runtime computes its deadline,
 * which it does synchronously before its first await; the process's value is restored at once. */
function connectOnce(rt: Runtime, args: ConnectArgs): Promise<WeaviateClientLike> {
  const saved = process.env.VECDSL_CONNECT_TIMEOUT;
  process.env.VECDSL_CONNECT_TIMEOUT = "0";
  try {
    return rt.connect(args);
  } finally {
    if (saved === undefined) delete process.env.VECDSL_CONNECT_TIMEOUT;
    else process.env.VECDSL_CONNECT_TIMEOUT = saved;
  }
}

/** The runtime's `connect` run over an existing client: `connectToCustom` of the SDK module the runtime loaded answers
 * that client for the one synchronous step in which the runtime calls it, so the runtime records the client's endpoint
 * in its private table. */
function adopt(rt: Runtime, client: WeaviateClientLike, args: ConnectArgs): Promise<WeaviateClientLike> {
  const api = (require(SDK_PACKAGE) as Sdk).default;
  const original = api.connectToCustom;
  api.connectToCustom = () => Promise.resolve(client);
  try {
    return connectOnce(rt, args);
  } finally {
    api.connectToCustom = original;
  }
}

function isWeaviateClient(value: unknown): value is WeaviateClientLike {
  if (value === null || typeof value !== "object") return false;
  const client = value as Record<string, unknown>;
  return typeof client.close === "function" && typeof client.getMeta === "function"
    && typeof client.getConnectionDetails === "function" && client.collections !== null && typeof client.collections === "object";
}

// ---------------------------------------------------------------- the driver

function optionsCheck(options: Readonly<Record<string, unknown>>): void {
  const unknown = Object.keys(options).filter((k) => !(OPTIONS as readonly string[]).includes(k)).sort();
  if (unknown.length > 0) {
    throw driverError("VN000", `unknown Weaviate connection options ${JSON.stringify(unknown)}; known: ${JSON.stringify(OPTIONS)}`);
  }
}

function typeName(value: unknown): string {
  if (value === null) return "null";
  if (typeof value === "object") return (value as object).constructor?.name ?? "Object";
  return typeof value;
}

/** A TCP port, or VN000 naming the option. */
export function port(value: unknown, name: string): number {
  const number = typeof value === "number" ? value : typeof value === "string" && /^\d+$/.test(value.trim()) ? Number(value) : -1;
  if (!Number.isInteger(number) || number <= 0 || number >= 65536) {
    throw driverError("VN000", `${name} must be a TCP port, got ${JSON.stringify(value)}`);
  }
  return number;
}

/** The REST base URL of a client's endpoint: @weaviate/node reports the host and port without the scheme
 * (`getConnectionDetails().host`), so port 443 means https, any other port http. */
export function baseOf(host: string): string {
  return `${/:443$/.test(host) ? "https" : "http"}://${host}`;
}

export const driver: CoreVendorDriver = {
  descriptor(): Descriptor {
    return {
      vendor: VENDOR, driverVersion: VERSION, vdbcVersion: "0.1", vecdslRange: ">=1.0,<2.0", sdk: sdk(),
      conformance: "VDBC Execute",
    };
  },

  features(): DriverFeatures {
    return driverFeatures({ cancel: false, timeout: "core", windowedTotals: false, sessionSettings: [] });
  },

  accepts(url: string): boolean {
    const part = url.startsWith(PREFIX) ? url.slice(PREFIX.length) : "";
    return (part.startsWith("http://") || part.startsWith("https://")) && part.split("//", 2)[1] !== "";
  },

  async open(url, options, env): Promise<Session> {
    if (!this.accepts(url)) {
      throw driverError("VN000", `not a Weaviate URL: ${JSON.stringify(url)} (vecdsl:weaviate:http://<host>:8080, gRPC port in the `
        + `option grpcPort, default ${DEFAULT_GRPC_PORT})`);
    }
    optionsCheck(options);
    const part = url.slice(PREFIX.length);
    let endpoint: URL;
    try {
      endpoint = new URL(part);
    } catch {
      throw driverError("VN000", `not a Weaviate URL: ${JSON.stringify(url)} (vecdsl:weaviate:http://<host>:8080)`);
    }
    if (endpoint.username !== "" || endpoint.password !== "") {
      throw driverError("VN000", "the server URL must not contain user information; name the API key's variable in the option apiKeyEnv");
    }
    const grpcPort = port(options.grpcPort ?? DEFAULT_GRPC_PORT, "grpcPort");
    const timeout = options.timeoutSeconds;
    const rt = runtime();
    // An unset variable means no key, as for the other drivers.
    const apiKey = env(String(options.apiKeyEnv || DEFAULT_API_KEY_ENV)) || undefined;
    const args: ConnectArgs = { uri: part, grpc_port: grpcPort };
    if (apiKey !== undefined) args.api_key = apiKey;
    if (timeout !== undefined && timeout !== null) args.timeout = Number(timeout);
    // One attempt (@weaviate/node checks the HTTP and the gRPC endpoint here); the runtime records the endpoint.
    const client = await connectOnce(rt, args);
    return { owned: true, client, runtimeClient: client, settings: [] };
  },

  async wrap(client, options): Promise<Session> {
    const rt = runtime();
    if (!isWeaviateClient(client)) {
      throw driverError("VN004", `a Weaviate connection wraps a WeaviateClient of ${SDK_PACKAGE}, not ${typeName(client)}`);
    }
    if (Object.keys(options).length > 0) {
      throw driverError("VN000", `a wrapped Weaviate connection takes no options, got ${JSON.stringify(Object.keys(options).sort())}`);
    }
    const details = await client.getConnectionDetails();
    const args: ConnectArgs = { uri: baseOf(details.host), grpc_port: DEFAULT_GRPC_PORT };
    if (typeof details.bearerToken === "string" && details.bearerToken !== "") args.api_key = details.bearerToken;
    await adopt(rt, client, args);
    return { owned: false, client, runtimeClient: client, settings: [] };
  },

  async execute(session, plan, bindings, context): Promise<RawResult> {
    const rt = runtime();
    let raw: unknown;
    try {
      const run = () => ENV.run(context.env, () => plan.compiled(session.runtimeClient, bindings));
      raw = await (rt.STOP ? rt.STOP.run(context.signal, run) : run());
    } catch (failure) {
      if (failure instanceof rt.UnsupportedFeature) throw new RuntimeRefusal(failure.message, { cause: failure });
      throw failure;
    }
    return adapt(plan, raw);
  },

  translate(error: unknown): VendorFailure {
    const message = error instanceof Error ? error.message : String(error);
    const lowered = message.toLowerCase();
    const chain = causes(error);
    const name = typeName(error);
    const status = httpStatus(chain);
    if (status !== null) {
      const vendorCode = `HTTP ${status}`;
      if (status === 404 || (status === 422 && lowered.includes("not found"))) return { code: "VE003", transient: false, vendorCode, vendorMessage: message };
      if (status === 409 || (status === 422 && lowered.includes("already exists"))) {
        return { code: "VE002", transient: false, vendorCode, vendorMessage: message };
      }
      if ([429, 502, 503, 504].includes(status)) return { code: "VE001", transient: true, vendorCode, vendorMessage: message };
      if (status === 408) return { code: "VT000", transient: true, vendorCode, vendorMessage: message };
      if (status === 401 || status === 403) return { code: "VN000", transient: true, vendorCode, vendorMessage: message };
      return { code: "VE000", transient: false, vendorCode, vendorMessage: message };
    }
    const names = new Set(chain.map(typeName));
    const grpc = /\b(OK|CANCELLED|UNKNOWN|INVALID_ARGUMENT|DEADLINE_EXCEEDED|NOT_FOUND|ALREADY_EXISTS|PERMISSION_DENIED|RESOURCE_EXHAUSTED|FAILED_PRECONDITION|ABORTED|OUT_OF_RANGE|UNIMPLEMENTED|INTERNAL|UNAVAILABLE|DATA_LOSS|UNAUTHENTICATED):/.exec(message);
    const vendorCode = grpc !== null ? `gRPC ${grpc[1]}` : name;
    if (names.has("WeaviateRequestTimeoutError") || lowered.includes("deadline exceeded") || lowered.includes("deadline_exceeded")) {
      return { code: "VT000", transient: true, vendorCode, vendorMessage: message };
    }
    if (lowered.includes("channel has been shut down")) return { code: "VN001", transient: true, vendorCode, vendorMessage: message };
    const network = networkCode(error);
    if (network === "UND_ERR_CONNECT_TIMEOUT" || network === "ETIMEDOUT") {
      return { code: "VT001", transient: true, vendorCode: `${name} (${network})`, vendorMessage: message };
    }
    if (names.has("WeaviateStartUpError") || names.has("WeaviateGRPCUnavailableError") || network !== null
      || (grpc !== null && grpc[1] === "UNAVAILABLE")) {
      return { code: "VN000", transient: true, vendorCode: network !== null && grpc === null ? `${name} (${network})` : vendorCode, vendorMessage: message };
    }
    if (names.has("WeaviateUnauthenticatedError") || names.has("WeaviateInsufficientPermissionsError")) {
      return { code: "VN000", transient: true, vendorCode, vendorMessage: message };
    }
    if (lowered.includes("already exists")) return { code: "VE002", transient: false, vendorCode, vendorMessage: message };
    if (lowered.includes("not found") || lowered.includes("does not exist") || lowered.includes("could not find class")) {
      return { code: "VE003", transient: false, vendorCode, vendorMessage: message };
    }
    return { code: "VE000", transient: false, vendorCode, vendorMessage: message };
  },

  /** A positive check of the client (SPEC 6.3, item 4): no closed mark, the meta endpoint answers over REST, and the
   * gRPC channel reaches the server (an aggregate over a class that does not exist: Weaviate's answer that it cannot
   * find the class counts, a shut-down or unreachable channel does not). */
  async isValid(session): Promise<boolean> {
    const client = session.client as WeaviateClientLike;
    if (client[CLOSED] === true) return false;
    try {
      await client.getMeta();
    } catch {
      return false;
    }
    try {
      await client.collections.use(PROBE_CLASS).aggregate.overAll();
      return true;
    } catch (error) {
      return /could not find class/i.test(error instanceof Error ? error.message : String(error));
    }
  },

  /** The server's version (`GET /v1/meta`), for example "1.40.4". */
  async serverVersion(session): Promise<string | null> {
    const version = (await (session.client as WeaviateClientLike).getMeta()).version;
    return version === undefined || version === null ? null : String(version);
  },

  async close(session): Promise<void> {
    if (!session.owned) return;
    const client = session.client as WeaviateClientLike;
    await client.close();
    client[CLOSED] = true;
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

function causes(error: unknown): unknown[] {
  const found: unknown[] = [];
  let current: unknown = error;
  while (current !== null && current !== undefined && !found.includes(current) && found.length < 8) {
    found.push(current);
    current = typeof current === "object" ? (current as { cause?: unknown }).cause : undefined;
  }
  return found;
}

/** The HTTP status behind the error: WeaviateUnexpectedStatusCodeError's `code`, or the status in the runtime's REST
 * failure ("PUT /schema/... failed with 404: ..."); null for anything else. */
function httpStatus(chain: unknown[]): number | null {
  for (const item of chain) {
    if (item === null || typeof item !== "object") continue;
    const name = typeName(item);
    const code = (item as { code?: unknown }).code;
    if ((name === "WeaviateUnexpectedStatusCodeError" || name === "WeaviateInsufficientPermissionsError")
      && typeof code === "number" && Number.isInteger(code)) {
      return code;
    }
    const match = REST_FAILURE.exec(String((item as { message?: unknown }).message ?? ""));
    if (match && name === "Error") return Number(match[1]);
  }
  return null;
}

/** The network error code under a failed fetch (undici's `TypeError: fetch failed` with `cause`), or null. */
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
  if (error instanceof Error && /fetch failed/.test(error.message) && typeName(error) === "WeaviateStartUpError") return "fetch failed";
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
  // a search hit carries the key under "id" (the runtime's hits), an object of get, scroll and sample under the key field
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
    // A keyword or hybrid search with explain carries the server's explanation (MAPPING.md note 27)
    let hit: CandidateHit = { key, score, fields };
    if (node.explain === true && "explanation" in fields) {
      hit = { key, score, fields, explanation: fields.explanation as JsonValue };
      delete fields.explanation;
    }
    if (!withVectors) return hit;
    const vectors: Record<string, number[]> = {};
    for (const name of Object.keys(fields)) {
      if (vectorNames.has(name)) {
        vectors[name] = fields[name] as number[];
        delete fields[name];
      }
    }
    return { ...hit, vectors };
  };
  if (raw.length > 0 && raw.every((item) => item !== null && typeof item === "object" && "group" in item && "hits" in item)) {
    return raw.map((item: { group: JsonValue; hits: unknown[] }) => ({ group: item.group, hits: item.hits.map(candidate) }));
  }
  return raw.map(candidate);
}
