// @vecdsl/driver-redis: the VDBC 0.1 vendor driver for Redis Open Source with the Query Engine, through node-redis (the
// npm package `redis`). The TypeScript counterpart of vdbc-python/drivers/redis.
//
// The driver implements the Driver SPI of @vecdsl/driver (SPEC 9.1). It runs the generated statement
// methods the core hands it in each plan; it holds no mapping from vecDSL to Redis commands (the generator builds every
// command's arguments). The generated runtime library `vecdslRedisRuntime.ts` ships in this package byte for byte as
// `vecdsl gen --target redis --lang typescript` writes it (runtime/, checked by
// vdbc-typescript/drivers/tools/sync_runtime.mjs), compiled with the generated tsconfig's options into dist/runtime/;
// the core refuses to load a program whose generated runtime differs.
//
// The runtime talks RESP2 over one node-redis client (`sendCommand`, without the client's reply transformations), reads
// and writes JSON documents (RedisJSON) and queries them with the Query Engine (RediSearch); writes run under
// WATCH/MULTI/EXEC on that client. Both modules are part of Redis Open Source 8 (the compose file's
// `redis:8.10.3-trixie`).
//
// Where the driver adds code, and why (everything else is the generated code and its runtime):
//
// | code | why |
// |---|---|
// | URL `vecdsl:redis:redis://<host>:<port>` and `vecdsl:redis:rediss://...`, the options `username`, `passwordEnv`, `timeoutSeconds` | the generated program reads VECDSL_REDIS_URL, the user from VECDSL_REDIS_USER and the password from VECDSL_REDIS_PASSWORD; a VDBC connection takes the server from the URL and the credential from the variables the options name, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10) |
// | the runtime's `connect` not used | it reads the user and password from process.env; the driver reads them through the resolver and opens the node-redis client with the runtime's own settings (RESP2, `disableOfflineQueue`, no reconnect: one connect attempt), which the runtime's `Client` takes as it is |
// | `timeoutSeconds` | the connect timeout: the runtime's 10 s, or `timeoutSeconds` if smaller, as in Python. It cannot bound a reply: node-redis 6.3 drops a command's `timeout` and `abortSignal` once the command is written (commands-queue.js), so the runtime's `sendCommand(args, {timeout: 30000})` bounds only the wait in the client's queue, and a reply is awaited without a client bound; the bound of a statement is the core's (`features().timeout` "core") |
// | logical databases | the Query Engine indexes database 0 only (FT.CREATE answers "Cannot create index on db != 0"), so a URL that names another numbered database is refused at `open` (VN000), as the runtime refuses it; the generator's logical databases are name prefixes in database 0 |
// | `wrap`: a connection of its own to the application's server | the runtime needs RESP2 replies and runs WATCH/MULTI/EXEC on its client, which another user of the same client would interleave with; the driver duplicates the application's client (`duplicate({RESP: 2, maintNotifications: "disabled"})`: the same server, user, password, TLS and timeouts; push notifications need RESP3), connects the duplicate once, leaves the application's client unchanged and closes only the duplicate |
// | a wrapped connection lives as long as the application's client | node-redis's close() is terminal; after it the wrapped connection is not valid and refuses to execute (VN001), although its own duplicate would still answer (Python reads redis-py's non-terminal close() and ends its connection with CLIENT KILL in its tests) |
// | hits: the key (`id` in the runtime's records), `score` taken out of each record | the runtime returns one record per hit with the key under `id`, `score` (canonical) and the returned fields side by side; the SPI wants `{key, score, fields}` (SPEC 9.3) |
// | `translate` | node-redis's errors to VDBC codes by the error prefix of the reply (`ERR`, `WRONGTYPE`, `NOPERM`, ...) and the Query Engine's message; the message, the prefix and the error unchanged (SPEC 8.3) |
// | `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
//
// Not offered, as in Python: cancellation (`features().cancel` false: a command that runs on the server cannot be
// stopped from the client; CLIENT KILL would close the connection the statement runs on, and node-redis's AbortSignal of
// a command only stops waiting for its reply) and a vendor-enforced statement timeout (`features().timeout` is "core").
// No client-side bound of a reply exists in node-redis 6.3; the core's timeout bounds a statement.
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
export const VENDOR = "redis";
export const SDK_PACKAGE = "redis";
/** The range the generated TypeScript pins (package.json of the generated project). */
export const SUPPORTED = "~6.3.1";
/** The variable the generated programs read the user from; unset (and no `username`): the default user. */
export const DEFAULT_USER_ENV = "VECDSL_REDIS_USER";
/** The variable the generated programs (and the compose file's `requirepass`) read the password from. */
export const DEFAULT_PASSWORD_ENV = "VECDSL_REDIS_PASSWORD";
/** The default of `timeoutSeconds` (the generated runtime's 3 x 10 s); with the runtime's 10 s connect timeout as the upper
 * bound, it bounds the connect only. */
