// @vecdsl/driver-pgvector: the VDBC 0.1 vendor driver for PostgreSQL with pgvector, through node-postgres (pg) (session
// AN). The TypeScript counterpart of vdbc-python/drivers/pgvector.
//
// The driver implements the Driver SPI of @vecdsl/driver (SPEC 9.1). It runs the generated statement
// methods the core hands it in each plan; it holds no mapping from vecDSL to SQL. The generated runtime library
// `vecdslPgvectorRuntime.ts` ships in this package byte for byte as `vecdsl gen --target pgvector --lang typescript`
// writes it (runtime/, checked by vdbc-typescript/drivers/tools/sync_runtime.mjs), compiled with the generated
// tsconfig's options into dist/runtime/; the core refuses to load a program whose generated runtime differs.
//
// Where the driver adds code, and why (everything else is the generated code and its runtime):
//
// | code | why |
// |---|---|
// | URL `vecdsl:pgvector:postgresql://<user>@<host>:<port>/<database>[?sslmode=...&connect_timeout=...]` and the option `passwordEnv` | the generated program reads VECDSL_PGVECTOR_URL and VECDSL_PGVECTOR_PASSWORD from the environment; a VDBC connection takes the URI from the URL and the password from the variable `passwordEnv` names, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10). The runtime's `Client` reads the password from `process.env` itself, so the driver sets it from the resolver |
// | `wrap`: the runtime's `Client` built over the application's `pg.Client` (or one client checked out of its `pg.Pool`) | the runtime has no constructor that adopts a connection; the driver seats the client in the runtime's connection table for its database and runs the runtime's own `CREATE EXTENSION IF NOT EXISTS vector` when the extension is missing, and reports it (SPEC 6.3, item 3). node-postgres has no autocommit switch: a client outside BEGIN is in autocommit already |
// | hits: the key field and `score` taken out of each row's JSON object | the runtime returns one JSON object per hit with the key, `score` and the output fields side by side; the SPI wants `{key, score, fields}` (SPEC 9.3) |
// | timeout and `cancel()`: `pg_cancel_backend(pid)` from a second connection, `statement_timeout` as the server's bound, ROLLBACK after a stopped call | SPEC 6.4, Execution, item 6: PostgreSQL cancels a running query on request; node-postgres has no cancel call, so the driver asks the server from another connection, repeatedly until the call ends (a statement of several queries is stopped at the next one), never while the runtime's BEGIN, COMMIT or ROLLBACK runs and never after a query of the call failed, and rolls back what a stopped call left open |
// | `translate` | node-postgres's errors to VDBC codes by SQLSTATE, the message, the SQLSTATE and the error unchanged (SPEC 8.3) |
// | `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
import { AsyncLocalStorage } from "node:async_hooks";
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  RuntimeRefusal, driverError, driverFeatures, kindOf,
  type CandidateHit, type CollectionInfo, type CoreVendorDriver, type Descriptor, type DriverFeatures,
  type ExecutionContext, type JsonValue, type RawResult, type RuntimeSupport, type SdkInfo, type Session,
  type StatementPlan, type VendorFailure,
} from "@vecdsl/driver";

