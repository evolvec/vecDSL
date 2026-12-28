// VDBC 0.1 for TypeScript: the core, level VDBC Core, with the execute path of level VDBC Execute ready for the first
// vendor drivers. A port of the behavior of vdbc-python/core/src/vecdsl/vdbc.py (not of its idioms): the registry,
// connections, the preparation pipeline through the toolchain process, parameter metadata and binding, the pre-flight
// check, capabilities from the shipped coverage index, provenance, diagnostics, the error taxonomy and the events. With
// a vendor driver registered (`registerDriver`, or `connect(url, { driver })`), a connection loads the generated
// TypeScript module of each prepared program, plans its statements, hands the plans to the driver through the SPI and
// normalizes the raw results (SPEC 3.1, 6.4 to 6.7, 9). Without a driver, `execute` runs the pre-flight check and then
// rejects with VC005 (level VDBC Core). Asynchronous throughout (D4): every operation that may reach the toolchain or a
// vendor returns a Promise.
import { AsyncLocalStorage } from "node:async_hooks";
import { readFileSync } from "node:fs";
import type {
  Capabilities as CapabilitiesShape, CollectionInfo, ColumnInfo, ConcealedPolicy, Conformance, ConnectOptions,
  Connection as ConnectionShape, CoverageRow, CoverageStatus, CoverageSummary, Descriptor, Driver as DriverShape,
  DriverFeatures, ExecuteOptions, ExecutionContext, ExecutionEntry, ExecutionResult as ExecutionResultShape, Group, Hit,
  Host, JsonValue, Listener, OnError, ParameterInfo, ParameterValue, ParamType, Pending, PreparedProgram as PreparedProgramShape,
  PreparedStatement as PreparedStatementShape, PrepareOptions, ProgramReport, ProvenanceEntry, RawResult,
  ResultKind, ResultSet as ResultSetShape, ScoreInfo, SdkInfo, Session, SourceRange, StatementInfo, StatementPlan,
  StatementReport, StatementResult, StatementSelector, ToolchainOptions as DeclaredToolchainOptions, VendorDetail,
  VendorDriver, Versions,
} from "./api.js";
import * as cache from "./cache.js";
import * as coverage from "./coverage.js";
import {
  BindingError, CapabilityError, CODES, ConnectionError, Diagnostic, ExecutionError, InternalError, PrepareError,
  StateError, VdbcError, makeError, type Source, type StatementRef,
} from "./errors.js";
import { emit, type CacheOrigin, type EventFields } from "./events.js";
import * as ir from "./ir.js";
import * as loader from "./load.js";
import { BRIDGE, DEADLINE_DETAIL, DEFAULT_START_TIMEOUT_MS, ToolchainFailure, type Answer } from "./toolchain.js";

/** The validator's refusal of a comparison with null (VecDSLValidator.CMP_NULL_LITERAL, NULL_LITERAL_MESSAGE), which
 * the pre-flight check gives for a null bound to a compared parameter. */
const NULL_COMPARISON_CODE = "wf.cmp.nullLiteral";
const NULL_COMPARISON = "comparison with null is constant; use is_null or is_not_null";
import * as deadline from "./deadline.js";
import { RuntimeRefusal } from "./spi.js";
import { checkRead, integerFields, wholeValue, type WideIntegers } from "./whole.js";

export const VDBC_VERSION = "0.1" as const;
export const VECDSL_RANGE = ">=1.0,<2.0";
/** The IR version the core reports before the toolchain answered; the core reads every IR 1.x (>=1.0,<2.0). */
const IR_VERSION = "1.0";
/** The IR version the running toolchain writes, once its `initialize` answer was accepted. */
let TOOLCHAIN_IR: string | null = null;
export const HOST: Host = "typescript";
/** Node 22 is the minimum host (SPEC 5, item 7; D18). */
export const NODE_MIN = 22;

export const CORE_VERSION: string = (() => {
  try {
    const document = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8")) as { version?: string };
    return document.version ?? "0.1.0";
  } catch {
    return "0.1.0";
  }
})();

/** Whether a vecDSL or IR version `x.y` lies in the core's range >=1.0,<2.0. */
export function inRange(version: string): boolean {
  const match = /^(\d+)\.(\d+)(?:\.\d+)?$/.exec(version.trim());
  if (!match) return false;
  const major = Number(match[1]);
  return major >= 1 && major < 2;
}

type Node = ir.Node;

// ---------------------------------------------------------------- coverage rows

function toRow(index: coverage.Index, row: coverage.Row): CoverageRow {
  const calls: Partial<Record<Host, string>> = {};
  for (const host of ["python", "typescript", "java"] as const) if (row.calls[host] !== undefined) calls[host] = row.calls[host];
  return {
    vendor: row.vendor, construct: row.construct, status: row.status as CoverageStatus, pending: row.pending as Pending,
    reason: row.reason, reference: row.reference, calls: calls as Record<Host, string>, indexSource: index.source,
    indexSha256: index.sourceSha256,
  };
}

function indexOf(target: string): coverage.Index {
  const found = coverage.load(target);
  if (found === null) {
    throw new CapabilityError(`no vendor ${JSON.stringify(target)}: the core has a coverage index for `
      + coverage.vendors().join(", "), { code: "VC005" });
  }
  return found;
}

/** What a target can do, from the coverage index the core ships (and, for programs, from preparation). */
export class Capabilities implements CapabilitiesShape {
  private readonly targetValue: string;
  private readonly index: coverage.Index;
  private rowsValue: CoverageRow[] | null = null;

  /** @internal */
  constructor(target: string, private readonly driverValue: Driver | null = null, private readonly session: Session | null = null) {
    this.targetValue = target;
    this.index = indexOf(target);
  }

  target(): string {
    return this.targetValue;
  }

  async versions(): Promise<Versions> {
    const toolchain = await toolchainInitialize();
    const driver = this.driverValue;
    const server = driver !== null && this.session !== null ? await driver.serverVersionOf(this.session) : null;
    return {
      vdbc: VDBC_VERSION, core: CORE_VERSION, toolchain: String(toolchain.toolchain), vecdslRange: VECDSL_RANGE,
      ir: TOOLCHAIN_IR ?? IR_VERSION, host: process.versions.node, driver: driver ? driver.version() : null,
      sdk: driver ? driver.sdk() : null, server,
    };
  }

  private all(): CoverageRow[] {
    if (this.rowsValue === null) this.rowsValue = this.index.rows.map((row) => toRow(this.index, row));
    return this.rowsValue;
  }

  coverage(): CoverageSummary {
    const counts: Record<CoverageStatus, number> = { native: 0, concealed: 0, unsupported: 0, "not-applicable": 0 };
    let pending = 0;
    for (const row of this.index.rows) {
      if (row.pending === "construct") pending++;
      else counts[row.status as CoverageStatus]++;
    }
    return {
      vendor: this.index.vendor, source: this.index.source, sha256: this.index.sourceSha256,
      rows: this.index.rows.length, byStatus: counts, pending,
    };
  }

  status(construct: string): CoverageRow | null {
    const row = this.index.byConstruct.get(construct);
    return row ? toRow(this.index, row) : null;
  }

  rows(filter: { status?: CoverageStatus | "pending"; prefix?: string } = {}): CoverageRow[] {
    return this.all().filter((row) => {
      if (filter.status === "pending" && row.pending === "none") return false;
      if (filter.status !== undefined && filter.status !== "pending" && row.status !== filter.status) return false;
      if (filter.prefix !== undefined && !row.construct.startsWith(filter.prefix)) return false;
      return true;
    });
  }

  async check(program: string | PreparedProgramShape): Promise<ProgramReport> {
    if (typeof program !== "string") return program.report();
    try {
      return (await prepare(program, this.targetValue)).report();
    } catch (error) {
      if (error instanceof PrepareError) {
        return { target: this.targetValue, runnable: false, diagnostics: [...error.diagnostics], statements: [] };
      }
      throw error;
    }
  }

  /** null at level VDBC Core, where no vendor driver is registered. */
  features(): DriverFeatures | null {
    return this.driverValue ? this.driverValue.features() : null;
  }
}

// ---------------------------------------------------------------- events

function errorFields(error: VdbcError): EventFields {
  const vendor = error.diagnostics.find((d) => d.vendor !== null)?.vendor ?? null;
  return {
    codes: [error.code], transient: error.transient, vendorErrorType: vendor ? vendor.exceptionType : null,
    vendorErrorCode: vendor && vendor.code ? vendor.code : null,
  };
}

const CACHE_OF_HIT: Record<string, CacheOrigin> = { "cache.hit": "hit", "cache.miss": "miss", "cache.aot": "aot" };

/** The statement part of a `statement.end` event: label, construct, kind, the provenance summary and the calls the
 * coverage rows name for the host (the documented calls, not observed traffic; drivers emit nothing, SPEC 13, item 1). */
function statementFields(info: StatementInfo): EventFields {
  let native = 0;
  let concealed = 0;
  const calls: string[] = [];
  for (const entry of info.provenance) {
    if (entry.status === "native") native++;
    if (entry.status === "concealed") concealed++;
    const call = entry.calls[HOST];
    if (call && !calls.includes(call)) calls.push(call);
  }
  return {
    statementIndex: info.index, label: info.label, construct: info.construct, kind: info.kind,
    provenance: { native, concealed }, calls,
  };
}

BRIDGE.onEvent((name, data) => emit([], name, "", null, { size: data.pid }));

// ---------------------------------------------------------------- core options and the toolchain

/** Core options (SPEC 6.1, item 6). `jar` is the core option `toolchain.jar` of SPEC 6.1, which vdbc.d.ts does not
 * declare yet; the environment variable VECDSL_CLI_JAR gives the same value. */
export interface ToolchainOptions extends DeclaredToolchainOptions {
  readonly jar?: string;
}

interface CoreOptions {
  command: readonly string[] | null;
  jar: string | null;
  startTimeoutMs: number;
  cacheDir: string | null;
  aotDir: string | null;
}

const OPTIONS: CoreOptions & { fixed: boolean } = {
  command: null, jar: null, startTimeoutMs: DEFAULT_START_TIMEOUT_MS, cacheDir: null, aotDir: null, fixed: false,
};
export const OPTION_KEYS = ["toolchain.command", "toolchain.jar", "toolchain.startTimeoutMs", "cache.dir", "aot.dir"] as const;

function sameOptions(a: CoreOptions, b: CoreOptions): boolean {
  return JSON.stringify([a.command, a.jar, a.startTimeoutMs, a.cacheDir, a.aotDir])
    === JSON.stringify([b.command, b.jar, b.startTimeoutMs, b.cacheDir, b.aotDir]);
}

/** Fix the core options on their first use; a later call that names different values rejects with VI000. Dotted keys
 * (`toolchain.command`, ...) in `options` are accepted as in the Python core. */
export function applyCoreOptions(toolchain: ToolchainOptions | null | undefined,
  options: Readonly<Record<string, unknown>> | null | undefined): void {
  const given: Partial<CoreOptions> = {};
  if (toolchain) {
    if (toolchain.command !== undefined) given.command = toolchain.command.length > 0 ? [...toolchain.command] : null;
    if (toolchain.jar !== undefined) given.jar = toolchain.jar;
    if (toolchain.startTimeoutMs !== undefined) given.startTimeoutMs = toolchain.startTimeoutMs;
    if (toolchain.cacheDir !== undefined) given.cacheDir = toolchain.cacheDir;
    if (toolchain.aotDir !== undefined) given.aotDir = toolchain.aotDir;
  }
  if (options) {
    const command = options["toolchain.command"];
    if (command !== undefined) {
      given.command = command === null ? null : typeof command === "string" ? command.split(/\s+/).filter(Boolean)
        : (command as unknown[]).map(String);
    }
    if (options["toolchain.jar"] !== undefined) given.jar = options["toolchain.jar"] as string | null;
    if (options["toolchain.startTimeoutMs"] !== undefined) given.startTimeoutMs = Number(options["toolchain.startTimeoutMs"]);
    if (options["cache.dir"] !== undefined) given.cacheDir = options["cache.dir"] as string | null;
    if (options["aot.dir"] !== undefined) given.aotDir = options["aot.dir"] as string | null;
  }
  const candidate: CoreOptions = {
    command: given.command !== undefined ? given.command : OPTIONS.command,
    jar: given.jar !== undefined ? given.jar : OPTIONS.jar,
    startTimeoutMs: given.startTimeoutMs ?? OPTIONS.startTimeoutMs,
    cacheDir: given.cacheDir !== undefined ? given.cacheDir : OPTIONS.cacheDir,
    aotDir: given.aotDir !== undefined ? given.aotDir : OPTIONS.aotDir,
  };
  const named = Object.keys(given).length > 0;
  if (OPTIONS.fixed) {
    if (named && !sameOptions(candidate, OPTIONS)) {
      throw new InternalError("core options are fixed on first use; this call names different values", { code: "VI000" });
    }
    return;
  }
  if (named) {
    Object.assign(OPTIONS, candidate);
    OPTIONS.fixed = true;
  }
  BRIDGE.configure({ command: OPTIONS.command, jar: OPTIONS.jar, startTimeoutMs: OPTIONS.startTimeoutMs });
}

