// @vecdsl/driver-pinecone: the VDBC 0.1 vendor driver for Pinecone serverless (API 2026-07), through the official
// Pinecone TypeScript SDK. The TypeScript counterpart of vdbc-python/drivers/pinecone.
//
// The driver implements the Driver SPI of @vecdsl/driver (SPEC 9.1). It runs the generated statement
// methods the core hands it in each plan; it holds no mapping from vecDSL to Pinecone requests (the generator builds every
// index schema, filter, scoring clause and write layout). The generated runtime library `vecdslPineconeRuntime.ts` ships in
// this package byte for byte as `vecdsl gen --target pinecone --lang typescript` writes it (runtime/, checked by
// vdbc-typescript/drivers/tools/sync_runtime.mjs), compiled with the generated tsconfig's options into dist/runtime/;
// the core refuses to load a program whose generated runtime differs.
//
// The target is a Pinecone project: the URL is its control plane (`https://api.pinecone.io`), and the data-plane host of
// each index comes from describing the index, as in the generated programs. Pinecone runs only as a managed service
// (Pinecone Local reached end of life on 7 October 2026); the generated compose file runs the Prism API mock, which checks
// request shapes and stores nothing (pinecone MAPPING.md, note 21).
//
// Where the driver adds code, and why (everything else is the generated code and its runtime):
//
// | code | why |
// |---|---|
// | URL `vecdsl:pinecone:https://<control host>` and the options `apiKeyEnv`, `timeoutSeconds`, `indexHost` | the generated program reads VECDSL_PINECONE_URI, the API key from VECDSL_PINECONE_API_KEY and an optional index host from VECDSL_PINECONE_INDEX_HOST; a VDBC connection takes the control plane from the URL and the key from the variable the option names, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10). `indexHost` sends every data-plane request to one host, which only the API mock and test servers need |
// | refusals of the URL: user information, a path, a query, `http://` to a host that is not the loopback | credentials never travel in a URL (SPEC 10; a key in the URL or in an option is VN002, the core's check); the API key goes in a header and must not cross a network in clear text, so plain HTTP is accepted only for a mock or test server on 127.0.0.1, ::1 or localhost |
// | the runtime's `Client` built through the runtime's `connect`, and one listing of the project's indexes at `connect` | the SDK checks nothing until the first request; the control-plane listing (free of read units) makes a wrong key or an unreachable control plane a connect error (VN000, VT001 for a timeout) rather than the first statement's |
// | `wrap`: the runtime's `Client` from `adopt` over the application's `Pinecone` | its REST helper needs the control-plane host and the API key, which the SDK's configuration holds (`getConfig()`); nothing is changed on the application's client, and closing the connection forgets only the data-plane handles the runtime opened. The runtime's `adopt` builds a second `Pinecone` with the application's configuration and fetch, wrapped in the fetch that records Pinecone's log positions, so a write through a wrapped client waits on the position as through `open` (closed) |
// | a closed mark on an owned client at `close` | `isValid` answers false for a closed connection's client without a request (the SDK's client has no close) |
// | hits: `id` (or the key field), `score` taken out of each record | the runtime returns one record per hit with the key under `id`, `score` (canonical) and the output fields side by side; the SPI wants `{key, score, fields}` (SPEC 9.3) |
// | `translate` | the SDK's errors (one class per HTTP status) and the runtime's `PineconeError` (REST, with the status and the error body) to VDBC codes; the message, `HTTP <status> <code>` and the error unchanged (SPEC 8.3); a wait of the runtime that passes its limit (an index that does not become ready or go away, a write the reads do not show yet) is VT000 with the vendor code `vecdsl.visibility` (SPEC 6.4, "Execution", item 9; D26) |
// | `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
//
// Not offered, as in Python: cancellation (`features().cancel` false: the generated runtime passes no AbortSignal of the
// statement to its requests, and Pinecone has no operation that stops a running request) and a vendor-enforced
// statement timeout (`features().timeout` "core"). `timeoutSeconds` (30 s, as in the generated programs) bounds each HTTP
// request, not a statement; the runtime's own waits keep their limits (VECDSL_PINECONE_WAIT_SECONDS, 180 s, and
// VECDSL_PINECONE_INDEX_TIMEOUT, 300 s, read from the process environment by the runtime).
//
// Visibility (D26): Pinecone applies writes asynchronously; the generated runtime waits after every write until searches
// reach the write's log position and filtered fetches show it (pinecone MAPPING.md, note 12), and waits until a created
// index is ready and a dropped one is gone (note 22). Index statistics (`describe ... stats`) stay eventually consistent.
// The driver adds no wait (SPEC 9.4, rule 6).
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
export const VENDOR = "pinecone";
export const SDK_PACKAGE = "@pinecone-database/pinecone";
/** The range the generated TypeScript pins (package.json of the generated project). */
export const SUPPORTED = "~9.2.0";
/** The variable the generated programs read the API key from (`api-key env(...)` in a program names another one). */
export const DEFAULT_API_KEY_ENV = "VECDSL_PINECONE_API_KEY";
/** The request timeout of the generated programs (the runtime's `Client.timeout`). */
export const DEFAULT_TIMEOUT_SECONDS = 30;
/** The control plane of a wrapped client whose configuration names none (the SDK's default). */
export const DEFAULT_CONTROL = "https://api.pinecone.io";
/** The API version the runtime speaks, reported as the server version. */
export const API_VERSION = "2026-07";
/** The vendor code of a runtime wait that passed its limit (SPEC 6.4, "Execution", item 9). */
export const VISIBILITY = "vecdsl.visibility";
const PREFIX = "vecdsl:pinecone:";
const OPTIONS = ["apiKeyEnv", "timeoutSeconds", "indexHost"] as const;
const RUNTIME_FILE = "vecdslPineconeRuntime.ts";
const LOOPBACK_NAMES = ["localhost"];
/** The HTTP status of each error class of the SDK (its mapHttpStatusError; 403 is a PineconeBadRequestError there too). */
const SDK_STATUS: Readonly<Record<string, number>> = {
  PineconeBadRequestError: 400, PineconeAuthorizationError: 401, PineconePaymentRequiredError: 402,
  PineconeNotFoundError: 404, PineconeMethodNotAllowedError: 405, PineconeConflictError: 409,
  PineconeFailedPreconditionError: 412, PineconePayloadTooLargeError: 413, PineconeUnprocessableEntityError: 422,
  PineconeInternalServerError: 500, PineconeNotImplementedError: 501, PineconeUnavailableError: 503,
};
/** The label the runtime's fetch appends to an error body's message: "(HTTP <status>[ <code>])". */
const LABEL = /\(HTTP (\d{3})(?: ([A-Za-z0-9_.-]+))?\)$/;
/** The runtime's bounded waits (index ready or gone, a log position, filtered reads; D26), which raise a plain Error
 * where the Python runtime raises TimeoutError, and the SDK's own wait for a created index. */
