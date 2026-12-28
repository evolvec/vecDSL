// @vecdsl/driver-vespa: the VDBC 0.1 vendor driver for Vespa, over its HTTP APIs with the fetch of Node.js (session.
// The TypeScript counterpart of vdbc-python/drivers/vespa.
//
// The driver implements the Driver SPI of @vecdsl/driver (SPEC 9.1). It runs the generated statement
// methods the core hands it in each plan; it holds no mapping from vecDSL to Vespa requests (the generator builds the
// application package files, the YQL texts and the query bodies). The generated runtime library `vecdslVespaRuntime.ts`
// ships in this package byte for byte as `vecdsl gen --target vespa --lang typescript` writes it (runtime/, checked by
// vdbc-typescript/drivers/tools/sync_runtime.mjs), compiled with the generated tsconfig's options into dist/runtime/;
// the core refuses to load a program whose generated runtime differs.
//
// No vendor SDK. The generated runtime uses Node's built-in fetch (with AbortSignal.timeout per request), zip and JSON
// of its own; the generated package.json has no dependencies. So `sdk()` names Node.js itself (package "node", the
// running version, the range "nothing pinned"), an SDK outside a range (T-VER-2) cannot occur and T-VER-3 checks that
// the generated package.json pins nothing, as the Python driver names the standard library.
//
// Two endpoints serve one application: the query and document API (the URL) and the config server's deploy API
// (`configUrl`, by default the URL's scheme and host with port 19071). Every DDL statement of a program deploys the whole
// application package it builds, which replaces the application the node runs. So the driver refuses, at `connect`, a
// node whose active application is not a vecDSL package (no content cluster `vecdsl` in its services.xml) unless
// `allowReplace` is true (as the Python driver).
//
// Where the driver adds code, and why (everything else is the generated code and its runtime):
//
// | code | why |
// |---|---|
// | URL `vecdsl:vespa:http://<host>:<port>` and the options `configUrl`, `tokenEnv`, `timeoutSeconds`, `allowReplace` | the generated program reads VECDSL_VESPA_URL, VECDSL_VESPA_CONFIG_URL and the bearer token from VECDSL_VESPA_TOKEN; a VDBC connection takes the query endpoint from the URL, the config server from the option and the token from the variable the option names, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10) |
// | the runtime's `Client` built with its own constructor | the TypeScript runtime's constructor takes the URLs, the token and the timeout as arguments and reads no environment (its `connect` does), so the driver passes what the resolver gave |
// | checks at `connect` and in `isValid` | before the first deployment only the config server answers: both check its health (`/state/v1/health`), and the query endpoint (`/status.html`) only while an application is active; `connect` also reads the active application's services.xml (the foreign-application refusal above). The runtime's `deployed()` is not exported in TypeScript, so the driver lists the applications itself with the runtime's `request` (the same two requests) |
// | `wrap`: a runtime `Client` | the runtime speaks fetch, so an application that holds a runtime `Client` (this package's, from `runtime()`, or the one a generated project compiles from its own copy of the file) hands it over; the driver's own class is used as it is, another copy's client is adopted into it with the same URLs, token and timeout. A fetch-like function cannot be wrapped: the generated runtime calls the global fetch |
// | a `closed` mark on an owned client at `close` | the runtime's `Client` holds no connection and its `close()` changes nothing; the mark makes `isValid` false for a closed connection's client (SPEC 6.3, item 4) |
// | hits: `id`, `score`, `highlight` and `explanation` taken out of each record | the runtime returns one record per hit with the key under `id`, `score` (canonical) and the output fields side by side; the SPI wants `{key, score, fields, highlight, explanation}` (SPEC 9.3) |
// | `translate` | the runtime's `VespaError` (with the HTTP status) and `ConflictError` to VDBC codes; the message, `HTTP <status>` and the error unchanged (SPEC 8.3); a wait of the runtime that passes its limit (a deployment that does not converge or serve, a reindexing run) is VT000 with the vendor code `vecdsl.visibility` (SPEC 6.4, "Execution", item 9; D26) |
// | `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
//
// Not offered, as in Python: cancellation (`features().cancel` false: the runtime gives each request its own
// AbortSignal.timeout and takes no signal from outside, and an aborted fetch does not take back a feed or a deployment the
// node has accepted; tools/probe_vespa_abort.mjs measures it) and a vendor-enforced statement timeout
// (`features().timeout` "core"; a search's own `timeout` clause is the query's, and `timeoutSeconds`, 30 s as in the
// generated programs, bounds each HTTP request; deployments keep the runtime's limits of 600 s and 300 s). mTLS is not
// offered in 0.1 (the runtime sends a bearer token or nothing).
//
// Visibility (D26): Vespa acknowledges a write when it is searchable (vespa MAPPING.md note 15), and the runtime waits for
// convergence and serving after a deployment and for the end of the reindexing run it triggered. The driver adds no wait
// (SPEC 9.4, rule 6).
import { AsyncLocalStorage } from "node:async_hooks";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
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
export const VENDOR = "vespa";
/** No vendor SDK: `sdk()` names Node.js, whose built-in fetch the generated runtime uses. */
export const SDK_PACKAGE = "node";
export const SUPPORTED = "built-in fetch of Node.js only; the generated package.json pins nothing";
/** The variable the generated programs read an optional bearer token from; unset: no token. */
export const DEFAULT_TOKEN_ENV = "VECDSL_VESPA_TOKEN";
/** The request timeout of the generated programs (`timeout` of their `connect`). */
export const DEFAULT_TIMEOUT_SECONDS = 30;
/** The config server's port (vespa.properties `config.port`). */
export const CONFIG_PORT = 19071;
/** The content cluster of every application package the generated programs deploy. */
export const CLUSTER = "vecdsl";
/** The vendor code of a runtime wait that passed its limit (SPEC 6.4, "Execution", item 9). */
export const VISIBILITY = "vecdsl.visibility";
const PREFIX = "vecdsl:vespa:";
const OPTIONS = ["configUrl", "tokenEnv", "timeoutSeconds", "allowReplace"] as const;
const SERVICES = new RegExp(`<content\\b[^>]*\\bid\\s*=\\s*["']${CLUSTER}["']`);
/** fetch could not reach the endpoint: the runtime's "<METHOD> <address> failed: <error>". */
const TRANSPORT = /^(GET|POST|PUT|DELETE) \S+ failed: /;
const MISSING = ["does not exist", "not found", "unknown document type", "could not find", "no such"];
/** The runtime's bounded waits (convergence and serving after a deployment, a reindexing run; D26), which raise a plain
 * Error where the Python runtime raises TimeoutError. */