function fixOptions(): void {
  OPTIONS.fixed = true;
  BRIDGE.configure({ command: OPTIONS.command, jar: OPTIONS.jar, startTimeoutMs: OPTIONS.startTimeoutMs });
}

/** Refuse a toolchain whose language is outside the core's range or whose coverage index differs from the core's. */
function validateToolchain(answer: Answer): void {
  const language = String(answer.language);
  if (!inRange(language)) {
    throw new ToolchainFailure(`the toolchain implements vecDSL ${language}, outside the core's range ${VECDSL_RANGE}`,
      "vecdsl.toolchain.version");
  }
  const irInfo = (answer.ir ?? {}) as { writes?: unknown };
  const writes = Array.isArray(irInfo.writes) ? irInfo.writes.map(String) : [];
  const readable = writes.filter(inRange);
  if (readable.length === 0) {
    throw new ToolchainFailure(`the toolchain writes IR ${JSON.stringify(writes)}, the core reads IR ${VECDSL_RANGE}`,
      "vecdsl.toolchain.version");
  }
  const served = new Map<string, string>();
  for (const entry of Array.isArray(answer.targets) ? answer.targets : []) {
    const object = (entry ?? {}) as { id?: unknown; coverageSha256?: unknown };
    served.set(String(object.id), String(object.coverageSha256));
  }
  const shipped = coverage.vendors();
  if (JSON.stringify([...served.keys()].sort()) !== JSON.stringify(shipped)) {
    throw new ToolchainFailure(`the toolchain serves the targets ${JSON.stringify([...served.keys()].sort())}, the core `
      + `ships indexes for ${JSON.stringify(shipped)}`, "vecdsl.toolchain.coverage");
  }
  const differ = shipped.filter((vendor) => coverage.load(vendor)?.fileSha256 !== served.get(vendor));
  if (differ.length > 0) {
    throw new ToolchainFailure("the coverage index of the toolchain differs from the core's (SHA-256) for "
      + differ.join(", "), "vecdsl.toolchain.coverage");
  }
  const key = (w: string): number => {
    const [major, minor] = w.split(".").map(Number);
    return (major ?? 0) * 1000 + (minor ?? 0);
  };
  TOOLCHAIN_IR = readable.reduce((best, w) => (key(w) > key(best) ? w : best));
}

BRIDGE.setValidator(validateToolchain);

function internal(failure: ToolchainFailure): InternalError {
  const diagnostic = new Diagnostic("error", "VI000", failure.detail, "planner", failure.message);
  return new InternalError(failure.message, { code: "VI000", diagnostics: [diagnostic], cause: failure });
}

/** The end (Date.now() value) of the prepare deadline of the current asynchronous context (D33). */
const PREPARE_END = new AsyncLocalStorage<number>();

/** Run `work` under a prepare deadline of `milliseconds`; an enclosing one that ends sooner wins. */
function withPrepareDeadline<T>(milliseconds: number, work: () => Promise<T>): Promise<T> {
  const outer = PREPARE_END.getStore();
  const end = deadline.endAfter(milliseconds);
  return PREPARE_END.run(outer === undefined ? end : Math.min(outer, end), work);
}

/** VI000 for a toolchain failure; VT000 for a request stopped at the deadline of its prepare (D33). */
function toolchainError(failure: ToolchainFailure): VdbcError {
  if (failure.detail === DEADLINE_DETAIL) {
    return makeError("VT000", `prepare did not finish before its deadline: ${failure.message}`, {
      source: "planner", detail: DEADLINE_DETAIL, cause: failure,
    });
  }
  return internal(failure);
}

async function toolchainInitialize(): Promise<Answer> {
  fixOptions();
  try {
    return await BRIDGE.initialize(PREPARE_END.getStore() ?? null);
  } catch (error) {
    if (error instanceof ToolchainFailure) throw toolchainError(error);
    throw error;
  }
}

async function toolchainRequest(method: string, params: Answer): Promise<Answer> {
  fixOptions();
  try {
    return await BRIDGE.request(method, params, PREPARE_END.getStore() ?? null);
  } catch (error) {
    if (error instanceof ToolchainFailure) throw toolchainError(error);
    throw error;
  }
}

// ---------------------------------------------------------------- the preparation pipeline

const SYNTAX = "org.eclipse.xtext.diagnostics.Diagnostic.Syntax";
const LINKING = "org.eclipse.xtext.diagnostics.Diagnostic.Linking";
const COVERAGE = "vecdsl.coverage.unsupported";
const READ_ONLY: readonly ResultKind[] = ["ROWS", "VALUE"];
const REFUSALS = ["VC001", "VC002", "VC003"];
const TOOLCHAIN_STEP_FAILED = -32000;

/** A provenance entry with the core's private `generationPending` flag (the explain answer's `generationPending`). */
interface Provenance extends ProvenanceEntry {
  readonly generationPending: boolean;
}

/** A StatementInfo with the core's own diagnostic and provenance objects. */
interface Info extends StatementInfo {
  readonly findings: Diagnostic[];
  readonly provenance: readonly Provenance[];
}

/** The core's plan of one statement (SPEC 9.3) before a driver sees it. */
interface Statement {
  readonly info: Info;
  readonly method: Node;
  readonly score: ScoreInfo | null;
  readonly columns: readonly ColumnInfo[];
  readonly env: readonly string[];
  /** The names that are integer fields in every collection of the statement that has them. */
  readonly integers: ReadonlySet<string>;
}

interface Plan extends StatementPlan {
  readonly collection: CollectionInfo | null;
}

/** @internal The state of a prepared program. */
export interface Prepared {
  readonly target: string;
  readonly text: string | null;
  readonly ir: Node;
  readonly irHash: string;
  readonly diagnostics: Diagnostic[];
  readonly statements: readonly Statement[];
  readonly parameters: readonly ParameterInfo[];
  module: cache.Module | null;
  readonly policy: ConcealedPolicy;
  readonly toolchain: string;
  readonly build: string;
  readonly vectorUses: readonly ir.VectorUse[];
  /** Statement index to the parameters an eq, neq, in or not_in compares. */
  readonly nullCompared: ReadonlyMap<number, readonly string[]>;
  /** Parameter of type records to its binary32 fields. */
  readonly binary32Fields: ReadonlyMap<string, readonly string[]>;
  /** Parameter of type records to its integer fields. */
  readonly integerFields: ReadonlyMap<string, readonly string[]>;
  plans: Plan[] | null;
}

/** Line and column positions of UTF-16 offsets in a program text (JavaScript string indices are UTF-16 offsets). */
class Positions {
  private readonly starts: number[] = [0];

  constructor(readonly text: string) {
    for (let i = 0; i < text.length; i++) if (text.charCodeAt(i) === 10) this.starts.push(i + 1);
  }

  at(offset: number): [number, number] {
    let low = 0;
    let high = this.starts.length - 1;
    while (low < high) {
      const middle = Math.floor((low + high + 1) / 2);
      if ((this.starts[middle] as number) <= offset) low = middle;
      else high = middle - 1;
    }
    return [low + 1, offset - (this.starts[low] as number) + 1];
  }

  range(line: number, column: number, length = 0): SourceRange {
    const offset = ir.offsetOf(this.text, line, column);
    const [endLine, endColumn] = this.at(offset + length);
    return { offset, length, line, column, endLine, endColumn };
  }

  span(span: Node): SourceRange {
    const offset = Number(span.offset);
    const length = Number(span.length);
    const [line, column] = this.at(offset);
    const [endLine, endColumn] = this.at(offset + length);
    return { offset, length, line, column, endLine, endColumn };
  }
}

function sourceOf(code: string): Source {
  if (code === SYNTAX) return "parser";
  if (code === LINKING) return "linker";
  if (code === COVERAGE) return "coverage";
  return "validator";
}

function vdbcCode(code: string): string {
  if (code === SYNTAX) return "VP000";
  if (code === LINKING) return "VV001";
  if (code === COVERAGE) return "VC001";
  return "VV000";
}

function policyOf(value: unknown): ConcealedPolicy {
  if (value === undefined || value === null) return "allow";
  if (value === "allow" || value === "warn" || value === "deny") return value;
  throw new TypeError(`${JSON.stringify(value)} is not a concealed policy (allow, warn, deny)`);
}

/** Every prepare of the process runs one after the other, the toolchain's requests and the events included (T-TC-3). */
let PREPARE_TAIL: Promise<void> = Promise.resolve();

async function prepareLocked<T>(work: () => Promise<T>): Promise<T> {
  let release!: () => void;
  const previous = PREPARE_TAIL;
  PREPARE_TAIL = new Promise<void>((resolve) => { release = resolve; });
  const end = PREPARE_END.getStore();
  if (end === undefined) {
    await previous;
  } else {
    const turn = await deadline.race(previous, end);
    if (turn.kind === "deadline") {
      void previous.then(() => release());
      throw makeError("VT000", "prepare did not finish before its deadline: another prepare held the toolchain", {
        source: "planner", detail: DEADLINE_DETAIL,
      });
    }
  }
  try {
    return await work();
  } finally {
    release();
  }
}

interface PipelineInput {
  readonly text?: string | null;
  readonly irDocument?: Node | null;
  readonly policy?: ConcealedPolicy;
  readonly nativeScore?: boolean;
  readonly driver?: Driver | null;
  readonly listeners?: readonly Listener[];
}

async function pipeline(target: string, input: PipelineInput): Promise<Prepared> {
  const index = indexOf(target);
  const driver = input.driver ?? null;
  const listeners = input.listeners ?? [];
  if (input.nativeScore && (driver === null || !driver.features().nativeScore)) {
    throw new CapabilityError(`the native score was requested, and no driver for ${target} declares the feature `
      + "nativeScore", { code: "VC007" });
  }
  const document = input.irDocument ?? null;
  if (document !== null) {
    const version = String(document["vecdsl-ir"]);
    if (!inRange(version)) {
      const diagnostic = new Diagnostic("error", "VV002", "VV002", "validator",
        `the IR document has vecdsl-ir ${version}, outside the core's range ${VECDSL_RANGE}`);
      throw new PrepareError(diagnostic.message, { code: "VV002", diagnostics: [diagnostic] });
    }
  }
  const text = input.text ?? null;
  return prepareLocked(async () => {
    const started = performance.now();
    emit(listeners, "prepare.start", target, text);
    let hit = "cache.none";
    try {
      const [prepared, found] = await prepareSteps(target, index, text, document, input.policy ?? "allow");
      hit = found;
      emit(listeners, "prepare.end", target, prepared.text, {
        codes: [...prepared.diagnostics.map((d) => d.code), hit], durationMs: performance.now() - started,
        size: prepared.diagnostics.length, cache: CACHE_OF_HIT[hit] ?? null,
      });
      return prepared;
    } catch (error) {
      if (error instanceof VdbcError) {
        emit(listeners, "error", target, text, errorFields(error));
        emit(listeners, "prepare.end", target, text, {
          codes: [...error.diagnostics.map((d) => d.code), hit], durationMs: performance.now() - started,
          size: error.diagnostics.length, cache: CACHE_OF_HIT[hit] ?? null,
        });
      }
      throw error;
    }
  });
}

const IR_REFERENCE = /IR reference '([^']*)' does not name exactly one (\w+) \((\d+) candidates\)/;

/** An IR document whose reference names no target (or several) is refused by the toolchain's IR reader with JSON-RPC
 * -32602 before validation. For text the same program is the linking error VV001; report it so, with the validator's
 * message, until the toolchain reports it as a diagnostic itself. */