/** An object node of the IR: plan.ir and the children of a BATCH plan are JSON (SPEC 9.3, D40). */
type IrNode = { [key: string]: JsonValue };
function isIrNode(value: unknown): value is IrNode {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export const VERSION = "0.1.0";
export const VENDOR = "pgvector";
export const SDK_PACKAGE = "pg";
/** The range the generated TypeScript pins (package.json of the generated project). */
export const SUPPORTED = "~8.23.1";
/** The variable the generated programs read the password from; `passwordEnv` names another one. */
export const DEFAULT_PASSWORD_ENV = "VECDSL_PGVECTOR_PASSWORD";
/** What `wrap` may change (SPEC 6.3, item 3): the runtime's `CREATE EXTENSION IF NOT EXISTS vector`, a change to the
 * database, listed because the runtime makes it on every connection it opens. Python also lists "autocommit"
 * (psycopg's switch); node-postgres has none. */
export const SESSION_SETTINGS = ["extension vector"] as const;
const PREFIX = "vecdsl:pgvector:";
const OPTIONS = ["passwordEnv"] as const;
const RUNTIME_FILE = "vecdslPgvectorRuntime.ts";
const SQLSTATE_CONFLICT = ["23505", "42P07", "42710", "42P04", "42723"];
const SQLSTATE_MISSING = ["42P01", "42704", "3D000", "42883", "3F000"];
const SQLSTATE_TRANSIENT = ["40001", "40P01", "53300", "55P03"];
const QUERY_CANCELED = "57014";
/** The runtime's own transaction control, which the driver never cancels. */
const CONTROL = /^\s*(BEGIN|COMMIT|ROLLBACK)\b/i;
const REPEAT_MS = 10;

const require = createRequire(import.meta.url);
const SOURCE_PATH = fileURLToPath(new URL(`../runtime/${RUNTIME_FILE}`, import.meta.url));
const COMPILED = "./runtime/vecdslPgvectorRuntime.js";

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

/** npm's tilde range (`~8.23.1`: 8.23.1 up to, not including, 8.24.0); a pre-release is outside it. */
export function inTildeRange(version: string, range: string): boolean {
  const want = /^~(\d+)\.(\d+)\.(\d+)$/.exec(range);
  const have = /^(\d+)\.(\d+)\.(\d+)$/.exec(version);
  if (want === null || have === null) return false;
  return have[1] === want[1] && have[2] === want[2] && Number(have[3]) >= Number(want[3]);
}

function sdk(): SdkInfo {
  return { package: SDK_PACKAGE, installed: installedVersion(SDK_PACKAGE), supported: SUPPORTED };
}

/** The parts of node-postgres the driver uses. */
interface QueryResultLike {
  rows: Record<string, unknown>[];
}
interface PgClientLike {
  readonly processID: number | null;
  readonly host: string;
  readonly port: number;
  readonly user?: string;
  readonly database?: string;
  readonly password?: unknown;
  readonly ssl?: unknown;
  query(text: string, values?: unknown[]): Promise<QueryResultLike>;
  query(config: { text: string; values?: unknown[] }): Promise<QueryResultLike>;
  getTransactionStatus(): string | null;
  connect(): Promise<void>;
  end(): Promise<void>;
}
interface PoolClientLike extends PgClientLike {
  release(error?: Error | boolean): void;
}
interface PgModule {
  Client: new (config: Record<string, unknown>) => PgClientLike;
  Pool: new (...args: never[]) => { connect(): Promise<PoolClientLike> };
}
/** The runtime's Client (vecdslPgvectorRuntime.ts): its private members are plain properties at run time. */
interface RuntimeClient {
  host: string;
  port: number;
  user: string;
  database: string;
  ssl: boolean;
  connectTimeoutMillis: number;
  password: unknown;
  connections: Map<string, PgClientLike>;
  connection(database?: string): Promise<PgClientLike>;
  forget(database: string): Promise<void>;
  close(): Promise<void>;
}
interface Runtime {
  UnsupportedFeature: new (message?: string) => Error;
  Client: { prototype: object };
  connect(options: { url: string; passwordVariable?: string }): Promise<RuntimeClient>;
  env(name: string): string;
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

function pg(): PgModule {
  return require(SDK_PACKAGE) as PgModule;
}

// ---------------------------------------------------------------- query tracking, for the stop rules

interface Tracked {
  current: string | null;
  failed: boolean;
}
const TRACKED = new WeakMap<object, Tracked>();

/** The query a runtime connection runs now, and whether one of the current call failed: the driver wraps the
 * connection's `query` once (the runtime awaits each query before the next, so one slot is enough). */
function track(connection: PgClientLike): Tracked {
  let state = TRACKED.get(connection);
  if (state !== undefined) return state;
  const created: Tracked = { current: null, failed: false };
  state = created;
  TRACKED.set(connection, created);
  const original = connection.query.bind(connection) as (...args: unknown[]) => unknown;
  (connection as unknown as { query: (...args: unknown[]) => unknown }).query = (...args: unknown[]) => {
    const first = args[0];
    created.current = typeof first === "string" ? first : (first as { text?: string } | null)?.text ?? null;
    const result = original(...args);
    if (result !== null && typeof result === "object" && typeof (result as Promise<unknown>).then === "function") {
      return (result as Promise<unknown>).then((value) => {
        created.current = null;
        return value;
      }, (error: unknown) => {
        created.current = null;
        created.failed = true;
        throw error;
      });
    }
    return result;
  };
  return created;
}

function connectionsOf(client: RuntimeClient): PgClientLike[] {
  return [...client.connections.values()];
}

/** Stops a running statement at the deadline or on `cancel()`: `pg_cancel_backend(pid)` of every runtime connection
 * that runs a query of the call, from a second connection, every 10 ms until the call ends. It never cancels
 * the runtime's BEGIN, COMMIT or ROLLBACK, and stops once a query of the call failed: the runtime then
 * rolls back. */
class Watch {
  reason: "timeout" | "cancel" | null = null;
  private timer: NodeJS.Timeout | null = null;
  private repeat: NodeJS.Timeout | null = null;
  private canceller: Promise<PgClientLike | null> | null = null;
  private sending = false;
  private readonly onAbort: () => void;

  constructor(private readonly context: ExecutionContext, private readonly client: RuntimeClient) {
    for (const connection of connectionsOf(client)) {
      const state = track(connection);
      state.failed = false;
    }
    this.onAbort = () => this.stop("cancel");
    if (context.timeoutMs !== null && context.timeoutMs !== undefined) {
      this.timer = setTimeout(() => this.stop("timeout"), context.timeoutMs);
    }
    if (context.signal.aborted) this.stop("cancel");
    else context.signal.addEventListener("abort", this.onAbort, { once: true });
  }

  private opener(): Promise<PgClientLike | null> {
    if (this.canceller === null) {
      const c = this.client;
      this.canceller = (async () => {
        const other = new (pg().Client)({ host: c.host, port: c.port, user: c.user, password: c.password, database: c.database,
          ssl: c.ssl, connectionTimeoutMillis: c.connectTimeoutMillis, application_name: "vecdsl-driver-pgvector cancel" });
        try {
          await other.connect();
          return other;
        } catch {
          return null;
        }
      })();
    }
    return this.canceller;
  }

  private async interrupt(): Promise<void> {
    if (this.sending) return;
    this.sending = true;
    try {
      const targets = connectionsOf(this.client).filter((connection) => {
        const state = track(connection);
        return !state.failed && state.current !== null && !CONTROL.test(state.current) && connection.processID !== null;
      });
      if (targets.length === 0) return;
      const other = await this.opener();
      if (other === null) return;
      for (const connection of targets) {
        try {
          await other.query("SELECT pg_cancel_backend($1)", [connection.processID]);
        } catch {
          // the cancel connection failed; the next tick tries again
        }
      }
    } finally {
      this.sending = false;
    }
  }

  private stop(reason: "timeout" | "cancel"): void {
    if (this.reason !== null) return;
    this.reason = reason;
    void this.interrupt();
    this.repeat = setInterval(() => void this.interrupt(), REPEAT_MS);
  }

  async end(): Promise<void> {
    if (this.timer !== null) clearTimeout(this.timer);
    if (this.repeat !== null) clearInterval(this.repeat);
    this.context.signal.removeEventListener("abort", this.onAbort);
    while (this.sending) await new Promise((resolve) => setTimeout(resolve, 2));
    if (this.canceller !== null) {
      const other = await this.canceller;
      if (other !== null) await other.end().catch(() => undefined);
    }
    if (this.reason === null) return;
    // a cancel can land as the stopped query ends, on the runtime's ROLLBACK: what a stopped call left open is
    // rolled back here
    for (const connection of connectionsOf(this.client)) {
      try {
        if (connection.getTransactionStatus() !== "I") await connection.query("ROLLBACK");
      } catch {
        // a broken connection is reported by the next statement
      }
    }
  }
}

/** The server's own bound for the statement's queries while a timeout is set: `statement_timeout` on every runtime
 * connection, restored after the call. */
async function withStatementTimeout<T>(client: RuntimeClient, timeoutMs: number | null, body: () => Promise<T>): Promise<T> {
  if (timeoutMs === null || timeoutMs === undefined) return body();
  const restore: [PgClientLike, string][] = [];
  for (const connection of connectionsOf(client)) {
    try {
      const previous = await connection.query("SELECT current_setting('statement_timeout') AS value");
      await connection.query("SELECT set_config('statement_timeout', $1, false)", [`${Math.max(1, Math.ceil(timeoutMs))}ms`]);
      restore.push([connection, String(previous.rows[0]?.value ?? "0")]);
    } catch {
      // a connection that cannot take the setting is bounded by the Watch alone
    }
  }
  try {
    return await body();
  } finally {
    for (const [connection, value] of restore) {
      try {
        await connection.query("SELECT set_config('statement_timeout', $1, false)", [value]);
      } catch {
        // reported by the next statement
      }
    }
  }
}

// ---------------------------------------------------------------- the driver

function optionsCheck(options: Readonly<Record<string, unknown>>): void {
  const unknown = Object.keys(options).filter((k) => !(OPTIONS as readonly string[]).includes(k)).sort();
  if (unknown.length > 0) {
    throw driverError("VN000", `unknown pgvector connection options ${JSON.stringify(unknown)}; known: ${JSON.stringify(OPTIONS)}`);
  }
}

function typeName(value: unknown): string {
  if (value === null) return "null";
  if (typeof value === "object") return (value as object).constructor?.name ?? "Object";
  return typeof value;
}

/** What a wrapped session holds besides the session itself: the client checked out of an application's pool. */
const POOLED = new WeakMap<object, PoolClientLike>();

async function adopt(rt: Runtime, connection: PgClientLike): Promise<{ adopted: RuntimeClient; changed: string[] }> {
  const status = connection.getTransactionStatus();
  if (status !== null && status !== "I") {
    throw driverError("VN000", "the application's client is inside a transaction; every generated statement runs in its own "
      + "BEGIN ... COMMIT, so wrap an idle client");
  }
  const changed: string[] = [];
  const installed = await connection.query("SELECT 1 FROM pg_extension WHERE extname = 'vector'");
  if (installed.rows.length === 0) {
    await connection.query("CREATE EXTENSION IF NOT EXISTS vector");
    changed.push("extension vector");
  }
  const database = String(connection.database ?? connection.user ?? "postgres");
  const adopted = Object.create(rt.Client.prototype) as RuntimeClient;
  Object.assign(adopted, {
    host: connection.host, port: connection.port, user: String(connection.user ?? "postgres"), database,
    ssl: Boolean(connection.ssl), connectTimeoutMillis: 10_000, password: connection.password,
    connections: new Map<string, PgClientLike>([[database, connection]]),
  });
  return { adopted, changed };
}

export const driver: CoreVendorDriver = {
  descriptor(): Descriptor {
    return {
      vendor: VENDOR, driverVersion: VERSION, vdbcVersion: "0.1", vecdslRange: ">=1.0,<2.0", sdk: sdk(),
      conformance: "VDBC Execute",
    };
  },

  features(): DriverFeatures {
    return driverFeatures({ cancel: true, timeout: "vendor", windowedTotals: false, sessionSettings: SESSION_SETTINGS });
  },

  accepts(url: string): boolean {
    const part = url.startsWith(PREFIX) ? url.slice(PREFIX.length) : "";
    return part.startsWith("postgresql://") || part.startsWith("postgres://");
  },

  async open(url, options, env): Promise<Session> {
    if (!this.accepts(url)) {
      throw driverError("VN000", `not a pgvector URL: ${JSON.stringify(url)} (vecdsl:pgvector:postgresql://<user>@<host>:<port>/<database>)`);
    }
    optionsCheck(options);
    const rt = runtime();
    // An unset variable means no password, as in the generated programs (process.env) and in Python.
    const variable = String(options.passwordEnv || DEFAULT_PASSWORD_ENV);
    const password = env(variable);
    let client: RuntimeClient;
    try {
      client = await rt.connect({ url: url.slice(PREFIX.length), passwordVariable: variable });
    } catch (error) {
      // the runtime's own URI checks (scheme, no password in the URI)
      throw driverError("VN000", String((error as Error)?.message ?? error), error);
    }
    client.password = password;
    const primary = await client.connection();
    return { owned: true, client: primary, runtimeClient: client, settings: [] };
  },

  async wrap(client, options): Promise<Session> {
    const rt = runtime();
    const api = pg();
    const isPool = client instanceof api.Pool;
    if (!(client instanceof api.Client) && !isPool) {
      throw driverError("VN004", `a pgvector connection wraps a pg.Client or a pg.Pool of node-postgres, not ${typeName(client)}`);
    }
    if (Object.keys(options).length > 0) {
      throw driverError("VN000", `a wrapped pgvector connection takes no options, got ${JSON.stringify(Object.keys(options).sort())}`);
    }
    // a pool: one client checked out for the connection's lifetime, released by close() (the runtime runs BEGIN and
    // COMMIT on one connection)
    const connection = isPool ? await (client as InstanceType<PgModule["Pool"]>).connect() : client as PgClientLike;
    try {
      const { adopted, changed } = await adopt(rt, connection);
      if (isPool) POOLED.set(adopted, connection as PoolClientLike);
      return { owned: false, client, runtimeClient: adopted, settings: changed };
    } catch (error) {
      if (isPool) (connection as PoolClientLike).release();
      throw error;
    }
  },

  async execute(session, plan, bindings, context): Promise<RawResult> {
    const rt = runtime();
    const client = session.runtimeClient as RuntimeClient;
    const watch = new Watch(context, client);
    let raw: unknown;
    try {
      raw = await withStatementTimeout(client, context.timeoutMs, () =>
        ENV.run(context.env, () => plan.compiled(session.runtimeClient, bindings)));
    } catch (failure) {
      if (failure instanceof rt.UnsupportedFeature) throw new RuntimeRefusal(failure.message, { cause: failure });
      const state = (failure as { code?: unknown } | null)?.code;
      const timedOut = watch.reason === "timeout"
        || (watch.reason === null && state === QUERY_CANCELED && /statement timeout/i.test(String((failure as Error).message)));
      if (state === QUERY_CANCELED && timedOut) {
        throw driverError("VT000", `the statement exceeded its timeout of ${context.timeoutMs} ms (PostgreSQL: ${(failure as Error).message})`, failure);
      }
      throw failure;
    } finally {
      await watch.end();
    }
    return adapt(plan, raw);
  },

  translate(error: unknown): VendorFailure {
    const message = error instanceof Error ? error.message : String(error);
    const code = (error as { code?: unknown } | null)?.code;
    const isSqlState = typeof code === "string" && /^[0-9A-Z]{5}$/.test(code) && typeof (error as { severity?: unknown }).severity === "string";
    if (isSqlState) {
      const state = code as string;
      if (SQLSTATE_CONFLICT.includes(state)) return { code: "VE002", transient: false, vendorCode: state, vendorMessage: message };
      if (SQLSTATE_MISSING.includes(state)) return { code: "VE003", transient: false, vendorCode: state, vendorMessage: message };
      if (SQLSTATE_TRANSIENT.includes(state)) return { code: "VE001", transient: true, vendorCode: state, vendorMessage: message };
      if (state.startsWith("08") || ["57P01", "57P02", "57P03"].includes(state)) {
        return { code: "VN001", transient: true, vendorCode: state, vendorMessage: message };
      }
      return { code: "VE000", transient: false, vendorCode: state, vendorMessage: message };
    }
    const vendorCode = typeof code === "string" ? code : typeName(error);
    const lowered = message.toLowerCase();
    if (code === "ETIMEDOUT" || lowered.includes("connection timeout") || lowered.includes("timeout expired")) {
      return { code: "VT001", transient: true, vendorCode, vendorMessage: message };
    }
    if (code === "ECONNRESET" || code === "EPIPE" || lowered.includes("connection terminated") || lowered.includes("not queryable")
      || lowered.includes("closed")) {
      return { code: "VN001", transient: true, vendorCode, vendorMessage: message };
    }
    if (typeof code === "string" && /^E[A-Z]+$/.test(code)) return { code: "VN000", transient: true, vendorCode, vendorMessage: message };
    if (lowered.includes("password") || lowered.includes("sasl") || lowered.includes("scram")) {
      return { code: "VN000", transient: true, vendorCode, vendorMessage: message };
    }
    return { code: "VE000", transient: false, vendorCode, vendorMessage: message };
  },

  /** PostgreSQL's `server_version` and the installed pgvector version, for example "18.6; pgvector 0.8.7". */
  async serverVersion(session): Promise<string | null> {
    const primary = primaryOf(session);
    const result = await primary.query("SELECT current_setting('server_version') AS server, (SELECT extversion FROM pg_extension "
      + "WHERE extname = 'vector') AS vector");
    const row = result.rows[0];
    if (row === undefined) return null;
    return row.vector ? `${String(row.server)}; pgvector ${String(row.vector)}` : String(row.server);
  },

  /** A positive check of the client (SPEC 6.3, item 4): the connection answers a trivial query. */
  async isValid(session): Promise<boolean> {
    try {
      await primaryOf(session).query("SELECT 1");
      return true;
    } catch {
      return false;
    }
  },

  async close(session): Promise<void> {
    const client = session.runtimeClient as RuntimeClient;
    if (session.owned) {
      await client.close();
      return;
    }
    const primary = primaryOf(session);
    for (const [name, connection] of [...client.connections.entries()]) {
      if (connection !== primary) await client.forget(name);
    }
    const pooled = POOLED.get(client);
    if (pooled !== undefined) {
      POOLED.delete(client);
      pooled.release();
    }
  },

  runtime(): RuntimeSupport {
    const module = runtime();
    return {
      libraries: [{ file: RUNTIME_FILE, source: runtimeSource as string, module }],
      require: (specifier: string) => require(specifier),
    };
  },
};

/** The connection a session's own checks use: the owned primary connection, the wrapped client, or the client checked
 * out of a wrapped pool. */
function primaryOf(session: Session): PgClientLike {
  const pooled = POOLED.get(session.runtimeClient as object);
  return pooled ?? session.client as PgClientLike;
}

// ---------------------------------------------------------------- results

/** The runtime's return value in the shapes of SPEC 9.3. Only hits change (each JSON object holds the key, `score` for
 * statements with a score, and the output fields), at the top level of a ROWS statement and in the ROWS items of a
 * BATCH statement. */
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
