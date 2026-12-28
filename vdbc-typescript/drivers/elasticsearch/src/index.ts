// @vecdsl/driver-elasticsearch: the VDBC 0.1 vendor driver for Elasticsearch (a server over HTTP), through the official
// @elastic/elasticsearch client. The TypeScript counterpart of vdbc-python/drivers/elasticsearch.
//
// The driver implements the Driver SPI of @vecdsl/driver (SPEC 9.1). It runs the generated statement
// methods the core hands it in each plan; it holds no mapping from vecDSL to Elasticsearch requests (the generator builds
// every request body). The generated runtime library `vecdslElasticsearchRuntime.ts` ships in this package byte for byte
// as `vecdsl gen --target elasticsearch --lang typescript` writes it (runtime/, checked by
// vdbc-typescript/drivers/tools/sync_runtime.mjs), compiled with the generated tsconfig's options into dist/runtime/;
// the core refuses to load a program whose generated runtime differs.
//
// Where the driver adds code, and why (everything else is the generated code and its runtime):
//
// | code | why |
// |---|---|
// | URL `vecdsl:elasticsearch:<http or https URL>` and the options `user`, `passwordEnv`, `apiKeyEnv`, `timeoutSeconds` | the generated program reads VECDSL_ELASTICSEARCH_URL and the password of user `elastic` from VECDSL_ELASTICSEARCH_PASSWORD; a VDBC connection takes the server from the URL and the credential from the variables the options name, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10) |
// | the runtime's `Client` built without its constructor | the runtime's constructor reads the password from process.env itself and refuses an unset variable; the driver reads the credential through the resolver, connects without one when the variable is unset (as the other drivers), and builds the `Client` of @elastic/elasticsearch with the runtime's own settings (`requestTimeout`, `maxRetries: 0`) |
// | `wrap`: the runtime's `Client` built over the application's `Client` | the runtime has no constructor that adopts a client; nothing is changed on the application's client (no session settings). Both classes of the package are accepted: its CommonJS build (what the runtime loads) and its ES module build are two classes |
// | hits: the key field, `score`, `highlight` and `explanation` taken out of each record | the runtime returns one record per hit with the key, `score` (canonical) and the source fields side by side, and a search's highlight and explanation as members; the SPI wants `{key, score, fields, highlight, explanation}` (SPEC 9.3) |
// | `translate` | the runtime's `ElasticsearchFailure` ("<method> <path> failed with status <status>: <type>: <reason>") and the client's own errors to VDBC codes by HTTP status and error type; the vendor code `HTTP <status> <error type>`, the message and the error unchanged (SPEC 8.3) |
// | `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
//
// Not offered, as in Python: cancellation (`features().cancel` false) and a vendor-enforced statement timeout
// (`features().timeout` "core"). The generated runtime sends its requests with `transport.request(request)` and no
// options, so no AbortSignal reaches them; Elasticsearch's own cancellation stops tasks, and a bulk write already
// received is applied (an aborted request may still complete). What the
// client offers is its `requestTimeout` per request (`timeoutSeconds`, 30 s as in the generated programs), which bounds
// each request of a statement, not the statement.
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
export const VENDOR = "elasticsearch";
export const SDK_PACKAGE = "@elastic/elasticsearch";
/** The range the generated TypeScript pins (package.json of the generated project). */
export const SUPPORTED = "~9.5.1";
export const DEFAULT_USER = "elastic";
/** The variable the generated programs read the password of user `elastic` from; `passwordEnv` names another one. */
export const DEFAULT_PASSWORD_ENV = "VECDSL_ELASTICSEARCH_PASSWORD";
/** The variable the driver reads an API key from; when it is set, the key is used instead of user and password (as the
 * runtime does with its `apiKeyVariable`, and as the Python driver). */
export const DEFAULT_API_KEY_ENV = "VECDSL_ELASTICSEARCH_API_KEY";
/** The request timeout the generated programs use (`timeoutSeconds` of their `connect`). */
export const DEFAULT_TIMEOUT_SECONDS = 30;
const PREFIX = "vecdsl:elasticsearch:";
const OPTIONS = ["user", "passwordEnv", "apiKeyEnv", "timeoutSeconds"] as const;
const CONFLICT_TYPES = ["resource_already_exists_exception", "version_conflict_engine_exception"];
const MISSING_TYPES = ["index_not_found_exception", "resource_not_found_exception", "alias_not_found_exception"];
const RUNTIME_FILE = "vecdslElasticsearchRuntime.ts";

const require = createRequire(import.meta.url);
const SOURCE_PATH = fileURLToPath(new URL(`../runtime/${RUNTIME_FILE}`, import.meta.url));
const COMPILED = "./runtime/vecdslElasticsearchRuntime.js";
// the shared result-shape module the runtime imports ships in this package too (SPEC 9.1), as in MongoDB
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

