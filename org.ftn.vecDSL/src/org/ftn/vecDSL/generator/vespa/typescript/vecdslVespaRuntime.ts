/**
 * Runtime support for vecDSL programs generated for Vespa, over its HTTP APIs with the fetch of Node.js. Generated
 * by vecDSL 7. Do not edit.
 *
 * Every statement arrives as application package files, YQL texts and query request bodies built by the generator, identical in
 * the Python, TypeScript and Java programs; values travel as request parameters that the YQL references with @name, never inside
 * the YQL text. DDL statements deploy the whole package through the deploy API of the config server and wait until the
 * application has converged and serves queries; writes go through document/v1 with the document id id:vecdsl:<type>::<key>;
 * reads use the query API.
 */
import { createHash, randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { UnsupportedShape, shape as shapeOf } from "./vecdslShapes";

const NAMESPACE = "vecdsl";
const CLUSTER = "vecdsl";
const EXPIRES = "vecdsl_expires";
const VERSION = "vecdsl_version";
const NO_EXPIRY = 253402300799;
const DIGITS = 6;

/**
 * A number rounded to DIGITS fraction digits from its exact binary value, half to even, as Python round(), Java
 * BigDecimal HALF_EVEN and the TCK's canonical_score round; toFixed alone rounds an exact tie away from zero.
 * toFixed(100) is exact for any value with a tie at DIGITS digits (such a value is at least 5e-7 in magnitude).
 */
function roundHalfEven(value: number): number {
  const away = Number(value.toFixed(DIGITS));
  if (!Number.isFinite(value) || Math.abs(value) >= 1e21) {
    return away;
  }
  const exact = Math.abs(value).toFixed(100);
  const point = exact.indexOf(".");
  if (!/^50*$/.test(exact.slice(point + 1 + DIGITS))) {
    return away;
  }
  const kept = exact.slice(0, point + 1 + DIGITS);
  return Number(kept.charAt(kept.length - 1)) % 2 === 0 ? Number((value < 0 ? "-" : "") + kept) : away;
}
const PAGE = 1000;
const HIGHLIGHT = "vecdsl_hl_";
const DEPLOY_TIMEOUT = 600;
const READY_TIMEOUT = 300;
const POLL = 2;
const RETRY_TIMEOUT = 60;
/** Documents a bulk import keeps in flight at once; fetch keeps its connections alive. */
export const FEED_WINDOW = 16;
/** How long close() waits for a feed that is still running to stop; below the core's deadline.closeMs. */
const CLOSE_WAIT = 20;
const UNTIL = "{" + "{until}}";
const APPLICATION = "/application/v2/tenant/default/application/default";
const INSTANCE = APPLICATION + "/environment/prod/region/default/instance/default";
const STALE = "; the content node serves this document type without an attribute its deployed schema declares, which Vespa adds "
  + "to an existing document type only when the content node restarts (D39): restart the Vespa node, then execute again";
const REFUSED = "; Vespa refused the application package, so nothing was deployed and every collection and its documents are as "
  + "before (D39): a change that Vespa refuses for an existing collection is made by dropping the collection and creating it "
  + "again, then writing its documents again";
/** Restart messages that leave a document type answering queries wrongly until the content node restarts (D39). */
const BREAKING = ["attribute aspect"];
export const PARKED = "vecdsl_parked";
const PARKED_SCHEMA = `schema ${PARKED} {\n    document ${PARKED} {\n        field id type int {\n            indexing: attribute | summary\n`
  + "        }\n    }\n}\n";

type Json = null | boolean | number | string | Json[] | { [key: string]: Json };
type Fields = Record<string, Json>;
type Hit = Record<string, unknown>;
type Body = Record<string, unknown>;

export class UnsupportedFeature extends Error {}

export class ConflictError extends Error {}

export class VespaError extends Error {
  constructor(message: string, readonly status?: number) {
    super(message);
  }
}

export function unsupported(vendor: string, feature: string): never {
  throw new UnsupportedFeature(`${feature} is not supported for target ${vendor}`);
}

export function env(name: string): string {
  const value = process.env[name];
  if (value === undefined) {
    throw new Error(`environment variable ${name} is not set`);
  }
  return value;
}

// ---------------------------------------------------------------- values

/** A number as text in one form for every host language: integers without a fraction, others in plain decimal notation. */
export function plain(value: number): string {
  if (!Number.isFinite(value)) {
    throw new Error("JSON has no infinite or NaN numbers");
  }
  if (Number.isInteger(value) && Math.abs(value) < 1e15) {
    return String(value);
  }
  const text = String(value);
  const match = /^(-?)(\d+)(?:\.(\d+))?e([+-]\d+)$/.exec(text);
  if (match === null) {
    return text;
  }
  const [, sign, whole, fraction = "", exponentText] = match;
  const exponent = Number(exponentText);
  const digits = whole + fraction;
  const point = whole.length + exponent;
  let result: string;
  if (point <= 0) {
    result = "0." + "0".repeat(-point) + digits;
  } else if (point >= digits.length) {
    result = digits + "0".repeat(point - digits.length);
  } else {
    result = digits.slice(0, point) + "." + digits.slice(point);
  }
  result = result.includes(".") ? result.replace(/0+$/, "").replace(/\.$/, "") : result;
  return sign + result.replace(/^0+(?=\d)/, "");
}

/** Compact JSON with numbers written by plain(), so that the three runtimes send identical bodies. */
export function dumps(value: unknown): string {
  if (value === null || value === undefined) {
    return "null";
  }
  if (typeof value === "boolean") {
    return value ? "true" : "false";
  }
  if (typeof value === "number") {
    return plain(value);
  }
  if (typeof value === "string") {
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) {
    return "[" + value.map(dumps).join(",") + "]";
  }
  if (typeof value === "object") {
    return "{" + Object.entries(value as Record<string, unknown>).map(([key, item]) => JSON.stringify(key) + ":" + dumps(item)).join(",") + "}";
  }
  throw new TypeError(`cannot write ${typeof value} as JSON`);
}

function normalize(value: unknown): unknown {
  if (typeof value === "number") {
    return Number.isInteger(value) ? value : roundHalfEven(value);
  }
  if (Array.isArray(value)) {
    return value.map(normalize);
  }
  if (value !== null && typeof value === "object") {
    return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([key, item]) => [key, normalize(item)]));
  }
  return value;
}

export function keyText(identifier: unknown): string {
  if (typeof identifier === "number") {
    return plain(identifier);
  }
  if (typeof identifier === "string") {
    return identifier;
  }
  throw new Error(`invalid record key ${JSON.stringify(identifier)}`);
}

function order(identifier: unknown): [number, number | string] {
  return typeof identifier === "number" ? [0, identifier] : [1, String(identifier)];
}

function compareIds(left: unknown, right: unknown): number {
  const [a, b] = [order(left), order(right)];
  if (a[0] !== b[0]) {
    return a[0] - b[0];
  }
  if (typeof a[1] === "number" && typeof b[1] === "number") {
    return a[1] - b[1];
  }
  return a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0;
}

function sleep(seconds: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, seconds * 1000));
}

function now(): number {
  return Math.floor(Date.now() / 1000);
}

function monotonic(): number {
  return performance.now() / 1000;
}

// ---------------------------------------------------------------- connection

/** The query and document API (url) and the config server (configUrl) of one Vespa application; an optional bearer token. */
export class Client {
  private halted = false;
  private feeds = 0;

  constructor(readonly url: string, readonly configUrl: string, readonly token: string | undefined, readonly timeout: number) {}

  stopped(): boolean {
    return this.halted;
  }

  /** Counts a running feed of this client, so that close() can wait for it to stop. */
  async feeding<T>(work: () => Promise<T>): Promise<T> {
    this.feeds += 1;
    try {
      return await work();
    } finally {
      this.feeds -= 1;
    }
  }

  /** One HTTP request; returns the status and the decoded JSON (or text) of the answer, for every status. */
  async request(method: string, base: string, path: string, query?: Record<string, unknown>, body?: Uint8Array | string,
    contentType = "application/json", timeout?: number): Promise<[number, unknown]> {
    let address = base + path;
    if (query !== undefined && Object.keys(query).length > 0) {
      address += "?" + new URLSearchParams(Object.entries(query).map(([name, item]): [string, string] => [name, parameter(item)])).toString();
    }
    const headers: Record<string, string> = {};
    if (body !== undefined) {
      headers["Content-Type"] = contentType;
    }
    if (this.token) {
      headers["Authorization"] = "Bearer " + this.token;
    }
    let response: Response;
    try {
      response = await fetch(address, { method, headers, body, signal: AbortSignal.timeout((timeout ?? this.timeout) * 1000) });
    } catch (error) {
      throw new VespaError(`${method} ${address} failed: ${String(error)}`);
    }
    return [response.status, decode(await response.text())];
  }

  /**
   * Stops every feed of this client: no feed sends another document after close() starts, and close() returns when the documents in
   * flight are answered, or after CLOSE_WAIT seconds.
   */
  async close(): Promise<void> {
    this.halted = true;
    const end = monotonic() + CLOSE_WAIT;
    while (this.feeds > 0 && monotonic() < end) {
      await sleep(0.05);
    }
  }
}

function halt(client: Client): void {
  if (client.stopped()) {
    throw new VespaError("the client was closed while the feed ran; documents not yet sent were not written");
  }
}

/**
 * call(item) for each item, at most window at a time, the results in the order of the items. The first failure in item order is thrown
 * once the calls in flight have ended; no call starts after a failure or after the client is closed. With window 1 the items go one
 * after the other and nothing after a failure is sent.
 */
async function each<T, R>(client: Client, items: T[], call: (item: T) => Promise<R>, window: number): Promise<R[]> {
  const results: R[] = new Array<R>(items.length);
  if (window <= 1 || items.length <= 1) {
    for (let index = 0; index < items.length; index += 1) {
      halt(client);
      results[index] = await call(items[index]);
    }
    return results;
  }
  const state: { next: number; failedAt: number; failure: unknown } = { next: 0, failedAt: Infinity, failure: undefined };
  const work = async (): Promise<void> => {
    for (;;) {
      if (state.failedAt !== Infinity || state.next >= items.length || client.stopped()) {
        return;
      }
      const index = state.next;
      state.next += 1;
      try {
        results[index] = await call(items[index]);
      } catch (error) {
        if (index < state.failedAt) {
          state.failedAt = index;
          state.failure = error;
        }
      }
    }
  };
  await Promise.all(Array.from({ length: Math.min(window, items.length) }, () => work()));
  if (state.failedAt !== Infinity) {
    throw state.failure;
  }
  if (state.next < items.length) {
    halt(client);
  }
  return results;
}

function parameter(value: unknown): string {
  if (typeof value === "boolean") {
    return value ? "true" : "false";
  }
  return typeof value === "number" ? plain(value) : String(value);
}