const WAIT = /(?:is not ready after \d+(?:\.\d+)? s|still exists after \d+(?:\.\d+)? s|did not reach log position \d+|do not see the last write yet|was not ready within \d+ms)/;

const require = createRequire(import.meta.url);
const SOURCE = fileURLToPath(new URL(`../runtime/${RUNTIME_FILE}`, import.meta.url));
const COMPILED = "./runtime/vecdslPineconeRuntime.js";
const CLOSED = Symbol.for("vecdsl.driver.closed");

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

/** npm's tilde range (`~9.2.0`: 9.2.0 up to, not including, 9.3.0); a pre-release is outside it. */
function inTildeRange(version: string, range: string): boolean {
  const want = /^~(\d+)\.(\d+)\.(\d+)$/.exec(range);
  const have = /^(\d+)\.(\d+)\.(\d+)$/.exec(version);
  if (want === null || have === null) return false;
  return have[1] === want[1] && have[2] === want[2] && Number(have[3]) >= Number(want[3]);
}

function sdk(): SdkInfo {
  return { package: SDK_PACKAGE, installed: installedVersion(SDK_PACKAGE), supported: SUPPORTED };
}

/** The parts of the SDK's Pinecone client the driver uses. */
interface PineconeLike {
  getConfig(): { apiKey?: string; controllerHostUrl?: string };
  listIndexes(): Promise<unknown>;
}
interface RuntimeClient {
  readonly pinecone: PineconeLike;
  readonly control: string;
  readonly apiKey: string;
  readonly timeout: number;
  readonly hosts: Map<string, string>;
  forget(name: string): void;
  close(): Promise<void>;
}
interface Runtime {
  UnsupportedFeature: new (message?: string) => Error;
  PineconeError: new (status: number, message: string) => Error & { status: number };
  Client: new (pinecone: unknown, indexHost: string | undefined, control: string, apiKey: string, timeout: number) => RuntimeClient;
  connect(args: { uri: string; api_key: string; index_host?: string; timeout?: number }): Promise<RuntimeClient>;
  adopt(application: unknown, timeout?: number): RuntimeClient;
  listObjects(client: RuntimeClient, args: { kind: string }): Promise<string[]>;
  env(name: string): string;
}
type PineconeClass = new (config: Record<string, unknown>) => PineconeLike;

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

