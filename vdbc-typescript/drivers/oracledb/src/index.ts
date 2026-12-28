// @vecdsl/driver-oracledb: the VDBC 0.1 vendor driver for Oracle AI Database 26ai, through node-oracledb in thin mode.
// The TypeScript counterpart of vdbc-python/drivers/oracledb.
//
// The driver implements the Driver SPI of @vecdsl/driver (SPEC 9.1). It runs the generated statement
// methods the core hands it in each plan; it holds no mapping from vecDSL to SQL (the generator writes every statement,
// PL/SQL block and bind list). The generated runtime library `vecdslOracledbRuntime.ts` ships in this package byte for
// byte as `vecdsl gen --target oracledb --lang typescript` writes it (runtime/, checked by
// vdbc-typescript/drivers/tools/sync_runtime.mjs), compiled with the generated tsconfig's options into dist/runtime/;
// the core refuses to load a program whose generated runtime differs. Thin mode needs no Oracle Client libraries.
//
// The target is the pluggable database of the generated compose file (`container-registry.oracle.com/database/free`,
// service FREEPDB1 on port 1521) and the schema of one user, `VECDSL` by default. A vecDSL logical database is a
// table-name prefix in that schema (oracledb MAPPING.md, O6): `d__c` is collection `c` of database `d`.
//
// Where the driver adds code, and why (everything else is the generated code and its runtime):
//
// | code | why |
// |---|---|
// | URL `vecdsl:oracledb:<host>:<port>/<service>` and the options `user`, `passwordEnv`, `timeoutSeconds` | the generated program reads VECDSL_ORACLEDB_DSN, the user from VECDSL_ORACLEDB_USER (default VECDSL) and the password from VECDSL_ORACLEDB_PASSWORD; a VDBC connection takes the Easy Connect string from the URL and the user and password through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10) |
// | refusals of the URL: user information (VN000), a password in it (`user/password@`, `user:password@`: VN002) | credentials never travel in a URL (SPEC 10); the core's check covers only `scheme://user:password@`, which is not the Easy Connect form |
// | the runtime's `Client` built without its constructor, and the connection opened at `connect` | the runtime's constructor reads the password from process.env and connects lazily; the driver reads it through the resolver and connects at once, so an unreachable listener or a wrong password is a connect error (VN000, VT001 for a connect timeout) rather than the first statement's |
// | `wrap`: the runtime's `Client` built over the application's `oracledb.Connection` | the runtime has no constructor that adopts a connection; a connection inside a transaction is refused (VN000), because the runtime commits after every call; nothing is changed on the connection (its `callTimeout` is kept) |
// | cancellation and the statement timeout (`Connection.breakExecution()` from a timer and the abort signal) | Oracle stops a running call on a break (ORA-01013); the runtime then rolls the call's transaction back, so a cancelled import leaves nothing; the driver rolls back once more after the call if a transaction is still open |
// | hits: the key column, `score`, `highlight` taken out of each JSON row | the runtime returns one JSON object per hit with the key, `score` (canonical) and the fields side by side (`highlight` for a keyword search with highlighting); the SPI wants `{key, score, fields, highlight}` (SPEC 9.3) |
// | `translate` | node-oracledb's errors to VDBC codes by the ORA- (or NJS-) code; the message, the full code and the error unchanged (SPEC 8.3); the runtime lets the driver's error through unchanged |
// | `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
//
// Visibility (D26): the runtime commits every call (DDL commits by itself), Oracle Text indexes are created with `SYNC (ON
// COMMIT)`, and `CREATE VECTOR INDEX` returns when the index is built, so the next statement on the connection sees every
// effect of the one before; there is no background effect to wait for. The driver adds no wait (SPEC 9.4, rule 6).
//
// Not offered: VDBC transactions (`features().transactions` none, D6; the program's `transaction` statement is one Oracle
// transaction of the runtime). `timeoutSeconds` (default 60 s, the runtime's call timeout) bounds each round trip to the
// server; the statement timeout of `setTimeout` is the watch's break.
import { AsyncLocalStorage } from "node:async_hooks";
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  RuntimeRefusal, driverError, driverFeatures, kindOf,
  type CandidateHit, type CollectionInfo, type CoreVendorDriver, type Descriptor, type DriverFeatures, type ExecutionContext,
  type JsonValue, type RawResult, type RuntimeSupport, type SdkInfo, type Session, type StatementPlan, type VendorFailure,
} from "@vecdsl/driver";

