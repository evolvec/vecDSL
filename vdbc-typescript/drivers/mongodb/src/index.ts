// @vecdsl/driver-mongodb: the VDBC 0.1 vendor driver for MongoDB with MongoDB Search and Vector Search (mongot), through
// the official mongodb driver for Node.js. The TypeScript counterpart of vdbc-python/drivers/mongodb.
//
// The driver implements the Driver SPI of @vecdsl/driver (SPEC 9.1). It runs the generated statement
// methods the core hands it in each plan; it holds no mapping from vecDSL to MongoDB commands (the generator builds every
// command document, index definition and pipeline). The generated runtime library `vecdslMongodbRuntime.ts` and the
// shared result-shape module `vecdslShapes.ts` it imports ship in this package byte for byte as `vecdsl gen --target
// mongodb --lang typescript` writes them (runtime/, checked by vdbc-typescript/drivers/tools/sync_runtime.mjs), compiled
// with the generated tsconfig's options into dist/runtime/; the core refuses to load a program whose generated
// runtime differs. `vecdslShapes.ts` is the same file the OpenSearch driver ships (generator/common/shapes).
//
// The target is one mongod with mongot as a single-node replica set, as the image `mongodb/mongodb-atlas-local:9.0.4` of
// the generated compose file runs them; an Atlas cluster (`mongodb+srv://`) is not a target (as the Python driver).
//
// Where the driver adds code, and why (everything else is the generated code and its runtime):
//
// | code | why |
// |---|---|
// | URL `vecdsl:mongodb:mongodb://<host>:<port>/[?<options>]` and the options `user`, `passwordEnv`, `timeoutSeconds` | the generated program reads VECDSL_MONGODB_URI, the user from VECDSL_MONGODB_USER and the password from VECDSL_MONGODB_PASSWORD; a VDBC connection takes the server from the URL and the credential from the variables the options name, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10) |
// | refusals of the URL: user information, `mongodb+srv://`, a database in the path | credentials never travel in a URL (SPEC 10); an Atlas cluster is not a target; the path of a MongoDB URI names the authentication database, which the generated runtime fixes to `admin` (a user of another database connects through `wrap`) |
// | the runtime's `Client` built without its constructor, and one `ping` at `connect` | the runtime's constructor reads the user and the password from process.env; the driver reads them through the resolver and builds the `MongoClient` with the runtime's own settings (the three timeouts, `appName` vecdsl, `authSource` admin); the Node driver connects lazily, so the driver asks the server once at `connect`, which makes an unreachable server or a wrong password a connect error (VN000) rather than the first statement's |
// | `wrap`: the runtime's `Client` built over the application's `MongoClient` | the runtime has no constructor that adopts a client; nothing is changed on the application's client (no session settings). The package has one MongoClient class for `require` and `import` (its ES module entry re-exports the CommonJS build), so the dual-package check finds one class |
// | hits: the key field, `score`, `highlights` (or the shared module's `highlight`) and `explanation` taken out of each record | the runtime returns one record per hit with the key, `score` (canonical) and the fields side by side, a keyword search's highlights and score details as members; the SPI wants `{key, score, fields, highlight, explanation}` (SPEC 9.3) |
// | `translate` | the runtime's `MongodbFailure` ("<command> on <database> failed: <code name>: <message>", "<op> into <namespace> failed: <code>: <message>") and the Node driver's own errors to VDBC codes by the server's error code and code name; the vendor code `<code> <codeName>` as the Python driver gives it, the message and the error unchanged (SPEC 8.3). The runtime does not chain the driver's error, so the code is read from its message and completed from the table of server codes below; a wait of the runtime that passes its limit (an index build, a write mongot does not show yet) is VT000 with the vendor code `vecdsl.visibility` (SPEC 6.4, "Execution", item 9; D26) |
// | `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
//
// Not offered, as in Python: cancellation (`features().cancel` false: the generated runtime runs commands and aggregations
// without an operation id or comment the driver could pass to killOp and without an AbortSignal; closing the client ends
// the connection, not a statement, and a write the server received is applied in whole commands, while mongod stops a
// read whose client went away; tools/probe_mongodb_abort.mjs measures it) and a vendor-enforced
// statement timeout (`features().timeout` "core"). `timeoutSeconds` (30 s, as in the generated programs) is the Node
// driver's server selection, connect and socket timeout, which bounds each command of a statement, not the statement.
// Transactions are the program's `transaction` statement (the runtime's multi-document transaction, aborted on any error
// inside the runtime), not a VDBC transaction (`features().transactions` none, D6); as cancel is false no call of the
// driver is ever stopped half-way, so a rollback after the stop has nothing to roll back.
//
// Visibility (D26): the waits are the generated runtime's (every write into a collection with search indexes polls
// mongot until it shows the write; created and updated search indexes are awaited until READY and queryable on their new
// definition). The driver adds none (SPEC 9.4, rule 6).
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
export const VENDOR = "mongodb";
export const SDK_PACKAGE = "mongodb";
/** The range the generated TypeScript pins (package.json of the generated project). */
export const SUPPORTED = "~7.9.0";
/** The variable the generated programs (and the compose file's root user) read the user from; unset: no authentication. */
export const DEFAULT_USER_ENV = "VECDSL_MONGODB_USER";
/** The variable the generated programs (and the compose file) read the password from; `passwordEnv` names another one. */
export const DEFAULT_PASSWORD_ENV = "VECDSL_MONGODB_PASSWORD";
/** The timeout of the generated programs (`timeoutSeconds` of their `connect`). */
export const DEFAULT_TIMEOUT_SECONDS = 30;
/** The authentication database of the generated runtime. */
export const AUTH_SOURCE = "admin";
/** The vendor code of a runtime wait that passed its limit (SPEC 6.4, "Execution", item 9). */
export const VISIBILITY = "vecdsl.visibility";
const PREFIX = "vecdsl:mongodb:";
const OPTIONS = ["user", "passwordEnv", "timeoutSeconds"] as const;
const RUNTIME_FILE = "vecdslMongodbRuntime.ts";
const SHAPES_FILE = "vecdslShapes.ts";
const FILES = [RUNTIME_FILE, SHAPES_FILE];