function decode(text: string): unknown {
  if (text.trim() === "") {
    return null;
  }
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

export async function connect(args: { url: string; configUrl: string; tokenVariable?: string; timeout?: number }): Promise<Client> {
  const token = process.env[args.tokenVariable ?? "VECDSL_VESPA_TOKEN"];
  return new Client(args.url.replace(/\/+$/, ""), args.configUrl.replace(/\/+$/, ""), token ? token : undefined, args.timeout ?? 30);
}

/** A request repeated while the server answers 429 or 503 (too many operations, or a cluster still starting), at most 60 s. */
async function retried(client: Client, method: string, base: string, path: string, query?: Record<string, unknown>,
  body?: Uint8Array | string, contentType = "application/json", timeout?: number): Promise<[number, unknown]> {
  const deadline = monotonic() + RETRY_TIMEOUT;
  let delay = 0.2;
  for (;;) {
    const [status, answer] = await client.request(method, base, path, query, body, contentType, timeout);
    if ((status !== 429 && status !== 503) || monotonic() > deadline || client.stopped()) {
      return [status, answer];
    }
    await sleep(delay);
    delay = Math.min(delay * 2, 2);
  }
}

function fail(what: string, status: number, answer: unknown): never {
  const message = answer !== null && typeof answer === "object" && "message" in answer ? (answer as { message: unknown }).message : answer;
  const text = typeof message === "string" ? message : JSON.stringify(message);
  const hint = String(text).includes("attribute not found") ? STALE : String(text).includes("Invalid application") ? REFUSED : "";
  throw new VespaError(`${what} failed with HTTP ${status}: ${text}${hint}`, status);
}

function record(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

// ---------------------------------------------------------------- deployment

/**
 * The document types of the active application (its schema files), or null without an application. The internal type of a
 * parked application (D39) is not a collection: it is left out unless parked is true.
 */
async function deployed(client: Client, parked = false): Promise<string[] | null> {
  let [status, answer] = await client.request("GET", client.configUrl, "/application/v2/tenant/default/application/");
  if (status !== 200) {
    fail("listing the applications", status, answer);
  }
  if (!Array.isArray(answer) || answer.length === 0) {
    return null;
  }
  [status, answer] = await client.request("GET", client.configUrl, INSTANCE + "/content/schemas/");
  if (status === 404) {
    return [];
  }
  if (status !== 200 || !Array.isArray(answer)) {
    fail("reading the deployed schemas", status, answer);
  }
  const names = (answer as string[]).map((entry) => entry.replace(/\/+$/, "").split("/").pop() ?? "");
  return names.filter((name) => name.endsWith(".sd")).map((name) => name.slice(0, -3)).filter((name) => parked || name !== PARKED).sort();
}

const CRC_TABLE = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k += 1) {
    c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  }
  return c >>> 0;
});

function crc32(data: Uint8Array): number {
  let c = 0xffffffff;
  for (const byte of data) {
    c = CRC_TABLE[(c ^ byte) & 0xff] ^ (c >>> 8);
  }
  return (c ^ 0xffffffff) >>> 0;
}

/** The package as a zip archive with fixed timestamps, stored (not compressed). */
function zip(files: Record<string, string>): Uint8Array {
  const parts: Buffer[] = [];
  const central: Buffer[] = [];
  let offset = 0;
  for (const [name, text] of Object.entries(files)) {
    const nameBytes = Buffer.from(name, "utf8");
    const data = Buffer.from(text, "utf8");
    const checksum = crc32(data);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt16LE(0x0800, 6);
    local.writeUInt16LE(0, 8);
    local.writeUInt16LE(0, 10);
    local.writeUInt16LE(0x0021, 12);
    local.writeUInt32LE(checksum, 14);
    local.writeUInt32LE(data.length, 18);
    local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(nameBytes.length, 26);
    local.writeUInt16LE(0, 28);
    const entry = Buffer.alloc(46);
    entry.writeUInt32LE(0x02014b50, 0);
    entry.writeUInt16LE(0x0314, 4);
    entry.writeUInt16LE(20, 6);
    entry.writeUInt16LE(0x0800, 8);
    entry.writeUInt16LE(0, 10);
    entry.writeUInt16LE(0, 12);
    entry.writeUInt16LE(0x0021, 14);
    entry.writeUInt32LE(checksum, 16);
    entry.writeUInt32LE(data.length, 20);
    entry.writeUInt32LE(data.length, 24);
    entry.writeUInt16LE(nameBytes.length, 28);
    entry.writeUInt32LE((0o100644 << 16) >>> 0, 38);
    entry.writeUInt32LE(offset, 42);
    parts.push(local, nameBytes, data);
    central.push(entry, nameBytes);
    offset += local.length + nameBytes.length + data.length;
  }
  const directory = Buffer.concat(central);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(Object.keys(files).length, 8);
  end.writeUInt16LE(Object.keys(files).length, 10);
  end.writeUInt32LE(directory.length, 12);
  end.writeUInt32LE(offset, 16);
  return new Uint8Array(Buffer.concat([...parts, directory, end]));
}

export interface DeployArgs {
  files: Record<string, string>;
  overrides?: string;
  created?: string[];
  skip_existing?: boolean;
  dropped?: string[];
  ignore_missing?: boolean;
}

/**
 * Deploys the package as the program's statements leave it. A created type that is already deployed fails the statement (or,
 * with skip_existing, leaves the application as it is); a dropped type that is not deployed fails it unless ignore_missing; the
 * documents of a deployed dropped type are deleted first. A package the node already runs is not deployed again, and a
 * deployment fails when Vespa reports a change that leaves documents unusable (D39). No files: a drop parks the application
 * (D39); without a drop the application is removed.
 */
export async function deploy(client: Client, args: DeployArgs): Promise<void> {
  const active = await deployed(client, true);
  const present = active === null ? null : active.filter((name) => name !== PARKED);
  const types = present ?? [];
  for (const name of args.created ?? []) {
    if (types.includes(name)) {
      if (args.skip_existing) {
        return;
      }
      throw new ConflictError(`collection ${name} already exists`);
    }
  }
  for (const name of args.dropped ?? []) {
    if (!types.includes(name) && !args.ignore_missing) {
      throw new VespaError(`collection ${name} does not exist`);
    }
  }
  for (const name of args.dropped ?? []) {
    if (types.includes(name)) {
      await deleteAll(client, name);
    }
  }
  const dropping = (args.dropped ?? []).length > 0;
  if (Object.keys(args.files).length === 0) {
    if (present === null || (dropping && present.length === 0)) {
      return; // no application, or a parked one whose drop finds nothing to drop
    }
    if (dropping && await park(client)) {
      return;
    }
    const [status, answer] = await client.request("DELETE", client.configUrl, APPLICATION, undefined, undefined, undefined, DEPLOY_TIMEOUT);
    if (status !== 200 && status !== 404) {
      fail("removing the application", status, answer);
    }
    return;
  }
  const schemaTypes = Object.keys(args.files).filter((name) => name.startsWith("schemas/") && name.endsWith(".sd"))
    .map((name) => name.slice("schemas/".length, -3));
  if (active !== null && await unchanged(client, args.files, active, schemaTypes)) {
    await awaitActive(client, schemaTypes, monotonic() + READY_TIMEOUT);
    return;
  }
  const packageFiles: Record<string, string> = { ...args.files };
  if (args.overrides !== undefined) {
    packageFiles["validation-overrides.xml"] = args.overrides;
  }
  if (active !== null && active.includes(PARKED) && !schemaTypes.includes(PARKED)) {
    packageFiles["validation-overrides.xml"] = allowing(packageFiles["validation-overrides.xml"], "schema-removal");
  }
  if (packageFiles["validation-overrides.xml"] !== undefined) {
    packageFiles["validation-overrides.xml"] = packageFiles["validation-overrides.xml"].split(UNTIL).join(tomorrow());
  }
  await activate(client, packageFiles, schemaTypes);
}

function tomorrow(): string {
  return new Date(Date.now() + 86_400_000).toISOString().slice(0, 10);
}

/** Deploys the package (prepare and activate), checks the config changes Vespa reports, and waits until it serves. */
async function activate(client: Client, packageFiles: Record<string, string>, schemaTypes: string[]): Promise<void> {
  const [status, answer] = await client.request("POST", client.configUrl, "/application/v2/tenant/default/prepareandactivate", undefined,
    zip(packageFiles), "application/zip", DEPLOY_TIMEOUT);
  if (status !== 200) {
    fail("deploying the application package", status, answer);
  }
  const actions = breakingActions(answer);
  if (actions.length > 0) {
    throw new VespaError("the application package was activated, but Vespa reports changes that leave documents unusable until "
      + `the content node restarts or they are written again (D39): ${actions.join("; ")}; restart the Vespa node (restart) or write `
      + "the documents again (refeed), then execute again");
  }
  const session = Number(record(answer)["session-id"]);
  await awaitConverged(client, session, monotonic() + DEPLOY_TIMEOUT);
  await awaitServing(client, schemaTypes, monotonic() + READY_TIMEOUT);
}

/**
 * A drop that leaves no collection keeps the application, with the internal empty document type vecdsl_parked as the content
 * cluster's only type, instead of removing it (D39): the node keeps its services running, so the next create deploys in
 * seconds, and Vespa removes the dropped types' document databases, so a type created again under the same name starts
 * clean. The active services.xml with its documents element replaced; false (the caller removes the application) when it has
 * none or the deployment is refused.
 */
async function park(client: Client): Promise<boolean> {
  const [status, services] = await client.request("GET", client.configUrl, INSTANCE + "/content/services.xml");
  const text = status === 200 && typeof services === "string" ? services : "";
  const start = text.indexOf("<documents>");
  const end = start >= 0 ? text.indexOf("</documents>", start) : -1;
  if (end < 0) {
    return false;
  }
  const packageFiles: Record<string, string> = {
    "services.xml": text.slice(0, start) + `<documents>\n            <document type="${PARKED}" mode="index"/>\n        ` + text.slice(end),
    [`schemas/${PARKED}.sd`]: PARKED_SCHEMA,
    "validation-overrides.xml": allowing(undefined, "schema-removal").split(UNTIL).join(tomorrow()),
  };
  const [deployedStatus, answer] = await client.request("POST", client.configUrl, "/application/v2/tenant/default/prepareandactivate",
    undefined, zip(packageFiles), "application/zip", DEPLOY_TIMEOUT);
  if (deployedStatus !== 200) {
    return false;
  }
  await awaitConverged(client, Number(record(answer)["session-id"]), monotonic() + DEPLOY_TIMEOUT);
  await awaitServing(client, [], monotonic() + READY_TIMEOUT);
  return true;
}

/** The validation overrides with an allow element for the rule (until the placeholder date). */
function allowing(overrides: string | undefined, rule: string): string {
  const text = overrides ?? "<validation-overrides>\n</validation-overrides>\n";
  if (text.includes(`>${rule}<`)) {
    return text;
  }
  const end = text.lastIndexOf("</validation-overrides>");
  return text.slice(0, end) + `    <allow until="${UNTIL}">${rule}</allow>\n` + text.slice(end);
}

/**
 * Whether the active application already is this package (D39): the same schemas, and every file of the package has the same
 * text in the active application (the validation overrides aside: they change no model, and their date moves every day).
 */
async function unchanged(client: Client, files: Record<string, string>, active: string[], schemaTypes: string[]): Promise<boolean> {
  if ([...schemaTypes].sort().join("\n") !== active.join("\n")) {
    return false;
  }
  for (const [name, text] of Object.entries(files)) {
    if (name === "validation-overrides.xml") {
      continue;
    }
    const [status, answer] = await client.request("GET", client.configUrl, INSTANCE + "/content/" + name);
    if (status !== 200 || answer !== text) {
      return false;
    }
  }
  return true;
}

/** Waits until the active application has converged and its document types serve, as after a deployment. */
async function awaitActive(client: Client, schemaTypes: string[], deadline: number): Promise<void> {
  const [status, answer] = await client.request("GET", client.configUrl, APPLICATION);
  if (status !== 200) {
    fail("reading the application", status, answer);
  }
  await awaitConverged(client, Number(record(answer)["generation"] ?? 0), deadline);
  await awaitServing(client, schemaTypes, deadline);
}