function irLinking(error: InternalError): Diagnostic | null {
  const match = IR_REFERENCE.exec(error.message);
  if (match === null) return null;
  const [, name, type, count] = match;
  const message = count === "0" ? `Couldn't resolve reference to ${type as string} '${name as string}'.`
    : `The reference to ${type as string} '${name as string}' names ${count as string} targets.`;
  return new Diagnostic("error", "VV001", LINKING, "validator", message);
}

function asNode(value: unknown): Node {
  return ir.isObject(value) ? value : {};
}

async function prepareSteps(target: string, index: coverage.Index, textIn: string | null, document: Node | null,
  policy: ConcealedPolicy): Promise<[Prepared, string]> {
  const described = await toolchainInitialize();
  const toolchain = String(described.toolchain);
  const build = String(described.build ?? "");
  const params: Answer = { target };
  if (document !== null) params.ir = document;
  else params.text = textIn;
  let answer: Answer;
  try {
    answer = await toolchainRequest("prepare", params);
  } catch (error) {
    const linking = document !== null && error instanceof InternalError ? irLinking(error) : null;
    if (linking === null) throw error;
    throw new PrepareError(`the program has 1 error(s): ${linking.message}`, { code: "VV001", diagnostics: [linking], cause: error });
  }
  const text = document !== null ? String(answer.text ?? "") : (textIn as string);
  const positions = new Positions(text);
  const diagnostics: Diagnostic[] = [];
  for (const raw of Array.isArray(answer.diagnostics) ? answer.diagnostics : []) {
    const item = asNode(raw);
    const code = String(item.code);
    const severity = String(item.severity ?? "error") as Diagnostic["severity"];
    const line = Number(item.line || 1);
    const column = Number(item.column || 1);
    diagnostics.push(new Diagnostic(severity, vdbcCode(code), code, sourceOf(code), String(item.message), {
      range: positions.range(line, column),
    }));
  }
  if (answer.admitted === false) {
    diagnostics.push(new Diagnostic("error", "VC004", "VC004", "coverage",
      `the program's targets list excludes the target ${target}`));
  }
  const errors = diagnostics.filter((d) => d.severity === "error");
  if (errors.length > 0) {
    const first = errors[0] as Diagnostic;
    const code = errors.every((e) => e.code === first.code) ? first.code
      : errors.some((e) => e.code === "VC004") ? "VC004" : first.code;
    throw new PrepareError(`the program has ${errors.length} error(s): ${first.message}`, { code, diagnostics });
  }
  const irValue = answer.ir;
  const irHash = String(answer.irHash);
  if (!ir.isObject(irValue)) {
    throw new InternalError("the toolchain returned no IR for a program without errors", { code: "VI000" });
  }
  const program = asNode(irValue.program);
  const methods = (Array.isArray(program.methods) ? program.methods : []).map(asNode);
  const listed = (Array.isArray(answer.statements) ? answer.statements : []).map(asNode);
  if (listed.length !== methods.length) {
    throw new InternalError(`the toolchain explained ${listed.length} statements, the IR has ${methods.length}`,
      { code: "VI000" });
  }
  const labels = methods.map((m) => (typeof m.name === "string" ? m.name : null));

  const [module, hit, generationFailure] = await generatedModule(target, toolchain, build, irHash, params, labels);
  const refusals = module ? module.refusals : [];
  if (generationFailure !== null) {
    diagnostics.push(new Diagnostic("warning", "VI000", "vecdsl.toolchain.generation", "planner",
      `the toolchain could not generate the TypeScript module of the program for ${target}, so no statement can be `
      + `planned or executed: ${generationFailure}`));
  }

  const spans = asNode(irValue.spans);
  const secrets = ir.secretLiterals(program);
  const declared = ir.collections(program);
  const statements: Statement[] = [];
  methods.forEach((method, number) => {
    const explained = listed[number] as Node;
    const base = `/methods/${number}`;
    const span = spans[base];
    const statementRange = ir.isObject(span) ? positions.span(span) : null;
    const label = labels[number] ?? null;
    const provenance: Provenance[] = [];
    for (const rawConstruct of Array.isArray(explained.constructs) ? explained.constructs : []) {
      const construct = asNode(rawConstruct);
      const vendorRows = Array.isArray(construct.vendors) && construct.vendors.length > 0 ? construct.vendors : [{}];
      const cell = asNode(vendorRows[0]);
      const constructId = String(construct.construct);
      const row = index.byConstruct.get(String(cell.row || constructId));
      if (row === undefined) {
        throw new InternalError(`the coverage index of ${target} has no row ${constructId}`, { code: "VI000" });
      }
      const pointer = pointerOf(method, base, constructId);
      const entrySpan = spans[pointer];
      const coverageRow = toRow(index, row);
      provenance.push({
        construct: constructId, irPath: pointer, range: ir.isObject(entrySpan) ? positions.span(entrySpan) : statementRange,
        status: String(cell.status ?? row.status) as CoverageStatus, pending: row.pending as Pending, reason: row.reason,
        reference: row.reference, calls: coverageRow.calls, coverage: coverageRow,
        generationPending: Boolean(cell.generationPending),
      });
    }
    const findings: Diagnostic[] = [];
    for (const diagnostic of diagnostics) {
      // By offset, not by line: the text the toolchain prints from an IR document (prepareIr) holds the whole program
      // on one line, so every statement's line range would contain every diagnostic.
      if (diagnostic.range && statementRange && diagnostic.statementIndex === null
        && statementRange.offset <= diagnostic.range.offset
        && diagnostic.range.offset <= statementRange.offset + statementRange.length) {
        diagnostic.statementIndex = number;
        diagnostic.statementLabel = label;
        if (diagnostic.code === "VC001") attributeCoverage(diagnostic, provenance, target);
        findings.push(diagnostic);
      }
    }
    const added: Diagnostic[] = [];
    for (const entry of provenance) {
      if (entry.generationPending && !added.some((d) => d.code === "VC002" && d.construct === entry.construct)) {
        added.push(new Diagnostic("warning", "VC002", "VC002", "coverage",
          `${entry.construct} is supported by ${target}, and its generation is pending`, {
            statementIndex: number, statementLabel: label, construct: entry.construct, irPath: entry.irPath,
            range: entry.range, coverage: entry.coverage,
          }));
      }
    }
    for (const rawRefusal of refusals) {
      const refusal = asNode(rawRefusal);
      if (refusal.index === number) {
        added.push(new Diagnostic("warning", "VC003", String(refusal.feature), "planner", String(refusal.message), {
          statementIndex: number, statementLabel: label, construct: String(explained.statement), irPath: base,
          range: statementRange,
        }));
      }
    }
    if (policy !== "allow") {
      for (const entry of provenance) {
        if (entry.status === "concealed" && !added.some((d) => d.code === "VC006" && d.construct === entry.construct)) {
          const verb = policy === "deny" ? "refused" : "allowed with a warning";
          added.push(new Diagnostic("warning", "VC006", "VC006", "coverage",
            `${entry.construct} is concealed on ${target} and ${verb} by the policy ${policy}`, {
              statementIndex: number, statementLabel: label, construct: entry.construct, irPath: entry.irPath,
              range: entry.range, coverage: entry.coverage,
            }));
        }
      }
    }
    for (const [statementIndex, pointer, attribute, connection] of secrets) {
      if (statementIndex === number) {
        const spanOf = spans[pointer];
        added.push(new Diagnostic("warning", "VN002", "VN002", "planner",
          `a string literal in ${attribute} of connection ${connection}: credentials are never read from program `
          + "text; use env(...)", {
            statementIndex: number, statementLabel: label, construct: "Concept Connection", irPath: pointer,
            range: ir.isObject(spanOf) ? positions.span(spanOf) : statementRange,
          }));
      }
    }
    diagnostics.push(...added);
    findings.push(...added);
    const info = {
      index: number, label, construct: String(explained.statement), kind: ir.kind(method), parameters: ir.slots(method),
      findings, provenance,
    };
    statements.push({ info, method, score: scoreInfoOf(method), columns: columnsOf(declared, method), env: ir.slots(method, "env"),
      integers: integersOf(referencedCollections(method, declared).map((name) => declared.get(name) as Node)) });
  });
  const parameters: ParameterInfo[] = (Array.isArray(program.parameters) ? program.parameters : []).map((raw) => {
    const p = asNode(raw);
    const hasDefault = p.defaultValue !== undefined && p.defaultValue !== null;
    return { name: String(p.name), type: String(p.type) as ParamType, hasDefault, default: hasDefault ? ir.literal(p.defaultValue) : null };
  });
  const prepared: Prepared = {
    target, text, ir: irValue, irHash, diagnostics, statements, parameters, module, policy, toolchain, build,
    vectorUses: ir.queryVectorUses(program), nullCompared: ir.nullCompared(program),
    binary32Fields: ir.binary32Fields(program), integerFields: ir.writtenFields(program, integerFields), plans: null,
  };
  return [prepared, hit];
}

/** The JSON pointer of the object a construct id names inside a statement. */
function pointerOf(method: Node, base: string, construct: string): string {
  if (construct.startsWith("Method ")) return base;
  if (construct.includes(" ")) return ir.firstPointer(method, base, construct.slice(construct.indexOf(" ") + 1)) ?? base;
  const feature = construct.includes(".") ? construct.slice(construct.indexOf(".") + 1) : "";
  return feature !== "" && Object.prototype.hasOwnProperty.call(method, feature) ? `${base}/${feature}` : base;
}

function attributeCoverage(diagnostic: Diagnostic, provenance: readonly Provenance[], target: string): void {
  const prefix = `unsupported on ${target}: `;
  const reason = diagnostic.message.startsWith(prefix) ? diagnostic.message.slice(prefix.length) : diagnostic.message;
  const candidates = provenance.filter((e) => e.status === "unsupported");
  let chosen = candidates.find((e) => (e.reason ?? "") === reason);
  if (chosen === undefined) chosen = candidates.find((e) => reason.startsWith((e.reason ?? "").replace(/[. ]+$/, "")));
  if (chosen === undefined && candidates.length === 1) chosen = candidates[0];
  if (chosen !== undefined) {
    diagnostic.construct = chosen.construct;
    diagnostic.coverage = chosen.coverage;
    diagnostic.irPath = chosen.irPath;
  }
}

/** The generated module of the program for the target and TypeScript: from the cache, an ahead-of-time directory, or the
 * toolchain's generator (then stored in the cache). With `useCache` false the generator is asked even when the key is
 * cached or in the ahead-of-time directory (a cached module that failed the runtime identity check). */
async function generatedModule(target: string, toolchain: string, build: string, irHash: string, params: Answer,
  labels: (string | null)[], useCache = true): Promise<[cache.Module | null, string, string | null]> {
  const key = new cache.Key(irHash, target, HOST, toolchain, build);
  const cacheDir = OPTIONS.cacheDir ?? cache.defaultDir();
  const cached = useCache ? cache.lookup(cacheDir, key) : null;
  if (cached !== null) return [cached, "cache.hit", null];
  if (OPTIONS.aotDir && useCache) {
    const found = cache.lookupAot(OPTIONS.aotDir, key);
    if (found !== null) {
      const [folder, manifest] = found;
      return [{ folder, manifest, refusals: cache.scanRefusals(folder, manifest, target, labels), origin: "aot" }, "cache.aot", null];
    }
  }
  fixOptions();
  let answer: Answer;
  try {
    answer = await BRIDGE.request("prepare", { ...params, host: HOST, generate: true });
  } catch (error) {
    if (error instanceof ToolchainFailure) {
      if (error.rpcCode === TOOLCHAIN_STEP_FAILED) return [null, "cache.none", error.message];
      throw internal(error);
    }
    throw error;
  }
  const generated = answer.module;
  if (!ir.isObject(generated)) {
    throw new InternalError("the toolchain generated no module for an admitted program", { code: "VI000" });
  }
  const refusals = (Array.isArray(answer.refusals) ? answer.refusals : []) as cache.Refusal[];
  const files = (Array.isArray(generated.files) ? generated.files : []).map((f) => {
    const file = asNode(f);
    return { path: String(file.path), content: String(file.content) };
  });
  const manifest = asNode(generated.manifest);
  if (manifest.irHash !== irHash) {
    throw new InternalError("the generated module's manifest names another IR hash", { code: "VI000" });
  }
  try {
    return [cache.store(cacheDir, key, files, manifest, refusals), "cache.miss", null];
  } catch {
    return [cache.store(cache.fallbackDir(), key, files, manifest, refusals), "cache.miss", null];
  }
}