/** An object node of the IR: plan.ir and the children of a BATCH plan are JSON (SPEC 9.3, D40). */
type IrNode = { [key: string]: JsonValue };
function isIrNode(value: unknown): value is IrNode {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export const VERSION = "0.1.0";
export const VENDOR = "oracledb";
export const SDK_PACKAGE = "oracledb";
/** The range the generated TypeScript pins (package.json of the generated project). */
export const SUPPORTED = "~26.0.0";
/** The user of the generated programs and of the compose file's setup script. */
export const DEFAULT_USER = "VECDSL";
/** The variable the generated programs read the user from (default VECDSL). */
export const DEFAULT_USER_ENV = "VECDSL_ORACLEDB_USER";
/** The variable the generated programs (and the compose file's setup script) read the password from. */
export const DEFAULT_PASSWORD_ENV = "VECDSL_ORACLEDB_PASSWORD";
/** The runtime's call timeout (CALL_TIMEOUT_MS), per round trip. */
export const DEFAULT_TIMEOUT_SECONDS = 60;
/** The runtime's connect timeout (CONNECT_TIMEOUT_SECONDS). */
export const CONNECT_TIMEOUT_SECONDS = 10;
/** Nothing is changed on a wrapped connection (SPEC 6.3, item 3). */
export const SESSION_SETTINGS: readonly string[] = [];
const PREFIX = "vecdsl:oracledb:";
const OPTIONS = ["user", "passwordEnv", "timeoutSeconds"] as const;
const RUNTIME_FILE = "vecdslOracledbRuntime.ts";
const EASY_CONNECT = /^(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9_.-]+):\d{1,5}\/[A-Za-z0-9_.$#-]+$/;
/** Unique constraint, name already used, column exists, primary key exists, unique key exists, column list already
 * indexed, user and role name conflicts, constraint exists, a CONTEXT index exists, unique index on duplicates. */
const EXISTS = new Set([1, 955, 1430, 2260, 2261, 1408, 1920, 1921, 2275, 29879, 1452]);
/** Table or view, object, index, identifier (column), sequence, user, role, trigger, constraint, synonym, metadata object
 * does not exist. */
const MISSING = new Set([942, 4043, 1418, 904, 2289, 1918, 1919, 4080, 2443, 1434, 31603]);
/** Deadlock, resource busy, cannot serialize, resource busy (DDL), lock wait timeout, sessions and processes exceeded, the
 * listener has no handler or no instance, the existing state of packages was discarded. */
const TRANSIENT = new Set([60, 54, 8177, 30006, 4021, 18, 20, 12516, 12519, 12520, 12528, 12521, 25408, 4068]);
/** Invalid credentials, account locked or expired, no CREATE SESSION, insufficient privileges, unknown service or SID, no
 * listener, destination host unreachable, unknown host, unresolved name. */
const AUTH = new Set([1017, 28000, 28001, 1045, 1031, 12514, 12505, 12541, 12543, 12545, 12154]);
/** End of file on the communication channel, not connected, lost contact, not logged on, session killed, instance
 * terminated. */
const LOST = new Set([3113, 3114, 3135, 1012, 28, 1092]);
/** node-oracledb's own codes (the counterparts of python-oracledb's DPY- codes): a call past callTimeout (DPY-4024 in
 * Python), a closed or lost connection (DPY-1001, DPY-4011), and a connect that timed out. */
const NJS_TIMEOUT = new Set(["NJS-123"]);
const NJS_LOST = new Set(["NJS-003", "NJS-500", "NJS-501", "NJS-521"]);
const NJS_CONNECT_TIMEOUT = new Set(["NJS-510"]);

const require = createRequire(import.meta.url);
const SOURCE = fileURLToPath(new URL(`../runtime/${RUNTIME_FILE}`, import.meta.url));
const COMPILED = "./runtime/vecdslOracledbRuntime.js";

// ---------------------------------------------------------------- the SDK and the runtime library

/** The installed version of an npm package, resolved from the driver's folder. */
function installedVersion(name: string): string | null {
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

/** npm's tilde range (`~26.0.0`: 26.0.0 up to, not including, 26.1.0); a pre-release is outside it. */
function inTildeRange(version: string, range: string): boolean {
  const want = /^~(\d+)\.(\d+)\.(\d+)$/.exec(range);
  const have = /^(\d+)\.(\d+)\.(\d+)$/.exec(version);
  if (want === null || have === null) return false;
  return have[1] === want[1] && have[2] === want[2] && Number(have[3]) >= Number(want[3]);
}

function sdk(): SdkInfo {
  return { package: SDK_PACKAGE, installed: installedVersion(SDK_PACKAGE), supported: SUPPORTED };
}

/** The parts of an oracledb.Connection the driver uses. */
interface ConnectionLike {
  callTimeout: number | undefined;
  readonly transactionInProgress?: boolean;
  readonly oracleServerVersionString?: string;
  readonly connectString?: string;
  readonly user?: string;
  breakExecution(): Promise<void>;
  rollback(): Promise<void>;
  isHealthy(): boolean;
  ping(): Promise<void>;
  close(): Promise<void>;
}
interface RuntimeClient {
  readonly dsn: string;
  readonly user: string;
  readonly callTimeout: number;
  close(): Promise<void>;
}
interface Runtime {
  UnsupportedFeature: new (message?: string) => Error;
  Client: { prototype: RuntimeClient };
  env(name: string): string;
}
interface OracleModule {
  getConnection(attributes: Record<string, unknown>): Promise<ConnectionLike>;
  Connection: Function;
}

const ENV = new AsyncLocalStorage<(name: string) => string | undefined>();
let runtimeModule: Runtime | null = null;
let runtimeSource = "";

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
function runtime(): Runtime {
  if (runtimeModule !== null) return runtimeModule;
  checkSdk();
  const source = readFileSync(SOURCE, "utf8");
  const stamp = JSON.parse(readFileSync(fileURLToPath(new URL("./runtime/SOURCES.json", import.meta.url)), "utf8")) as Record<string, string>;
  const digest = createHash("sha256").update(source.replace(/\r\n/g, "\n"), "utf8").digest("hex");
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
  runtimeSource = source;
  runtimeModule = loaded;
  return loaded;
}

/** node-oracledb as the compiled runtime uses it (CommonJS; `import` gives the same module object). */
function oracle(): OracleModule {
  return require(SDK_PACKAGE) as OracleModule;
}

/** A runtime `Client` over an open connection (the runtime's constructor would read the environment). */
function adopt(rt: Runtime, connection: ConnectionLike, dsn: string, user: string, password: string | undefined,
  callTimeout: number): RuntimeClient {
  const client = Object.create(rt.Client.prototype) as Record<string, unknown>;
  client.dsn = dsn;
  client.user = user;
  client.password = password;
  client.callTimeout = callTimeout;
  client.current = connection;
  return client as unknown as RuntimeClient;
}

function connectionOf(client: unknown): ConnectionLike | undefined {
  return (client as { current?: ConnectionLike }).current;
}

// ---------------------------------------------------------------- the URL

/** The Easy Connect string of a VDBC URL; refuses credentials and anything but `host:port/service`. */
function endpoint(part: string): string {
  if (part.includes("@")) {
    const userinfo = part.split("@", 1)[0] ?? "";
    if (userinfo.includes("/") || userinfo.includes(":")) {
      throw driverError("VN002", "the URL carries a password in its user information; name the variable that holds it in the "
        + "option passwordEnv");
    }
    throw driverError("VN000", "the URL must not contain user information; name the user in the option user");
  }
  if (!EASY_CONNECT.test(part)) {
    throw driverError("VN000", `not an Oracle URL: ${JSON.stringify(part)} (vecdsl:oracledb:<host>:<port>/<service>, for example `
      + "vecdsl:oracledb:127.0.0.1:1521/FREEPDB1)");
  }
  return part;
}

function timeoutOption(value: unknown): number {
  if (value === undefined || value === null) return DEFAULT_TIMEOUT_SECONDS;
  const seconds = typeof value === "number" ? value : typeof value === "string" && value.trim() !== "" ? Number(value) : Number.NaN;
  if (!Number.isFinite(seconds)) {
    throw driverError("VN000", `the option timeoutSeconds takes a number of seconds, not ${JSON.stringify(value)}`);
  }
  if (seconds <= 0) throw driverError("VN000", `the option timeoutSeconds must be positive, not ${JSON.stringify(value)}`);
  return seconds;
}

// ---------------------------------------------------------------- cancellation and the statement timeout

/** The break of a running call: at the statement's deadline (context.timeoutMs) and when the core's abort signal fires
 * (cancel()), and again every second while the call still runs; a break per second at most, so that the runtime's rollback
 * after the first break is not broken again (the Python driver's Watch and interrupt). */
class Watch {
  reason: "timeout" | "cancel" | null = null;
  private timer: NodeJS.Timeout | null = null;
  private repeat: NodeJS.Timeout | null = null;
  private last = 0;
  private readonly onAbort: () => void;

  constructor(private readonly context: Pick<ExecutionContext, "timeoutMs" | "signal">, private readonly connection: () => ConnectionLike | undefined) {
    this.onAbort = () => this.stop("cancel");
    if (context.timeoutMs !== null && context.timeoutMs !== undefined) {
      this.timer = setTimeout(() => this.stop("timeout"), context.timeoutMs);
    }
    if (context.signal.aborted) this.stop("cancel");
    else context.signal.addEventListener("abort", this.onAbort, { once: true });
  }

  private interrupt(): void {
    const now = Date.now();
    if (now - this.last < 1000) return;
    this.last = now;
    const connection = this.connection();
    if (connection !== undefined) connection.breakExecution().catch(() => undefined);
  }

  private stop(reason: "timeout" | "cancel"): void {
    if (this.reason !== null) return;
    this.reason = reason;
    this.interrupt();
    this.repeat = setInterval(() => this.interrupt(), 1000);
  }

  end(): void {
    if (this.timer !== null) clearTimeout(this.timer);
    if (this.repeat !== null) clearInterval(this.repeat);
    this.timer = null;
    this.repeat = null;
    this.context.signal.removeEventListener("abort", this.onAbort);
  }
}

/** After a break: roll back what the runtime could not (its own rollback may have met the break). */
async function settle(client: unknown): Promise<void> {
  const connection = connectionOf(client);
  if (connection === undefined) return;
  try {
    if (connection.transactionInProgress) await connection.rollback();
  } catch {
    // a connection that fails here reports it on its next call
  }
}

// ---------------------------------------------------------------- the driver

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
    // windowedTotals false: with-total and aggregations rank every match, not a candidate window (MAPPING O24), as in Python
    return driverFeatures({ cancel: true, timeout: "vendor", windowedTotals: false, sessionSettings: SESSION_SETTINGS });
  },

  accepts(url: string): boolean {
    const part = url.startsWith(PREFIX) ? url.slice(PREFIX.length) : "";
    return part !== "" && !part.includes("://");
  },

  async open(url, options, env): Promise<Session> {
    if (!this.accepts(url)) {
      throw driverError("VN000", `not an Oracle URL: ${JSON.stringify(url)} (vecdsl:oracledb:<host>:<port>/<service>)`);
    }
    const unknown = Object.keys(options).filter((k) => !(OPTIONS as readonly string[]).includes(k)).sort();
    if (unknown.length > 0) {
      throw driverError("VN000", `unknown Oracle connection options ${JSON.stringify(unknown)}; known: ${JSON.stringify(OPTIONS)}`);
    }
    const dsn = endpoint(url.slice(PREFIX.length));
    const timeout = timeoutOption(options.timeoutSeconds);
    const rt = runtime();
    const user = String(options.user || env(DEFAULT_USER_ENV) || DEFAULT_USER);
    const variable = String(options.passwordEnv || DEFAULT_PASSWORD_ENV);
    const password = env(variable);
    if (password === undefined) {
      throw driverError("VN000", `the environment variable ${variable} is not set (the password of the Oracle user ${user})`);
    }
    const callTimeout = Math.round(timeout * 1000);
    let connection: ConnectionLike;
    try {
      connection = await oracle().getConnection({ user, password, connectString: dsn,
        connectTimeout: Math.max(1, Math.min(CONNECT_TIMEOUT_SECONDS, Math.ceil(timeout))) });
    } catch (error) {
      const failure = driver.translate(error);
      throw driverError(failure.code === "VT000" || failure.code === "VT001" ? "VT001" : "VN000",
        `cannot connect to Oracle at ${dsn} as ${user}: ${failure.vendorCode}: ${failure.vendorMessage}`, error);
    }
    connection.callTimeout = callTimeout;
    return { owned: true, client: connection, runtimeClient: adopt(rt, connection, dsn, user, password, callTimeout), settings: [] };
  },

  async wrap(client, options): Promise<Session> {
    const rt = runtime();
    if (!(client instanceof oracle().Connection)) {
      throw driverError("VN004", `an Oracle connection wraps an oracledb.Connection, not ${typeName(client)}`);
    }
    if (Object.keys(options).length > 0) {
      throw driverError("VN000", `a wrapped Oracle connection takes no options, got ${JSON.stringify(Object.keys(options).sort())}`);
    }
    const connection = client as ConnectionLike;
    if (connection.transactionInProgress) {
      throw driverError("VN000", "the application's connection is inside a transaction; the generated runtime commits after every "
        + "statement, so wrap a connection without pending work");
    }
    const adopted = adopt(rt, connection, String(connection.connectString ?? ""), String(connection.user ?? ""), undefined,
      Number(connection.callTimeout ?? 0));
    return { owned: false, client, runtimeClient: adopted, settings: [...SESSION_SETTINGS] };
  },

  async execute(session, plan, bindings, context): Promise<RawResult> {
    const rt = runtime();
    const client = session.runtimeClient;
    const watch = new Watch(context, () => connectionOf(client));
    let raw: unknown;
    try {
      raw = await ENV.run(context.env, () => plan.compiled(client, bindings));
    } catch (failure) {
      if (failure instanceof rt.UnsupportedFeature) throw new RuntimeRefusal(failure.message, { cause: failure });
      if (watch.reason !== null && oracleCode(failure) !== null) await settle(client);
      if (watch.reason === "timeout" && oracleCode(failure) !== null) {
        throw driverError("VT000", `the statement exceeded its timeout of ${context.timeoutMs} ms (Oracle: ${oracleCode(failure)})`, failure);
      }
      throw failure;
    } finally {
      watch.end();
    }
    return adapt(plan, raw);
  },

  translate(error: unknown): VendorFailure {
    const found = oracleError(error);
    if (found === null) {
      const message = error instanceof Error ? error.message : String(error);
      const name = typeName(error);
      if (String((error as { name?: unknown } | null)?.name ?? "") === "TimeoutError") {
        return { code: "VT000", transient: true, vendorCode: name, vendorMessage: message };
      }
      return { code: "VE000", transient: false, vendorCode: name, vendorMessage: message };
    }
    const { code, number, message, recoverable } = found;
    const failure = (vdbcCode: VendorFailure["code"], transient: boolean): VendorFailure =>
      ({ code: vdbcCode, transient, vendorCode: code, vendorMessage: message });
    if (NJS_TIMEOUT.has(code)) return failure("VT000", true);
    if (NJS_LOST.has(code)) return failure("VN001", true);
    if (NJS_CONNECT_TIMEOUT.has(code)) return failure("VT001", true);
    if (code.startsWith("NJS-5")) {
      // Oracle Net: refused, host not found, unknown service, TLS (python-oracledb's DPY-6xxx)
      return /timed out|timeout/i.test(message) ? failure("VT001", true) : failure("VN000", true);
    }
    if (number === 1013) {
      // a break stopped the call: the core reports VT002 when cancel() asked for it, the driver VT000 at its deadline
      return failure("VT000", true);
    }
    if (number !== null && EXISTS.has(number)) return failure("VE002", false);
    if (number !== null && MISSING.has(number)) return failure("VE003", false);
    if (number !== null && LOST.has(number)) return failure("VN001", true);
    if (number !== null && AUTH.has(number)) return failure("VN000", true);
    if ((number !== null && TRANSIENT.has(number)) || recoverable) return failure("VE001", true);
    return failure("VE000", false);
  },

  /** The server's version as the connection reports it, for example "23.26.3.0.0" (SPEC 7.1). */
  async serverVersion(session): Promise<string | null> {
    const version = (session.client as ConnectionLike).oracleServerVersionString;
    return version === undefined || version === null ? null : String(version);
  },

  /** A positive check of the client (SPEC 6.3, item 4): the connection is healthy and answers a ping. */
  async isValid(session): Promise<boolean> {
    try {
      const connection = session.client as ConnectionLike;
      if (!connection.isHealthy()) return false;
      await connection.ping();
      return true;
    } catch {
      return false;
    }
  },

  async close(session): Promise<void> {
    if (session.owned) await (session.runtimeClient as RuntimeClient).close();
  },

  runtime(): RuntimeSupport {
    const module = runtime();
    return {
      libraries: [{ file: RUNTIME_FILE, source: runtimeSource, module }],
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

/** The first error of node-oracledb in the chain: an `ORA-nnnnn` (with `errorNum`), an `NJS-nnn` or a `DPI-nnnn` code. */
function oracleError(error: unknown): { code: string; number: number | null; message: string; recoverable: boolean } | null {
  for (const item of causes(error)) {
    if (item === null || typeof item !== "object") continue;
    const record = item as { code?: unknown; errorNum?: unknown; message?: unknown; isRecoverable?: unknown };
    const code = typeof record.code === "string" ? record.code : "";
    const match = /^(ORA|NJS|DPI)-(\d+)$/.exec(code);
    if (match === null) continue;
    const number = match[1] === "ORA" ? (typeof record.errorNum === "number" ? record.errorNum : Number(match[2])) : null;
    return { code, number, message: String(record.message ?? ""), recoverable: record.isRecoverable === true };
  }
  return null;
}

function oracleCode(error: unknown): string | null {
  return oracleError(error)?.code ?? null;
}

// ---------------------------------------------------------------- results

/** The runtime's return value in the shapes of SPEC 9.3. Only hits change, at the top level of a ROWS statement and in
 * the ROWS items of a BATCH statement. */
function adapt(plan: StatementPlan, raw: unknown): RawResult {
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
  const candidate = (row: unknown): CandidateHit => {
    const fields: Record<string, JsonValue> = { ...(row as Record<string, JsonValue>) };
    // as the Python driver's `fields.pop(key_field) if key_field in fields else fields.pop("id", None)`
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
    let highlight: JsonValue | undefined;
    if (highlighted && "highlight" in fields) {
      highlight = fields.highlight;
      delete fields.highlight;
    }
    const hit: { key: string | number; score: number | null; fields: Record<string, JsonValue>;
      vectors?: Record<string, number[]>; highlight?: JsonValue } = { key, score, fields };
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
    return hit;
  };
  if (raw.length > 0 && raw.every((item) => item !== null && typeof item === "object" && "group" in item && "hits" in item)) {
    return raw.map((item: { group: JsonValue; hits: unknown[] }) => ({ group: item.group, hits: item.hits.map(candidate) }));
  }
  return raw.map(candidate);
}