/** The server error codes the driver classifies, with their code names (MongoDB's error_codes.yml), so that a code
 * the runtime's message gives by number or by name yields `<code> <codeName>` as the Python driver's vendor code. */
export const CODE_NAMES: Readonly<Record<number, string>> = {
  2: "BadValue", 6: "HostUnreachable", 7: "HostNotFound", 8: "UnknownError", 9: "FailedToParse", 11: "UserNotFound",
  13: "Unauthorized", 14: "TypeMismatch", 18: "AuthenticationFailed", 20: "IllegalOperation", 26: "NamespaceNotFound",
  27: "IndexNotFound", 31: "RoleNotFound", 40: "ConflictingUpdateOperators", 43: "CursorNotFound",
  48: "NamespaceExists", 50: "MaxTimeMSExpired", 51: "DuplicateKeyValue", 59: "CommandNotFound", 64: "WriteConcernFailed",
  67: "CannotCreateIndex", 68: "IndexAlreadyExists", 72: "InvalidOptions", 85: "IndexOptionsConflict",
  86: "IndexKeySpecsConflict", 89: "NetworkTimeout", 91: "ShutdownInProgress", 112: "WriteConflict",
  121: "DocumentValidationFailure", 166: "CommandNotSupportedOnView", 189: "PrimarySteppedDown", 251: "NoSuchTransaction",
  262: "ExceededTimeLimit", 8000: "AtlasError", 9001: "SocketException", 10107: "NotWritablePrimary", 11000: "DuplicateKey",
  11600: "InterruptedAtShutdown", 11601: "Interrupted", 11602: "InterruptedDueToReplStateChange",
  13435: "NotPrimaryNoSecondaryOk", 13436: "NotPrimaryOrSecondary", 31082: "SearchNotEnabled",
};
const CODE_OF: Readonly<Record<string, number>> = Object.fromEntries(Object.entries(CODE_NAMES).map(([code, name]) => [name, Number(code)]));
/** DuplicateKey (and its legacy forms), NamespaceExists, IndexAlreadyExists, IndexOptionsConflict, IndexKeySpecsConflict,
 * WriteConflict (the Python driver's _EXISTS_CODES). */