function scoreInfoOf(method: Node): ScoreInfo | null {
  const norm = method.$norm;
  if (!ir.isObject(norm) || !("score" in norm)) return null;
  const score = asNode(norm.score);
  const bounds = score.range;
  const form = score.form;
  return {
    form: form === "similarity" || form === "native" ? form : null,
    higherIsBetter: typeof score.higherIsBetter === "boolean" ? score.higherIsBetter : null,
    range: Array.isArray(bounds) && bounds.length === 2 ? [bounds[0] as number | null, bounds[1] as number | null] : null,
    metric: typeof norm.metric === "string" ? norm.metric : null,
  };
}

function columnsOf(declared: Map<string, Node>, method: Node): ColumnInfo[] {
  const output = method.output;
  if (!ir.isObject(output)) return [];
  const collectionName = method.collection;
  const collection = collectionName ? declared.get(String(collectionName)) : undefined;
  const types = new Map<string, string>();
  if (collection) {
    for (const field of Array.isArray(collection.fields) ? collection.fields : []) {
      if (ir.isObject(field) && typeof field.name === "string") types.set(field.name, String(field.type));
    }
  }
  if (output.allFields) return [...types].map(([name, type]) => ({ name, type }));
  return (Array.isArray(output.fields) ? output.fields : []).map((qualified) => {
    const text = String(qualified);
    const name = text.includes(".") ? text.slice(text.indexOf(".") + 1) : text;
    return { name, type: types.get(name) ?? "unknown" };
  });
}

// ---------------------------------------------------------------- binding (SPEC 6.4, "Binding")

function isNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isNumberList(value: unknown): boolean {
  if (value instanceof Float32Array || value instanceof Float64Array) return Array.from(value).every(Number.isFinite);
  return Array.isArray(value) && value.every(isNumber);
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const prototype = Object.getPrototypeOf(value) as unknown;
  return prototype === Object.prototype || prototype === null;
}

function isJson(value: unknown, depth = 0): boolean {
  if (depth > 200) return false;
  if (value === null || typeof value === "boolean" || typeof value === "string") return true;
  if (typeof value === "number") return Number.isFinite(value);
  if (typeof value === "bigint") return true;
  if (Array.isArray(value)) return value.every((v) => isJson(v, depth + 1));
  if (isPlainObject(value)) return Object.values(value).every((v) => isJson(v, depth + 1));
  return false;
}

export function typeOk(kind: ParamType, value: unknown): boolean {
  switch (kind) {
    case "vector": return isNumberList(value);
    case "sparse_vector": {
      if (!isPlainObject(value)) return false;
      const { indices, values } = value as { indices?: unknown; values?: unknown };
      return Array.isArray(indices) && Array.isArray(values) && indices.length === values.length
        && indices.every((i) => Number.isInteger(i)) && values.every(isNumber);
    }
    case "multi_vector": return Array.isArray(value) && value.every(isNumberList);
    case "text": return typeof value === "string";
    case "int": return typeof value === "bigint" || (typeof value === "number" && Number.isInteger(value));
    case "float": return isNumber(value);
    case "bool": return typeof value === "boolean";
    case "string_list": return Array.isArray(value) && value.every((v) => typeof v === "string");
    case "records": return Array.isArray(value) && value.every(isPlainObject);
    default: return isJson(value);
  }
}

function typeName(value: unknown): string {
  if (value === null) return "null";
  if (Array.isArray(value)) return "array";
  if (typeof value === "object") return (value as object).constructor?.name ?? "object";
  return typeof value;
}

/** The nearest binary32 value of a number; a finite number outside the binary32 range is VB002, as every
 * typed engine refuses it. Math.fround gives the value Python's struct and Java's cast to float give. */
function binary32(item: unknown, name: string): unknown {
  if (typeof item !== "number" && typeof item !== "bigint") return item;
  const number = Number(item);
  if (!Number.isFinite(number)) {
    if (typeof item === "bigint") {
      throw bindingError("VB002", `$${name} holds ${String(item)}, which is outside the range of float (binary32, at most 3.4028235e38 in magnitude)`, name);
    }
    return item;
  }
  const rounded = Math.fround(number);
  if (!Number.isFinite(rounded)) {
    throw bindingError("VB002", `$${name} holds ${String(item)}, which is outside the range of float (binary32, at most 3.4028235e38 in magnitude)`, name);
  }
  return rounded === number && typeof item === "number" ? item : rounded;
}

/** A bound value as the program receives it: a `float` parameter is rounded to the nearest
 * binary32 value; a `records` parameter has the values of the `float` fields (and the items of `array` fields of element
 * type `float`) of the collections it is written into rounded the same way. */
export function binary32Value(parameter: ParameterInfo, value: ParameterValue, fields: readonly string[], name: string): ParameterValue {
  if (parameter.type === "float") return binary32(value, name) as ParameterValue;
  if (parameter.type !== "records" || fields.length === 0 || !Array.isArray(value)) return value;
  return (value as readonly Readonly<Record<string, unknown>>[]).map((record) => {
    const copied: Record<string, unknown> = { ...record };
    for (const field of fields) {
      const item = copied[field];
      if (Array.isArray(item)) copied[field] = item.map((element) => binary32(element, name));
      else if (item !== null && item !== undefined) copied[field] = binary32(item, name);
    }
    return copied;
  }) as ParameterValue;
}

function bindingError(code: string, message: string, parameter: string, statement: StatementInfo | null = null): BindingError {
  const diagnostic = new Diagnostic("error", code, code, "binder", message, {
    statementIndex: statement ? statement.index : null, statementLabel: statement ? statement.label : null,
  });
  return new BindingError(message, { code, diagnostics: [diagnostic], parameter });
}

// ---------------------------------------------------------------- prepared programs and statements

function refuses(diagnostic: Diagnostic, policy: ConcealedPolicy): boolean {
  return REFUSALS.includes(diagnostic.code) || (diagnostic.code === "VC006" && policy === "deny");
}

/** The finding of a program whose generated module could not be produced or loaded, if any. */
function unplanned(prepared: Prepared): Diagnostic | null {
  return prepared.diagnostics.find((d) => d.code === "VI000") ?? null;
}

function selectStatement(statements: readonly Statement[], selector: StatementSelector): Statement {
  if (typeof selector === "number") {
    if (Number.isInteger(selector) && selector >= 0 && selector < statements.length) return statements[selector] as Statement;
    throw new RangeError(`the program has no statement ${selector} (it has ${statements.length})`);
  }
  const found = statements.find((s) => s.info.label === selector);
  if (found === undefined) throw new RangeError(`the program has no statement labeled ${JSON.stringify(selector)}`);
  return found;
}

function deepCopy<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

/** A prepared program that can be inspected but not executed (detached preparation, SPEC 6.1, item 7). */
export class PreparedProgram implements PreparedProgramShape {
  protected closedValue = false;

  /** @internal */
  constructor(protected readonly prepared: Prepared) {}

  protected state(): Prepared {
    if (this.closedValue) throw new StateError("the prepared statement is closed", { code: "VS000" });
    return this.prepared;
  }

  get target(): string {
    return this.prepared.target;
  }

  get text(): string | null {
    return this.prepared.text;
  }

  diagnostics(): readonly Diagnostic[] {
    return [...this.state().diagnostics];
  }

  /** The IR document (vecdsl-ir 1.1 from a specification 1.1 toolchain). */
  ir(): JsonValue {
    return deepCopy(this.state().ir);
  }

  /** @internal The IR hash of the program: SHA-256 of the canonical JSON of the IR's program member (from the toolchain). */
  _irHash(): string {
    return this.state().irHash;
  }

  /** @internal The prepared state (the TCK adapter and the tools read the module). */
  _state(): Prepared {
    return this.state();
  }

  parameters(): readonly ParameterInfo[] {
    return [...this.state().parameters];
  }

  statements(): readonly StatementInfo[] {
    return this.state().statements.map((s) => s.info);
  }

  protected select(selector: StatementSelector): Statement {
    return selectStatement(this.state().statements, selector);
  }

  statement(selector: StatementSelector): StatementInfo {
    return this.select(selector).info;
  }

  columns(selector: StatementSelector): readonly ColumnInfo[] {
    return [...this.select(selector).columns];
  }

  /** @internal The score metadata of a statement (SPEC 6.6, item 2), null for a statement without a score. */
  _scoreInfo(selector: StatementSelector): ScoreInfo | null {
    return this.select(selector).score;
  }

  report(): ProgramReport {
    const prepared = this.state();
    const reports: StatementReport[] = prepared.statements.map((statement) => {
      const info = statement.info;
      const split: Record<string, CoverageRow[]> = { native: [], concealed: [], unsupported: [], pending: [], "not-applicable": [] };
      for (const entry of info.provenance) (split[entry.generationPending ? "pending" : entry.status] as CoverageRow[]).push(entry.coverage);
      const runnable = !info.findings.some((d) => refuses(d, prepared.policy) || d.severity === "error");
      return {
        index: info.index, label: info.label, construct: info.construct, runnable, native: split.native as CoverageRow[],
        concealed: split.concealed as CoverageRow[], unsupported: split.unsupported as CoverageRow[],
        pending: split.pending as CoverageRow[], notApplicable: split["not-applicable"] as CoverageRow[],
        diagnostics: [...info.findings],
      };
    });
    const runnable = reports.every((r) => r.runnable) && unplanned(prepared) === null
      && !prepared.diagnostics.some((d) => d.severity === "error");
    return { target: prepared.target, runnable, diagnostics: [...prepared.diagnostics], statements: reports };
  }

  toString(): string {
    return `<${this.constructor.name} target=${this.prepared.target} statements=${this.prepared.statements.length}>`;
  }
}

const SKIPPED_REASON = "connection statements are not executed under VDBC";

/** A prepared program of a connection: bound and executed any number of times. */
export class PreparedStatement extends PreparedProgram implements PreparedStatementShape {
  private readonly bound = new Map<string, ParameterValue>();
  private timeoutMs: number | null = null;
  private maxRows: number | null = null;
  private controller: AbortController = new AbortController();

  /** @internal */
  constructor(prepared: Prepared, private readonly connection: Connection, private readonly nativeScore: boolean) {
    super(prepared);
  }

  private checkOpen(): Prepared {
    this.connection.checkOpen();
    return this.state();
  }

  /** Bind a value to $name. Throws BindingError (VB001 unknown name, VB002 type, VB005 dimension). */
  bind(name: string, value: ParameterValue): this {
    const prepared = this.checkOpen();
    const parameter = prepared.parameters.find((p) => p.name === name);
    if (parameter === undefined) {
      const declared = prepared.parameters.map((p) => p.name).join(", ") || "none";
      throw bindingError("VB001", `the program declares no parameter $${name} (declared: ${declared})`, name);
    }
    if (!typeOk(parameter.type, value)) {
      throw bindingError("VB002", `$${name} is declared ${parameter.type}; a ${typeName(value)} value cannot be bound to it`, name);
    }
    if (parameter.type === "vector") {
      const length = (value as ArrayLike<number>).length;
      for (const [statementIndex, used, field, dimension] of prepared.vectorUses) {
        if (used === name && length !== dimension) {
          const statement = (prepared.statements[statementIndex] as Statement).info;
          throw bindingError("VB005", `$${name} has ${length} elements; statement ${statement.label ?? statementIndex} uses it `
            + `as the query vector of ${field}, which has dimension ${dimension}`, name, statement);
        }
      }
    }
    const whole = wholeValue(parameter.type, value, prepared.integerFields.get(name) ?? [], this.connection.wideIntegers(), (why) => {
      throw bindingError("VB002", `$${name} holds ${why}`, name);
    }) as ParameterValue;
    this.bound.set(name, binary32Value(parameter, whole, prepared.binary32Fields.get(name) ?? [], name));
    return this;
  }

  bindAll(parameters: Readonly<Record<string, ParameterValue>>): this {
    for (const [name, value] of Object.entries(parameters)) this.bind(name, value);
    return this;
  }

  clearBindings(): void {
    this.checkOpen();
    this.bound.clear();
  }

  /** @internal The values a statement would receive: the bound value, else the declared default. */
  _effectiveBindings(selector: StatementSelector): Record<string, ParameterValue> {
    const prepared = this.checkOpen();
    const statement = this.select(selector);
    const values: Record<string, ParameterValue> = {};
    for (const name of statement.info.parameters) {
      if (this.bound.has(name)) values[name] = this.bound.get(name) as ParameterValue;
      else {
        const parameter = prepared.parameters.find((p) => p.name === name);
        if (parameter && parameter.hasDefault) {
          values[name] = binary32Value(parameter, parameter.default, prepared.binary32Fields.get(name) ?? [], name);
        }
      }
    }
    return values;
  }

