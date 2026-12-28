// @vecdsl/driver-chroma: the VDBC 0.1 vendor driver for Chroma (a server over HTTP), through chromadb, the JS client.
// The TypeScript counterpart of vdbc-python/drivers/chroma.
//
// The driver implements the Driver SPI of @vecdsl/driver (SPEC 9.1). It runs the generated statement
// methods the core hands it in each plan; it holds no mapping from vecDSL to Chroma requests. The generated runtime
// library `vecdslChromaRuntime.ts` ships in this package byte for byte as `vecdsl gen --target chroma --lang typescript`
// writes it (runtime/, checked by vdbc-typescript/drivers/tools/sync_runtime.mjs), compiled with the generated
// tsconfig's options into dist/runtime/; the core refuses to load a program whose generated runtime differs.
//
// Where the driver adds code, and why (everything else is the generated code and its runtime):
//
// | code | why |
// |---|---|
// | URL `vecdsl:chroma:<http or https URL>` and the options `tenant`, `database`, `tokenEnv`, `tokenHeader` | the generated program reads VECDSL_CHROMA_URI and VECDSL_CHROMA_DATABASE from the environment (tenant `default_tenant`); a VDBC connection takes the server from the URL, the tenant and database from the options and a token from the variable `tokenEnv` names, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10), as the Python driver |
// | `open` asks the server once for the tenant and database | the runtime's `Client` builds its SDK clients on first use and chromadb's `ChromaClient` sends nothing when it is built; the driver asks for the connection's database once (`AdminClient.getDatabase`, which checks the tenant too), so an unreachable server or a missing tenant or database is a connection failure at `connect`, from one attempt, as chromadb-client's `HttpClient` does in Python |
// | a subclass of the runtime's `Client` that sends headers | only when a token is set, or when a wrapped client has headers: the runtime builds its `ChromaClient` and `AdminClient` without headers (the open-source server has no authentication); the subclass builds the same clients with the header (`Authorization: Bearer <token>` or `X-Chroma-Token: <token>`) |
// | `wrap`: the runtime's `Client` over the application's `ChromaClient` | the runtime's `Client` holds one SDK client per database; the application's client serves its own database and is never changed; another database gets a client of the same server, tenant and headers. chromadb is published as CommonJS and as an ES module, two `ChromaClient` classes of one version: both are accepted |
// | a closed mark on an owned connection's SDK clients | chromadb's `ChromaClient` has no close() and the runtime's `close` only forgets its clients; the mark makes a closed connection's client refuse `isValid` and the TCK probe, as for Vespa and Qdrant |
// | hits: `id` and `score` taken out of each scored row; the key field out of each unscored row | the runtime returns `{id, score, <output fields>}` per search hit and `{<key field>: <key>, <output fields>}` per record of get, scroll and sample; the SPI wants `{key, score, fields}` (SPEC 9.3) |
// | `translate` | chromadb's error classes (by name: the HTTP status each class stands for is the vendor code), the runtime's own errors to VDBC codes, the message and the error unchanged (SPEC 8.3) |
// | `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
//
// Not offered, as in Python: cancellation (`features().cancel` false) and a vendor-enforced statement timeout
// (`features().timeout` "core"). Chroma has no operation that stops a running request, and the runtime passes no
// AbortSignal to the SDK (a statement is many requests; an aborted fetch whose body reached the server is still
// applied). chromadb sets no request timeout, so there is no `timeoutSeconds` option.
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
export const VENDOR = "chroma";
export const SDK_PACKAGE = "chromadb";
/** The range the generated TypeScript pins (package.json of the generated project). */
export const SUPPORTED = "~3.5.0";
export const DEFAULT_TENANT = "default_tenant";
export const DEFAULT_DATABASE = "default_database";
/** The variable the driver reads a token from; `tokenEnv` names another one. The generated programs send no token. */
export const DEFAULT_TOKEN_ENV = "VECDSL_CHROMA_TOKEN";
/** The two headers Chroma's token authentication reads (`chroma_auth_token_transport_header`). */
export const TOKEN_HEADERS = ["Authorization", "X-Chroma-Token"] as const;
/** The mark an owned connection's SDK clients get when it is closed: `client[CLOSED] === true`. */
export const CLOSED: unique symbol = Symbol.for("vecdsl.driver.closed");
const PREFIX = "vecdsl:chroma:";
const OPTIONS = ["tenant", "database", "tokenEnv", "tokenHeader"] as const;
const RUNTIME_FILE = "vecdslChromaRuntime.ts";