/** npm's tilde range (`~9.5.1`: 9.5.1 up to, not including, 9.6.0); a pre-release is outside it. */
export function inTildeRange(version: string, range: string): boolean {
  const want = /^~(\d+)\.(\d+)\.(\d+)$/.exec(range);
  const have = /^(\d+)\.(\d+)\.(\d+)$/.exec(version);
  if (want === null || have === null) return false;
  return have[1] === want[1] && have[2] === want[2] && Number(have[3]) >= Number(want[3]);
}

function sdk(): SdkInfo {
  return { package: SDK_PACKAGE, installed: installedVersion(SDK_PACKAGE), supported: SUPPORTED };
}

/** The parts of the client of @elastic/elasticsearch the driver uses. */
export interface EsClientLike {
  info(): Promise<{ version?: { number?: string } }>;
  close(): Promise<void>;
  connectionPool?: { connections?: { url?: URL }[] };
}
interface RuntimeClient {
  readonly url: string;
  readonly es: EsClientLike;
  close(): Promise<void>;
}
interface Runtime {
  UnsupportedFeature: new (message?: string) => Error;
  ElasticsearchFailure: new (message?: string) => Error;
  Client: { prototype: RuntimeClient };
  env(name: string): string;
}
type EsClass = new (options: Record<string, unknown>) => EsClientLike;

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

/** The Client class the compiled runtime uses (the package's CommonJS build). */
function commonJsClient(): EsClass {
  return (require(SDK_PACKAGE) as { Client: EsClass }).Client;
}

/** The Client classes an application may hold: the package's CommonJS build (`require`) and its ES module build
 * (`import`), two distinct classes of one version (as for Qdrant). */
let clientClasses: Promise<Function[]> | null = null;
function esClasses(): Promise<Function[]> {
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

/** A runtime `Client` over a client of @elastic/elasticsearch (the runtime's constructor would read the environment). */
function adopt(rt: Runtime, es: EsClientLike, url: string): RuntimeClient {
  const client = Object.create(rt.Client.prototype) as { url: string; es: EsClientLike };
  client.url = url;
  client.es = es;
  return client as RuntimeClient;
}

/** The node URL of a client, for the runtime's messages ("cannot reach Elasticsearch at <url> ..."). */
function urlOf(es: EsClientLike): string {
  const url = es.connectionPool?.connections?.[0]?.url;
  return url !== undefined ? String(url).replace(/\/$/, "") : "the application's Elasticsearch client";
}

// ---------------------------------------------------------------- the driver

function optionsCheck(options: Readonly<Record<string, unknown>>): void {
  const unknown = Object.keys(options).filter((k) => !(OPTIONS as readonly string[]).includes(k)).sort();
  if (unknown.length > 0) {
    throw driverError("VN000", `unknown Elasticsearch connection options ${JSON.stringify(unknown)}; known: ${JSON.stringify(OPTIONS)}`);
  }
}

function typeName(value: unknown): string {
  if (value === null) return "null";
  if (typeof value === "object") return (value as object).constructor?.name ?? "Object";
  return typeof value;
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
      throw driverError("VN000", `not an Elasticsearch URL: ${JSON.stringify(url)} (vecdsl:elasticsearch:http://<host>:9200)`);
    }
    optionsCheck(options);
    const part = url.slice(PREFIX.length);
    let parsed: URL | null = null;
    try {
      parsed = new URL(part);
    } catch {
      parsed = null;
    }
    if (parsed === null) throw driverError("VN000", `not an Elasticsearch URL: ${JSON.stringify(url)} (vecdsl:elasticsearch:http://<host>:9200)`);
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
    // The API key first, then user and password, as the runtime's Client does; an unset variable means no credential,
    // where the runtime would refuse to start.
    const apiKey = env(String(options.apiKeyEnv || DEFAULT_API_KEY_ENV));
    if (apiKey) {
      settings.auth = { apiKey };
    } else {
      const password = env(String(options.passwordEnv || DEFAULT_PASSWORD_ENV));
      if (password !== undefined) settings.auth = { username: String(options.user || DEFAULT_USER), password };
    }
    const Client = commonJsClient();
    const es = new Client(settings);
    return { owned: true, client: es, runtimeClient: adopt(rt, es, part), settings: [] };
  },

  async wrap(client, options): Promise<Session> {
    const rt = runtime();
    const classes = await esClasses();
    if (!classes.some((klass) => client instanceof klass)) {
      throw driverError("VN004", `an Elasticsearch connection wraps a Client of ${SDK_PACKAGE}, not ${typeName(client)}`);
    }
    if (Object.keys(options).length > 0) {
      throw driverError("VN000", `a wrapped Elasticsearch connection takes no options, got ${JSON.stringify(Object.keys(options).sort())}`);
    }
    const es = client as EsClientLike;
    return { owned: false, client, runtimeClient: adopt(rt, es, urlOf(es)), settings: [] };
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
      const { status, kind, product } = answer;
      const code = `HTTP ${status}` + (kind ? ` ${kind}` : "");
      if (status === 404 || (kind !== null && MISSING_TYPES.includes(kind))) return failure("VE003", false, code);
      if (status === 409 || (kind !== null && CONFLICT_TYPES.includes(kind))) return failure("VE002", false, code);
      if ([429, 502, 503, 504].includes(status)) return failure("VE001", true, code);
      if (status === 408) return failure("VT000", true, code);
      if (status === 401 || status === 403 || product) return failure("VN000", true, code);
      return failure("VE000", false, code);
    }
    const name = typeName(error);
    const chain = causes(error).map(typeName);
    // the runtime's "cannot reach Elasticsearch at <url> within the request timeout: <message of the client's error>"
    const unreachable = lowered.startsWith("cannot reach elasticsearch at ");
    if (chain.includes("TimeoutError") || (unreachable && lowered.includes("request timed out"))) {
      return failure("VT000", true, "TimeoutError");
    }
    if (chain.includes("ConnectionError") || unreachable) {
      return failure(lowered.includes("closed") ? "VN001" : "VN000", true, "ConnectionError");
    }
    // the client's pool after close(): "There are no living connections" (the runtime lets it through)
    if (chain.includes("NoLivingConnectionsError")) return failure("VN001", true, "NoLivingConnectionsError");
    if (chain.includes("ProductNotSupportedError")) return failure("VN000", true, "ProductNotSupportedError");
    if (lowered.includes("already exist")) return failure("VE002", false, name);
    if (lowered.includes("not found") || lowered.includes("no such index")) return failure("VE003", false, name);
    return failure("VE000", false, name);
  },

  /** A positive check of the client (SPEC 6.3, item 4): the server answers `GET /`. */
  async isValid(session): Promise<boolean> {
    try {
      await (session.client as EsClientLike).info();
      return true;
    } catch {
      return false;
    }
  },

  /** The server's version (`GET /`, `version.number`, for example "9.5.6"; SPEC 7.1). */
  async serverVersion(session): Promise<string | null> {
    const info = await (session.client as EsClientLike).info();
    const version = info?.version?.number;
    return version === undefined || version === null ? null : String(version);
  },

  async close(session): Promise<void> {
    if (session.owned) await (session.client as EsClientLike).close();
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
    current = (current as { cause?: unknown }).cause;
  }
  return found;
}