  setTimeout(milliseconds: number | null): void {
    this.checkOpen();
    this.timeoutMs = milliseconds;
  }

  /** Caps the rows of a scroll statement (SPEC 6.6, item 4). */
  setMaxRows(rows: number | null): void {
    this.checkOpen();
    this.maxRows = rows;
  }

  /** May be called from another task; rejects with CapabilityError (VC007) when the driver cannot cancel. Cancels the
   * statement running now, if any, and the statements of the same execution that have not started; the cancelled
   * statement rejects with VT002 (SPEC 6.4, Execution, item 6). */
  async cancel(): Promise<void> {
    const driver = this.connection.driverOf();
    if (driver === null || !driver.features().cancel) {
      throw new CapabilityError("the connection's driver cannot cancel a statement", { code: "VC007" });
    }
    this.controller.abort(new Error("cancel() was called"));
  }

  execute(options?: ExecuteOptions): Promise<ExecutionResult>;
  execute(statement: StatementSelector, parameters?: Readonly<Record<string, ParameterValue>>, options?: ExecuteOptions): Promise<StatementResult>;
  async execute(first?: StatementSelector | ExecuteOptions, parameters?: Readonly<Record<string, ParameterValue>>,
    options?: ExecuteOptions): Promise<ExecutionResult | StatementResult> {
    const single = typeof first === "string" || typeof first === "number";
    const selector = single ? first : null;
    const chosenOptions = (single ? options : first as ExecuteOptions | undefined) ?? {};
    const prepared = this.checkOpen();
    const listeners = this.connection.listeners;
    if (parameters) this.bindAll(parameters);
    const chosen = selector !== null ? [this.select(selector)] : [...prepared.statements];
    emit(listeners, "execute.start", prepared.target, prepared.text, { size: chosen.length });
    let driver: Driver;
    let onError: OnError;
    try {
      onError = chosenOptions.onError ?? "stop";
      if (onError !== "stop" && onError !== "continue") throw new TypeError(`${String(onError)} is not an onError value (stop, continue)`);
      this.preflight(prepared, chosen, onError);
      const missing = unplanned(prepared);
      if (missing !== null) throw new InternalError(missing.message, { code: "VI000", diagnostics: [missing] });
      const found = this.connection.driverOf();
      if (found === null) {
        throw new CapabilityError(`no executing driver for the target ${prepared.target}: this is level VDBC Core; `
          + `register @vecdsl/driver-${prepared.target} to execute`, { code: "VC005" });
      }
      if (prepared.plans === null) throw new InternalError("the program has no statement plans (SPEC 9.3)", { code: "VI000" });
      driver = found;
    } catch (error) {
      if (error instanceof VdbcError) emit(listeners, "error", prepared.target, null, errorFields(error));
      throw error;
    }
    this.controller = new AbortController();
    const entries: ExecutionEntry[] = [];
    const completed: StatementResult[] = [];
    for (const statement of chosen) {
      const info = statement.info;
      let result: StatementResult;
      try {
        result = await this.runOne(prepared, driver, statement);
      } catch (error) {
        if (!(error instanceof VdbcError)) throw error;
        emit(listeners, "error", prepared.target, null, errorFields(error));
        if (selector !== null) throw error;
        if (onError === "continue") {
          entries.push({ index: info.index, label: info.label, result: null, error, failed: true });
          continue;
        }
        throw new ExecutionError(`statement ${info.label ?? info.index} failed: ${error.message}`, {
          code: error.code, diagnostics: error.diagnostics, transient: error.transient, cause: error,
          failedIndex: info.index, failedLabel: info.label, completed,
        });
      }
      completed.push(result);
      entries.push({ index: info.index, label: info.label, result, error: null, failed: false });
      if (selector !== null) return result;
    }
    return new ExecutionResult(entries);
  }

  /** One statement through the driver (SPEC 9.1): the plan, the bound values, the context; the raw result normalized to
   * the statement's kind (SPEC 6.5, 6.6). */
  private async runOne(prepared: Prepared, driver: Driver, statement: Statement): Promise<StatementResult> {
    const info = statement.info;
    const listeners = this.connection.listeners;
    const started = performance.now();
    if (info.kind === "SKIPPED") {
      const result: StatementResult = { ...base(info, 0), kind: "SKIPPED", reason: SKIPPED_REASON };
      emit(listeners, "statement.end", prepared.target, null, {
        durationMs: 0, codes: ["status.skipped"], outcome: "skipped", ...statementFields(info),
      });
      return result;
    }
    const plan = (prepared.plans as Plan[])[info.index] as Plan;
    const bindings = this._effectiveBindings(info.index);
    const native = this.nativeScore && driver.features().nativeScore;
    const signal = this.controller.signal;
    const context: ExecutionContext = { timeoutMs: this.timeoutMs, nativeScore: native, signal, env: this.connection.env };
    let result: StatementResult;
    let elapsed: number;
    try {
      if (signal.aborted) {
        throw makeError("VT002", "the execution was cancelled before the statement started", {
          source: "driver", detail: "vecdsl.cancelled", statement: ref(info),
        });
      }
      const raw = await this.connection.callDriver(driver, plan, bindings, context, info);
      elapsed = performance.now() - started;
      result = normalize(plan, statement, raw, elapsed, this.maxRows, native);
    } catch (error) {
      if (error instanceof VdbcError) {
        emit(listeners, "statement.end", prepared.target, null, {
          durationMs: performance.now() - started, outcome: error.code.startsWith("VC") ? "refused" : "failed",
          ...statementFields(info), ...errorFields(error), codes: ["status.failed", error.code],
        });
      }
      throw error;
    }
    emit(listeners, "statement.end", prepared.target, null, {
      size: sizeOf(result), durationMs: elapsed, codes: ["status.ok"], outcome: "ok", ...statementFields(info),
    });
    return result;
  }

  private preflight(prepared: Prepared, chosen: readonly Statement[], onError: OnError): void {
    const resolve = this.connection.env;
    for (const statement of chosen) {
      const info = statement.info;
      if (info.kind === "SKIPPED") continue;
      for (const name of info.parameters) {
        const parameter = prepared.parameters.find((p) => p.name === name);
        if (!this.bound.has(name) && !(parameter && parameter.hasDefault)) {
          throw bindingError("VB003", `$${name} has no value and no default; statement ${info.label ?? info.index} reads it`, name, info);
        }
      }
      for (const name of prepared.nullCompared.get(info.index) ?? []) {
        // A null bound to a parameter of eq, neq, in or not_in is the comparison with null that check
        // refuses (wf.cmp.nullLiteral): the same code and message, before any vendor call
        const value: unknown = this.bound.has(name) ? this.bound.get(name)
          : prepared.parameters.find((p) => p.name === name)?.default ?? null;
        if (value === null || value === undefined || (Array.isArray(value) && value.some((item) => item === null || item === undefined))) {
          throw makeError("VV000", NULL_COMPARISON, { source: "validator", detail: NULL_COMPARISON_CODE, statement: info });
        }
      }
      for (const variable of statement.env) {
        const value = resolve(variable);
        if (value === undefined || value === null) {
          throw bindingError("VB004", `the environment variable ${variable} is not set; statement ${info.label ?? info.index} `
            + "reads it", variable, info);
        }
      }
      for (const finding of info.findings) {
        if (refuses(finding, prepared.policy)) {
          throw new CapabilityError(`statement ${info.label ?? info.index} is refused: ${finding.message}`, {
            code: finding.code, diagnostics: [finding],
          });
        }
      }
      if (onError === "continue" && !READ_ONLY.includes(info.kind)) {
        const diagnostic = new Diagnostic("error", "VC007", "VC007", "planner",
          `onError continue needs a read-only program; statement ${info.label ?? info.index} has kind ${info.kind}`,
          { statementIndex: info.index, statementLabel: info.label });
        throw new CapabilityError(diagnostic.message, { code: "VC007", diagnostics: [diagnostic] });
      }
    }
  }

  async close(): Promise<void> {
    this.closedValue = true;
    this.bound.clear();
  }
}

function ref(info: StatementInfo): StatementRef {
  return { index: info.index, label: info.label, construct: info.construct };
}

function base(info: StatementInfo, elapsedMs: number): {
  index: number; label: string | null; construct: string; provenance: readonly ProvenanceEntry[]; elapsedMs: number;
} {
  return { index: info.index, label: info.label, construct: info.construct, provenance: info.provenance, elapsedMs };
}

// ---------------------------------------------------------------- results (SPEC 6.5, 6.6)

const NO_SCORE: ScoreInfo = { form: null, higherIsBetter: null, range: null, metric: null };

/** The rows of one ROWS result, materialized when the statement returned (SPEC 6.6, D7). */
export class ResultSet implements ResultSetShape {
  /** A hint, as in JDBC. */
  fetchSize = 100;
  private position = 0;
  private closed = false;

  /** @internal */
  constructor(private readonly hits: readonly Hit[], private readonly score: ScoreInfo = NO_SCORE,
    private readonly columnList: readonly ColumnInfo[] = [], private readonly groupList: readonly Group[] | null = null,
    private readonly totalValue: number | null = null,
    private readonly aggregationValues: Readonly<Record<string, JsonValue>> | null = null) {}

  private open(): void {
    if (this.closed) throw new StateError("the result set is closed", { code: "VS000" });
  }

  scoreInfo(): ScoreInfo {
    return this.score;
  }

  columns(): readonly ColumnInfo[] {
    return [...this.columnList];
  }

  rowCount(): number {
    return this.hits.length;
  }

  /** @internal Every row, whatever has been read. */
  _all(): readonly Hit[] {
    return this.hits;
  }

  async next(): Promise<Hit | null> {
    this.open();
    if (this.position >= this.hits.length) return null;
    return this.hits[this.position++] as Hit;
  }

  async fetchMany(size?: number): Promise<Hit[]> {
    this.open();
    const rows = this.hits.slice(this.position, this.position + (size ?? this.fetchSize));
    this.position += rows.length;
    return rows;
  }

  async fetchAll(): Promise<Hit[]> {
    this.open();
    const rows = this.hits.slice(this.position);
    this.position = this.hits.length;
    return rows;
  }

  groups(): readonly Group[] | null {
    return this.groupList ? [...this.groupList] : null;
  }

  total(): number | null {
    return this.totalValue;
  }

  aggregations(): Readonly<Record<string, JsonValue>> | null {
    return this.aggregationValues;
  }

  async close(): Promise<void> {
    this.closed = true;
  }

  async *[Symbol.asyncIterator](): AsyncIterator<Hit> {
    for (;;) {
      const hit = await this.next();
      if (hit === null) return;
      yield hit;
    }
  }
}

export class ExecutionResult implements ExecutionResultShape {
  private position = 0;

  /** @internal */
  constructor(private readonly entryList: readonly ExecutionEntry[]) {}

  async nextResult(): Promise<StatementResult | null> {
    if (this.position >= this.entryList.length) return null;
    const entry = this.entryList[this.position++] as ExecutionEntry;
    if (entry.error !== null) throw entry.error;
    return entry.result;
  }

  async results(): Promise<StatementResult[]> {
    return this.entryList.flatMap((e) => (e.result !== null ? [e.result] : []));
  }

  async entries(): Promise<ExecutionEntry[]> {
    return [...this.entryList];
  }

  async get(selector: StatementSelector): Promise<StatementResult> {
    for (const entry of this.entryList) {
      if ((entry.index === selector || entry.label === selector) && entry.result !== null) return entry.result;
    }
    throw new RangeError(`no result for the statement ${JSON.stringify(selector)}`);
  }

  async *[Symbol.asyncIterator](): AsyncIterator<StatementResult> {
    for (const result of await this.results()) yield result;
  }
}

function field(item: unknown, name: string): unknown {
  return ir.isObject(item) || (typeof item === "object" && item !== null) ? (item as Record<string, unknown>)[name] : undefined;
}