const WAIT = /^(?:the application did not (?:converge on session \d+|serve \S+)|reindexing \S+ did not finish) within \d+ s\b/;
/** The runtime's paths of the one application of a node (its APPLICATION and INSTANCE constants). */
const APPLICATIONS = "/application/v2/tenant/default/application/";
const INSTANCE = "/application/v2/tenant/default/application/default/environment/prod/region/default/instance/default";
const CLOSED = Symbol.for("vecdsl.driver.closed");
const RUNTIME_FILE = "vecdslVespaRuntime.ts";

const require = createRequire(import.meta.url);
const SOURCE_PATH = fileURLToPath(new URL(`../runtime/${RUNTIME_FILE}`, import.meta.url));
const COMPILED = "./runtime/vecdslVespaRuntime.js";
// The runtime imports the shared result-shape module, which ships beside it (generator/common/shapes)
const SHAPES_FILE = "vecdslShapes.ts";
const SHAPES_PATH = fileURLToPath(new URL(`../runtime/${SHAPES_FILE}`, import.meta.url));

// ---------------------------------------------------------------- the runtime library

function sdk(): SdkInfo {
  return { package: SDK_PACKAGE, installed: process.versions.node, supported: SUPPORTED };
}

/** The runtime's Client: the two endpoints, the token, the timeout and one HTTP request (status and decoded answer). */
export interface VespaClientLike {
  readonly url: string;
  readonly configUrl: string;
  readonly token: string | undefined;
  readonly timeout: number;
  request(method: string, base: string, path: string, query?: Record<string, unknown>, body?: Uint8Array | string,
    contentType?: string, timeout?: number): Promise<[number, unknown]>;
  close(): Promise<void>;
}
interface Runtime {
  UnsupportedFeature: new (message?: string) => Error;
  ConflictError: new (message?: string) => Error;
  VespaError: new (message?: string, status?: number) => Error & { status?: number };
  Client: new (url: string, configUrl: string, token: string | undefined, timeout: number) => VespaClientLike;
  env(name: string): string;
}

const ENV = new AsyncLocalStorage<(name: string) => string | undefined>();
let runtimeModule: Runtime | null = null;
let runtimeSource: string | null = null;

function normalized(text: string): string {
  return text.replace(/\r\n/g, "\n");
}