/** The Pinecone class the compiled runtime uses (the SDK is CommonJS only; `import` gives the same class). */
function pineconeClass(): PineconeClass {
  return (require(SDK_PACKAGE) as { Pinecone: PineconeClass }).Pinecone;
}

let clientClasses: Promise<Function[]> | null = null;
/** The Pinecone classes an application may hold: the CommonJS build (`require`) and what `import` gives; checked rather
 * than assumed. */
function pineconeClasses(): Promise<Function[]> {
  if (clientClasses === null) {
    clientClasses = (async () => {
      const classes: Function[] = [pineconeClass()];
      try {
        const esm = (await import(SDK_PACKAGE)) as { Pinecone?: Function; default?: { Pinecone?: Function } };
        for (const found of [esm.Pinecone, esm.default?.Pinecone]) {
          if (found !== undefined && !classes.includes(found)) classes.push(found);
        }
      } catch {
        // the CommonJS class alone
      }
      return classes;
    })();
  }
  return clientClasses;
}

// ---------------------------------------------------------------- the URL

function loopback(host: string): boolean {
  const bare = host.replace(/^\[|\]$/g, "").toLowerCase();
  if (LOOPBACK_NAMES.includes(bare)) return true;
  if (/^127(?:\.\d{1,3}){3}$/.test(bare)) return true;
  return bare === "::1" || bare === "0:0:0:0:0:0:0:1";
}

/** An https URL without user information, path, query or fragment (http only to the loopback), as the Python driver's
 * _base; `what` names it in the messages. */