const EXISTS_CODES = new Set([11000, 11001, 12582, 48, 68, 85, 86, 112]);
/** NamespaceNotFound, IndexNotFound, UserNotFound, RoleNotFound. */
const MISSING_CODES = new Set([26, 27, 11, 31]);
/** Unauthorized, AuthenticationFailed, AtlasError (authentication). */
const AUTH_CODES = new Set([13, 18, 8000]);
const TRANSIENT_CODES = new Set([6, 7, 89, 91, 189, 262, 9001, 10107, 11600, 11602, 13435, 13436, 64]);
/** MaxTimeMSExpired, NetworkTimeout, ExceededTimeLimit. */
const TIMEOUT_CODES = new Set([50, 89, 262]);
/** The Node driver's errors that mean the server could not be reached (pymongo's ConnectionFailure and
 * ServerSelectionTimeoutError), and those that mean a timeout (pymongo's NetworkTimeout, ExecutionTimeout). */
const UNREACHABLE = ["MongoServerSelectionError", "MongoNetworkError", "MongoTopologyClosedError", "MongoPoolClosedError",
  "MongoServerClosedError"];
const TIMEOUTS = ["MongoNetworkTimeoutError", "MongoOperationTimeoutError", "MongoWaitQueueTimeoutError"];
/** The runtime's bounded waits (await_index, the probes after a write, update_search_index; D26), which raise a plain
 * Error where the Python runtime raises TimeoutError. */
const WAIT = /(?:was not queryable|did not show the write|did not list its new definition) within \d+(?:\.\d+)? seconds/;

const require = createRequire(import.meta.url);
const SOURCE_FOLDER = fileURLToPath(new URL("../runtime/", import.meta.url));
const COMPILED = "./runtime/vecdslMongodbRuntime.js";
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

/** npm's tilde range (`~7.9.0`: 7.9.0 up to, not including, 7.10.0); a pre-release is outside it. */
export function inTildeRange(version: string, range: string): boolean {
  const want = /^~(\d+)\.(\d+)\.(\d+)$/.exec(range);
  const have = /^(\d+)\.(\d+)\.(\d+)$/.exec(version);
  if (want === null || have === null) return false;
  return have[1] === want[1] && have[2] === want[2] && Number(have[3]) >= Number(want[3]);
}

function sdk(): SdkInfo {
  return { package: SDK_PACKAGE, installed: installedVersion(SDK_PACKAGE), supported: SUPPORTED };
}

/** The parts of a MongoClient of the mongodb package the driver uses. */
export interface MongoClientLike {
  db(name: string): { command(document: Record<string, unknown>): Promise<Record<string, unknown>> };
  close(): Promise<void>;
}
interface RuntimeClient {
  readonly url: string;
  readonly mongo: MongoClientLike;
  readonly timeoutSeconds: number;
  close(): Promise<void>;
}
interface Runtime {
  UnsupportedFeature: new (message?: string) => Error;
  MongodbFailure: new (message?: string) => Error;
  Client: { prototype: RuntimeClient };
  env(name: string): string;
}
type MongoClass = new (url: string, options: Record<string, unknown>) => MongoClientLike;

const ENV = new AsyncLocalStorage<(name: string) => string | undefined>();
let runtimeModule: Runtime | null = null;
let shapesModule: unknown = null;
const runtimeSources: Record<string, string> = {};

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
  const stamp = JSON.parse(readFileSync(fileURLToPath(new URL("./runtime/SOURCES.json", import.meta.url)), "utf8")) as Record<string, string>;
  for (const file of FILES) {
    const source = readFileSync(join(SOURCE_FOLDER, file), "utf8");
    const digest = createHash("sha256").update(normalized(source), "utf8").digest("hex");
    if (stamp[file] !== digest) {
      throw driverError("VI000", `the compiled runtime in dist/runtime was not built from runtime/${file}; run npm run build`);
    }
    runtimeSources[file] = source;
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
  return loaded;
}

/** The MongoClient class the compiled runtime uses (the package's CommonJS build; its ES module entry re-exports it). */
function mongoClass(): MongoClass {
  return (require(SDK_PACKAGE) as { MongoClient: MongoClass }).MongoClient;
}

let clientClasses: Promise<Function[]> | null = null;
/** The MongoClient classes an application may hold: the CommonJS build (`require`) and the ES module entry (`import`);
 * the mongodb package's ES module entry re-exports the CommonJS class, so this is one class, checked rather
 * than assumed. */
function mongoClasses(): Promise<Function[]> {
  if (clientClasses === null) {
    clientClasses = (async () => {
      const classes: Function[] = [mongoClass()];
      try {
        const esm = (await import(SDK_PACKAGE)) as { MongoClient?: Function };
        if (esm.MongoClient !== undefined && !classes.includes(esm.MongoClient)) classes.push(esm.MongoClient);
      } catch {
        // the CommonJS class alone
      }
      return classes;
    })();
  }
  return clientClasses;
}