/** The runtime library as the driver compiled it, with `env` read through the resolver of the executing connection. */
export function runtime(): Runtime {
  if (runtimeModule !== null) return runtimeModule;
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

// ---------------------------------------------------------------- URLs and the node's state

/** Scheme, host and port of an http(s) URL without user information, path, query or fragment (the Python driver's _base). */
export function base(text: string, what: string): [string, string, number] {
  let parsed: URL;
  try {
    parsed = new URL(text);
  } catch (error) {
    throw driverError("VN000", `not a Vespa ${what}: ${JSON.stringify(text)} (${error instanceof Error ? error.message : String(error)})`);
  }
  if ((parsed.protocol !== "http:" && parsed.protocol !== "https:") || parsed.hostname === "") {
    throw driverError("VN000", `not a Vespa ${what}: ${JSON.stringify(text)} (vecdsl:vespa:http://<host>:8080)`);
  }
  if (parsed.username !== "" || parsed.password !== "") {
    throw driverError("VN000", `the ${what} must not contain user information; name the token's variable in the option tokenEnv`);
  }
  // new URL normalizes an empty path to "/"; a trailing "?" or "#" alone leaves search and hash empty, as urlsplit does
  if (parsed.pathname !== "/" || parsed.search !== "" || parsed.hash !== "") {
    throw driverError("VN000", `a Vespa ${what} takes no path, query or fragment: ${JSON.stringify(text)}`);
  }
  const scheme = parsed.protocol.slice(0, -1);
  const port = parsed.port !== "" ? Number(parsed.port) : scheme === "https" ? 443 : 8080;
  return [scheme, parsed.hostname.replace(/^\[(.*)\]$/, "$1"), port];
}

function host(name: string): string {
  return name.includes(":") ? `[${name}]` : name;
}

function flag(value: unknown): boolean {
  if (typeof value === "boolean") return value;
  if (typeof value === "string" && (value.toLowerCase() === "true" || value.toLowerCase() === "false")) return value.toLowerCase() === "true";
  throw driverError("VN000", `the option allowReplace takes true or false, not ${JSON.stringify(value)}`);
}

function text(answer: unknown): string {
  return (typeof answer === "string" ? answer : JSON.stringify(answer) ?? String(answer)).slice(0, 200);
}

/** Null when the config server reports itself up, else what it answered. */
async function health(rt: Runtime, client: VespaClientLike): Promise<string | null> {
  let status: number;
  let answer: unknown;
  try {
    [status, answer] = await client.request("GET", client.configUrl, "/state/v1/health");
  } catch (error) {
    if (error instanceof rt.VespaError) return error.message;
    throw error;
  }
  const code = answer !== null && typeof answer === "object" ? (answer as { status?: { code?: unknown } }).status?.code : undefined;
  return status === 200 && code === "up" ? null : `HTTP ${status}: ${text(answer)}`;
}

/** Null when the query endpoint answers /status.html, else what it answered. */
async function serving(rt: Runtime, client: VespaClientLike): Promise<string | null> {
  let status: number;
  let answer: unknown;
  try {
    [status, answer] = await client.request("GET", client.url, "/status.html");
  } catch (error) {
    if (error instanceof rt.VespaError) return error.message;
    throw error;
  }
  return status === 200 ? null : `HTTP ${status}: ${text(answer)}`;
}

/** Whether the node has an active application (the runtime's deployed() !== null: the config server lists one). */
async function active(rt: Runtime, client: VespaClientLike): Promise<boolean> {
  const [status, answer] = await client.request("GET", client.configUrl, APPLICATIONS);
  if (status !== 200) throw new rt.VespaError(`listing the applications failed with HTTP ${status}: ${text(answer)}`, status);
  return Array.isArray(answer) && answer.length > 0;
}

/** Null without an active application; whether the active one is a vecDSL package (content cluster vecdsl). */
async function vecdslApplication(rt: Runtime, client: VespaClientLike): Promise<boolean | null> {
  if (!(await active(rt, client))) return null;
  const [status, answer] = await client.request("GET", client.configUrl, INSTANCE + "/content/services.xml");
  return status === 200 && typeof answer === "string" && SERVICES.test(answer);
}

/** A runtime-like Client: the fields and methods of the generated runtime's Client class. */
function runtimeLike(value: unknown): value is VespaClientLike {
  if (value === null || typeof value !== "object") return false;
  const candidate = value as Partial<VespaClientLike>;
  return typeof candidate.url === "string" && typeof candidate.configUrl === "string" && typeof candidate.timeout === "number"
    && (candidate.token === undefined || typeof candidate.token === "string")
    && typeof candidate.request === "function" && typeof candidate.close === "function";
}

function typeName(value: unknown): string {
  if (value === null) return "null";
  if (typeof value === "object") return (value as object).constructor?.name ?? "Object";
  return typeof value;
}

// ---------------------------------------------------------------- the driver

export const driver: CoreVendorDriver = {
  descriptor(): Descriptor {
    return {
      vendor: VENDOR, driverVersion: VERSION, vdbcVersion: "0.1", vecdslRange: ">=1.0,<2.0", sdk: sdk(),
      conformance: "VDBC Execute",
    };
  },

  features(): DriverFeatures {
    // windowedTotals false: with-total is the totalCount of a query of the filter, every match (MAPPING.md note 23)
    return driverFeatures({ cancel: false, timeout: "core", windowedTotals: false, sessionSettings: [] });
  },

  accepts(url: string): boolean {
    const part = url.startsWith(PREFIX) ? url.slice(PREFIX.length) : "";
    return (part.startsWith("http://") || part.startsWith("https://")) && (part.split("//", 2)[1] ?? "") !== "";
  },

  async open(url, options, env): Promise<Session> {
    if (!this.accepts(url)) {
      throw driverError("VN000", `not a Vespa URL: ${JSON.stringify(url)} (vecdsl:vespa:http://<host>:8080)`);
    }
    const unknown = Object.keys(options).filter((k) => !(OPTIONS as readonly string[]).includes(k)).sort();
    if (unknown.length > 0) {
      throw driverError("VN000", `unknown Vespa connection options ${JSON.stringify(unknown)}; known: ${JSON.stringify(OPTIONS)}`);
    }
    const [scheme, name, port] = base(url.slice(PREFIX.length), "URL");
    const query = `${scheme}://${host(name)}:${port}`;
    let config: string;
    if (options.configUrl !== undefined && options.configUrl !== null) {
      const [cScheme, cName, cPort] = base(String(options.configUrl), "config server URL");
      config = `${cScheme}://${host(cName)}:${cPort}`;
    } else {
      config = `${scheme}://${host(name)}:${CONFIG_PORT}`;
    }
    const replace = flag(options.allowReplace ?? false);
    const value = options.timeoutSeconds;
    const timeout = value === undefined || value === null ? DEFAULT_TIMEOUT_SECONDS : Number(value);
    const token = env(String(options.tokenEnv || DEFAULT_TOKEN_ENV)) || undefined;
    const rt = runtime();
    const client = new rt.Client(query, config, token, timeout);
    const problem = await health(rt, client);
    if (problem !== null) throw driverError("VN000", `the Vespa config server at ${config} is not up: ${problem}`);
    let ours: boolean | null;
    try {
      ours = await vecdslApplication(rt, client);
    } catch (error) {
      if (!(error instanceof rt.VespaError)) throw error;
      throw driverError("VN000", `cannot read the active application from ${config}: ${error.message}`, error);
    }
    if (ours === false && !replace) {
      throw driverError("VN000", "the Vespa node runs an application that is not a vecDSL package (no content cluster "
        + "vecdsl in its services.xml); every DDL statement deploys the whole package and would replace it; connect with "
        + "the option allowReplace true to allow that");
    }
    if (ours !== null) {
      const down = await serving(rt, client);
      if (down !== null) throw driverError("VN000", `the Vespa query endpoint ${query} does not answer: ${down}`);
    }
    return { owned: true, client, runtimeClient: client, settings: [] };
  },

  async wrap(client, options): Promise<Session> {
    const rt = runtime();
    if (!runtimeLike(client)) {
      throw driverError("VN004", `a Vespa connection wraps a Client of the generated Vespa runtime (vecdslVespaRuntime), not ${typeName(client)}`);
    }
    if (Object.keys(options).length > 0) {
      throw driverError("VN000", `a wrapped Vespa connection takes no options, got ${JSON.stringify(Object.keys(options).sort())}`);
    }
    // this package's class as it is (one object, as Python); a client of another copy of the runtime (a generated
    // project's own compiled file) adopted into the driver's class with the same endpoints, token and timeout
    const given: VespaClientLike = client;
    const own = (given as object) instanceof (rt.Client as unknown as new () => object);
    const runtimeClient = own ? given : new rt.Client(given.url, given.configUrl, given.token, given.timeout);
    return { owned: false, client, runtimeClient, settings: [] };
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
    const name = typeName(error);
    const lowered = message.toLowerCase();
    const failure = (code: VendorFailure["code"], transient: boolean, vendorCode: string | null): VendorFailure =>
      ({ code, transient, vendorCode, vendorMessage: message });
    if (name === "ConflictError") return failure("VE002", false, name);
    const status = name === "VespaError" ? (error as { status?: unknown }).status : undefined;
    if (name === "VespaError" && typeof status !== "number" && TRANSPORT.test(message)) {
      // fetch could not reach the endpoint (refused, reset, DNS) or AbortSignal.timeout fired: "<METHOD> <url> failed: ..."
      if (/timed out|timeouterror|aborted due to timeout/.test(lowered)) return failure("VT000", true, name);
      return failure("VN000", true, name);
    }
    if (name === "VespaError" && typeof status === "number") {
      const code = `HTTP ${status}`;
      if (status === 404 || MISSING.some((phrase) => lowered.includes(phrase))) return failure("VE003", false, code);
      if (status === 409 || status === 412) return failure("VE002", false, code);
      if ([429, 502, 503, 504, 507].includes(status)) return failure("VE001", true, code);
      if (status === 408) return failure("VT000", true, code);
      if (status === 401 || status === 403) return failure("VN000", true, code);
      return failure("VE000", false, code);
    }
    if (WAIT.test(message)) return failure("VT000", true, VISIBILITY);
    if (MISSING.some((phrase) => lowered.includes(phrase))) return failure("VE003", false, name);
    return failure("VE000", false, name);
  },

  /** A positive check (SPEC 6.3, item 4): the config server is up, and the query endpoint answers while an application
   * is active; an owned client that was closed is not valid. */
  async isValid(session): Promise<boolean> {
    const client = session.client as VespaClientLike & { [CLOSED]?: boolean };
    if (client[CLOSED] === true) return false;
    try {
      const rt = runtime();
      if ((await health(rt, client)) !== null) return false;
      return !(await active(rt, client)) || (await serving(rt, client)) === null;
    } catch {
      return false;
    }
  },

  /** Vespa's version from `/ApplicationStatus` (config server, else the query endpoint), for example "8.781.11". */
  async serverVersion(session): Promise<string | null> {
    const rt = runtime();
    const client = session.client as VespaClientLike;
    for (const address of [client.configUrl, client.url]) {
      let status: number;
      let answer: unknown;
      try {
        [status, answer] = await client.request("GET", address, "/ApplicationStatus");
      } catch (error) {
        if (error instanceof rt.VespaError) continue;
        throw error;
      }
      const version = answer !== null && typeof answer === "object"
        ? (answer as { application?: { vespa?: { version?: unknown } } }).application?.vespa?.version : undefined;
      if (status === 200 && version) return String(version);
    }
    return null;
  },

  async close(session): Promise<void> {
    if (session.owned) {
      const client = session.client as VespaClientLike & { [CLOSED]?: boolean };
      await client.close();
      // the runtime's Client holds no connection (fetch per request), so its close() changes nothing; the mark makes an
      // owned client that was closed invalid
      client[CLOSED] = true;
    }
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
  const highlighted = Boolean(node.highlighted);
  const explained = Boolean(node.explain);
  const candidate = (row: unknown): CandidateHit => {
    const fields: Record<string, JsonValue> = { ...(row as Record<string, JsonValue>) };
    // the runtime's records carry the key under "id" (its project()), whatever the key field is called
    let key: string | number;
    if ("id" in fields) {
      key = fields.id as string | number;
      delete fields.id;
    } else {
      key = (fields[keyField] ?? null) as string | number;
      delete fields[keyField];
    }
    if (keyField !== "id" && keyField in fields && fields[keyField] === key) delete fields[keyField];
    let score: number | null = null;
    if (scored) {
      score = (fields.score ?? null) as number | null;
      delete fields.score;
    }
    let highlight: JsonValue | undefined;
    if (highlighted && "highlight" in fields) {
      highlight = fields.highlight;
      delete fields.highlight;
    }
    let explanation: JsonValue | undefined;
    if (explained && "explanation" in fields) {
      explanation = fields.explanation;
      delete fields.explanation;
    }
    const hit: { key: string | number; score: number | null; fields: Record<string, JsonValue>;
      vectors?: Record<string, number[]>; highlight?: JsonValue; explanation?: JsonValue } = { key, score, fields };
    if (withVectors) {
      const vectors: Record<string, number[]> = {};
      for (const name of Object.keys(fields)) {
        if (vectorNames.has(name)) {
          vectors[name] = fields[name] as number[];
          delete fields[name];
        }
      }
      hit.vectors = vectors;
    }
    if (highlight !== undefined && highlight !== null) hit.highlight = highlight;
    if (explanation !== undefined && explanation !== null) hit.explanation = explanation;
    return hit;
  };
  if (raw.length > 0 && raw.every((item) => item !== null && typeof item === "object" && "group" in item && "hits" in item)) {
    return raw.map((item: { group: JsonValue; hits: unknown[] }) => ({ group: item.group, hits: item.hits.map(candidate) }));
  }
  return raw.map(candidate);
}