export const DEFAULT_TIMEOUT_SECONDS = 30;
/** The connect timeout of the generated runtime. */
export const CONNECT_TIMEOUT_SECONDS = 10;
const PREFIX = "vecdsl:redis:";
const OPTIONS = ["username", "passwordEnv", "timeoutSeconds"] as const;
const MISSING = ["unknown index name", "no such index", "unknown index", "not found", "unknown alias", "alias does not exist",
  "no such user", "user does not exist"];
const EXISTS = ["index already exists", "alias already exists", "already exists"];
const TRANSIENT_PREFIXES = ["LOADING", "BUSY", "TRYAGAIN", "OOM", "MASTERDOWN", "CLUSTERDOWN"];
const REPLY_ERRORS = ["ErrorReply", "SimpleError", "BlobError", "MultiErrorReply"];
const RUNTIME_FILE = "vecdslRedisRuntime.ts";

const require = createRequire(import.meta.url);
const SOURCE_PATH = fileURLToPath(new URL(`../runtime/${RUNTIME_FILE}`, import.meta.url));
const COMPILED = "./runtime/vecdslRedisRuntime.js";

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

/** npm's tilde range (`~6.3.1`: 6.3.1 up to, not including, 6.4.0); a pre-release is outside it. */
export function inTildeRange(version: string, range: string): boolean {
  const want = /^~(\d+)\.(\d+)\.(\d+)$/.exec(range);
  const have = /^(\d+)\.(\d+)\.(\d+)$/.exec(version);
  if (want === null || have === null) return false;
  return have[1] === want[1] && have[2] === want[2] && Number(have[3]) >= Number(want[3]);
}

function sdk(): SdkInfo {
  return { package: SDK_PACKAGE, installed: installedVersion(SDK_PACKAGE), supported: SUPPORTED };
}

/** The parts of a node-redis client the driver uses. */
export interface RedisLike {
  readonly isOpen: boolean;
  readonly options?: { database?: number; RESP?: number };
  connect(): Promise<unknown>;
  close(): Promise<void>;
  sendCommand(args: Array<string | Buffer>, options?: { timeout?: number }): Promise<unknown>;
  duplicate(overrides?: Record<string, unknown>): RedisLike;
  on(event: string, listener: (...args: unknown[]) => void): unknown;
}
interface RuntimeClient {
  readonly redis: RedisLike;
  call(args: Array<string | Buffer>): Promise<unknown>;
  close(): Promise<void>;
}
interface Runtime {
  UnsupportedFeature: new (message?: string) => Error;
  ConflictError: new (message?: string) => Error;
  Client: new (redis: RedisLike) => RuntimeClient;
  env(name: string): string;
}
interface RedisApi {
  createClient(options: Record<string, unknown>): RedisLike;
  RedisClient: Function;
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

function api(): RedisApi {
  return require(SDK_PACKAGE) as RedisApi;
}

function seconds(value: unknown, fallback: number): number {
  return value === undefined || value === null ? fallback : Number(value);
}

/** Scheme, host and port of a redis:// or rediss:// URL; refuses what the runtime refuses, and user information. */
function endpoint(part: string): { tls: boolean; host: string; port: number } {
  let parsed: URL;
  try {
    parsed = new URL(part);
  } catch (error) {
    throw driverError("VN000", `not a Redis URL: ${JSON.stringify(part)} (${String((error as Error).message)})`);
  }
  if ((parsed.protocol !== "redis:" && parsed.protocol !== "rediss:") || parsed.hostname === "") {
    throw driverError("VN000", `not a Redis URL: ${JSON.stringify(part)} (vecdsl:redis:redis://<host>:6379 or `
      + "vecdsl:redis:rediss://<host>:<port>)");
  }
  if (parsed.username !== "" || parsed.password !== "") {
    throw driverError("VN000", "the server URL must not contain user information; name the user in the option username "
      + "and the password's variable in passwordEnv");
  }
  if (parsed.search !== "" || parsed.hash !== "") throw driverError("VN000", `a Redis URL takes no query or fragment: ${JSON.stringify(part)}`);
  const database = decodeURIComponent(parsed.pathname).replace(/^\/+/, "");
  if (database !== "" && database !== "0") {
    throw driverError("VN000", `the URL names database ${database}: the Query Engine indexes only database 0 (FT.CREATE answers `
      + "'Cannot create index on db != 0'); a vecDSL logical database is a name prefix in database 0");
  }
  const host = parsed.hostname.replace(/^\[(.*)\]$/, "$1");
  return { tls: parsed.protocol === "rediss:", host, port: parsed.port ? Number(parsed.port) : 6379 };
}

function optionsCheck(options: Readonly<Record<string, unknown>>): void {
  const unknown = Object.keys(options).filter((k) => !(OPTIONS as readonly string[]).includes(k)).sort();
  if (unknown.length > 0) {
    throw driverError("VN000", `unknown Redis connection options ${JSON.stringify(unknown)}; known: ${JSON.stringify(OPTIONS)}`);
  }
}

function typeName(value: unknown): string {
  if (value === null) return "null";
  if (typeof value === "object") return (value as object).constructor?.name ?? "Object";
  return typeof value;
}

/** Connect once (no reconnect strategy, so a refused or failed connection is not retried); the client is closed when the
 * attempt fails, so no socket stays behind. */
async function connectOnce(redis: RedisLike): Promise<void> {
  redis.on("error", () => undefined);
  try {
    await redis.connect();
  } catch (error) {
    try {
      if (redis.isOpen) await redis.close();
    } catch { /* nothing left to close */ }
    throw error;
  }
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
    return driverFeatures({ cancel: false, timeout: "core", windowedTotals: false, sessionSettings: [] });
  },