/**
 * The config changes Vespa reports for an activated package that leave documents unusable until the content node restarts or
 * they are written again: a restart that adds or removes an attribute aspect, and any refeed (D39). Other restarts (fast-search,
 * HNSW parameters) only make filters slower until then, and reindexing runs on its own.
 */
function breakingActions(answer: unknown): string[] {
  const actions = record(record(answer)["configChangeActions"]);
  const found: string[] = [];
  for (const kind of ["restart", "refeed"]) {
    const list = actions[kind];
    for (const action of Array.isArray(list) ? list : []) {
      const messages = record(action)["messages"];
      for (const message of Array.isArray(messages) ? messages : []) {
        if (kind === "refeed" || BREAKING.some((phrase) => String(message).includes(phrase))) {
          found.push(`${kind}: ${String(message)}`);
        }
      }
    }
  }
  return found;
}

/** Polls serviceconverge until every service runs the deployed session's config generation. */
async function awaitConverged(client: Client, session: number, deadline: number): Promise<void> {
  for (;;) {
    const [status, answer] = await client.request("GET", client.configUrl, INSTANCE + "/serviceconverge");
    const state = record(answer);
    if (status === 200 && state["converged"] === true && Number(state["currentGeneration"] ?? 0) >= session) {
      return;
    }
    if (monotonic() > deadline) {
      throw new Error(`the application did not converge on session ${session} within ${DEPLOY_TIMEOUT} s (serviceconverge: ${JSON.stringify(answer)})`);
    }
    await sleep(POLL);
  }
}

/** Waits until the container answers /status.html and each document type answers a query and a document lookup. */
async function awaitServing(client: Client, types: string[], deadline: number): Promise<void> {
  const pending = ["/status.html", ...types];
  while (pending.length > 0) {
    const target = pending[0];
    let ready = false;
    let answer: unknown = null;
    try {
      if (target === "/status.html") {
        const [status, text] = await client.request("GET", client.url, "/status.html");
        [ready, answer] = [status === 200, text];
      } else {
        const [status, result] = await client.request("POST", client.url, "/search/", undefined,
          dumps({ yql: `select * from ${target} where true`, hits: 0 }));
        answer = result;
        ready = status === 200 && !record(record(result)["root"])["errors"];
        if (ready) {
          const [probe, found] = await client.request("GET", client.url, path(target, "vecdsl-readiness-probe"), { "format.tensors": "short-value" });
          [ready, answer] = [probe === 200 || probe === 404, found];
        }
      }
    } catch (error) {
      [ready, answer] = [false, String(error)];
    }
    if (ready) {
      pending.shift();
      continue;
    }
    if (monotonic() > deadline) {
      throw new Error(`the application did not serve ${target} within ${READY_TIMEOUT} s (last answer: ${JSON.stringify(answer)})`);
    }
    await sleep(POLL);
  }
}

/** Waits until the deployment has converged and the document type serves queries, at most timeout seconds. */
export async function awaitReady(client: Client, args: { document_type: string; timeout?: number }): Promise<unknown> {
  const deadline = monotonic() + (args.timeout ?? READY_TIMEOUT);
  const [status, answer] = await client.request("GET", client.configUrl, APPLICATION);
  if (status !== 200) {
    fail("reading the application", status, answer);
  }
  await awaitConverged(client, Number(record(answer)["generation"] ?? 0), deadline);
  await awaitServing(client, [args.document_type], deadline);
  return { collection: args.document_type, state: "ready" };
}

export async function requireCollection(client: Client, args: { document_type: string }): Promise<void> {
  if (!((await deployed(client)) ?? []).includes(args.document_type)) {
    throw new VespaError(`collection ${args.document_type} does not exist`);
  }
}

async function reindexing(client: Client, documentType: string): Promise<[Record<string, unknown> | undefined, unknown, boolean]> {
  const [status, answer] = await client.request("GET", client.configUrl, INSTANCE + "/reindexing");
  if (status !== 200) {
    return [undefined, answer, false];
  }
  const cluster = record(record(record(answer)["clusters"])[CLUSTER]);
  const entry = record(cluster["ready"])[documentType];
  const pending = record(cluster["pending"]);
  return [entry !== undefined && entry !== null && typeof entry === "object" ? record(entry) : undefined, answer, documentType in pending];
}

/**
 * Triggers reindexing of the document type and polls the reindexing status until this run succeeds, at most timeout seconds.
 * The status keeps the last run of the type, so a run counts only once its readyMillis differs from the one before the trigger
 * and the type is no longer pending (VDBC D26: a later statement sees the reindexed documents).
 */
export async function reindex(client: Client, args: { document_type: string; timeout?: number }): Promise<unknown> {
  await requireCollection(client, { document_type: args.document_type });
  const timeout = args.timeout ?? DEPLOY_TIMEOUT;
  const [previous] = await reindexing(client, args.document_type);
  const before = previous === undefined ? undefined : previous["readyMillis"];
  const [status, answer] = await client.request("POST", client.configUrl, INSTANCE + "/reindex", { clusterId: CLUSTER, documentType: args.document_type });
  if (status !== 200) {
    fail("triggering reindexing", status, answer);
  }
  const deadline = monotonic() + timeout;
  for (;;) {
    const [entry, whole, pending] = await reindexing(client, args.document_type);
    const state = entry === undefined ? undefined : entry["state"];
    const fresh = entry !== undefined && !pending && entry["readyMillis"] !== before;
    if (fresh && state === "successful") {
      return { collection: args.document_type, state };
    }
    if (fresh && state === "failed") {
      throw new VespaError(`reindexing ${args.document_type} failed: ${JSON.stringify(whole)}`);
    }
    if (monotonic() > deadline) {
      throw new Error(`reindexing ${args.document_type} did not finish within ${timeout} s (state ${String(state)})`);
    }
    await sleep(POLL);
  }
}

/** The deployed schema of the collection, its document count on request, and whether the deployment has converged. */
export async function describe(client: Client, args: { document_type: string; stats?: Search; progress?: boolean }): Promise<unknown> {
  const [status, answer] = await client.request("GET", client.configUrl, INSTANCE + `/content/schemas/${args.document_type}.sd`);
  if (status !== 200) {
    fail(`reading the schema of ${args.document_type}`, status, answer);
  }
  const result: Record<string, unknown> = { name: args.document_type, schema: answer };
  if (args.stats !== undefined) {
    result["count"] = await count(client, args.stats);
  }
  if (args.progress) {
    const [converge, state] = await client.request("GET", client.configUrl, INSTANCE + "/serviceconverge");
    result["converged"] = converge === 200 && record(state)["converged"] === true;
  }
  return result;
}

/** collections and databases (the deployed schemas), the program's index names, and the values of a slice attribute (grouping). */
export async function names(client: Client, args: {
  kind: string; prefix?: string; limit?: number; database?: string; names?: string[]; body?: Body;
}): Promise<string[]> {
  let found: string[];
  if (args.kind === "collections" || args.kind === "databases") {
    const types = (await deployed(client)) ?? [];
    if (args.kind === "databases") {
      found = [...new Set(types.filter((name) => name.includes("_")).map((name) => name.split("_", 1)[0]))];
    } else if (args.database !== undefined) {
      const database = args.database;
      found = types.filter((name) => name.startsWith(database + "_")).map((name) => name.slice(database.length + 1));
    } else {
      found = [...types];
    }
  } else if (args.kind === "indexes") {
    found = [...(args.names ?? [])];
  } else {
    const root = await query(client, { body: args.body ?? {} });
    found = [];
    for (const groupList of (root["children"] as Array<Record<string, unknown>> | undefined) ?? []) {
      for (const listNode of (groupList["children"] as Array<Record<string, unknown>> | undefined) ?? []) {
        for (const group of (listNode["children"] as Array<Record<string, unknown>> | undefined) ?? []) {
          // a document without the slice has the empty string in the attribute, which is not a slice name
          if (group["value"] !== undefined && group["value"] !== null && group["value"] !== "") {
            found.push(String(group["value"]));
          }
        }
      }
    }
  }
  found = found.filter((name) => args.prefix === undefined || name.startsWith(args.prefix)).sort();
  return args.limit === undefined ? found : found.slice(0, args.limit);
}

// ---------------------------------------------------------------- documents

function path(documentType: string, key: unknown): string {
  return `/document/v1/${NAMESPACE}/${documentType}/docid/` + encodeURIComponent(keyText(key));
}

/** value rounded half away from zero, the same in the three runtimes. */
function int8(value: number): number {
  return value >= 0 ? Math.floor(value + 0.5) : -Math.floor(-value + 0.5);
}

/** The kind of a vector that is not dense (sparse, multi, binary) and its declared dimension, or 0. */
export type Form = [string, number];

/** Bits packed into int8 cells, 8 in each, the most significant bit first. */
function pack(values: number[]): number[] {
  const packed: number[] = [];
  for (let start = 0; start < values.length; start += 8) {
    let byte = 0;
    values.slice(start, start + 8).forEach((item, offset) => {
      if (item > 0) {
        byte |= 0x80 >> offset;
      }
    });
    packed.push(byte > 127 ? byte - 256 : byte);
  }
  return packed;
}

/** An array or a typed array, or undefined for any other value. */
function listOf(value: unknown): unknown[] | undefined {
  return Array.isArray(value) ? value : ArrayBuffer.isView(value) && !(value instanceof DataView) ? Array.from(value as unknown as ArrayLike<unknown>) : undefined;
}

function numbersOf(name: string, value: unknown, dim: number): number[] {
  const values = listOf(value);
  if (values === undefined || values.some((item) => typeof item !== "number")) {
    throw new Error(`vector field ${name} takes lists of numbers`);
  }
  if (dim > 0 && values.length !== dim) {
    throw new Error(`vector field ${name} has ${values.length} dimensions, the schema expects ${dim}`);
  }
  return values as number[];
}

/**
 * The tensor of a vector that is not dense (MAPPING.md note 51). sparse: {dimension: weight}, from {indices, values} or a
 * mapping; multi: {position: vector}, one vector alone counts as a list of one; binary: the 0 and 1 values packed into int8 cells.
 */
export function encoded(name: string, value: unknown, form: Form): Json {
  const [kind, dim] = form;
  if (kind === "sparse") {
    const given = record(value);
    const indices = listOf(given["indices"]);
    const weights = listOf(given["values"]);
    let pairs: Array<[number, unknown]>;
    if (indices === undefined && weights === undefined && typeof value === "object" && value !== null && listOf(value) === undefined) {
      pairs = Object.entries(given).map(([index, weight]): [number, unknown] => [Number(index), weight]);
    } else if (indices === undefined || weights === undefined || indices.length !== weights.length) {
      throw new Error(`sparse vector field ${name} takes indices and values of the same length`);
    } else {
      pairs = indices.map((index, position): [number, unknown] => [Number(index), weights[position]]);
    }
    pairs.sort((left, right) => left[0] - right[0]);
    const cells: Record<string, Json> = {};
    pairs.forEach(([index, weight], position) => {
      if (!Number.isInteger(index) || index < 0 || (dim > 0 && index >= dim)) {
        throw new Error(`sparse vector field ${name} has no dimension ${index}`);
      }
      if (position > 0 && pairs[position - 1][0] === index) {
        throw new Error(`sparse vector field ${name} has dimension ${index} twice`);
      }
      cells[String(index)] = Number(weight);
    });
    return cells;
  }
  if (kind === "multi") {
    const given = listOf(value);
    if (given === undefined || given.length === 0) {
      throw new Error(`multi-vector field ${name} takes a list of at least one vector`);
    }
    const rows = listOf(given[0]) === undefined ? [given] : given;
    return Object.fromEntries(rows.map((row, position): [string, Json] => [String(position), numbersOf(name, row, dim)]));
  }
  if (kind === "binary") {
    const bits = numbersOf(name, value, dim);
    if (bits.some((item) => item !== 0 && item !== 1)) {
      throw new Error(`binary vector field ${name} takes the values 0 and 1`);
    }
    return pack(bits);
  }
  throw new Error(`unknown vector form ${kind}`);
}