/** A runtime `Client` over a MongoClient (the runtime's constructor would read the environment). */
function adopt(rt: Runtime, mongo: MongoClientLike, url: string, timeoutSeconds: number): RuntimeClient {
  const client = Object.create(rt.Client.prototype) as { url: string; mongo: MongoClientLike; timeoutSeconds: number };
  client.url = url;
  client.mongo = mongo;
  client.timeoutSeconds = timeoutSeconds;
  return client as RuntimeClient;
}

// ---------------------------------------------------------------- the URL

/** The MongoDB URI of a VDBC URL; refuses what the driver does not connect to (as the Python driver). */
export function endpoint(part: string): string {
  if (part.startsWith("mongodb+srv://")) {
    throw driverError("VN000", "mongodb+srv:// names an Atlas cluster, which is not a target of the generated programs; "
      + "connect to the Atlas Local deployment with mongodb://<host>:<port>");
  }
  if (!part.startsWith("mongodb://")) {
    throw driverError("VN000", `not a MongoDB URL: ${JSON.stringify(part)} (vecdsl:mongodb:mongodb://<host>:27017/)`);
  }
  const authority = (part.slice("mongodb://".length).split("/", 1)[0] ?? "").split("?", 1)[0] ?? "";
  if (authority.includes("@")) {
    throw driverError("VN000", "the server URL must not contain user information; name the user in the option user and "
      + "the password's variable in passwordEnv");
  }
  if (authority === "") throw driverError("VN000", `not a MongoDB URL: ${JSON.stringify(part)} (no host)`);
  const first = authority.split(",", 1)[0] ?? "";
  const port = /^(?:\[[^\]]*\]|[^:]*)(?::(.*))?$/.exec(first)?.[1];
  if (port !== undefined && !/^\d{1,5}$/.test(port)) {
    throw driverError("VN000", `not a MongoDB URL: ${JSON.stringify(part)} (the port ${JSON.stringify(port)} is not a number)`);
  }
  const rest = part.slice("mongodb://".length + authority.length);
  const path = rest.split("?", 1)[0] ?? "";
  if (path !== "" && path !== "/") {
    throw driverError("VN000", `the URL names the database ${JSON.stringify(path.replace(/^\/+/, ""))}: the path of a MongoDB `
      + "URI is its authentication database, which the generated programs fix to admin, and a vecDSL logical database is "
      + "a MongoDB database the program names; a user of another database connects through wrap");
  }
  return part;
}

// ---------------------------------------------------------------- the driver