  accepts(url: string): boolean {
    const part = url.startsWith(PREFIX) ? url.slice(PREFIX.length) : "";
    return (part.startsWith("redis://") || part.startsWith("rediss://")) && part.split("//", 2)[1] !== "";
  },

  async open(url, options, env): Promise<Session> {
    if (!this.accepts(url)) throw driverError("VN000", `not a Redis URL: ${JSON.stringify(url)} (vecdsl:redis:redis://<host>:6379)`);
    optionsCheck(options);
    const { tls, host, port } = endpoint(url.slice(PREFIX.length));
    const rt = runtime();
    const timeout = seconds(options.timeoutSeconds, DEFAULT_TIMEOUT_SECONDS);
    // The user from the option, else the variable the generated programs read, else the default user; the password from
    // the variable passwordEnv names. An unset variable means no credential.
    const username = options.username || env(DEFAULT_USER_ENV) || undefined;
    const password = env(String(options.passwordEnv || DEFAULT_PASSWORD_ENV));
    const connectTimeout = Math.min(CONNECT_TIMEOUT_SECONDS, timeout) * 1000;
    const redis = api().createClient({
      socket: tls ? { host, port, tls: true, connectTimeout, reconnectStrategy: false } : { host, port, connectTimeout, reconnectStrategy: false },
      username: username === undefined ? undefined : String(username), password, RESP: 2, disableOfflineQueue: true,
    });
    await connectOnce(redis);
    return { owned: true, client: redis, runtimeClient: new rt.Client(redis), settings: [] };
  },

  async wrap(client, options): Promise<Session> {
    const rt = runtime();
    if (!(client instanceof api().RedisClient)) {
      throw driverError("VN004", `a Redis connection wraps a client of ${SDK_PACKAGE} (createClient), not ${typeName(client)}`);
    }
    if (Object.keys(options).length > 0) {
      throw driverError("VN000", `a wrapped Redis connection takes no options, got ${JSON.stringify(Object.keys(options).sort())}`);
    }
    const application = client as RedisLike;
    const database = Number(application.options?.database ?? 0);
    if (database !== 0) {
      throw driverError("VN000", `the wrapped client uses database ${database}: the Query Engine indexes only database 0`);
    }
    if (!application.isOpen) throw driverError("VN001", "the application's Redis client is closed");
    // the application's settings with the runtime's protocol and no reconnect (one attempt, as an owned connection)
    const socket = { ...((application.options as { socket?: Record<string, unknown> } | undefined)?.socket ?? {}), reconnectStrategy: false };
    const own = application.duplicate({ RESP: 2, maintNotifications: "disabled", disableOfflineQueue: true, socket });
    await connectOnce(own);
    return { owned: false, client, runtimeClient: new rt.Client(own), settings: [] };
  },