const require = createRequire(import.meta.url);
const SOURCE_PATH = fileURLToPath(new URL(`../runtime/${RUNTIME_FILE}`, import.meta.url));
const COMPILED = "./runtime/vecdslChromaRuntime.js";

/** The HTTP status each chromadb error class stands for (chromaFetch of chromadb 3.5 throws one class per status and
 * keeps no status on the error). ChromaClientError is 400 or 422, ChromaServerError any other failed status. */
export const STATUS_OF: Readonly<Record<string, number>> = {
  ChromaClientError: 400, ChromaUnauthorizedError: 401, ChromaForbiddenError: 403, ChromaNotFoundError: 404,
  ChromaUniqueError: 409, ChromaQuotaExceededError: 422, ChromaRateLimitError: 429, ChromaServerError: 500,
};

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

/** npm's tilde range (`~3.5.0`: 3.5.0 up to, not including, 3.6.0); a pre-release is outside it. */
export function inTildeRange(version: string, range: string): boolean {
  const want = /^~(\d+)\.(\d+)\.(\d+)$/.exec(range);
  const have = /^(\d+)\.(\d+)\.(\d+)$/.exec(version);
  if (want === null || have === null) return false;
  return have[1] === want[1] && have[2] === want[2] && Number(have[3]) >= Number(want[3]);
}

function sdk(): SdkInfo {
  return { package: SDK_PACKAGE, installed: installedVersion(SDK_PACKAGE), supported: SUPPORTED };
}

/** The parts of chromadb's ChromaClient the driver uses. */
interface ChromaClientLike {
  readonly tenant?: string;
  readonly database?: string;
  readonly headers?: Record<string, string>;
  heartbeat(): Promise<number>;
  version(): Promise<string>;
  apiClient?: { getConfig?: () => { baseUrl?: string } };
  [CLOSED]?: boolean;
}
interface AdminClientLike {
  getDatabase(args: { name: string; tenant: string }): Promise<unknown>;
  [CLOSED]?: boolean;
}
/** The parts of the generated runtime the driver uses (vecdslChromaRuntime.ts). */
interface RuntimeClient {
  readonly host: string;
  readonly port: number;
  readonly ssl: boolean;
  readonly tenant: string;
  readonly database: string;
  db(database?: string | null): ChromaClientLike;
  admin(): AdminClientLike;
  close(): Promise<void>;
}
type RuntimeClientClass = new (uri: string, tenant: string, database: string) => RuntimeClient;
interface Runtime {
  UnsupportedFeature: new (message?: string) => Error;
  Client: RuntimeClientClass;
  connect(options: { uri: string; tenant?: string; database?: string }): Promise<RuntimeClient>;
  env(name: string): string;
}
interface Sdk {
  ChromaClient: new (args: Record<string, unknown>) => ChromaClientLike;
  AdminClient: new (args: Record<string, unknown>) => AdminClientLike;
}

const ENV = new AsyncLocalStorage<(name: string) => string | undefined>();
let runtimeModule: Runtime | null = null;
let runtimeSource: string | null = null;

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

/** The ChromaClient classes an application may hold: CommonJS (`require`, what the compiled runtime loads) and the ES
 * module (`import`), two distinct classes of one version. */
let clientClasses: Promise<Function[]> | null = null;
function chromaClasses(): Promise<Function[]> {
  if (clientClasses === null) {
    clientClasses = (async () => {
      const classes: Function[] = [(require(SDK_PACKAGE) as Sdk).ChromaClient];
      try {
        const esm = (await import(SDK_PACKAGE)) as { ChromaClient?: Function };
        if (esm.ChromaClient !== undefined && !classes.includes(esm.ChromaClient)) classes.push(esm.ChromaClient);
      } catch {
        // the CommonJS class alone
      }
      return classes;
    })();
  }
  return clientClasses;
}

/** The runtime's `Client` whose SDK clients send `headers` (one class per runtime module). */
const HEADER_CLASSES = new WeakMap<object, RuntimeClientClass>();
function withHeaders(rt: Runtime): RuntimeClientClass {
  const known = HEADER_CLASSES.get(rt);
  if (known !== undefined) return known;
  const api = require(SDK_PACKAGE) as Sdk;
  const base = rt.Client;
  class HeaderClient extends base {
    headers: Record<string, string> = {};

    override db(database?: string | null): ChromaClientLike {
      const name = database ?? this.database;
      const clients = (this as unknown as { clients: Map<string, ChromaClientLike> }).clients;
      let client = clients.get(name);
      if (client === undefined) {
        client = new api.ChromaClient({ host: this.host, port: this.port, ssl: this.ssl, tenant: this.tenant, database: name,
          headers: { ...this.headers } });
        clients.set(name, client);
      }
      return client;
    }

    override admin(): AdminClientLike {
      const self = this as unknown as { adminClient?: AdminClientLike };
      self.adminClient ??= new api.AdminClient({ host: this.host, port: this.port, ssl: this.ssl, headers: { ...this.headers } });
      return self.adminClient;
    }
  }
  HEADER_CLASSES.set(rt, HeaderClient);
  return HeaderClient;
}