function toHit(item: unknown, keyField: string, native: boolean): Hit {
  if (typeof item !== "object" || item === null || !("key" in item)) {
    throw new InternalError(`the driver returned a hit that is not a candidate hit: ${JSON.stringify(item)}`, { code: "VI000" });
  }
  const score = field(item, "score");
  const nativeScore = native ? field(item, "nativeScore") : undefined;
  return {
    key: field(item, "key") as string | number, keyField, score: score === null || score === undefined ? null : Number(score),
    nativeScore: nativeScore === null || nativeScore === undefined ? null : Number(nativeScore),
    fields: { ...((field(item, "fields") ?? {}) as Record<string, JsonValue>) },
    vectors: (field(item, "vectors") ?? null) as Record<string, readonly number[]> | null,
    highlight: (field(item, "highlight") ?? null) as JsonValue, explanation: (field(item, "explanation") ?? null) as JsonValue,
  };
}

/** The names that are integer fields in every collection that has them. */
function integersOf(collections: readonly Node[]): Set<string> {
  const integers = new Set(collections.flatMap(integerFields));
  for (const collection of collections) {
    const own = integerFields(collection);
    for (const item of Array.isArray(collection.fields) ? collection.fields : []) {
      if (ir.isObject(item) && !own.includes(String(item.name))) integers.delete(String(item.name));
    }
  }
  return integers;
}

function rowsOf(rawIn: unknown, plan: Plan, statement: Statement, method: Node, maxRows: number | null, native: boolean): ResultSet {
  const keyField = plan.collection ? plan.collection.keyField : "id";
  let raw = rawIn;
  let groups: Group[] | null = null;
  let total: number | null = null;
  let aggregations: Record<string, JsonValue> | null = null;
  if (ir.isObject(raw)) {
    const object = raw as Record<string, unknown>;
    total = object.total === undefined || object.total === null ? null : Number(object.total);
    aggregations = (object.aggregations ?? null) as Record<string, JsonValue> | null;
    raw = object.groups !== undefined && object.groups !== null ? object.groups : (object.hits ?? []);
  }
  if (!Array.isArray(raw)) {
    throw new InternalError(`statement ${plan.label ?? plan.index} of kind ROWS returned ${typeName(raw)}, not a list of hits`,
      { code: "VI000" });
  }
  let hits: Hit[] = [];
  if (raw.length > 0 && raw.every((g) => ir.isObject(g) && "group" in g && "hits" in g)) {
    groups = [];
    for (const group of raw as { group: JsonValue; hits: unknown[] }[]) {
      const members = group.hits.map((h) => toHit(h, keyField, native));
      groups.push({ value: group.group, hits: members });
      hits.push(...members);
    }
  } else {
    hits = raw.map((h) => toHit(h, keyField, native));
  }
  if (maxRows !== null && plan.construct === "Method Scroll") hits = hits.slice(0, maxRows);
  checkRead(method, keyField, statement.integers, { hits, groups, aggregations }, (message) => {
    throw makeError("VE000", message, { source: "driver" });
  });
  return new ResultSet(hits, statement.score ?? NO_SCORE, statement.columns, groups, total, aggregations);
}

function childMethods(method: Node): Node[] {
  const steps = method.$type === "BatchQuery" ? method.queries : method.methods;
  return (Array.isArray(steps) ? steps : []).map(asNode);
}

type Payload =
  | { kind: "ROWS"; rows: ResultSet } | { kind: "COUNT"; count: number; counts: Record<string, number>; generatedKeys: (string | number)[] }
  | { kind: "VALUE"; value: JsonValue } | { kind: "DONE"; applied: boolean | null; details: Record<string, JsonValue> };

function payloadOf(kind: ResultKind, raw: unknown, plan: Plan, statement: Statement, method: Node, maxRows: number | null, native: boolean): Payload {
  if (kind === "ROWS") return { kind, rows: rowsOf(raw, plan, statement, method, maxRows, native) };
  if (kind === "COUNT") {
    let counts: Record<string, number>;
    let generatedKeys: (string | number)[] = [];
    if (ir.isObject(raw)) {
      counts = {};
      for (const [key, value] of Object.entries(raw)) if (typeof value === "number") counts[key] = Math.trunc(value);
      if (Array.isArray(raw.generated_keys)) generatedKeys = raw.generated_keys as (string | number)[];
    } else if (typeof raw === "number" && Number.isInteger(raw)) {
      counts = { count: raw };
    } else {
      throw new InternalError(`statement ${plan.label ?? plan.index} of kind COUNT returned ${JSON.stringify(raw)}`, { code: "VI000" });
    }
    const first = Object.values(counts)[0];
    return { kind, count: first === undefined ? 0 : first, counts, generatedKeys };
  }
  if (kind === "VALUE") return { kind, value: (raw === undefined ? null : raw) as JsonValue };
  if (kind === "DONE") {
    if (raw === undefined || raw === null) return { kind, applied: null, details: {} };
    if (ir.isObject(raw)) return { kind, applied: typeof raw.applied === "boolean" ? raw.applied : null, details: { ...raw } };
    if (typeof raw === "boolean") return { kind, applied: raw, details: {} };
    return { kind, applied: null, details: { value: raw as JsonValue } };
  }
  throw new InternalError(`no payload for kind ${kind}`, { code: "VI000" });
}

function normalize(plan: Plan, statement: Statement, raw: unknown, elapsedMs: number, maxRows: number | null,
  native: boolean): StatementResult {
  const info = statement.info;
  if (info.kind === "BATCH") {
    const steps = childMethods(statement.method);
    const values = Array.isArray(raw) ? raw : [];
    const items: StatementResult[] = values.map((value: unknown, position: number) => {
      const step = steps[position];
      const kind = step === undefined ? "VALUE" : ir.kind(step);
      const child = { index: info.index, label: info.label, construct: `Method ${String(statement.method.$type)}`, provenance: [], elapsedMs: 0 };
      try {
        return { ...child, ...payloadOf(kind, value, plan, statement, step ?? statement.method, maxRows, native) } as StatementResult;
      } catch (error) {
        if (!(error instanceof InternalError)) throw error;
        return { ...child, kind: "VALUE", value: value as JsonValue };
      }
    });
    return { ...base(info, elapsedMs), kind: "BATCH", items };
  }
  return { ...base(info, elapsedMs), ...payloadOf(info.kind, raw, plan, statement, statement.method, maxRows, native) } as StatementResult;
}

function sizeOf(result: StatementResult): number | null {
  if (result.kind === "ROWS") return result.rows.rowCount();
  if (result.kind === "COUNT") return result.count;
  if (result.kind === "BATCH") return result.items.length;
  return null;
}

// ---------------------------------------------------------------- plans (SPEC 9.3)

function collectionInfo(collection: Node): CollectionInfo {
  const name = String(collection.name);
  const primary = collection.primaryKey;
  const keyField = typeof primary === "string" && primary ? (primary.includes(".") ? primary.slice(primary.indexOf(".") + 1) : primary) : "id";
  let keyType = collection.idType ? String(collection.idType) : "";
  const vectorFields: Record<string, Record<string, JsonValue>> = {};
  for (const fieldNode of Array.isArray(collection.fields) ? collection.fields : []) {
    if (!ir.isObject(fieldNode)) continue;
    if (fieldNode.name === keyField && !keyType) keyType = String(fieldNode.type);
    if (fieldNode.$type === "VectorField") {
      vectorFields[String(fieldNode.name)] = {
        dimension: fieldNode.dimension ?? null, metric: fieldNode.metric ?? null, type: fieldNode.type ?? null,
      };
    }
  }
  return { name, keyField, keyType: keyType || "unknown", vectorFields };
}

/** The names of the declared collections a statement refers to (its own, lookups, steps), in document order. */
function referencedCollections(method: Node, declared: Map<string, Node>): string[] {
  const found: string[] = [];
  for (const [, node] of ir.walk(method)) {
    let names: string[] = [];
    if (node.$type === "VectorCollection" && typeof node.name === "string") names = [node.name];
    else {
      for (const key of ["collection", "lookupCollection", "targetCollection", "into", "from"]) {
        const value = node[key];
        if (typeof value === "string") names.push(value.split(".")[0] as string);
      }
    }
    for (const name of names) if (declared.has(name) && !found.includes(name)) found.push(name);
  }
  return found;
}

/** Drop the prepared program's cached module and ask the toolchain's generator for it again. */
async function regenerate(prepared: Prepared): Promise<cache.Module> {
  if (prepared.module) cache.drop(prepared.module);
  const program = asNode(prepared.ir.program);
  const labels = (Array.isArray(program.methods) ? program.methods : []).map((m) => {
    const node = asNode(m);
    return typeof node.name === "string" ? node.name : null;
  });
  let module: cache.Module | null;
  let failure: string | null;
  try {
    [module, , failure] = await generatedModule(prepared.target, prepared.toolchain, prepared.build, prepared.irHash,
      { target: prepared.target, ir: prepared.ir }, labels, false);
  } catch (error) {
    throw new loader.LoadFailure(`the toolchain could not generate the module again: ${String(error)}`, "vecdsl.toolchain.generation");
  }
  if (module === null) throw new loader.LoadFailure(`the toolchain could not generate the module again: ${failure}`, "vecdsl.toolchain.generation");
  prepared.module = module;
  return module;
}

/** Load the generated module (SPEC 3.1, item 2) and plan every statement (SPEC 6.4, step 6; 9.3). A module that cannot
 * be loaded is a VI000 warning finding, as a generation failure is (D20): the program stays prepared and execution
 * refuses it after the pre-flight check. */
async function attachPlans(prepared: Prepared, driver: Driver): Promise<void> {
  if (prepared.module === null || prepared.plans !== null || unplanned(prepared) !== null) return;
  const key = new cache.Key(prepared.irHash, prepared.target, HOST, prepared.toolchain, prepared.build);
  const support = driver.runtimeSupport();
  let loaded: loader.Loaded;
  try {
    try {
      loaded = loader.load(prepared.module, key, support);
    } catch (error) {
      if (!(error instanceof loader.LoadFailure) || error.detail !== "vecdsl.core.runtime" || prepared.module.origin !== "cache") throw error;
      // A module from the cache whose runtime library differs from the installed one: drop it and generate it once
      // more; a second difference is the VI000 finding below (SPEC 3.1, item 3).
      loaded = loader.load(await regenerate(prepared), key, support);
    }
    if (loaded.calls.length !== prepared.statements.length) {
      throw new loader.LoadFailure(`the generated run function calls ${loaded.calls.length} methods, the program has `
        + `${prepared.statements.length} statements`);
    }
  } catch (error) {
    if (!(error instanceof loader.LoadFailure)) throw error;
    prepared.diagnostics.push(new Diagnostic("warning", "VI000", error.detail, "planner",
      `the generated TypeScript module of the program for ${prepared.target} cannot be loaded, so no statement can be `
      + `executed: ${error.message}`));
    return;
  }
  const declared = ir.collections(asNode(prepared.ir.program));
  prepared.plans = prepared.statements.map((statement, position) => {
    const names = referencedCollections(statement.method, declared);
    const collections: Record<string, CollectionInfo> = {};
    for (const name of names) collections[name] = collectionInfo(declared.get(name) as Node);
    const own = statement.method.collection;
    const collection = typeof own === "string" && collections[own] ? collections[own] as CollectionInfo
      : (Object.values(collections)[0] ?? null);
    const info = statement.info;
    return {
      index: info.index, label: info.label, construct: info.construct, kind: info.kind, ir: statement.method, collections,
      parameters: info.parameters, provenance: info.provenance,
      compiled: loader.compiled(loaded, loaded.calls[position] as loader.Call) as StatementPlan["compiled"], collection,
    };
  });
}

// ---------------------------------------------------------------- driver, connection, registry

/** The SPI as the core uses it: vdbc.d.ts's VendorDriver plus the runtime support that loads generated code. */
export interface CoreVendorDriver extends VendorDriver {
  /** The runtime libraries the driver ships and the resolver of the vendor SDK (SPEC 9.1, D22). */
  runtime?(): loader.RuntimeSupport;
}

/** The application-facing view of a vendor driver (SPEC 6.2). */
export class Driver implements DriverShape {
  /** @internal */
  constructor(readonly impl: CoreVendorDriver) {}

  private descriptor(): Descriptor {
    return this.impl.descriptor();
  }

  vendor(): string {
    return String(this.descriptor().vendor);
  }

  version(): string {
    return String(this.descriptor().driverVersion);
  }

  vdbcVersion(): string {
    return String(this.descriptor().vdbcVersion);
  }

  vecdslRange(): string {
    return String(this.descriptor().vecdslRange);
  }

  sdk(): SdkInfo {
    return this.descriptor().sdk;
  }

  conformance(): Conformance {
    return this.descriptor().conformance;
  }

  features(): DriverFeatures {
    return this.impl.features();
  }