function base(text: string, what: string): string {
  let parsed: URL;
  try {
    parsed = new URL(text);
  } catch (error) {
    throw driverError("VN000", `not a Pinecone ${what}: ${JSON.stringify(text)} (${error instanceof Error ? error.message : String(error)})`);
  }
  if ((parsed.protocol !== "http:" && parsed.protocol !== "https:") || parsed.hostname === "") {
    throw driverError("VN000", `not a Pinecone ${what}: ${JSON.stringify(text)} (vecdsl:pinecone:https://api.pinecone.io)`);
  }
  const authority = text.slice(text.indexOf("//") + 2).split(/[/?#]/, 1)[0] ?? "";
  if (authority.includes("@")) {
    throw driverError("VN000", `the ${what} must not contain user information; name the API key's variable in the option apiKeyEnv`);
  }
  const rest = text.slice(text.indexOf("//") + 2 + authority.length);
  if (!(rest === "" || rest === "/")) {
    throw driverError("VN000", `a Pinecone ${what} takes no path, query or fragment: ${JSON.stringify(text)}`);
  }
  if (parsed.protocol === "http:" && !loopback(parsed.hostname)) {
    throw driverError("VN000", `the ${what} ${JSON.stringify(text)} is plain http to a host that is not the loopback; the API key `
      + "travels in a header, so use https (http is for a mock or test server on this machine)");
  }
  return text.replace(/\/+$/, "");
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
    // windowedTotals false: with-total and aggregate are unsupported on Pinecone (MAPPING.md row 92), as in Python
    return driverFeatures({ cancel: false, timeout: "core", windowedTotals: false, sessionSettings: [] });
  },

  accepts(url: string): boolean {
    const part = url.startsWith(PREFIX) ? url.slice(PREFIX.length) : "";
    return (part.startsWith("https://") || part.startsWith("http://")) && (part.split("//", 2)[1] ?? "") !== "";
  },

  async open(url, options, env): Promise<Session> {
    if (!this.accepts(url)) {
      throw driverError("VN000", `not a Pinecone URL: ${JSON.stringify(url)} (vecdsl:pinecone:https://api.pinecone.io)`);
    }
    const unknown = Object.keys(options).filter((k) => !(OPTIONS as readonly string[]).includes(k)).sort();
    if (unknown.length > 0) {
      throw driverError("VN000", `unknown Pinecone connection options ${JSON.stringify(unknown)}; known: ${JSON.stringify(OPTIONS)}`);
    }
    const uri = base(url.slice(PREFIX.length), "URL");
    const indexHost = options.indexHost;
    const host = indexHost ? base(String(indexHost), "index host (option indexHost)") : undefined;
    const timeout = timeoutOption(options.timeoutSeconds);
    const rt = runtime();
    const variable = String(options.apiKeyEnv || DEFAULT_API_KEY_ENV);
    const apiKey = env(variable);
    if (!apiKey) throw driverError("VN000", `the environment variable ${variable} is not set (the Pinecone API key)`);
    const client = await rt.connect({ uri, api_key: apiKey, index_host: host, timeout });
    try {
      await rt.listObjects(client, { kind: "collections" });
    } catch (error) {
      await client.close().catch(() => undefined);
      const failure = driver.translate(error);
      throw driverError(failure.code === "VT000" || failure.code === "VT001" ? "VT001" : "VN000",
        `cannot reach the Pinecone control plane at ${uri}: ${failure.vendorCode}: ${failure.vendorMessage}`, error);
    }
    return { owned: true, client: client.pinecone, runtimeClient: client, settings: [] };
  },

  async wrap(client, options): Promise<Session> {
    const rt = runtime();
    const classes = await pineconeClasses();
    if (!classes.some((klass) => client instanceof klass)) {
      throw driverError("VN004", `a Pinecone connection wraps a Pinecone of ${SDK_PACKAGE}, not ${typeName(client)}`);
    }
    if (Object.keys(options).length > 0) {
      throw driverError("VN000", `a wrapped Pinecone connection takes no options, got ${JSON.stringify(Object.keys(options).sort())}`);
    }
    // the runtime's adopt: a second Pinecone with the application's configuration and a fetch that records the log
    // positions, so that writes wait on them as through open; the application's client is not changed
    const adopted = rt.adopt(client, DEFAULT_TIMEOUT_SECONDS);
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
    const failure = (code: VendorFailure["code"], transient: boolean, vendorCode: string | null): VendorFailure =>
      ({ code, transient, vendorCode, vendorMessage: message });
    const answer = status(error);
    if (answer !== null) {
      const vendorCode = `HTTP ${answer.status}` + (answer.code ? ` ${answer.code}` : "");
      const code = answer.status;
      if (code === 401 || code === 403) return failure("VN000", true, vendorCode);
      if (code === 404) return failure("VE003", false, vendorCode);
      if (code === 409) return failure("VE002", false, vendorCode);
      if (code === 408) return failure("VT000", true, vendorCode);
      if (code === 429 || code >= 500) return failure("VE001", true, vendorCode);
      return failure("VE000", false, vendorCode);
    }
    const name = typeName(error);
    for (const item of causes(error)) {
      const kind = typeName(item);
      const itemName = String((item as { name?: unknown } | null)?.name ?? "");
      if (kind === "PineconeTimeoutError" || itemName === "TimeoutError") {
        // the SDK's wait for a created index, and a request past its AbortSignal.timeout (a DOMException TimeoutError)
        return failure("VT000", true, WAIT.test(message) && kind === "PineconeTimeoutError" ? VISIBILITY : itemName || kind);
      }
      if (kind === "PineconeMaxRetriesExceededError") return failure("VE001", true, kind);
      const code = (item as { code?: unknown } | null)?.code;
      if (kind === "PineconeConnectionError" || kind === "PineconeRequestError"
        || (typeof code === "string" && /^(?:E[A-Z]+|UND_ERR_[A-Z_]+)$/.test(code))) {
        return failure("VN000", true, kind === "PineconeConnectionError" || kind === "PineconeRequestError" ? kind : String(code));
      }
    }
    if (WAIT.test(message)) return failure("VT000", true, VISIBILITY);
    const lowered = message.toLowerCase();
    if (lowered.includes("client has been closed") || lowered.includes("connection is closed")) return failure("VN001", true, name);
    if (lowered.includes("already exist")) return failure("VE002", false, name);
    if (lowered.includes("not found") || lowered.includes("does not exist")) return failure("VE003", false, name);
    return failure("VE000", false, name);
  },

  /** Pinecone serverless reports no server version; the API version the runtime speaks, "API 2026-07" (as Python). */
  async serverVersion(): Promise<string | null> {
    return `API ${API_VERSION}`;
  },

  /** A positive check of the client (SPEC 6.3, item 4): the SDK's client lists the project's indexes. */
  async isValid(session): Promise<boolean> {
    if ((session.runtimeClient as Record<symbol, unknown>)[CLOSED] === true) return false;
    try {
      await (session.client as PineconeLike).listIndexes();
      return true;
    } catch {
      return false;
    }
  },

  async close(session): Promise<void> {
    const client = session.runtimeClient as RuntimeClient & Record<symbol, unknown>;
    if (session.owned) {
      await client.close();
      client[CLOSED] = true;
      (session.client as Record<symbol, unknown>)[CLOSED] = true;
      return;
    }
    for (const name of [...client.hosts.keys()]) client.forget(name);
    await client.close();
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

/** The HTTP status of the first runtime PineconeError (with the error body's code) or SDK error of a known status in the
 * chain. The runtime's message is "<METHOD> <url> returned <status>: <body>"; the SDK's errors carry no status, so their
 * class gives it (SDK_STATUS), and a PineconeUnmappedHttpError's message ("Status: <n>."). */
function status(error: unknown): { status: number; code: string | null } | null {
  for (const item of causes(error)) {
    if (item === null || typeof item !== "object") continue;
    const kind = typeName(item);
    const record = item as { status?: unknown; message?: unknown };
    if (kind === "PineconeError" && typeof record.status === "number") {
      return { status: record.status, code: bodyCode(String(record.message ?? "")) };
    }
    if (kind in SDK_STATUS) {
      // the runtime's fetch labels an error body's message with the answer's status and code (the SDK makes a 403
      // a PineconeBadRequestError and keeps only the body's message); the class gives the status of an unlabelled one
      const label = LABEL.exec(String(record.message ?? ""));
      if (label !== null) return { status: Number(label[1]), code: label[2] ?? null };
      return { status: SDK_STATUS[kind] as number, code: null };
    }
    if (kind === "PineconeUnmappedHttpError") {
      const found = /Status: (\d{3})\./.exec(String(record.message ?? ""));
      if (found !== null) return { status: Number(found[1]), code: bodyCode(String(record.message ?? "")) };
    }
  }
  return null;
}

/** The `error.code` (or `code`) of the JSON body a message ends with, as the Python driver's _body_code. */
function bodyCode(message: string): string | null {
  const at = message.indexOf("{");
  if (at < 0) return null;
  try {
    const body = JSON.parse(message.slice(at)) as { error?: { code?: unknown }; code?: unknown };
    const code = body !== null && typeof body.error === "object" && body.error !== null ? body.error.code : body?.code;
    return typeof code === "string" && code !== "" ? code : null;
  } catch {
    return null;
  }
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
  const candidate = (row: unknown): CandidateHit => {
    const fields: Record<string, JsonValue> = { ...(row as Record<string, JsonValue>) };
    // search hits carry the key under id; scroll and get rows under the key field (the Python driver's rule)
    let key: string | number;
    if (scored || !(keyField in fields)) {
      if ("id" in fields) {
        key = fields.id as string | number;
        delete fields.id;
      } else {
        key = (fields[keyField] ?? null) as string | number;
        delete fields[keyField];
      }
    } else {
      key = fields[keyField] as string | number;
      delete fields[keyField];
    }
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
