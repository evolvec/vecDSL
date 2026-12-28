// @vecdsl/driver-opensearch: the VDBC 0.1 vendor driver for OpenSearch (a server over HTTP), through the official
// @opensearch-project/opensearch client. The TypeScript counterpart of vdbc-python/drivers/opensearch.
//
// The driver implements the Driver SPI of @vecdsl/driver (SPEC 9.1). It runs the generated statement
// methods the core hands it in each plan; it holds no mapping from vecDSL to OpenSearch requests (the generator builds
// every request body). The generated runtime library `vecdslOpenSearchRuntime.ts` and the shared result-shape module
// `vecdslShapes.ts` it imports ship in this package byte for byte as `vecdsl gen --target opensearch --lang typescript`
// writes them (runtime/, checked by vdbc-typescript/drivers/tools/sync_runtime.mjs), compiled with the generated
// tsconfig's options into dist/runtime/; the core refuses to load a program whose generated runtime differs.
//
// OpenSearch is a fork of Elasticsearch 7.10; the driver follows the design of @vecdsl/driver-elasticsearch (session
// and of the Python driver, and shares no code with either.
//
// Where the driver adds code, and why (everything else is the generated code and its runtime):
//
// | code | why |
// |---|---|
// | URL `vecdsl:opensearch:<http or https URL>` and the options `user`, `passwordEnv`, `timeoutSeconds` | the generated program reads VECDSL_OPENSEARCH_URL, the user from VECDSL_OPENSEARCH_USER (default `admin`) and the password from VECDSL_OPENSEARCH_PASSWORD; a VDBC connection takes the server from the URL and the credential from the variables the options name, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10). No `apiKeyEnv`, as in Python |
// | the runtime's `Client` built without its constructor | the runtime's constructor reads the password from process.env itself and refuses an unset variable; the driver reads the credential through the resolver, connects without one when the variable is unset, and builds the `Client` of @opensearch-project/opensearch with the runtime's own settings (`requestTimeout`, `maxRetries: 0`) |
// | `wrap`: the runtime's `Client` built over the application's `Client` | the runtime has no constructor that adopts a client; nothing is changed on the application's client (no session settings). The package's ES module build re-exports the CommonJS class (one class), so the check finds one class here |
// | the shared result-shape module shipped next to the runtime | the runtime imports `./vecdslShapes` for the result-shape clauses of a hybrid search; the core loads it as a second support library (its RUNTIME_FILE pattern) |
// | hits: the key field, `score`, `highlight` and `explanation` taken out of each record | the runtime returns one record per hit with the key, `score` (canonical) and the source fields side by side, and a search's highlight and explanation as members; the SPI wants `{key, score, fields, highlight, explanation}` (SPEC 9.3) |
// | `translate` | the runtime's `OpenSearchFailure` ("<method> <path> failed with status <status>: <type>: <reason>") and the client's own errors to VDBC codes by HTTP status and error type; the vendor code `HTTP <status> <error type>`, the message and the error unchanged (SPEC 8.3, the runtime does not chain the client's error) |
// | `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
//
// Not offered, as in Python: cancellation (`features().cancel` false) and a vendor-enforced statement timeout
// (`features().timeout` "core"). The generated runtime sends its requests with `transport.request(request)` and no
// options, so no AbortSignal reaches them; OpenSearch's task cancellation stops tasks, and a bulk write already received
// is applied (an aborted request may still complete). What the client offers
// is its `requestTimeout` per request (`timeoutSeconds`, 30 s as in the generated programs), which bounds each request of
// a statement, not the statement.
//
// Unlike opensearch-py, the Node client's close() is terminal: the pool is emptied and the next request fails with
// NoLivingConnectionsError, so `isValid` needs no closed mark of its own.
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
export const VENDOR = "opensearch";
export const SDK_PACKAGE = "@opensearch-project/opensearch";
/** The range the generated TypeScript pins (package.json of the generated project). */
export const SUPPORTED = "~3.10.0";
/** The user of the generated programs (the security plugin's demo configuration). */
export const DEFAULT_USER = "admin";
/** The variable the generated programs read a user name from before they fall back to `admin`. */
export const DEFAULT_USER_ENV = "VECDSL_OPENSEARCH_USER";
/** The variable the generated programs (and the compose file) read the password of the user from. */
export const DEFAULT_PASSWORD_ENV = "VECDSL_OPENSEARCH_PASSWORD";
/** The request timeout the generated programs use (`timeoutSeconds` of their `connect`). */
export const DEFAULT_TIMEOUT_SECONDS = 30;
const PREFIX = "vecdsl:opensearch:";
const OPTIONS = ["user", "passwordEnv", "timeoutSeconds"] as const;
const CONFLICT_TYPES = ["resource_already_exists_exception", "version_conflict_engine_exception"];
const MISSING_TYPES = ["index_not_found_exception", "resource_not_found_exception", "alias_not_found_exception"];
const RUNTIME_FILE = "vecdslOpenSearchRuntime.ts";
const SHAPES_FILE = "vecdslShapes.ts";