/** The value encoded() stored: {indices, values}, a list of vectors, or a list of 0 and 1. */
export function decoded(value: Json | undefined, form: Form): Json {
  if (value === undefined || value === null) {
    return null;
  }
  if (form[0] === "sparse" || form[0] === "multi") {
    const cells = value as { [key: string]: Json };
    const labels = Object.keys(cells).map(Number).sort((left, right) => left - right);
    const values = labels.map((label) => cells[String(label)]);
    return form[0] === "multi" ? values : { indices: labels, values };
  }
  return (value as number[]).flatMap((cell) => [7, 6, 5, 4, 3, 2, 1, 0].map((shift) => (cell >> shift) & 1));
}

function decodedFields(fields: Fields, forms?: Record<string, Form>): Fields {
  if (forms === undefined) {
    return fields;
  }
  return Object.fromEntries(Object.entries(fields).map(([name, item]): [string, Json] => [name, name in forms ? decoded(item, forms[name]) : item]));
}

/** The place of the sparse query vector's dimensions in the YQL. */
export const SHARED = "{vecdsl_shared}";

/** The YQL whose marker becomes the dimensions of the sparse query vector, as long literals; no record has the largest one,
 *  which stands for an empty vector. */
function sharing(yql: unknown, vector: unknown): string {
  return String(yql ?? "").replaceAll(SHARED, Object.keys(record(vector)).map((index) => `${index}L`).join(", ") || "9223372036854775807L");
}

/**
 * The value of a vector field's companion. Of an encoded sparse or multi-vector field (note 51): dims: its dimensions; rows: the
 * number of vectors. Of a quantized field (MAPPING.md note 46): half: the values as they are (Vespa stores
 * bfloat16 cells); byte: each value scaled by 127 over the largest absolute value of the vector, as an int8; bits: the signs
 * packed big-endian into int8 cells (binarize with threshold 0, then pack_bits), as the indexing statement does for the field.
 */
export function companionValue(vector: Json, form: string): Json {
  if (form === "dims") {
    return Object.keys(record(vector)).map(Number);
  }
  if (form === "rows") {
    return Object.keys(record(vector)).length;
  }
  if (!Array.isArray(vector)) {
    throw new TypeError("a quantized vector field holds a list of numbers");
  }
  const values = vector.map((item) => Number(item));
  if (form === "half") {
    return values;
  }
  if (form === "byte") {
    const largest = values.reduce((most, item) => Math.max(most, Math.abs(item)), 0);
    return values.map((item) => (largest === 0 ? 0 : int8((item * 127.0) / largest)));
  }
  if (form === "bits") {
    return pack(values);
  }
  throw new Error(`unknown companion form ${form}`);
}

const COMPANION_QUERIES: Record<string, string> = { vecdsl_qb: "bits", vecdsl_qh: "half", vecdsl_qi: "byte" };

/** The query tensors of the companions the YQL names, derived from input.query(vecdsl_q) (MAPPING.md note 46). */
function companionQueries(request: Body): Body {
  const yql = String(request["yql"] ?? "");
  const named = Object.keys(COMPANION_QUERIES).filter((name) => yql.includes(name));
  if (named.length === 0) {
    return request;
  }
  const inputs: Record<string, unknown> = { ...((request["input"] as Record<string, unknown> | undefined) ?? {}) };
  const vector = inputs["query(vecdsl_q)"];
  if (vector === undefined || vector === null) {
    throw new Error("a search on a quantized field without a query vector");
  }
  for (const name of named) {
    inputs[`query(${name})`] = companionValue(vector as Json, COMPANION_QUERIES[name]);
  }
  return { ...request, input: inputs };
}

function fieldsOf(row: Fields, key: string, vectors?: Record<string, number>, slices?: Fields,
  companions?: Record<string, string[]>, forms?: Record<string, Form>): Fields {
  if (row[key] === null || row[key] === undefined) {
    throw new Error(`a record without its key field ${key}`);
  }
  const fields: Fields = {};
  for (const [name, item] of Object.entries(row)) {
    if (item !== null && item !== undefined) {
      fields[name] = item;
    }
  }
  for (const [name, dim] of Object.entries(vectors ?? {})) {
    const vector = fields[name];
    if (Array.isArray(vector) && vector.length !== dim) {
      throw new Error(`vector field ${name} has ${vector.length} dimensions, the schema expects ${dim}`);
    }
  }
  for (const [name, form] of Object.entries(forms ?? {})) {
    if (fields[name] !== undefined) {
      fields[name] = encoded(name, fields[name], form);
    }
  }
  for (const [companion, [source, form]] of Object.entries(companions ?? {})) {
    if (fields[source] !== undefined) {
      fields[companion] = companionValue(fields[source], form);
    }
  }
  return { ...fields, ...(slices ?? {}) };
}

async function getFields(client: Client, documentType: string, key: unknown): Promise<Fields | null> {
  const [status, answer] = await retried(client, "GET", client.url, path(documentType, key), { "format.tensors": "short-value" });
  if (status === 404) {
    return null;
  }
  if (status !== 200) {
    fail(`reading document ${keyText(key)}`, status, answer);
  }
  return (record(answer)["fields"] ?? {}) as Fields;
}

function expired(fields: Fields, at: number): boolean {
  const value = fields[EXPIRES];
  return typeof value === "number" && value <= at;
}

export interface WriteArgs {
  document_type: string;
  key: string;
  records: Fields[];
  policy: string;
  counter: string;
  vectors?: Record<string, number>;
  slices?: Fields;
  expiring?: boolean;
  ttl?: number;
  versioned?: boolean;
  window?: number;
  companions?: Record<string, string[]>;
  forms?: Record<string, Form>;
}

/**
 * Puts each record as a document. error: every id is read first and any existing one fails the write before anything is written;
 * error and ignore then put with the condition false and create (an existing document answers 412); replace puts unconditionally.
 * window > 1 (a bulk import): that many documents in flight.
 */
export async function write(client: Client, args: WriteArgs): Promise<Record<string, number>> {
  const at = now();
  const documents: Array<[Json, Fields]> = [];
  for (const row of args.records) {
    const fields = fieldsOf(row, args.key, args.vectors, args.slices, args.companions, args.forms);
    if (args.expiring) {
      fields[EXPIRES] = args.ttl !== undefined ? at + args.ttl : NO_EXPIRY;
    }
    if (args.versioned) {
      fields[VERSION] = 1;
    }
    documents.push([row[args.key], fields]);
  }
  const window = args.window ?? 1;
  return client.feeding(async () => {
    if (args.policy === "error") {
      const found = await each(client, documents, ([identifier]) => getFields(client, args.document_type, identifier), window);
      const existing = documents.filter((_, index) => found[index] !== null && !expired(found[index] as Fields, at))
        .map(([identifier]) => keyText(identifier));
      if (existing.length > 0) {
        throw new ConflictError(`records with these ids exist already: ${existing.join(", ")}; nothing was written`);
      }
    }
    const put = async ([identifier, fields]: [Json, Fields]): Promise<boolean> => {
      const operation = args.policy === "error" || args.policy === "ignore" ? { condition: "false", create: true, fields } : { fields };
      const [status, answer] = await retried(client, "POST", client.url, path(args.document_type, identifier), undefined, dumps(operation));
      if (status === 412) {
        if (args.policy === "ignore") {
          return false;
        }
        throw new ConflictError(`record ${keyText(identifier)} exists already`);
      }
      if (status !== 200) {
        fail(`writing document ${keyText(identifier)}`, status, answer);
      }
      return true;
    };
    const written = (await each(client, documents, put, window)).filter((done) => done).length;
    return { [args.counter]: written };
  });
}

/** A JSON text of a file. JavaScript may read a whole number beyond 2^53 - 1 as a neighbour; such a number is refused. */
function exactJson(text: string): unknown {
  return JSON.parse(text, (_key, value: unknown, context?: { source?: string }) => {
    if (typeof value === "number" && /^-?[0-9]+$/.test(context?.source ?? "") && !Number.isSafeInteger(value) && String(value) !== context?.source) {
      throw new RangeError(`the whole number ${context?.source} in a file: JavaScript would round it; import the file with the generated Python or Java `
        + "program, or keep numbers beyond 9007199254740991 in a varchar field");
    }
    return value;
  });
}

/** Records of a local JSON array or JSON Lines file (file:// URI or path); with columns (field to kind), of a CSV file. */
export async function readRecords(_client: Client, args: { location: string; columns?: Record<string, string> }): Promise<Fields[]> {
  const file = args.location.startsWith("file://") ? args.location.slice("file://".length) : args.location;
  const text = readFileSync(file, "utf8");
  if (args.columns !== undefined) {
    return csvRecords(text, args.columns);
  }
  if (text.trimStart().startsWith("[")) {
    return exactJson(text) as Fields[];
  }
  return text.split(/\r?\n/).filter((line) => line.trim() !== "").map((line) => exactJson(line) as Fields);
}

/** The records of a CSV text (RFC 4180) whose header row names fields: each cell read by the kind of its field, an empty cell null. */
function csvRecords(text: string, columns: Record<string, string>): Fields[] {
  const [header = [], ...rows] = csvRows(text.replace(/^\uFEFF/, ""));
  for (const name of header) {
    if (!Object.hasOwn(columns, name)) {
      throw new Error(`the CSV column ${JSON.stringify(name)} is no field of the collection`);
    }
  }
  return rows.map((row, index) => {
    if (row.length !== header.length) {
      throw new Error(`CSV record ${index + 1} has ${row.length} cells, its header ${header.length}`);
    }
    return Object.fromEntries(header.map((name, i) => [name, csvCell(name, row[i], columns[name])])) as Fields;
  });
}

function csvRows(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let at = 0;
  while (at < text.length) {
    let cell = "";
    if (text[at] === '"') {
      let end = text.indexOf('"', at + 1);
      while (end >= 0 && text[end + 1] === '"') {
        cell += text.slice(at + 1, end + 1);
        at = end + 1;
        end = text.indexOf('"', at + 1);
      }
      if (end < 0 || (end + 1 < text.length && !",\r\n".includes(text[end + 1]))) {
        throw new Error(`malformed quotes in CSV record ${rows.length}`);
      }
      cell += text.slice(at + 1, end);
      at = end + 1;
    } else {
      const start = at;
      while (at < text.length && !",\r\n".includes(text[at])) {
        at++;
      }
      cell = text.slice(start, at);
      if (cell === "" && row.length === 0 && text[at] !== ",") {
        at++;
        continue;
      }
    }
    row.push(cell);
    if (text[at] === ",") {
      at++;
      if (at < text.length) {
        continue;
      }
      row.push("");
    }
    rows.push(row);
    row = [];
    at += text[at] === "\r" && text[at + 1] === "\n" ? 2 : 1;
  }
  return rows;
}