  async execute(session, plan, bindings, context): Promise<RawResult> {
    const rt = runtime();
    if (!session.owned && !(session.client as RedisLike).isOpen) {
      throw driverError("VN001", "the application closed the Redis client this connection wraps");
    }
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
    const failure = (code: VendorFailure["code"], transient: boolean, vendorCode: string | null): VendorFailure =>
      ({ code, transient, vendorCode, vendorMessage: message });
    const chain = causes(error);
    const names = chain.flatMap(classNames);
    const reply = chain.find((item) => classNames(item).some((n) => REPLY_ERRORS.includes(n)));
    if (reply !== undefined) {
      const text = reply instanceof Error ? reply.message : String(reply);
      const prefix = prefixOf(text);
      const code = prefix ?? typeName(reply);
      const lowered = text.toLowerCase();
      if (prefix !== null && ["NOAUTH", "WRONGPASS", "NOPERM"].includes(prefix)) return failure("VN000", true, code);
      if (prefix !== null && TRANSIENT_PREFIXES.includes(prefix)) return failure("VE001", true, code);
      if (EXISTS.some((phrase) => lowered.includes(phrase))) return failure("VE002", false, code);
      if (MISSING.some((phrase) => lowered.includes(phrase))) return failure("VE003", false, code);
      return failure("VE000", false, code);
    }
    const lowered = message.toLowerCase();
    if (names.includes("ConflictError")) return failure("VE002", false, "WATCH");
    if (names.includes("ClientClosedError") || names.includes("SocketClosedUnexpectedlyError")) {
      return failure("VN001", true, names.includes("ClientClosedError") ? "ClientClosedError" : "SocketClosedUnexpectedlyError");
    }
    if (names.includes("ClientOfflineError")) return failure("VN000", true, "ClientOfflineError");
    if (names.includes("ConnectionTimeoutError")) return failure("VT000", true, "ConnectionTimeoutError");
    if (names.includes("TimeoutError") || names.includes("SocketTimeoutError")) {
      return failure("VT000", true, names.includes("SocketTimeoutError") ? "SocketTimeoutError" : "TimeoutError");
    }
    const errno = chain.map((item) => (item as { code?: unknown })?.code).find((c) => typeof c === "string" && /^E[A-Z]+$/.test(c));
    if (typeof errno === "string") return failure("VN000", true, errno);
    if (EXISTS.some((phrase) => lowered.includes(phrase))) return failure("VE002", false, typeName(error));
    if (lowered.includes("not found") || lowered.includes("no vector")) return failure("VE003", false, typeName(error));
    return failure("VE000", false, typeName(error));
  },

  /** A positive check (SPEC 6.3, item 4): the server answers PING on the runtime's connection; a wrapped connection
   * also needs the application's client to be open. */
  async isValid(session): Promise<boolean> {
    if (!session.owned && !(session.client as RedisLike).isOpen) return false;
    try {
      const answer = await (session.runtimeClient as RuntimeClient).call(["PING"]);
      return answer === "PONG";
    } catch {
      return false;
    }
  },

  /** The server's version (`INFO server`, `redis_version`, for example "8.10.3"; SPEC 7.1). */
  async serverVersion(session): Promise<string | null> {
    const info = String(await (session.runtimeClient as RuntimeClient).call(["INFO", "server"]));
    const line = info.split(/\r?\n/).find((l) => l.startsWith("redis_version:"));
    return line === undefined ? null : line.slice("redis_version:".length).trim();
  },

  /** Owned: the client is closed. Wrapped: only the driver's own duplicate; the application's client stays open. */
  async close(session): Promise<void> {
    await (session.runtimeClient as RuntimeClient).close();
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

function causes(error: unknown): unknown[] {
  const found: unknown[] = [];
  let current: unknown = error;
  while (current !== null && current !== undefined && !found.includes(current) && found.length < 8) {
    found.push(current);
    current = (current as { cause?: unknown }).cause;
  }
  return found;
}

/** The class names of an error and its ancestors (node-redis's SimpleError extends ErrorReply). */
function classNames(value: unknown): string[] {
  const names: string[] = [];
  let proto = value !== null && typeof value === "object" ? Object.getPrototypeOf(value) : null;
  while (proto !== null && proto !== Object.prototype && names.length < 8) {
    const name = (proto as { constructor?: { name?: string } }).constructor?.name;
    if (name) names.push(name);
    proto = Object.getPrototypeOf(proto);
  }
  return names;
}

/** The error prefix of a reply: its first word when it is an upper-case code (ERR, WRONGTYPE, NOPERM, or the Query
 * Engine's SEARCH_INDEX_NOT_FOUND and others); node-redis keeps the whole reply as the message. */
function prefixOf(text: string): string | null {
  const first = text.split(" ", 1)[0] ?? "";
  return first.length > 1 && /^[A-Z][A-Z_]+$/.test(first) ? first : null;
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
  const candidate = (row: unknown): CandidateHit => {
    const fields: Record<string, JsonValue> = { ...(row as Record<string, JsonValue>) };
    // The runtime's records carry the key under "id" (its project step), whatever the key field is called.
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
    const hit: { key: string | number; score: number | null; fields: Record<string, JsonValue>; vectors?: Record<string, number[]> } =
      { key, score, fields };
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
    return hit;
  };
  if (raw.length > 0 && raw.every((item) => item !== null && typeof item === "object" && "group" in item && "hits" in item)) {
    return raw.map((item: { group: JsonValue; hits: unknown[] }) => ({ group: item.group, hits: item.hits.map(candidate) }));
  }
  return raw.map(candidate);
}