const require = createRequire(import.meta.url);
const source = (file: string): string => fileURLToPath(new URL(`../runtime/${file}`, import.meta.url));
const COMPILED = "./runtime/vecdslOpenSearchRuntime.js";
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

/** npm's tilde range (`~3.10.0`: 3.10.0 up to, not including, 3.11.0); a pre-release is outside it. */
export function inTildeRange(version: string, range: string): boolean {
  const want = /^~(\d+)\.(\d+)\.(\d+)$/.exec(range);
  const have = /^(\d+)\.(\d+)\.(\d+)$/.exec(version);
  if (want === null || have === null) return false;
  return have[1] === want[1] && have[2] === want[2] && Number(have[3]) >= Number(want[3]);
}

function sdk(): SdkInfo {
  return { package: SDK_PACKAGE, installed: installedVersion(SDK_PACKAGE), supported: SUPPORTED };
}

/** The parts of the client of @opensearch-project/opensearch the driver uses. */
export interface OsClientLike {
  info(): Promise<{ body?: { version?: { number?: string } } }>;
  close(): Promise<void>;
  connectionPool?: { connections?: { url?: URL }[] };
}
interface RuntimeClient {
  readonly url: string;
  readonly os: OsClientLike;
  close(): Promise<void>;
}
interface Runtime {
  UnsupportedFeature: new (message?: string) => Error;
  OpenSearchFailure: new (message?: string) => Error;
  Client: { prototype: RuntimeClient };
  env(name: string): string;
}
type OsClass = new (options: Record<string, unknown>) => OsClientLike;

const ENV = new AsyncLocalStorage<(name: string) => string | undefined>();
let runtimeModule: Runtime | null = null;
let shapesModule: unknown = null;
const sources: Record<string, string> = {};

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

/** The runtime library as the driver compiled it (with the result-shape module it imports), with `env` read through the
 * resolver of the executing connection. */
export function runtime(): Runtime {
  if (runtimeModule !== null) return runtimeModule;
  checkSdk();
  const stamp = JSON.parse(readFileSync(fileURLToPath(new URL("./runtime/SOURCES.json", import.meta.url)), "utf8")) as Record<string, string>;
  for (const file of [RUNTIME_FILE, SHAPES_FILE]) {
    const text = readFileSync(source(file), "utf8");
    const digest = createHash("sha256").update(normalized(text), "utf8").digest("hex");
    if (stamp[file] !== digest) {
      throw driverError("VI000", `the compiled runtime in dist/runtime was not built from runtime/${file}; run npm run build`);
    }
    sources[file] = text;
  }
  const loaded = require(COMPILED) as Runtime;
  shapesModule = require(COMPILED_SHAPES) as unknown;
  const processEnv = loaded.env;
  loaded.env = (name: string): string => {
    const resolver = ENV.getStore();
    if (resolver === undefined) return processEnv(name);
    const value = resolver(name);
    if (value === undefined) throw new Error(`environment variable ${name} is not set`);
    return value;
  };
  runtimeModule = loaded;
  return loaded;
}

/** The Client class the compiled runtime uses (the package's CommonJS build). */
function commonJsClient(): OsClass {
  return (require(SDK_PACKAGE) as { Client: OsClass }).Client;
}

/** The Client classes an application may hold: the CommonJS build (`require`) and the ES module build (`import`).
 * @opensearch-project/opensearch's index.mjs re-exports the CommonJS class, so both are one class; the check is
 * kept so that a later release with a separate ES module build is still accepted. */
let clientClasses: Promise<Function[]> | null = null;
function osClasses(): Promise<Function[]> {
  if (clientClasses === null) {
    clientClasses = (async () => {
      const classes: Function[] = [commonJsClient()];
      try {
        const esm = (await import(SDK_PACKAGE)) as { Client?: Function };
        if (esm.Client !== undefined && !classes.includes(esm.Client)) classes.push(esm.Client);
      } catch {
        // the CommonJS class alone
      }
      return classes;
    })();
  }
  return clientClasses;
}

/** A runtime `Client` over a client of @opensearch-project/opensearch (the runtime's constructor would read the
 * environment). */