  accepts(url: string): boolean {
    return Boolean(this.impl.accepts(url));
  }

  /** @internal */
  runtimeSupport(): loader.RuntimeSupport | null {
    return typeof this.impl.runtime === "function" ? this.impl.runtime() : null;
  }

  /** @internal */
  async serverVersionOf(session: Session): Promise<string | null> {
    // bounded by the default validity deadline: a server that does not answer is a server of unknown version (D33)
    let work: Promise<string | null>;
    try {
      work = Promise.resolve(this.impl.serverVersion(session));
    } catch {
      return null;
    }
    const outcome = await deadline.race(work, deadline.endAfter(deadline.DEFAULTS["deadline.validMs"]));
    if (outcome.kind !== "done") return null;
    const version = outcome.value;
    return version === null || version === undefined ? null : String(version);
  }

  /** @internal Refuse a driver that implements another VDBC version, a vecDSL range that excludes the core's, or needs a
   * newer Node (SPEC 5, items 3 and 7). */
  check(): void {
    const descriptor = this.descriptor();
    if (String(descriptor.vdbcVersion) !== VDBC_VERSION) {
      throw new InternalError(`the driver ${descriptor.vendor} ${descriptor.driverVersion} implements VDBC `
        + `${descriptor.vdbcVersion}, the core VDBC ${VDBC_VERSION}`, { code: "VI000" });
    }
    const low = />=\s*(\d+\.\d+)/.exec(String(descriptor.vecdslRange));
    if (low === null || !inRange(low[1] as string)) {
      throw new InternalError(`the driver ${descriptor.vendor} declares the vecDSL range ${descriptor.vecdslRange}, outside `
        + `the core's ${VECDSL_RANGE}`, { code: "VI000" });
    }
    if (descriptor.nodeMin) {
      const want = String(descriptor.nodeMin).split(".").map(Number);
      const have = process.versions.node.split(".").map(Number);
      const older = (have[0] ?? 0) < (want[0] ?? 0) || ((have[0] ?? 0) === (want[0] ?? 0) && (have[1] ?? 0) < (want[1] ?? 0));
      if (older) throw new InternalError(`the driver ${descriptor.vendor} needs Node ${descriptor.nodeMin} or later`, { code: "VI000" });
    }
  }
}

const URL_PATTERN = /^vecdsl:([a-z][a-z0-9_-]*):([\s\S]*)$/;
const SECRET_OPTION = /^(api[-_]?key|password|token|secret|credential)s?$/i;
const USERINFO_SECRET = /^[a-z][a-z0-9+.-]*:\/\/[^/@:]*:[^/@]+@/i;

function parseUrl(url: string): [string, string] {
  const match = URL_PATTERN.exec(url);
  if (!match) throw new ConnectionError(`not a VDBC URL (vecdsl:<vendor>:<vendor-part>): ${JSON.stringify(url)}`, { code: "VN000" });
  return [match[1] as string, match[2] as string];
}

function checkSecrets(urlPart: string | null, options: Readonly<Record<string, unknown>>): void {
  if (urlPart !== null && USERINFO_SECRET.test(urlPart)) {
    throw new ConnectionError("the URL carries a secret in its user information; name an environment variable in the "
      + "options instead", { code: "VN002" });
  }
  for (const [key, value] of Object.entries(options)) {
    if (SECRET_OPTION.test(key) && value !== null && value !== undefined) {
      throw new ConnectionError(`the option ${key} carries a secret value; options may only name environment variables `
        + `(for example ${key}Env)`, { code: "VN002" });
    }
  }
}

const REGISTERED: Driver[] = [];

function driverFor(vendor: string): Driver | null {
  for (const found of REGISTERED) {
    try {
      if (found.vendor() === vendor) return found;
    } catch {
      continue;
    }
  }
  return null;
}

function defaultEnv(name: string): string | undefined {
  return process.env[name];
}

/** The client of a level-Core `wrap`: kept for `unwrap()`, never used and never closed. */
function coreSession(client: unknown): Session {
  return { owned: false, client, runtimeClient: null, settings: [] };
}

function exceptionType(error: unknown): string {
  if (typeof error === "object" && error !== null) {
    // an anonymous subclass (the Qdrant client's `fun.Error = class extends ApiError`) is named "": the
    // nearest named class of the prototype chain is the vendor's error type
    let type: unknown = (error as object).constructor;
    while (typeof type === "function") {
      if (type.name) return type.name;
      type = Object.getPrototypeOf(type);
    }
    return "Object";
  }
  return typeof error;
}

/** A connection to one target: at level VDBC Core without a driver and a vendor client, at level VDBC Execute over the
 * session a vendor driver opened (from a URL, owning its client) or adopted (`wrap`, not owning it). */
export class Connection implements ConnectionShape {
  private closedValue = false;
  /** @internal */
  readonly listeners: Listener[] = [];
  /** An abandoned vendor call that may still run on the session (D33). */
  private busy: Promise<void> | null = null;
  /** True after an abandoned write: the next execution re-validates the connection first (D33). */
  dirty = false;
  /** When the last driver call ended, at first when the connection was made (Date.now()). */
  private lastCall = Date.now();

  /** @internal */
  constructor(private readonly targetValue: string, private readonly driverValue: Driver | null,
    private readonly session: Session | null, readonly env: (name: string) => string | undefined,
    readonly deadlines: deadline.Deadlines = new deadline.Deadlines()) {}

  /** @internal */
  checkOpen(): void {
    if (this.closedValue) throw new StateError("the connection is closed", { code: "VS000" });
  }

  /** @internal What the driver carries exactly as BigInt. */
  wideIntegers(): WideIntegers {
    return this.driverValue?.features().wideIntegers ?? "none";
  }

  /** @internal */
  driverOf(): Driver | null {
    return this.driverValue;
  }

  get closed(): boolean {
    return this.closedValue;
  }

  target(): string {
    this.checkOpen();
    return this.targetValue;
  }

  capabilities(): Capabilities {
    this.checkOpen();
    return new Capabilities(this.targetValue, this.driverValue, this.session);
  }

  /** Prepare a program for the connection's target. The first prepare of the process starts the toolchain. */
  async prepare(text: string, options: PrepareOptions = {}): Promise<PreparedStatement> {
    this.checkOpen();
    return withPrepareDeadline(this.deadlines.prepareMs, async () => {
      const prepared = await pipeline(this.targetValue, {
        text, policy: policyOf(options.concealed), nativeScore: Boolean(options.nativeScore), driver: this.driverValue,
        listeners: this.listeners,
      });
      return this.statementOf(prepared, Boolean(options.nativeScore));
    });
  }

  /** Prepare an IR document (SPEC 6.4, "Preparing IR"): steps 3 to 6 on the document, through the toolchain. */
  async prepareIr(document: JsonValue, options: PrepareOptions = {}): Promise<PreparedStatement> {
    this.checkOpen();
    return withPrepareDeadline(this.deadlines.prepareMs, async () => {
      const prepared = await pipeline(this.targetValue, {
        irDocument: asIrDocument(document), policy: policyOf(options.concealed), nativeScore: Boolean(options.nativeScore),
        driver: this.driverValue, listeners: this.listeners,
      });
      return this.statementOf(prepared, Boolean(options.nativeScore));
    });
  }

  private async statementOf(prepared: Prepared, nativeScore: boolean): Promise<PreparedStatement> {
    if (this.driverValue !== null) await attachPlans(prepared, this.driverValue);
    return new PreparedStatement(prepared, this, nativeScore);
  }

  /** @internal `execute` of the SPI with the error rules of SPEC 8.3 and 9.4, bounded by a deadline the core owns
   * (SPEC 6.4, "Execution", item 6; D33): the statement's timeout when setTimeout set one (plus a grace when the driver
   * passes it to the SDK), else the connection's `deadline.statementMs`. On expiry the call is abandoned and the caller
   * gets VT000; after cancel() the driver has a grace to stop the call, then the caller gets VT002. */
  async callDriver(driver: Driver, plan: Plan, bindings: Readonly<Record<string, ParameterValue>>,
    context: ExecutionContext, info: StatementInfo): Promise<RawResult> {
    const given = context.timeoutMs !== null && context.timeoutMs > 0 ? context.timeoutMs : null;
    let budget = given ?? this.deadlines.statementMs;
    if (given !== null && driver.features().timeout === "vendor") budget += deadline.VENDOR_GRACE_MS;
    const end = deadline.endAfter(budget);
    const label = info.label ?? info.index;
    if (!(await this.awaitIdle(end))) {
      throw makeError("VT000", `statement ${label} did not start before its deadline of ${budget} ms: an earlier call `
        + "abandoned at its deadline still runs on the connection", { source: "driver", detail: DEADLINE_DETAIL, statement: ref(info) });
    }
    if (this.dirty) await this.revalidate(end, info);
    if (Date.now() - this.lastCall >= deadline.IDLE_MS) await deadline.pollSockets();
    // the driver sees a signal that the cancel of the execution or the deadline of this statement aborts
    const stop = new AbortController();
    const signal = AbortSignal.any([context.signal, stop.signal]);
    const work = this.driverExecute(driver, plan, bindings, { ...context, signal }, info, context.signal);
    const outcome = await deadline.race(work, end, context.signal);
    this.lastCall = Date.now();
    if (outcome.kind === "done") return outcome.value;
    if (outcome.kind === "failed") throw outcome.error;
    this.busy = deadline.quiet(work);
    stop.abort(new Error("the core abandoned the call at its deadline (D33)"));
    const writes = info.kind !== "ROWS" && info.kind !== "VALUE";
    if (writes) this.dirty = true;
    const effect = writes ? " A write abandoned this way may or may not be applied." : "";
    if (outcome.kind === "cancelled") {
      throw makeError("VT002", `statement ${label} was cancelled; the driver did not stop the vendor call within `
        + `${deadline.CANCEL_GRACE_MS} ms, so the core abandoned it.${effect}`, { source: "driver", detail: "vecdsl.cancelled", statement: ref(info) });
    }
    throw makeError("VT000", `statement ${label} exceeded its deadline of ${budget} ms; the vendor call goes on in the `
      + `background and its result is discarded.${effect}`, { source: "driver", detail: DEADLINE_DETAIL, statement: ref(info) });
  }

  /** After an abandoned write the connection is possibly dirty: check it positively before the next statement;
   * transactions are `none` in 0.1, so there is nothing to roll back (D33). */
  private async revalidate(end: number, info: StatementInfo): Promise<void> {
    const budget = Math.min(this.deadlines.validMs, Math.max(0, end - Date.now()));
    if (!(await this.probe(budget, null))) {
      throw makeError("VN001", `the connection is not valid after a write abandoned at its deadline (checked within ${budget} ms `
        + `before statement ${info.label ?? info.index}); close it and open a new one`, {
        source: "driver", detail: "vecdsl.deadline.dirty", statement: ref(info),
      });
    }
    this.dirty = false;
  }

  private async driverExecute(driver: Driver, plan: Plan, bindings: Readonly<Record<string, ParameterValue>>,
    context: ExecutionContext, info: StatementInfo, cancel: AbortSignal): Promise<RawResult> {
    try {
      return await driver.impl.execute(this.session as Session, plan, bindings, context);
    } catch (error) {
      if (error instanceof VdbcError) {
        const first = error.diagnostics[0];
        if (first && first.statementIndex === null) {
          for (const diagnostic of error.diagnostics) {
            diagnostic.statementIndex = info.index;
            diagnostic.statementLabel = info.label;
            diagnostic.construct = diagnostic.construct ?? info.construct;
          }
        }
        throw error;
      }
      if (error instanceof RuntimeRefusal) {
        const message = error.message;
        const feature = message.split(" is not supported for target ")[0] as string;
        throw makeError("VC003", message, { source: "driver", detail: feature, statement: ref(info), cause: error.cause ?? error });
      }
      if (cancel.aborted) {
        // SPEC 6.4, item 6: a statement stopped by cancel() rejects with VT002; the vendor's interrupt error is the cause
        throw makeError("VT002", `statement ${info.label ?? info.index} was cancelled (${exceptionType(error)}: ${String(error)})`,
          { source: "driver", detail: "vecdsl.cancelled", statement: ref(info), cause: error });
      }
      throw vendorError(driver, error, info);
    }
  }