function runtimeClient(rt: Runtime, uri: string, tenant: string, database: string, headers: Record<string, string>): RuntimeClient {
  if (Object.keys(headers).length === 0) return new rt.Client(uri, tenant, database);
  const client = new (withHeaders(rt))(uri, tenant, database) as RuntimeClient & { headers: Record<string, string> };
  client.headers = { ...headers };
  return client;
}

function clientsOf(client: RuntimeClient): Map<string, ChromaClientLike> {
  return (client as unknown as { clients: Map<string, ChromaClientLike> }).clients;
}

// ---------------------------------------------------------------- the driver

function optionsCheck(options: Readonly<Record<string, unknown>>): void {
  const unknown = Object.keys(options).filter((k) => !(OPTIONS as readonly string[]).includes(k)).sort();
  if (unknown.length > 0) {
    throw driverError("VN000", `unknown Chroma connection options ${JSON.stringify(unknown)}; known: ${JSON.stringify(OPTIONS)}`);
  }
}

function typeName(value: unknown): string {
  if (value === null) return "null";
  if (typeof value === "object") return (value as object).constructor?.name ?? "Object";
  return typeof value;
}

/** The server URL of an application's ChromaClient (the base URL of its HTTP client). */
export function uriOf(client: ChromaClientLike): string | null {
  try {
    const base = client.apiClient?.getConfig?.().baseUrl;
    return typeof base === "string" && base !== "" ? base.replace(/\/+$/, "") : null;
  } catch {
    return null;
  }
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
      throw driverError("VN000", `not a Chroma URL: ${JSON.stringify(url)} (vecdsl:chroma:http://<host>:8000)`);
    }
    optionsCheck(options);
    const part = url.slice(PREFIX.length);
    let endpoint: URL;
    try {
      endpoint = new URL(part);
    } catch {
      throw driverError("VN000", `not a Chroma URL: ${JSON.stringify(url)} (vecdsl:chroma:http://<host>:8000)`);
    }
    if (endpoint.username !== "" || endpoint.password !== "") {
      throw driverError("VN000", "the server URL must not contain user information; name the token's variable in the option tokenEnv");
    }
    const header = String(options.tokenHeader || TOKEN_HEADERS[0]);
    if (!(TOKEN_HEADERS as readonly string[]).includes(header)) {
      throw driverError("VN000", `tokenHeader must be one of ${JSON.stringify(TOKEN_HEADERS)}, got ${JSON.stringify(header)}`);
    }
    const rt = runtime();
    // An unset variable means no token, as for the other drivers; the generated programs send none.
    const token = env(String(options.tokenEnv || DEFAULT_TOKEN_ENV)) || undefined;
    const headers: Record<string, string> = token === undefined ? {} : { [header]: header === "Authorization" ? `Bearer ${token}` : token };
    const tenant = String(options.tenant || DEFAULT_TENANT);
    const database = String(options.database || DEFAULT_DATABASE);
    const client = runtimeClient(rt, part, tenant, database, headers);
    // One request: the connection's database in its tenant (a refused or unreachable server, or a missing tenant or
    // database, fails here and is translated by the core), as chromadb-client's HttpClient checks them.
    await client.admin().getDatabase({ name: database, tenant });
    return { owned: true, client: client.db(), runtimeClient: client, settings: [] };
  },

  async wrap(client, options): Promise<Session> {
    const rt = runtime();
    const classes = await chromaClasses();
    if (!classes.some((klass) => client instanceof klass)) {
      throw driverError("VN004", `a Chroma connection wraps a ChromaClient of ${SDK_PACKAGE}, not ${typeName(client)}`);
    }
    if (Object.keys(options).length > 0) {
      throw driverError("VN000", `a wrapped Chroma connection takes no options, got ${JSON.stringify(Object.keys(options).sort())}`);
    }
    const app = client as ChromaClientLike;
    const uri = uriOf(app);
    if (uri === null) throw driverError("VN004", "the ChromaClient has no server URL (a CloudClient or a client of another kind)");
    const database = app.database ?? DEFAULT_DATABASE;
    const adopted = runtimeClient(rt, uri, app.tenant ?? DEFAULT_TENANT, database, { ...(app.headers ?? {}) });
    clientsOf(adopted).set(database, app);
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
    const name = chromaName(error);
    if (name !== null) {
      const status = STATUS_OF[name];
      const vendorCode = status !== undefined ? `HTTP ${status} ${name}` : name;
      if (name === "ChromaConnectionError") return { code: "VN000", transient: true, vendorCode: name, vendorMessage: message };
      if (name === "ChromaNotFoundError") return { code: "VE003", transient: false, vendorCode, vendorMessage: message };
      if (name === "ChromaUniqueError") return { code: "VE002", transient: false, vendorCode, vendorMessage: message };
      if (name === "ChromaRateLimitError") return { code: "VE001", transient: true, vendorCode, vendorMessage: message };
      if (name === "ChromaUnauthorizedError" || name === "ChromaForbiddenError") {
        return { code: "VN000", transient: true, vendorCode, vendorMessage: message };
      }
      if (lowered.includes("does not exist") || lowered.includes("not found")) {
        return { code: "VE003", transient: false, vendorCode, vendorMessage: message };
      }
      if (lowered.includes("already exists")) return { code: "VE002", transient: false, vendorCode, vendorMessage: message };
      return { code: "VE000", transient: false, vendorCode, vendorMessage: message };
    }
    const kind = typeName(error);
    const network = networkCode(error);
    if (network !== null) {
      const vendorCode = `${kind} (${network})`;
      if (network === "UND_ERR_CONNECT_TIMEOUT" || network === "ETIMEDOUT") return { code: "VT001", transient: true, vendorCode, vendorMessage: message };
      return { code: "VN000", transient: true, vendorCode, vendorMessage: message };
    }
    if (lowered.includes("already exists")) return { code: "VE002", transient: false, vendorCode: kind, vendorMessage: message };
    if (lowered.includes("does not exist") || lowered.includes("not found")) {
      return { code: "VE003", transient: false, vendorCode: kind, vendorMessage: message };
    }
    return { code: "VE000", transient: false, vendorCode: kind, vendorMessage: message };
  },

  /** A positive check of the client (SPEC 6.3, item 4): the client has no closed mark and the server answers its
   * heartbeat. */
  async isValid(session): Promise<boolean> {
    const client = session.client as ChromaClientLike;
    if (client[CLOSED] === true) return false;
    try {
      await client.heartbeat();
      return true;
    } catch {
      return false;
    }
  },

  /** The server's version (`GET /api/v2/version`): the API version of the frontend ("1.0.0" for Chroma 1.5.9, Y). */
  async serverVersion(session): Promise<string | null> {
    const version = await (session.client as ChromaClientLike).version();
    return version === undefined || version === null ? null : String(version);
  },

  /** An owned connection's SDK clients get the closed mark (they have no close()); the application's client of a
   * wrapped connection is left as it is. */
  async close(session): Promise<void> {
    const client = session.runtimeClient as RuntimeClient;
    const built = [...clientsOf(client).values()].filter((c) => session.owned || c !== session.client);
    const admin = (client as unknown as { adminClient?: AdminClientLike }).adminClient;
    await client.close();
    for (const sdkClient of built) sdkClient[CLOSED] = true;
    if (admin !== undefined) admin[CLOSED] = true;
  },

  runtime(): RuntimeSupport {
    const module = runtime();
    return {
      libraries: [{ file: RUNTIME_FILE, source: runtimeSource as string, module }],
      require: (specifier: string) => require(specifier),
    };
  },
};

// ---------------------------------------------------------------- errors

/** The chromadb error class behind the error, by name (the CommonJS and ES-module classes differ), following
 * `cause`; null when there is none. */
function chromaName(error: unknown): string | null {
  const seen = new Set<unknown>();
  let current: unknown = error;
  while (current !== null && typeof current === "object" && !seen.has(current) && seen.size < 8) {
    seen.add(current);
    const name = typeName(current);
    if (name === "ChromaError" || name === "ChromaConnectionError" || name in STATUS_OF
      || name === "ChromaValueError" || name === "InvalidCollectionError" || name === "InvalidArgumentError") {
      return name;
    }
    current = (current as { cause?: unknown }).cause;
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
  // a search hit carries the key under "id" (the runtime's hitsOf()), a record of get, scroll and sample under the key field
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