function adopt(rt: Runtime, os: OsClientLike, url: string): RuntimeClient {
  const client = Object.create(rt.Client.prototype) as { url: string; os: OsClientLike };
  client.url = url;
  client.os = os;
  return client as RuntimeClient;
}

/** The node URL of a client, for the runtime's messages ("cannot reach OpenSearch at <url> ..."). */
function urlOf(os: OsClientLike): string {
  const url = os.connectionPool?.connections?.[0]?.url;
  return url !== undefined ? String(url).replace(/\/$/, "") : "the application's OpenSearch client";
}

// ---------------------------------------------------------------- the driver

function optionsCheck(options: Readonly<Record<string, unknown>>): void {
  const unknown = Object.keys(options).filter((k) => !(OPTIONS as readonly string[]).includes(k)).sort();
  if (unknown.length > 0) {
    throw driverError("VN000", `unknown OpenSearch connection options ${JSON.stringify(unknown)}; known: ${JSON.stringify(OPTIONS)}`);
  }
}

function typeName(value: unknown): string {
  if (value === null) return "null";
  if (typeof value === "object") return (value as object).constructor?.name ?? "Object";
  return typeof value;
}

const URL_HINT = "(vecdsl:opensearch:http://<host>:9200)";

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
    if (!this.accepts(url)) throw driverError("VN000", `not an OpenSearch URL: ${JSON.stringify(url)} ${URL_HINT}`);
    optionsCheck(options);
    const part = url.slice(PREFIX.length);
    let parsed: URL | null = null;
    try {
      parsed = new URL(part);
    } catch {
      parsed = null;
    }
    if (parsed === null) throw driverError("VN000", `not an OpenSearch URL: ${JSON.stringify(url)} ${URL_HINT}`);
    if (parsed.username !== "" || parsed.password !== "") {
      throw driverError("VN000", "the server URL must not contain user information; name the user in the option user and "
        + "the password's variable in passwordEnv");
    }
    const rt = runtime();
    const timeout = options.timeoutSeconds;
    const settings: Record<string, unknown> = {
      node: part, requestTimeout: (timeout === undefined || timeout === null ? DEFAULT_TIMEOUT_SECONDS : Number(timeout)) * 1000,
      maxRetries: 0,
    };
    // The user from the option, else the variable the generated programs read, else admin; the password from the
    // variable passwordEnv names. An unset password variable means no credential, where the runtime would refuse
    // to start.
    const password = env(String(options.passwordEnv || DEFAULT_PASSWORD_ENV));
    if (password !== undefined) {
      const user = options.user || env(DEFAULT_USER_ENV) || DEFAULT_USER;
      settings.auth = { username: String(user), password };
    }
    const Client = commonJsClient();
    const os = new Client(settings);
    return { owned: true, client: os, runtimeClient: adopt(rt, os, part), settings: [] };
  },

  async wrap(client, options): Promise<Session> {
    const rt = runtime();
    const classes = await osClasses();
    if (!classes.some((klass) => client instanceof klass)) {
      throw driverError("VN004", `an OpenSearch connection wraps a Client of ${SDK_PACKAGE}, not ${typeName(client)}`);
    }
    if (Object.keys(options).length > 0) {
      throw driverError("VN000", `a wrapped OpenSearch connection takes no options, got ${JSON.stringify(Object.keys(options).sort())}`);
    }
    const os = client as OsClientLike;
    return { owned: false, client, runtimeClient: adopt(rt, os, urlOf(os)), settings: [] };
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
    const answer = httpAnswer(error);
    if (answer !== null) {
      const { status, kind } = answer;
      const code = `HTTP ${status}` + (kind ? ` ${kind}` : "");
      if (status === 404 || (kind !== null && MISSING_TYPES.includes(kind))) return failure("VE003", false, code);
      if (status === 409 || (kind !== null && CONFLICT_TYPES.includes(kind))) return failure("VE002", false, code);
      if ([429, 502, 503, 504].includes(status)) return failure("VE001", true, code);
      if (status === 408) return failure("VT000", true, code);
      if (status === 401 || status === 403) return failure("VN000", true, code);
      return failure("VE000", false, code);
    }
    const name = typeName(error);
    const chain = causes(error).map(typeName);
    // the runtime's "cannot reach OpenSearch at <url> within the request timeout: <message of the client's error>"
    const unreachable = lowered.startsWith("cannot reach opensearch at ");
    if (chain.includes("TimeoutError") || (unreachable && lowered.includes("request timed out"))) {
      return failure("VT000", true, "TimeoutError");
    }
    // the client's pool after close(): "the ConnectionPool was not able to find a usable Connection"
    if (chain.includes("NoLivingConnectionsError")) return failure("VN001", true, "NoLivingConnectionsError");
    if (chain.includes("ConnectionError") || unreachable) {
      return failure(lowered.includes("closed") ? "VN001" : "VN000", true, "ConnectionError");
    }
    if (lowered.includes("already exist")) return failure("VE002", false, name);
    if (lowered.includes("not found") || lowered.includes("no such index")) return failure("VE003", false, name);
    return failure("VE000", false, name);
  },

  /** A positive check of the client (SPEC 6.3, item 4): the server answers `GET /`; a closed client has no living
   * connection and fails. */
  async isValid(session): Promise<boolean> {
    try {
      await (session.client as OsClientLike).info();
      return true;
    } catch {
      return false;
    }
  },

  /** The server's version (`GET /`, `version.number`, for example "3.9.0"; SPEC 7.1). */
  async serverVersion(session): Promise<string | null> {
    const info = await (session.client as OsClientLike).info();
    const version = info?.body?.version?.number;
    return version === undefined || version === null ? null : String(version);
  },

  async close(session): Promise<void> {
    if (session.owned) await (session.client as OsClientLike).close();
  },

  runtime(): RuntimeSupport {
    const module = runtime();
    return {
      libraries: [
        { file: RUNTIME_FILE, source: sources[RUNTIME_FILE] as string, module },
        { file: SHAPES_FILE, source: sources[SHAPES_FILE] as string, module: shapesModule },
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
    current = (current as { cause?: unknown }).cause;
  }
  return found;
}

/** The first error type of an OpenSearch error body (root_cause first, as the runtime's reason() and Python's). */
function errorType(body: unknown): string | null {
  const error = body !== null && typeof body === "object" ? (body as { error?: unknown }).error : undefined;
  if (error === null || typeof error !== "object") return null;
  const record = error as { root_cause?: { type?: string }[]; type?: string };
  const first = Array.isArray(record.root_cause) && record.root_cause.length > 0 && typeof record.root_cause[0] === "object"
    ? record.root_cause[0] : record;
  const kind = first?.type ?? record.type;
  return kind ? String(kind) : null;
}

/** The HTTP status and error type of a failed request: from the client's ResponseError ({meta: {statusCode, body}})
 * anywhere in the chain, else from the runtime's OpenSearchFailure, whose message is "<method> <path> failed with status
 * <status>: <type>: <reason>" (or "HEAD <path> failed with status <status>" of its exists()); the runtime does not chain
 * the client's error. */
function httpAnswer(error: unknown): { status: number; kind: string | null } | null {
  for (const item of causes(error)) {
    const meta = item !== null && typeof item === "object" ? (item as { meta?: { statusCode?: unknown; body?: unknown } }).meta : undefined;
    if (meta !== undefined && meta !== null && typeof meta.statusCode === "number") {
      return { status: meta.statusCode, kind: errorType(meta.body) };
    }
  }
  const message = error instanceof Error ? error.message : String(error);
  const match = /^[A-Z]+ \S* failed with status (\d{3}): ([^:\s]+): /.exec(message)
    ?? /^[A-Z]+ \S* failed with status (\d{3})(?::|$)/.exec(message);
  if (match === null) return null;
  const kind = match[2] !== undefined && match[2] !== "undefined" && /^[a-z_]+$/.test(match[2]) ? match[2] : null;
  return { status: Number(match[1]), kind };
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
  const highlighted = Boolean(node.highlighted);
  const explained = Boolean(node.explain);
  const candidate = (row: unknown): CandidateHit => {
    const fields: Record<string, JsonValue> = { ...(row as Record<string, JsonValue>) };
    let key: string | number;
    if (keyField in fields) {
      key = fields[keyField] as string | number;
      delete fields[keyField];
    } else {
      key = (fields.id ?? null) as string | number;
      delete fields.id;
    }
    let score: number | null = null;
    if (scored) {
      score = (fields.score ?? null) as number | null;
      delete fields.score;
    }
    // The IR's `highlighted` (fields to highlight) and `explain` (a boolean) ask for the two members.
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
    if (highlight !== undefined) hit.highlight = highlight;
    if (explanation !== undefined) hit.explanation = explanation;
    return hit;
  };
  if (raw.length > 0 && raw.every((item) => item !== null && typeof item === "object" && "group" in item && "hits" in item)) {
    return raw.map((item: { group: JsonValue; hits: unknown[] }) => ({ group: item.group, hits: item.hits.map(candidate) }));
  }
  return raw.map(candidate);
}