function optionsCheck(options: Readonly<Record<string, unknown>>): void {
  const unknown = Object.keys(options).filter((k) => !(OPTIONS as readonly string[]).includes(k)).sort();
  if (unknown.length > 0) {
    throw driverError("VN000", `unknown MongoDB connection options ${JSON.stringify(unknown)}; known: ${JSON.stringify(OPTIONS)}`);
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
    // windowedTotals: a vector search's with-total and aggregate run in $facet after $vectorSearch, whose limit is the
    // window, and the shared result-shape module counts its candidate window (MAPPING.md note 20), as in Python
    return driverFeatures({ cancel: false, timeout: "core", windowedTotals: true, sessionSettings: [] });
  },

  accepts(url: string): boolean {
    const part = url.startsWith(PREFIX) ? url.slice(PREFIX.length) : "";
    return (part.startsWith("mongodb://") || part.startsWith("mongodb+srv://")) && (part.split("//", 2)[1] ?? "") !== "";
  },

  async open(url, options, env): Promise<Session> {
    if (!this.accepts(url)) {
      throw driverError("VN000", `not a MongoDB URL: ${JSON.stringify(url)} (vecdsl:mongodb:mongodb://<host>:27017/)`);
    }
    optionsCheck(options);
    const part = endpoint(url.slice(PREFIX.length));
    const rt = runtime();
    const value = options.timeoutSeconds;
    const timeout = value === undefined || value === null ? DEFAULT_TIMEOUT_SECONDS : Number(value);
    const millis = Math.round(timeout * 1000);
    const settings: Record<string, unknown> = {
      serverSelectionTimeoutMS: millis, connectTimeoutMS: millis, socketTimeoutMS: millis, appName: "vecdsl",
    };
    // The user from the option, else the variable the generated programs read; unset: no authentication. The
    // password from the variable passwordEnv names; a user without a password is refused, as the runtime refuses it.
    const user = options.user || env(DEFAULT_USER_ENV);
    if (user) {
      const variable = String(options.passwordEnv || DEFAULT_PASSWORD_ENV);
      const password = env(variable);
      if (password === undefined) {
        throw driverError("VN000", `the environment variable ${variable} is not set (the password of the MongoDB user)`);
      }
      settings.auth = { username: String(user), password };
      settings.authSource = AUTH_SOURCE;
    }
    const MongoClient = mongoClass();
    let mongo: MongoClientLike;
    try {
      mongo = new MongoClient(part, settings);
    } catch (error) {
      // the Node driver parses the URI in its constructor (an unknown URI option, a malformed host)
      throw driverError("VN000", `not a MongoDB URL: ${JSON.stringify(part)} (${error instanceof Error ? error.message : String(error)})`, error);
    }
    try {
      await mongo.db("admin").command({ ping: 1 });
    } catch (error) {
      await mongo.close().catch(() => undefined);
      const failure = driver.translate(error);
      throw driverError(failure.code === "VT000" ? "VT000" : "VN000",
        `cannot connect to MongoDB: ${failure.vendorCode}: ${failure.vendorMessage}`, error);
    }
    return { owned: true, client: mongo, runtimeClient: adopt(rt, mongo, part, timeout), settings: [] };
  },

  async wrap(client, options): Promise<Session> {
    const rt = runtime();
    const classes = await mongoClasses();
    if (!classes.some((klass) => client instanceof klass)) {
      throw driverError("VN004", `a MongoDB connection wraps a MongoClient of ${SDK_PACKAGE}, not ${typeName(client)}`);
    }
    if (Object.keys(options).length > 0) {
      throw driverError("VN000", `a wrapped MongoDB connection takes no options, got ${JSON.stringify(Object.keys(options).sort())}`);
    }
    return {
      owned: false, client, runtimeClient: adopt(rt, client as MongoClientLike, "the application's MongoClient", DEFAULT_TIMEOUT_SECONDS),
      settings: [],
    };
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
    const answer = serverAnswer(error);
    if (answer !== null) {
      const { number, name } = answer;
      const vendorCode = number !== null && name !== null ? `${number} ${name}` : number !== null ? String(number) : String(name);
      if (number !== null && TIMEOUT_CODES.has(number)) return failure("VT000", true, vendorCode);
      if (number !== null && AUTH_CODES.has(number)) return failure("VN000", true, vendorCode);
      if (number !== null && EXISTS_CODES.has(number)) return failure("VE002", false, vendorCode);
      if (number !== null && MISSING_CODES.has(number)) return failure("VE003", false, vendorCode);
      if ((number !== null && TRANSIENT_CODES.has(number)) || answer.labels.includes("TransientTransactionError")
        || answer.labels.includes("RetryableWriteError")) {
        return failure("VE001", true, vendorCode);
      }
      return failure("VE000", false, vendorCode);
    }
    // the Node driver's own errors, behind the runtime's "<what> failed (<ErrorName>): <message>" or let through
    const kind = clientError(error);
    if (kind !== null) {
      if (kind === "MongoNotConnectedError" || kind === "MongoClientClosedError"
        || (kind === "MongoTopologyClosedError" && lowered.includes("closed"))) {
        // a closed MongoClient: "Client must be connected before running operations", and a command that close()
        // interrupted on the client, "Operation interrupted because client was closed" (pymongo's InvalidOperation
        // after close; the server still applies a write it received)
        return failure("VN001", true, kind);
      }
      if (TIMEOUTS.includes(kind) || /timed out/.test(lowered)) return failure("VT000", true, kind);
      if (UNREACHABLE.includes(kind)) return failure("VN000", true, kind);
      if (kind === "MongoBulkWriteError" && lowered.includes("e11000")) return failure("VE002", false, "11000 DuplicateKey");
    }
    const name = kind ?? typeName(error);
    if (WAIT.test(message)) return failure("VT000", true, VISIBILITY);
    if (lowered.includes("already exist")) return failure("VE002", false, name);
    if (lowered.includes("not found") || lowered.includes("does not exist")) return failure("VE003", false, name);
    return failure("VE000", false, name);
  },

  /** A positive check of the client (SPEC 6.3, item 4): the server answers `ping` (a closed MongoClient raises
   * MongoNotConnectedError: the Node driver's close() is terminal, as PyMongo's). */
  async isValid(session): Promise<boolean> {
    try {
      const answer = await (session.client as MongoClientLike).db("admin").command({ ping: 1 });
      return Number(answer?.ok ?? 0) === 1;
    } catch {
      return false;
    }
  },

  /** The server's version (`buildInfo`, `version`), for example "9.0.4" (SPEC 7.1). */
  async serverVersion(session): Promise<string | null> {
    const info = await (session.client as MongoClientLike).db("admin").command({ buildInfo: 1 });
    const version = info?.version;
    return version === undefined || version === null ? null : String(version);
  },

  async close(session): Promise<void> {
    if (session.owned) await (session.client as MongoClientLike).close();
  },

  runtime(): RuntimeSupport {
    const module = runtime();
    return {
      libraries: [
        { file: RUNTIME_FILE, source: runtimeSources[RUNTIME_FILE] as string, module },
        { file: SHAPES_FILE, source: runtimeSources[SHAPES_FILE] as string, module: shapesModule },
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

/** The server's error code and code name, with the error labels: from a MongoServerError (or a write error of one) in the
 * chain, or from the runtime's MongodbFailure, whose message is "<what> failed: <code name or code>: <message>" (the
 * runtime does not chain the driver's error). The other half is completed from CODE_NAMES. */
function serverAnswer(error: unknown): { number: number | null; name: string | null; labels: string[] } | null {
  for (const item of causes(error)) {
    if (item === null || typeof item !== "object") continue;
    const record = item as { code?: unknown; codeName?: unknown; errorLabels?: unknown; errorLabelSet?: unknown; writeErrors?: unknown };
    const kind = typeName(item);
    if (!/^Mongo[A-Za-z]*Error$/.test(kind) || kind === "MongoNotConnectedError" || kind === "MongoClientClosedError") continue;
    if (typeof record.code === "number") {
      const labels = record.errorLabelSet instanceof Set ? [...record.errorLabelSet].map(String)
        : Array.isArray(record.errorLabels) ? record.errorLabels.map(String) : [];
      const name = typeof record.codeName === "string" ? record.codeName : CODE_NAMES[record.code] ?? null;
      return { number: record.code, name, labels };
    }
  }
  const message = error instanceof Error ? error.message : String(error);
  // "<command> on <database> failed: NamespaceNotFound: ...", "insert into <db>.<coll> failed: 11000: E11000 ..."; a
  // client error is "<what> failed (<ErrorName>): ..." and is not a server answer
  const match = /\bfailed: ([A-Za-z][A-Za-z0-9]*|\d+): /.exec(message);
  if (match === null || match[1] === undefined) return null;
  const token = match[1];
  if (/^\d+$/.test(token)) {
    const number = Number(token);
    return { number, name: CODE_NAMES[number] ?? null, labels: [] };
  }
  return { number: CODE_OF[token] ?? null, name: token, labels: [] };
}

/** The name of a Node driver error in the chain (MongoServerSelectionError, MongoNotConnectedError, ...), or the one the
 * runtime's message names: "<what> failed (<ErrorName>): <message>". */
function clientError(error: unknown): string | null {
  for (const item of causes(error)) {
    const kind = typeName(item);
    // the Node driver's classes are Mongo<Name>Error; the runtime's own MongodbFailure is not one of them
    if (/^Mongo[A-Za-z]*Error$/.test(kind) && kind !== "MongoServerError") return kind;
  }
  const message = error instanceof Error ? error.message : String(error);
  const match = /\bfailed \((Mongo[A-Za-z]+)\): /.exec(message);
  return match !== null && match[1] !== undefined ? match[1] : null;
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
      // as the Python driver's `fields.pop("_id", fields.pop("id", None))`: `id` goes in either case, `_id` wins
      const id = (fields.id ?? null) as string | number;
      delete fields.id;
      key = "_id" in fields ? fields._id as string | number : id;
      delete fields._id;
    }
    let score: number | null = null;
    if (scored) {
      score = (fields.score ?? null) as number | null;
      delete fields.score;
    }
    // mongot's highlights ($meta searchHighlights) as the target gives them; the shared module names them highlight
    let highlight: JsonValue | undefined;
    if (highlighted) {
      if ("highlights" in fields) {
        highlight = fields.highlights;
        delete fields.highlights;
      } else if ("highlight" in fields) {
        highlight = fields.highlight;
        delete fields.highlight;
      }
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