  /** A call abandoned at its deadline may still run on the session; the next call waits for it (SPEC 6.3, item 12),
   * until `end` at most. True when the session is idle. */
  private async awaitIdle(end: number): Promise<boolean> {
    const busy = this.busy;
    if (busy === null) return true;
    const outcome = await deadline.race(busy, end);
    if (outcome.kind !== "done") return false;
    if (this.busy === busy) this.busy = null;
    return true;
  }

  async execute(text: string, parameters?: Readonly<Record<string, ParameterValue>>): Promise<ExecutionResult> {
    const statement = await this.prepare(text);
    try {
      if (parameters) statement.bindAll(parameters);
      return await statement.execute();
    } finally {
      await statement.close();
    }
  }

  /** No operation: a connection is always in autocommit mode (SPEC 6.3, item 8, D6). */
  async commit(): Promise<void> {
    this.checkOpen();
  }

  /** Rejects with CapabilityError (VC007): autocommit only in 0.1. */
  async rollback(): Promise<void> {
    this.checkOpen();
    throw new CapabilityError("transactions are not supported: a connection is always in autocommit mode", { code: "VC007" });
  }

  /** False when the connection is closed; with a driver, the driver's positive check of the vendor client. */
  async isValid(timeoutMs?: number): Promise<boolean> {
    if (this.closedValue) return false;
    if (this.driverValue === null) return true;
    return this.probe(deadline.positiveMs(timeoutMs, this.deadlines.validMs), timeoutMs ?? null);
  }

  /** The driver's positive check, within `budgetMs`: a check that does not answer in time is false (D33). */
  private async probe(budgetMs: number, timeoutMs: number | null): Promise<boolean> {
    const driver = this.driverValue as Driver;
    const end = deadline.endAfter(budgetMs);
    if (!(await this.awaitIdle(end))) return false;
    let work: Promise<boolean>;
    try {
      work = Promise.resolve(driver.impl.isValid(this.session as Session, timeoutMs));
    } catch {
      return false;
    }
    const outcome = await deadline.race(work, end);
    if (outcome.kind === "done") return Boolean(outcome.value);
    if (outcome.kind === "deadline") this.busy = deadline.quiet(work);
    return false;
  }

  /** The vendor client. */
  unwrap<T = unknown>(): T {
    this.checkOpen();
    return (this.session ? this.session.client : null) as T;
  }

  addListener(listener: Listener): void {
    this.listeners.push(listener);
  }

  /** Releases the connection; the vendor client is closed only when the connection owns it (SPEC 6.3). */
  async close(): Promise<void> {
    if (this.closedValue) return;
    this.closedValue = true;
    try {
      if (this.driverValue !== null && this.session !== null) {
        // D33: an abandoned call gets a short grace, then the client is closed under it; a driver close that does not
        // settle within deadline.closeMs is abandoned, and close() resolves
        const end = deadline.endAfter(this.deadlines.closeMs);
        await this.awaitIdle(Math.min(end, deadline.endAfter(deadline.CLOSE_GRACE_MS)));
        let work: Promise<void>;
        try {
          work = Promise.resolve(this.driverValue.impl.close(this.session));
        } catch (error) {
          work = Promise.reject(error);
        }
        const outcome = await deadline.race(work, end);
        if (outcome.kind === "failed") throw outcome.error;
      }
    } finally {
      emit(this.listeners, "connection.close", this.targetValue);
    }
  }

  toString(): string {
    const level = this.driverValue === null ? "VDBC Core" : this.driverValue.conformance();
    return `<Connection ${this.targetValue} ${this.closedValue ? "closed" : "open"} (${level})>`;
  }
}

function vendorError(driver: Driver, failure: unknown, info: StatementInfo | null): VdbcError {
  let translated;
  try {
    translated = driver.impl.translate(failure);
    const code = String(translated.code);
    if (!["VE", "VN", "VT"].includes(code.slice(0, 2)) || !CODES.has(code)) throw new Error(`translate returned the code ${code}`);
  } catch (error) {
    return makeError("VI000", `the driver could not translate a vendor error (${exceptionType(failure)}: ${String(failure)}): `
      + String(error instanceof Error ? error.message : error), { statement: info ? ref(info) : null, cause: failure });
  }
  const vendor: VendorDetail = { code: translated.vendorCode, message: String(translated.vendorMessage), exceptionType: exceptionType(failure) };
  return makeError(translated.code, String(translated.vendorMessage), {
    source: "vendor", detail: translated.vendorCode ?? translated.code, statement: info ? ref(info) : null, vendor,
    transient: Boolean(translated.transient), cause: failure,
  });
}

function asIrDocument(document: JsonValue): Node {
  if (!ir.isObject(document)) throw new TypeError("an IR document is a JSON object");
  return document;
}

function openConnection(target: string, driver: Driver | null, session: Session | null,
  env: ((name: string) => string | undefined) | undefined, deadlines?: deadline.Deadlines): Connection {
  const connection = new Connection(target, driver, session, env ?? defaultEnv, deadlines);
  // the driver's package and version; never the URL or a host name (SPEC 13, item 5)
  emit([], "connection.open", target, null, {
    driver: driver !== null ? `@vecdsl/driver-${target}` : null, driverVersion: driver !== null ? driver.version() : null,
  });
  return connection;
}

/** `open` or `wrap` of the SPI: a VDBC error of the driver propagates; any other exception is a connection failure
 * (VN000) with the vendor's exception as the cause. */
async function driverSession(driver: Driver, action: () => Promise<Session>,
  deadlines: deadline.Deadlines = new deadline.Deadlines()): Promise<Session> {
  let work: Promise<Session>;
  try {
    work = Promise.resolve(action());
  } catch (error) {
    work = Promise.reject(error);
  }
  // D33: bounded by deadline.connectMs; on expiry VT001, and a session the driver opens later is closed by the core
  const outcome = await deadline.race(work, deadline.endAfter(deadlines.connectMs));
  if (outcome.kind === "deadline" || outcome.kind === "cancelled") {
    void work.then(async (late) => { if (late) await driver.impl.close(late); }).catch(() => undefined);
    throw makeError("VT001", `the driver did not open the connection within its deadline of ${deadlines.connectMs} ms; `
      + "a connection it opens later is closed", { source: "driver", detail: DEADLINE_DETAIL });
  }
  try {
    if (outcome.kind === "failed") throw outcome.error;
    return outcome.value;
  } catch (failure) {
    if (failure instanceof VdbcError) throw failure;
    let code = "VN000";
    let message = `${exceptionType(failure)}: ${String(failure)}`;
    let vendorCode: string | null = null;
    try {
      const translated = driver.impl.translate(failure);
      code = String(translated.code).startsWith("VN") || String(translated.code).startsWith("VT") ? String(translated.code) : "VN000";
      message = String(translated.vendorMessage);
      vendorCode = translated.vendorCode;
    } catch { /* the default above */ }
    const vendor: VendorDetail = { code: vendorCode, message, exceptionType: exceptionType(failure) };
    throw makeError(code, message, { source: "vendor", detail: vendorCode ?? code, vendor, cause: failure });
  }
}

function vendorOptions(options: Readonly<Record<string, unknown>> | undefined): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  const core = [...OPTION_KEYS, ...deadline.KEYS] as readonly string[];
  for (const [key, value] of Object.entries(options ?? {})) if (!core.includes(key)) out[key] = value;
  return out;
}

function deadlinesOf(options: Readonly<Record<string, unknown>> | undefined): deadline.Deadlines {
  try {
    return new deadline.Deadlines(options);
  } catch (error) {
    throw makeError("VN000", error instanceof Error ? error.message : String(error), { source: "driver" });
  }
}

/** Open a connection from `vecdsl:<vendor>:<vendor-part>` (SPEC 6.1, item 5). Options may name environment variables
 * but never carry secret values. With a registered driver for the vendor (or `options.driver`) the connection owns the
 * vendor client the driver opens (level VDBC Execute); without one it is at level VDBC Core. */
export async function connect(url: string, options: ConnectOptions & { readonly toolchain?: ToolchainOptions } = {}): Promise<Connection> {
  const [vendor, part] = parseUrl(url);
  const deadlines = deadlinesOf(options.options);
  const given = vendorOptions(options.options);
  checkSecrets(part, given);
  applyCoreOptions(options.toolchain, options.options);
  const driver = options.driver ? new Driver(options.driver) : driverFor(vendor);
  if (driver === null && !coverage.vendors().includes(vendor)) {
    throw new CapabilityError(`no driver and no coverage index for the vendor ${JSON.stringify(vendor)} of ${JSON.stringify(url)}`,
      { code: "VC005" });
  }
  if (driver === null) return openConnection(vendor, null, null, options.env, deadlines);
  driver.check();
  const resolver = options.env ?? defaultEnv;
  const session = await driverSession(driver, () => driver.impl.open(url, given, resolver), deadlines);
  return openConnection(vendor, driver, session, resolver, deadlines);
}

/** Open a connection over the application's vendor client, which the connection does not own (SPEC 6.3, item 2). */
export async function wrap(client: unknown, target: string,
  options: ConnectOptions & { readonly toolchain?: ToolchainOptions } = {}): Promise<Connection> {
  const deadlines = deadlinesOf(options.options);
  const given = vendorOptions(options.options);
  checkSecrets(null, given);
  applyCoreOptions(options.toolchain, options.options);
  const driver = options.driver ? new Driver(options.driver) : driverFor(target);
  if (driver === null && !coverage.vendors().includes(target)) {
    throw new CapabilityError(`no driver and no coverage index for the vendor ${JSON.stringify(target)}`, { code: "VC005" });
  }
  if (driver === null) return openConnection(target, null, coreSession(client), options.env, deadlines);
  driver.check();
  const session = await driverSession(driver, () => driver.impl.wrap(client, given), deadlines);
  return openConnection(target, driver, session, options.env, deadlines);
}

/** @internal A connection at level VDBC Core for a vendor with a coverage index, whether or not a driver is registered:
 * the TCK's "core" connection (vdbc-tck/ADAPTER.md) and tools that only prepare and inspect (D22, c). */
export function coreConnection(target: string, env?: (name: string) => string | undefined): Connection {
  indexOf(target);
  applyCoreOptions(null, null);
  return openConnection(target, null, null, env);
}

/** Detached preparation (SPEC 6.1, item 7): diagnostics, IR, parameters, provenance and report, no execution. */
export async function prepare(text: string, target: string, toolchain?: ToolchainOptions): Promise<PreparedProgram> {
  applyCoreOptions(toolchain, null);
  return withPrepareDeadline(deadline.DEFAULTS["deadline.prepareMs"],
    async () => new PreparedProgram(await pipeline(target, { text })));
}

/** Detached preparation of an IR document (SPEC 6.4, "Preparing IR"), for tools that produce IR such as the generated
 * builders (vdbc/BUILDERS.md): the same result as `prepare` for the text of the same program. */
export async function prepareIr(document: JsonValue, target: string, toolchain?: ToolchainOptions): Promise<PreparedProgram> {
  applyCoreOptions(toolchain, null);
  return withPrepareDeadline(deadline.DEFAULTS["deadline.prepareMs"],
    async () => new PreparedProgram(await pipeline(target, { irDocument: asIrDocument(document) })));
}

/** Capabilities without a connection, at level VDBC Core (SPEC 7). */
export function capabilities(target: string): Capabilities {
  return new Capabilities(target, driverFor(target));
}

/** Register a vendor driver for the process (SPEC 6.1, item 1; D11): npm has no plugin discovery, so a driver package
 * `@vecdsl/driver-<vendor>` is registered by the application, `registerDriver(driver)` with the object its module
 * exports as `driver` (README, "Drivers"). A second registration of the same vendor replaces the first. */
export function registerDriver(driver: VendorDriver): void {
  const wrapped = new Driver(driver);
  wrapped.check();
  const vendor = wrapped.vendor();
  const position = REGISTERED.findIndex((d) => d.vendor() === vendor);
  if (position >= 0) REGISTERED.splice(position, 1, wrapped);
  else REGISTERED.push(wrapped);
}

/** @internal Remove a registered driver (tests). */
export function unregisterDriver(vendor: string): void {
  const position = REGISTERED.findIndex((d) => d.vendor() === vendor);
  if (position >= 0) REGISTERED.splice(position, 1);
}

export function drivers(): readonly Driver[] {
  return [...REGISTERED];
}

export function driver(vendor: string): Driver {
  const found = driverFor(vendor);
  if (found === null) throw new CapabilityError(`no driver for the vendor ${JSON.stringify(vendor)} is registered (level VDBC Core)`, { code: "VC005" });
  return found;
}