function csvCell(name: string, cell: string, kind: string): unknown {
  if (cell === "") {
    return null;
  }
  if (kind === "text") {
    return cell;
  }
  if (kind === "json") {
    return exactJson(cell);
  }
  const value = cell.trim();
  if (kind === "boolean" && /^(true|false|1|0)$/i.test(value)) {
    return value.toLowerCase() === "true" || value === "1";
  }
  if ((kind === "integer" && /^[+-]?[0-9]+$/.test(value)) || (kind === "number" && /^[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?$/.test(value))) {
    return kind === "integer" ? exactJson(value.replace(/^\+/, "").replace(/^(-?)0+(?=[0-9])/, "$1")) : Number(value);
  }
  throw new Error(`the CSV cell ${JSON.stringify(cell)} of field ${name} is no ${kind}`);
}

export async function importFile(client: Client, args: Omit<WriteArgs, "records"> & { location: string; columns?: Record<string, string> }): Promise<Record<string, number>> {
  return write(client, { ...args, records: await readRecords(client, { location: args.location, columns: args.columns }), window: FEED_WINDOW });
}

/**
 * The records of an insert into an auto-id collection, each with a random UUID as its key (MAPPING.md, Generated keys). They get their keys
 * before the first request, so a repeated request finds the record it wrote. A record that brings a key is refused.
 */
function keyed(records: Fields[], key: string): Fields[] {
  if (records.some((record) => key in record)) {
    throw new Error(`a record with the key ${key} for an auto-id collection, which generates its keys; leave the key out of the record`);
  }
  return records.map((record) => ({ [key]: randomUUID(), ...record }));
}

/** A write into an auto-id collection: the counts of write and generated_keys, the keys in the order of the records. */
export async function writeKeyed(client: Client, args: WriteArgs): Promise<Record<string, unknown>> {
  const records = keyed(args.records, args.key);
  return { ...(await write(client, { ...args, records })), generated_keys: records.map((record) => record[args.key]) };
}

/** The records of a local file written into an auto-id collection: importFile with generated keys, which the result does not list. */
export async function importKeyed(client: Client, args: Omit<WriteArgs, "records"> & { location: string; columns?: Record<string, string> }): Promise<Record<string, number>> {
  const records = keyed(await readRecords(client, { location: args.location, columns: args.columns }), args.key);
  return write(client, { ...args, records, window: FEED_WINDOW });
}

export interface Search {
  body: Body;
  texts?: Record<string, unknown>;
  numbers?: Record<string, unknown>;
  flags?: Record<string, unknown>;
  clock?: boolean;
  metric?: string;
  feature?: string;
  native?: boolean;
  lookup?: Lookup;
  scores?: boolean;
  /** The term-level text queries the YQL names. */
  terms?: Record<string, Terms>;
  /** Every hit scores 1. */
  constant?: boolean;
  /** The kind of the query vector of a field that is not dense. */
  form?: Form;
  /** The kinds of the returned vector fields that are not dense. */
  forms?: Record<string, Form>;
}

/** The words of a term-level text query (prefix, phrase_prefix, term, wildcard): any of them, or all. */
export interface Terms {
  text: string;
  mode: string;
  any?: boolean;
}

export interface Lookup {
  document_type: string;
  field: string;
  positive_ids?: unknown[];
  negative_ids?: unknown[];
  positive_vectors?: number[][];
  negative_vectors?: number[][];
}

/** The keys of the documents a query selects, in key order: every page, or the first limit keys. */
async function selected(client: Client, key: string, select: Search, limit?: number): Promise<unknown[]> {
  const keys: unknown[] = [];
  for (;;) {
    const wanted = limit === undefined ? PAGE : Math.min(PAGE, limit - keys.length);
    const root = await query(client, { ...select, body: { ...select.body, hits: wanted, offset: keys.length } });
    const found = hitsOf(root).map((hit) => record(hit["fields"])[key]);
    keys.push(...found);
    if (found.length < wanted || (limit !== undefined && keys.length >= limit)) {
      return keys;
    }
  }
}

export interface UpdateArgs {
  document_type: string;
  key: string;
  ids?: unknown[];
  select?: Search;
  records?: Fields[];
  set?: Fields;
  append?: Record<string, Json[]>;
  remove?: Record<string, Json[]>;
  clear?: string[];
  vectors?: Record<string, number>;
  version?: number;
  versioned?: boolean;
  companions?: Record<string, string[]>;
  forms?: Record<string, Form>;
}

/** Partial updates by id, each conditional on the document existing (or on its version), so missing documents are not counted. */
export async function update(client: Client, args: UpdateArgs): Promise<Record<string, number>> {
  const condition = args.version !== undefined ? `${args.document_type}.${VERSION}==${args.version}` : args.document_type;
  const changes: Array<[unknown, Record<string, unknown>]> = [];
  if (args.records !== undefined) {
    for (const row of args.records) {
      const fields = fieldsOf(row, args.key, args.vectors, undefined, args.companions, args.forms);
      const operations: Record<string, unknown> = {};
      for (const [name, item] of Object.entries(fields)) {
        if (name !== args.key) {
          operations[name] = { assign: item };
        }
      }
      changes.push([row[args.key], operations]);
    }
  } else {
    const operations: Record<string, unknown> = {};
    for (const [name, item] of Object.entries(args.set ?? {})) {
      const dim = (args.vectors ?? {})[name];
      if (dim !== undefined && Array.isArray(item) && item.length !== dim) {
        throw new Error(`vector field ${name} has ${item.length} dimensions, the schema expects ${dim}`);
      }
      const form = (args.forms ?? {})[name];
      operations[name] = { assign: form !== undefined && item !== null ? encoded(name, item, form) : item };
    }
    for (const [name, items] of Object.entries(args.append ?? {})) {
      operations[name] = { add: items };
    }
    for (const [name, items] of Object.entries(args.remove ?? {})) {
      operations[name] = { remove: items };
    }
    for (const name of args.clear ?? []) {
      operations[name] = { assign: null };
    }
    for (const [companion, [source, form]] of Object.entries(args.companions ?? {})) {
      const operation = operations[source] as { assign?: Json } | undefined;
      if (operation !== undefined) {
        operations[companion] = { assign: operation.assign === null || operation.assign === undefined ? null : companionValue(operation.assign, form) };
      }
    }
    const targets = args.ids !== undefined ? [...args.ids] : await selected(client, args.key, args.select ?? { body: {} });
    for (const identifier of targets) {
      changes.push([identifier, operations]);
    }
  }
  let updated = 0;
  for (const [identifier, operations] of changes) {
    const fields: Record<string, unknown> = { ...operations };
    if (args.versioned) {
      fields[VERSION] = { increment: 1 };
    }
    const [status, answer] = await retried(client, "PUT", client.url, path(args.document_type, identifier), undefined,
      dumps({ condition, fields }));
    if (status === 412) {
      continue;
    }
    if (status !== 200) {
      fail(`updating document ${keyText(identifier)}`, status, answer);
    }
    updated += 1;
  }
  return { update_count: updated };
}

/** Removes documents by id (conditional on the type, so missing ids are not counted), selected by a query, or every document. */
async function delete_(client: Client, args: {
  document_type: string; key: string; ids?: unknown[]; select?: Search; limit?: number; all?: boolean;
}): Promise<Record<string, number>> {
  if (args.all) {
    return { delete_count: await deleteAll(client, args.document_type) };
  }
  const targets = args.ids !== undefined ? [...args.ids] : await selected(client, args.key, args.select ?? { body: {} }, args.limit);
  let deleted = 0;
  for (const identifier of targets) {
    const [status, answer] = await retried(client, "DELETE", client.url, path(args.document_type, identifier), { condition: args.document_type });
    if (status === 412) {
      continue;
    }
    if (status !== 200) {
      fail(`deleting document ${keyText(identifier)}`, status, answer);
    }
    deleted += 1;
  }
  return { delete_count: deleted };
}
export { delete_ as delete };

/** Delete where the selection is true over the type's documents, chunk by chunk; returns how many there were. */
async function deleteAll(client: Client, documentType: string): Promise<number> {
  const total = await count(client, { body: { yql: `select * from ${documentType} where true`, hits: 0 } });
  let continuation: string | undefined;
  for (;;) {
    const params: Record<string, unknown> = { selection: "true", cluster: CLUSTER };
    if (continuation) {
      params["continuation"] = continuation;
    }
    const [status, answer] = await retried(client, "DELETE", client.url, `/document/v1/${NAMESPACE}/${documentType}/docid`, params,
      undefined, undefined, DEPLOY_TIMEOUT);
    if (status !== 200) {
      fail(`deleting the documents of ${documentType}`, status, answer);
    }
    const next = record(answer)["continuation"];
    continuation = typeof next === "string" && next !== "" ? next : undefined;
    if (continuation === undefined) {
      return total;
    }
  }
}

/** Sets the expiry time of every existing document (an update where the selection is true); returns how many there were. */
export const COPY_PAGE = 100;

/**
 * One page of a visit of the document type (at most COPY_PAGE documents): [user id part, fields] of each document, and the
 * continuation token of the next page, or undefined after the last.
 */
async function visited(client: Client, documentType: string, continuation?: string): Promise<[Array<[string, Fields]>, string | undefined]> {
  const query: Record<string, unknown> = { cluster: CLUSTER, wantedDocumentCount: COPY_PAGE, "format.tensors": "short-value" };
  if (continuation !== undefined) {
    query.continuation = continuation;
  }
  const [status, answer] = await retried(client, "GET", client.url, `/document/v1/${NAMESPACE}/${documentType}/docid`, query, undefined,
    "application/json", DEPLOY_TIMEOUT);
  if (status !== 200) {
    fail(`visiting the documents of ${documentType}`, status, answer);
  }
  const root = (answer !== null && typeof answer === "object" ? answer : {}) as { documents?: Array<{ id?: string; fields?: Fields }>;
    continuation?: string };
  const page = (root.documents ?? []).map((document): [string, Fields] => {
    const id = String(document.id ?? "");
    return [id.includes("::") ? id.slice(id.indexOf("::") + 2) : id, document.fields ?? {}];
  });
  return [page, root.continuation ? root.continuation : undefined];
}

async function counted(client: Client, documentType: string): Promise<number> {
  return count(client, { body: { yql: `select * from ${documentType} where true`, hits: 0 } });
}

export interface CopyArgs {
  what: string;
  source: string;
  target: string;
  key: string;
  files: Record<string, string>;
  created?: boolean;
  fields?: Record<string, string>;
  after?: Record<string, string>;
  overrides?: string;
}

/**
 * Clone, alter rename and rename-field (MAPPING.md note 48). Deploys files (the package with the target document type, or
 * with the new field; created: an existing target fails before anything is written), visits the source one page at a time and writes
 * each document under the target (fields: assigns each new field from the old one in place) with the concurrent feed, then verifies the
 * copy by count. Only then is after deployed (a rename: the package without the source, whose documents are deleted first, or without
 * the old field). A failure before the verification leaves the source intact and names the partial target. Memory holds one page;
 * time is linear in the number of documents. Not atomic: a write to the source during the copy may be missed.
 */
export async function copy(client: Client, args: CopyArgs): Promise<Record<string, unknown>> {
  const { what, source, target } = args;
  await requireCollection(client, { document_type: source });
  const renamed = args.fields !== undefined && Object.keys(args.fields).length > 0 ? args.fields : undefined;
  const partial = renamed !== undefined ? `field ${Object.values(renamed).join(", ")} of ${source}` : `collection ${target}`;
  try {
    await deploy(client, { files: args.files, created: args.created ? [target] : [] });
  } catch (error) {
    if (error instanceof ConflictError) {
      throw new ConflictError(`${what} of ${source} to ${target}: collection ${target} exists already; nothing was copied and ${source} `
        + "is intact. Drop it first or choose another name");
    }
    if (error instanceof VespaError) {
      throw new VespaError(`${what} of ${source}: Vespa refuses the application package with the ${partial}: ${error.message}. Nothing `
        + `was copied and ${source} is intact. Choose another name (Vespa keeps a removed field's type until its data is gone)`, error.status);
    }
    throw error;
  }
  const before = await counted(client, source);
  let visits = 0;
  let written = 0;
  try {
    await client.feeding(async () => {
      let continuation: string | undefined;
      do {
        const [page, next] = await visited(client, source, continuation);
        continuation = next;
        visits += page.length;
        if (renamed !== undefined) {
          const changes = page.map(([identifier, document]): [string, Fields] => {
            const operations: Fields = {};
            for (const [old, fresh] of Object.entries(renamed)) {
              if (document[old] !== undefined && document[old] !== null) {
                operations[fresh] = { assign: document[old] } as unknown as Json;
              }
            }
            return [identifier, operations];
          }).filter(([, operations]) => Object.keys(operations).length > 0);
          const assign = async ([identifier, operations]: [string, Fields]): Promise<boolean> => {
            const [status, answer] = await retried(client, "PUT", client.url, path(source, identifier), undefined,
              dumps({ condition: source, fields: operations }));
            if (status !== 200) {
              fail(`assigning the renamed field of document ${identifier}`, status, answer);
            }
            return true;
          };
          written += (await each(client, changes, assign, FEED_WINDOW)).filter((done) => done).length;
        } else {
          const put = async ([identifier, document]: [string, Fields]): Promise<boolean> => {
            const [status, answer] = await retried(client, "POST", client.url, path(target, identifier), undefined, dumps({ fields: document }));
            if (status !== 200) {
              fail(`writing document ${identifier} to ${target}`, status, answer);
            }
            return true;
          };
          written += (await each(client, page, put, FEED_WINDOW)).filter((done) => done).length;
        }
      } while (continuation !== undefined);
    });
  } catch (error) {
    const cause = error instanceof Error ? error.message : String(error);
    throw new VespaError(`${what} of ${source} to ${target} failed after ${written} of the documents visited: ${cause}. ${source} is intact; `
      + `the partial ${partial} holds the documents written so far (drop it, then run the statement again)`);
  }
  const copies = renamed !== undefined ? written : await counted(client, target);
  const now = await counted(client, source);
  if (copies !== (renamed !== undefined ? written : visits) || now !== before || visits !== before) {
    throw new VespaError(`${what} of ${source} to ${target}: the copy is not verified by count (${source} held ${before} documents before `
      + `and ${now} after, ${visits} were visited, the ${partial} holds ${copies}). ${source} is intact; the source was written during the `
      + "copy, so run the statement again when no program writes it");
  }
  if (args.after !== undefined) {
    await deploy(client, { files: args.after, overrides: args.overrides, dropped: args.created ? [source] : [] });
  }
  return { applied: true, copied: visits, warning: `not atomic on Vespa; copies ${visits} documents` };
}

export async function expire(client: Client, args: { document_type: string; seconds: number }): Promise<Record<string, number>> {
  const total = await count(client, { body: { yql: `select * from ${args.document_type} where true`, hits: 0 } });
  const body = dumps({ fields: { [EXPIRES]: { assign: now() + args.seconds } } });
  let continuation: string | undefined;
  for (;;) {
    const params: Record<string, unknown> = { selection: "true", cluster: CLUSTER };
    if (continuation) {
      params["continuation"] = continuation;
    }
    const [status, answer] = await retried(client, "PUT", client.url, `/document/v1/${NAMESPACE}/${args.document_type}/docid`, params,
      body, undefined, DEPLOY_TIMEOUT);
    if (status !== 200) {
      fail(`setting the expiry of ${args.document_type}`, status, answer);
    }
    const next = record(answer)["continuation"];
    continuation = typeof next === "string" && next !== "" ? next : undefined;
    if (continuation === undefined) {
      return { expire_count: total };
    }
  }
}

/** Documents by id, in the order of the ids; missing documents, documents outside the slices and expired ones are skipped. */
export async function get(client: Client, args: {
  document_type: string; key: string; ids: unknown[]; output: string[]; vectors?: string[]; slices?: Record<string, Json[]>; expiring?: boolean;
  forms?: Record<string, Form>;
}): Promise<Hit[]> {
  const at = now();
  const hits: Hit[] = [];
  for (const identifier of args.ids) {
    const fields = await getFields(client, args.document_type, identifier);
    if (fields === null || (args.expiring && expired(fields, at))) {
      continue;
    }
    if (Object.entries(args.slices ?? {}).some(([name, allowed]) => !allowed.includes(fields[name] ?? null))) {
      continue;
    }
    hits.push(project(decodedFields(fields, args.forms), args.key, args.output, args.vectors ?? [], null));
  }
  return hits;
}

// ---------------------------------------------------------------- queries

function project(fields: Fields, key: string, output: string[], vectors: string[], score: number | null, highlight?: string[],
  explanation?: unknown): Hit {
  const hit: Hit = { id: fields[key] ?? null };
  if (score !== null) {
    hit["score"] = score;
  }
  for (const name of [...output, ...vectors]) {
    hit[name] = fields[name] ?? null;
  }
  if (highlight !== undefined && highlight.length > 0) {
    const marked: Record<string, unknown> = {};
    for (const name of highlight) {
      const value = fields[HIGHLIGHT + name];
      if (marked_(value)) {
        marked[name] = [value];
      }
    }
    hit["highlight"] = marked;
  }
  if (explanation !== undefined && explanation !== null) {
    hit["explanation"] = explanation;
  }
  return normalize(hit) as Hit;
}

/** A candidate of the shared result-shape module (MAPPING.md note 40): the key, the unrounded score, the output and vector fields as
 * project gives them, the stored vectors, and the highlight and explanation of the hit. */
function candidate(fields: Fields, key: string, output: string[], vectors: string[], score: number | null, highlight?: string[],
  explanation?: unknown): Record<string, unknown> {
  const item: Record<string, unknown> = {
    key: normalize(fields[key] ?? null), score,
    fields: Object.fromEntries([...output, ...vectors].map((name) => [name, normalize(fields[name] ?? null)])),
    vectors: Object.fromEntries(vectors.map((name) => [name, normalize(fields[name] ?? null)])),
  };
  if (highlight !== undefined && highlight.length > 0) {
    const marked: Record<string, unknown> = {};
    for (const name of highlight) {
      const value = fields[HIGHLIGHT + name];
      if (marked_(value)) {
        marked[name] = [value];
      }
    }
    item["highlight"] = marked;
  }
  if (explanation !== undefined && explanation !== null) {
    item["explanation"] = normalize(explanation);
  }
  return item;
}

/** With-total and aggregate through the module read every match in one result: more matches than hits is an error. */
async function every(client: Client, total: Search | undefined, found: number): Promise<void> {
  if (total !== undefined) {
    const matched = await count(client, total);
    if (matched > found) {
      throw new VespaError(`${matched} documents match; with-total and aggregate read every match in one result of at most ${found} hits `
        + "(maxHits of the query profile)");
    }
  }
}

/** The result-shape clauses (mmr, boost, aggregate, and with them with-total, cursor, sort, groups, offset and bounds) over the
 * candidates a search returned with shaped, by the shared module vecdslShapes (MAPPING.md note 40). */
export async function shape(_client: Client, args: { candidates: unknown; spec: Record<string, unknown> }): Promise<unknown> {
  try {
    return shapeOf(args.candidates as never, args.spec as never);
  } catch (error) {
    if (error instanceof UnsupportedShape) {
      return unsupported("vespa", error.message);
    }
    throw error;
  }
}

/** POST /search/ with the generated body and the bound values, each checked against the type its @reference expects. */
const IN_WORD = "[\\pL\\pM\\pN]";
const BETWEEN = "[^\\pL\\pM\\pN]";

/**
 * The regular expressions of a term-level text query (MAPPING.md note 52), in the syntax that RE2 and java.util.regex share, for
 * words of letters, marks and digits, without regard to case. prefix and term: one expression per word of the text;
 * phrase_prefix: one for the words side by side, the last one a prefix; wildcard: one for the pattern, which is a single word with
 * * for any run of its signs and ? for one.
 */
export function termPatterns(text: string, mode: string): string[] {
  const start = `(?i)(^|${BETWEEN})`;
  const end = `(${BETWEEN}|$)`;
  if (mode === "wildcard") {
    const pattern = String(text ?? "").trim();
    if (!/^[\p{L}\p{M}\p{N}*?]+$/u.test(pattern)) {
      throw new Error("a wildcard query is one word of letters and digits with * and ?");
    }
    return [start + pattern.replaceAll("*", `${IN_WORD}*`).replaceAll("?", IN_WORD) + end];
  }
  const words = String(text ?? "").match(/[\p{L}\p{M}\p{N}]+/gu) ?? [];
  if (words.length === 0) {
    throw new Error("a keyword search needs at least one word of letters or digits");
  }
  if (mode === "phrase_prefix") {
    return [start + words.join(`${BETWEEN}+`)];
  }
  return words.map((word) => start + word + (mode === "term" ? end : ""));
}

/** The search whose places of term-level queries hold one test per expression, all of them or any. */
function withTerms(search: Search): Search {
  if (search.terms === undefined) {
    return search;
  }
  const texts: Record<string, unknown> = { ...(search.texts ?? {}) };
  const names = new Map<string, string[]>();
  for (const [name, terms] of Object.entries(search.terms)) {
    names.set(name, termPatterns(terms.text, terms.mode).map((expression, index) => {
      texts[`vecdsl_${name}_${index}`] = expression;
      return `vecdsl_${name}_${index}`;
    }));
  }
  const terms = search.terms;
  const yql = String(search.body["yql"]).replace(/\{vecdsl_terms (\w+) (\w+)\}/g, (_place, name: string, field: string) =>
    `(${(names.get(name) ?? []).map((bound) => `${field} matches @${bound}`).join(terms[name].any ? " or " : " and ")})`);
  return { ...search, body: { ...search.body, yql }, texts };
}

async function query(client: Client, given: Search): Promise<Record<string, unknown>> {
  const search = withTerms(given);
  const request: Body = companionQueries({ ...search.body });
  for (const [name, item] of Object.entries(search.texts ?? {})) {
    if (typeof item !== "string") {
      throw new TypeError(`query parameter ${name} must be a string, not ${JSON.stringify(item)}`);
    }
    request[name] = item;
  }
  for (const [name, item] of Object.entries(search.numbers ?? {})) {
    if (typeof item !== "number" || !Number.isFinite(item)) {
      throw new TypeError(`query parameter ${name} must be a finite number, not ${JSON.stringify(item)}`);
    }
    request[name] = item;
  }
  for (const [name, item] of Object.entries(search.flags ?? {})) {
    if (typeof item !== "boolean") {
      throw new TypeError(`query parameter ${name} must be a boolean, not ${JSON.stringify(item)}`);
    }
    request[name] = item;
  }
  if (search.clock) {
    request["vecdsl_now"] = now();
  }
  const [status, answer] = await retried(client, "POST", client.url, "/search/", undefined, dumps(request));
  const root = record(record(answer)["root"]);
  if (status !== 200 || root["errors"] !== undefined) {
    fail("the query", status, root["errors"] !== undefined ? root["errors"] : answer);
  }
  complete(record(root["coverage"]));
  return root;
}

/** Vespa answers a query that runs out of time, or meets a cluster that moves documents, from a part of the documents and says so only
 * in the coverage of the result. */
function complete(coverage: Record<string, unknown>): void {
  if (coverage["full"] === false) {
    const reasons = Object.entries(record(coverage["degraded"])).filter(([, given]) => given).map(([name]) => name);
    throw new VespaError(`the query counts as failed with HTTP 504: Vespa read ${String(coverage["coverage"])} percent of the documents (${reasons.join(", ") || "no reason given"}), so its `
      + "result is not complete; run it again, or give a search more time with params { timeout MILLISECONDS }", 504);
  }
}

/** A highlight fragment counts only with a bolded term: Vespa also returns the bolded summary field, unmarked, in hits that matched no term. */
function marked_(text: unknown): boolean {
  return typeof text === "string" && text.includes("<hi>");
}

function hitsOf(root: Record<string, unknown>): Array<Record<string, unknown>> {
  const children = (root["children"] as Array<Record<string, unknown>> | undefined) ?? [];
  // A hit filled from a document summary without documentid has an id index:<cluster>/<part>/<gid>, not id:...; only grouping nodes are left out.
  return children.filter((child) => "fields" in child && !String(child["id"] ?? "").startsWith("group:"));
}

async function vectorOf(client: Client, documentType: string, field: string, identifier: unknown): Promise<number[]> {
  const fields = await getFields(client, documentType, identifier);
  const vector = fields === null ? null : fields[field];
  if (!Array.isArray(vector)) {
    throw new Error(`no vector ${field} stored for id ${keyText(identifier)} in ${documentType}`);
  }
  return vector as number[];
}

/** The body with input.query(vecdsl_q): given, a stored document's vector, or 2 avg(positive) - avg(negative) of the examples.
 *  form: the query of a field that is not dense, encoded (a stored vector is already), with the sparse dimensions in the YQL. */
async function queryVector(client: Client, body: Body, lookup?: Lookup, form?: Form): Promise<Body> {
  if (form !== undefined) {
    let vector: Json;
    if (lookup === undefined) {
      vector = encoded("of the query", record(body["input"])["query(vecdsl_q)"], form);
    } else {
      const identifier = lookup.positive_ids?.[0];
      vector = (await getFields(client, lookup.document_type, identifier))?.[lookup.field] ?? null;
      if (vector === null) {
        throw new Error(`no vector ${lookup.field} stored for id ${keyText(identifier)} in ${lookup.document_type}`);
      }
    }
    return {
      ...body, input: { ...record(body["input"]), "query(vecdsl_q)": vector },
      yql: form[0] === "sparse" ? sharing(body["yql"], vector) : body["yql"],
    };
  }
  if (lookup === undefined) {
    return body;
  }
  const positives = [...(lookup.positive_vectors ?? [])];
  const negatives = [...(lookup.negative_vectors ?? [])];
  for (const identifier of lookup.positive_ids ?? []) {
    positives.push(await vectorOf(client, lookup.document_type, lookup.field, identifier));
  }
  for (const identifier of lookup.negative_ids ?? []) {
    negatives.push(await vectorOf(client, lookup.document_type, lookup.field, identifier));
  }
  if (positives.length === 0) {
    throw new Error("no positive example to search with");
  }
  const average = (vectors: number[][]) => vectors[0].map((_, i) => vectors.reduce((sum, vector) => sum + vector[i], 0) / vectors.length);
  let mean = average(positives);
  if (negatives.length > 0) {
    const negative = average(negatives);
    mean = mean.map((value, i) => 2 * value - negative[i]);
  }
  return { ...body, input: { ...record(body["input"]), "query(vecdsl_q)": mean } };
}

/** Canonical similarity from a Vespa distance: cosine from the angle, the negated distance for euclidean and hamming, dot from -dot. */
function similarity(distance: number, metric: string | undefined): number {
  return metric === "cosine" ? Math.cos(distance) : -distance;
}

/** The distance from the relevance of a hit ranked by a generated vecdsl_nn_ profile (first phase closeness = 1 / (1 + distance)).
 *  Grouping hits (output(summary())) carry no match features, only the relevance. */
function closenessDistance(hit: Record<string, unknown>, search: Search): number | undefined {
  const profile = String(record(record(search.body)["ranking"])["profile"] ?? "");
  const relevance = hit["relevance"];
  if (profile.startsWith("vecdsl_nn_") && search.metric === "dot" && typeof relevance === "number") {
    return -relevance; // the closeness of dotproduct is the dot product itself
  }
  if (!profile.startsWith("vecdsl_nn_") || !["cosine", "euclidean", "hamming"].includes(search.metric ?? "")
      || typeof relevance !== "number" || relevance <= 0) {
    return undefined;
  }
  return 1 / relevance - 1;
}

/** The canonical score of a hit (from the distance match feature), the native relevance, or no score. */
function scoreOf(hit: Record<string, unknown>, search: Search): number | null {
  if (search.scores === false) {
    return null;
  }
  if (search.constant) {
    return 1;
  }
  if (search.feature === "vecdsl_similarity" && !search.native) {
    const found = record(record(hit["fields"])["matchfeatures"])[search.feature];
    if (typeof found === "number") {
      return found;
    }
    // a grouping hit carries the relevance only: the similarity, or 1 / (1 + distance) of unit vectors
    const relevance = Number(hit["relevance"] ?? 0);
    return search.form !== undefined ? relevance : 2 - 1 / relevance;
  }
  if (search.feature !== undefined && !search.native) {
    const found = record(record(hit["fields"])["matchfeatures"])[search.feature];
    const value = typeof found === "number" ? found : closenessDistance(hit, search);
    if (typeof value !== "number") {
      throw new VespaError(`hit ${String(hit["id"])} has no match feature ${search.feature}`);
    }
    return similarity(value, search.metric);
  }
  return Number(hit["relevance"] ?? 0);
}

async function rootOf(client: Client, search: Search): Promise<Record<string, unknown>> {
  const body = await queryVector(client, search.body, search.lookup, search.form);
  return query(client, { ...search, body });
}

/** The hits of one query, best first, with their canonical score (or the native relevance), or no score. */
async function scored(client: Client, search: Search): Promise<Array<[Fields, number | null]>> {
  return hitsOf(await rootOf(client, search)).map((hit): [Fields, number | null] =>
    [decodedFields(record(hit["fields"]) as Fields, search.forms), scoreOf(hit, search)]);
}

function childrenOf(node: Record<string, unknown>): Array<Record<string, unknown>> {
  return (node["children"] as Array<Record<string, unknown>> | undefined) ?? [];
}

/** The groups of a query whose YQL ends in all(group(f) max(n) each(max(m) each(output(summary())))), in Vespa's order. */
async function groupsOf(client: Client, search: Search): Promise<Array<[Json, Array<[Fields, number | null]>]>> {
  const groups: Array<[Json, Array<[Fields, number | null]>]> = [];
  for (const top of childrenOf(await rootOf(client, search))) {
    if (!String(top["id"] ?? "").startsWith("group:root")) {
      continue;
    }
    for (const groupList of childrenOf(top)) {
      for (const group of childrenOf(groupList)) {
        const hits: Array<[Fields, number | null]> = [];
        for (const hitList of childrenOf(group)) {
          for (const hit of childrenOf(hitList)) {
            if ("fields" in hit) {
              hits.push([decodedFields(record(hit["fields"]) as Fields, search.forms), scoreOf(hit, search)]);
            }
          }
        }
        groups.push([(group["value"] ?? null) as Json, hits]);
      }
    }
  }
  return groups;
}

function compareValues(left: unknown, right: unknown): number {
  if (typeof left === "string" && typeof right === "string") {
    return left < right ? -1 : left > right ? 1 : 0;
  }
  if (typeof left === "string" || typeof right === "string") {
    return typeof left === "string" ? 1 : -1;
  }
  return Number(left) - Number(right);
}

/** Hits ordered by the sort keys (null names the score), missing values last, the earlier order breaking ties. */
function sortedHits(found: Array<[Fields, number | null]>, order: Array<[string | null, string]>): Array<[Fields, number | null]> {
  const value = (item: [Fields, number | null], field: string | null): unknown => (field === null ? item[1] : item[0][field]);
  return [...found].sort((left, right) => {
    for (const [field, direction] of order) {
      const [a, b] = [value(left, field), value(right, field)];
      const missingA = a === undefined || a === null;
      const missingB = b === undefined || b === null;
      if (missingA || missingB) {
        if (missingA !== missingB) {
          return missingA ? 1 : -1;
        }
        continue;
      }
      const difference = compareValues(a, b) * (direction === "desc" ? -1 : 1);
      if (difference !== 0) {
        return difference;
      }
    }
    return 0;
  });
}

/** Slice i of n: the first 28 bits of the md5 of the key text, modulo n, are i (the same slices on every target). */
function inSlice(identifier: unknown, part: [number, number]): boolean {
  const digest = createHash("md5").update(keyText(identifier), "utf8").digest("hex");
  return parseInt(digest.slice(0, 7), 16) % part[1] === part[0];
}

/** Pages of a query in result order: every page, or the hits after the cursor record and in the slice, offset and limit applied. */
async function stream(client: Client, args: SearchArgs): Promise<Array<[Fields, number | null]>> {
  const size = Number(args.body["hits"]);
  const plainPages = args.after === undefined && args.slice === undefined;
  let start = plainPages ? Number(args.body["offset"] ?? 0) : 0;
  let passed = args.after === undefined;
  const offset = args.offset ?? 0;
  const found: Array<[Fields, number | null]> = [];
  for (;;) {
    const batch = await scored(client, { ...args, body: { ...args.body, offset: start } });
    start += batch.length;
    for (const [fields, score] of batch) {
      if (!passed) {
        passed = keyText(fields[args.key]) === keyText(args.after);
      } else if (args.slice === undefined || inSlice(fields[args.key], args.slice)) {
        found.push([fields, score]);
      }
    }
    if (batch.length < size || (!args.every && args.limit !== undefined && found.length >= offset + args.limit)) {
      break;
    }
  }
  if (plainPages) {
    return found;
  }
  return args.limit === undefined ? found.slice(offset) : found.slice(offset, offset + args.limit);
}

function within(score: number | null, low?: number, high?: number): boolean {
  return score === null || ((low === undefined || score >= low) && (high === undefined || score <= high));
}

export interface SearchArgs extends Search {
  key: string;
  output: string[];
  vectors?: string[];
  low?: number;
  high?: number;
  total?: Search;
  every?: boolean;
  after?: unknown;
  slice?: [number, number];
  order?: Array<[string | null, string]>;
  groups?: { field?: string; size?: number; offset?: number };
  highlight?: string[];
  limit?: number;
  offset?: number;
  shaped?: boolean;
  stages?: Stage[];
}

/** A prefetch stage: its own query, and the stages whose records it searches (MAPPING.md note 47). */
export interface Stage extends Search {
  stages?: Stage[];
}

export const STAGED = "{vecdsl_staged_keys}";

/**
 * The query whose staged-keys marker becomes (key = @vecdsl_k0 or ...), numbers, or (key contains @vecdsl_k0 or ...), strings, with
 * the keys bound as request parameters.
 */
function restricted<T extends Search>(query: T, key: string, keys: unknown[]): T {
  const yql = String(query.body.yql ?? "");
  const markers = yql.split(STAGED).length - 1;
  if (markers !== 1) {
    throw new VespaError(`the query has ${markers} staged-keys markers, expected one: ${yql}`);
  }
  const texts: Record<string, unknown> = { ...(query.texts ?? {}) };
  const numbers: Record<string, unknown> = { ...(query.numbers ?? {}) };
  const tests = keys.map((identifier, index) => {
    const name = `vecdsl_k${index}`;
    if (typeof identifier === "number" || typeof identifier === "bigint") {
      numbers[name] = Number(identifier);
      return `${key} = @${name}`;
    }
    texts[name] = String(identifier);
    return `${key} contains @${name}`;
  });
  return {
    ...query, body: { ...query.body, yql: yql.replace(STAGED, `(${tests.join(" or ")})`) },
    texts: Object.keys(texts).length > 0 ? texts : undefined, numbers: Object.keys(numbers).length > 0 ? numbers : undefined,
  };
}

/**
 * The keys of the records the stages return, depth first, in stage order without repeats (pgvector's prefetch semantics):
 * a stage with nested stages searches only their records, and returns nothing without sending a query when they return none.
 */
async function staged(client: Client, stages: Stage[], key: string): Promise<unknown[]> {
  const keys: unknown[] = [];
  const seen = new Set<string>();
  for (const stage of stages) {
    let query: Search = {
      body: stage.body, texts: stage.texts, numbers: stage.numbers, flags: stage.flags, clock: stage.clock, lookup: stage.lookup,
      scores: false, form: stage.form,
    };
    if (stage.stages !== undefined && stage.stages.length > 0) {
      const inner = await staged(client, stage.stages, key);
      if (inner.length === 0) {
        continue;
      }
      query = restricted(query, key, inner);
    }
    for (const [fields] of await scored(client, query)) {
      const identifier = fields[key];
      if (identifier !== undefined && identifier !== null && !seen.has(keyText(identifier))) {
        seen.add(keyText(identifier));
        keys.push(identifier);
      }
    }
  }
  return keys;
}

/**
 * A query built by the generator: the hits (id, score, output fields, vector fields), or {hits, total} with total; every: all pages;
 * after: the hits after the cursor record; slice: [i, n]; order: sort keys over the selected hits; groups: Vespa's groups; stages:
 * prefetch stages, whose records alone the search ranks.
 */
export async function search(client: Client, asked: SearchArgs): Promise<unknown> {
  let given = asked;
  if (asked.form !== undefined && asked.total !== undefined && String(asked.total.body["yql"]).includes(SHARED)) {
    const body = await queryVector(client, asked.body, asked.lookup, asked.form);
    const yql = sharing(asked.total.body["yql"], record(body["input"])["query(vecdsl_q)"]);
    // the query vector is resolved, and encoding it again changes nothing
    given = { ...asked, body, lookup: undefined, total: { ...asked.total, body: { ...asked.total.body, yql } } };
  }
  let args = given;
  if (given.stages !== undefined && given.stages.length > 0) {
    const keys = await staged(client, given.stages, given.key);
    if (keys.length === 0) {
      return given.total === undefined || given.shaped ? [] : { hits: [], total: 0 };
    }
    args = restricted(given, given.key, keys);
    if (given.total !== undefined) {
      args = { ...args, total: restricted(given.total, given.key, keys) };
    }
  }
  if (args.shaped) {
    const found = await scored(client, args);
    await every(client, args.total, found.length);
    return found.map(([fields, score]) => candidate(fields, args.key, args.output, args.vectors ?? [], score, args.highlight, fields["rankfeatures"]));
  }
  const hitOf = ([fields, score]: [Fields, number | null]) =>
    project(fields, args.key, args.output, args.vectors ?? [], score, args.highlight, fields["rankfeatures"]);
  let result: unknown[];
  if (args.groups !== undefined) {
    result = (await groupsOf(client, args)).slice(args.groups.offset ?? 0).map(([value, hits]) => ({
      group: normalize(value), hits: hits.filter(([, score]) => within(score, args.low, args.high)).map(hitOf),
    }));
  } else {
    let found = args.every || args.after !== undefined || args.slice !== undefined ? await stream(client, args) : await scored(client, args);
    found = found.filter(([, score]) => within(score, args.low, args.high));
    if (args.order !== undefined && args.order.length > 0) {
      found = sortedHits(found, args.order);
    }
    result = found.map(hitOf);
  }
  return args.total === undefined ? result : { hits: result, total: await count(client, args.total) };
}

/**
 * Legs queried one by one and fused as vecDSL defines rrf (sum of 1/(k + rank)), weighted and relative_score; ties by key. after: the hits
 * after the cursor record; groups: the fused hits grouped by a field; explain: each leg's rank features; total: {hits, total}.
 */
export async function hybrid(client: Client, args: {
  legs: Array<Search & { low?: number; high?: number }>; fusion: string; key: string; output: string[]; limit?: number; offset?: number; k?: number; weights?: number[];
  vectors?: string[]; low?: number; high?: number; after?: unknown; order?: Array<[string | null, string]>;
  groups?: { field: string; size?: number }; highlight?: string[]; explain?: boolean; total?: Search; shaped?: boolean;
  forms?: Record<string, Form>;
}): Promise<unknown> {
  const weights = args.weights ?? args.legs.map(() => 1);
  const k = args.k ?? 60;
  const fused = new Map<string, number>();
  const documents = new Map<string, Fields>();
  const explained = new Map<string, Json[]>();
  for (let index = 0; index < args.legs.length; index += 1) {
    const leg = args.legs[index];
    let values = (await scored(client, args.forms === undefined ? leg : { ...leg, forms: args.forms })).filter(([, score]) => within(score, leg.low, leg.high)).map(([fields, score]): [Fields, number] => [fields, score ?? 0]);
    if (args.fusion === "relative_score" && values.length > 0) {
      const least = Math.min(...values.map(([, value]) => value));
      const most = Math.max(...values.map(([, value]) => value));
      values = values.map(([fields, value]): [Fields, number] => [fields, most === least ? 1 : (value - least) / (most - least)]);
    }
    values.forEach(([fields, value], position) => {
      const name = keyText(fields[args.key]);
      const merged = documents.get(name) ?? {};
      for (const [field, item] of Object.entries(fields)) {
        // the keyword leg's bolded fragment wins over the vector leg's unmarked one
        if (!(field in merged) || (field.startsWith(HIGHLIGHT) && marked_(item))) {
          merged[field] = item;
        }
      }
      documents.set(name, merged);
      if (args.explain) {
        const legs = explained.get(name) ?? args.legs.map((): Json => null);
        legs[index] = fields["rankfeatures"] ?? null;
        explained.set(name, legs);
      }
      const part = args.fusion === "rrf" ? 1 / (k + position + 1) : weights[index] * value;
      fused.set(name, (fused.get(name) ?? 0) + part);
    });
  }
  const order = [...documents.keys()].sort((left, right) => {
    const difference = (fused.get(right) ?? 0) - (fused.get(left) ?? 0);
    return difference !== 0 ? difference : compareIds(documents.get(left)?.[args.key], documents.get(right)?.[args.key]);
  });
  if (args.shaped) {
    await every(client, args.total, order.length);
    return order.map((name) => candidate(documents.get(name) ?? {}, args.key, args.output, args.vectors ?? [], fused.get(name) ?? 0,
      args.highlight, explained.get(name)));
  }
  // the bounds apply to the selected page, so they come after the cursor, offset and limit
  const inside = (name: string): boolean => within(fused.get(name) ?? 0, args.low, args.high);
  let ranked = order;
  if (args.after !== undefined) {
    const position = ranked.indexOf(keyText(args.after));
    ranked = position < 0 ? [] : ranked.slice(position + 1);
  }
  const hitOf = (name: string) => project(documents.get(name) ?? {}, args.key, args.output, args.vectors ?? [], fused.get(name) ?? 0,
    args.highlight, explained.get(name));
  const offset = args.offset ?? 0;
  let result: unknown[];
  if (args.groups !== undefined) {
    const members = new Map<string, string[]>();
    const labels = new Map<string, Json>();
    for (const name of ranked) {
      const label = (documents.get(name) ?? {})[args.groups.field];
      if (label === undefined || label === null) {
        continue;
      }
      const group = dumps(label);
      if (!labels.has(group)) {
        labels.set(group, label);
      }
      const names = members.get(group) ?? [];
      if (names.length < (args.groups.size ?? 1)) {
        names.push(name);
      }
      members.set(group, names);
    }
    result = [...members.entries()].slice(offset, offset + (args.limit ?? 0))
      .map(([group, names]) => ({ group: normalize(labels.get(group) ?? null), hits: names.filter(inside).map(hitOf) }))
      .filter((entry) => entry.hits.length > 0);
  } else {
    let page = ranked.slice(offset, offset + (args.limit ?? 0)).filter(inside);
    if (args.order !== undefined && args.order.length > 0) {
      page = sortedHits(page.map((name): [Fields, number | null] => [documents.get(name) ?? {}, fused.get(name) ?? 0]), args.order)
        .map(([fields]) => keyText(fields[args.key]));
    }
    result = page.map(hitOf);
  }
  return args.total === undefined ? result : { hits: result, total: await count(client, args.total) };
}

/** The totalCount of a query without hits (exact for filters; a count never uses nearestNeighbor). */
export async function count(client: Client, args: Search): Promise<number> {
  const root = await query(client, args);
  return Number(record(root["fields"])["totalCount"] ?? 0);
}

/** Each sampled record with its nearest neighbours among the sample (canonical similarity, computed in the runtime). */
export async function distanceMatrix(client: Client, args: Search & { key: string; field: string; metric: string; limit: number }): Promise<unknown> {
  const sample = (await scored(client, { ...args, scores: false })).map(([fields]) => fields)
    .filter((fields) => Array.isArray(fields[args.field]) && (fields[args.field] as Json[]).length > 0);
  const pairs: Hit[] = [];
  for (const left of sample) {
    const scores: Array<[number, Fields]> = [];
    for (const right of sample) {
      if (right === left) {
        continue;
      }
      const u = left[args.field] as number[];
      const v = right[args.field] as number[];
      let value: number;
      if (args.metric === "euclidean") {
        value = -Math.sqrt(u.reduce((sum, a, i) => sum + (a - v[i]) ** 2, 0));
      } else if (args.metric === "dot") {
        value = u.reduce((sum, a, i) => sum + a * v[i], 0);
      } else if (args.metric === "hamming") {
        value = -u.reduce((sum, a, i) => sum + ((a ^ v[i]) & 0xff).toString(2).split("").filter((bit) => bit === "1").length, 0);
      } else {
        const norms = Math.sqrt(u.reduce((sum, a) => sum + a * a, 0)) * Math.sqrt(v.reduce((sum, b) => sum + b * b, 0));
        value = norms === 0 ? 0 : u.reduce((sum, a, i) => sum + a * v[i], 0) / norms;
      }
      scores.push([value, right]);
    }
    scores.sort((a, b) => (b[0] - a[0]) || compareIds(a[1][args.key], b[1][args.key]));
    for (const [value, right] of scores.slice(0, args.limit)) {
      pairs.push({ a: left[args.key] ?? null, b: right[args.key] ?? null, score: value });
    }
  }
  return normalize(pairs);
}