/** The first error type of an Elasticsearch error body (root_cause first, as the runtime's reason() and Python's). */
function errorType(body: unknown): string | null {
  const error = body !== null && typeof body === "object" ? (body as { error?: unknown }).error : undefined;
  if (error === null || typeof error !== "object") return null;
  const record = error as { root_cause?: { type?: string }[]; type?: string };
  const first = Array.isArray(record.root_cause) && record.root_cause.length > 0 && typeof record.root_cause[0] === "object"
    ? record.root_cause[0] : record;
  const kind = first?.type ?? record.type;
  return kind ? String(kind) : null;
}

/** The HTTP status and error type of a failed request: from the runtime's ElasticsearchFailure, whose message is
 * "<method> <path> failed with status <status>: <type>: <reason>" (the runtime does not chain the client's error),
 * or from the client's ResponseError of either build ({meta: {statusCode, body}}), which the runtime lets through
 * when its instanceof check does not know the class (a wrapped ES-module client). */
function httpAnswer(error: unknown): { status: number; kind: string | null; product: boolean } | null {
  for (const item of causes(error)) {
    const meta = item !== null && typeof item === "object" ? (item as { meta?: { statusCode?: unknown; body?: unknown } }).meta : undefined;
    if (meta !== undefined && meta !== null && typeof meta.statusCode === "number") {
      return { status: meta.statusCode, kind: errorType(meta.body), product: false };
    }
  }
  if (typeName(error) === "ProductNotSupportedError") return null;
  const message = error instanceof Error ? error.message : String(error);
  const match = /^[A-Z]+ \S* failed with status (\d{3}): ([^:\s]+): /.exec(message)
    ?? /^[A-Z]+ \S* failed with status (\d{3}): /.exec(message);
  if (match === null) return null;
  const kind = match[2] !== undefined && match[2] !== "undefined" && /^[a-z_]+$/.test(match[2]) ? match[2] : null;
  return { status: Number(match[1]), kind, product: false };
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
