/**
 * VDBC 0.1 for TypeScript (@vecdsl/driver): type declarations only.
 *
 * A direct rendering of SPEC.md. Section numbers refer to SPEC.md, "Dn" names a decision of DECISIONS.md. TypeScript
 * 5.9 with target ES2022 on Node 22 (SPEC 5, item 7). TypeScript is asynchronous throughout (SPEC 11, D4):
 * features().async is "native". No implementation.
 *
 * Thread safety (SPEC 6.3, item 12): the registry, the module cache and the toolchain process are shared by the
 * process; a Connection with the PreparedStatement, ExecutionResult and ResultSet objects it produced is used by one
 * task at a time (no interleaved awaits on one connection from several tasks). cancel() may be called from another
 * task.
 */

export declare const VDBC_VERSION: "0.1";

export type JsonValue = null | boolean | number | string | JsonValue[] | { [key: string]: JsonValue };

// ---------------------------------------------------------------- enumerations

export type Severity = "error" | "warning" | "information";
export type CoverageStatus = "native" | "concealed" | "unsupported" | "not-applicable";
export type Pending = "none" | "part" | "construct";
export type ResultKind = "ROWS" | "COUNT" | "VALUE" | "DONE" | "BATCH" | "SKIPPED";
export type ParamType =
  | "vector" | "sparse_vector" | "multi_vector" | "text" | "int" | "float" | "bool" | "string_list" | "records" | "json";
export type Conformance = "VDBC Core" | "VDBC Execute" | "VDBC Conformant";
/** SPEC 6.4, Rejection (D9). Default "allow": concealed constructs appear in the provenance only. */
export type ConcealedPolicy = "allow" | "warn" | "deny";
/** SPEC 6.4, Execution, item 5 (D5). "continue" is allowed for read-only programs only. */
export type OnError = "stop" | "continue";
export type Host = "python" | "typescript" | "java";
export type ErrorCategory =
  | "parse" | "validation" | "capability" | "binding" | "vendor" | "connection" | "timeout" | "state" | "internal";

// ---------------------------------------------------------------- value objects

export interface SparseVector {
  readonly indices: readonly number[];
  readonly values: readonly number[];
}

/** 1-based line and column; offset and length in UTF-16 code units (SPEC 8.1). */
export interface SourceRange {
  readonly offset: number;
  readonly length: number;
  readonly line: number;
  readonly column: number;
  readonly endLine: number;
  readonly endColumn: number;
}

export interface CoverageRow {
  readonly vendor: string;
  readonly construct: string;
  readonly status: CoverageStatus;
  readonly pending: Pending;
  readonly reason: string | null;
  readonly reference: string | null;
  readonly calls: Readonly<Record<Host, string>>;
  readonly indexSource: string;
  readonly indexSha256: string;
}

export interface VendorDetail {
  readonly code: string | null;
  readonly message: string;
  readonly exceptionType: string;
}

/** SPEC 8.1. */
export interface Diagnostic {
  readonly severity: Severity;
  readonly code: string;
  readonly detail: string | null;
  readonly source: "parser" | "linker" | "validator" | "coverage" | "planner" | "binder" | "driver" | "vendor";
  readonly message: string;
  readonly statementIndex: number | null;
  readonly statementLabel: string | null;
  readonly construct: string | null;
  readonly irPath: string | null;
  readonly range: SourceRange | null;
  readonly coverage: CoverageRow | null;
  readonly vendor: VendorDetail | null;
  /** Projection 1 of SPEC 8.1. */
  toIrDiagnostic(): { severity: "error"; code: string | null; message: string; line: number | null; column: number | null };
  /** Projection 2 of SPEC 8.1 (an LSP Diagnostic). */
  toLspDiagnostic(): JsonValue;
}

/** SPEC 6.7. */
export interface ProvenanceEntry {
  readonly construct: string;
  readonly irPath: string;
  readonly range: SourceRange | null;
  readonly status: CoverageStatus;
  readonly pending: Pending;
  readonly reason: string | null;
  readonly reference: string | null;
  readonly calls: Readonly<Record<Host, string>>;
  readonly coverage: CoverageRow;
}

export interface ParameterInfo {
  readonly name: string;
  readonly type: ParamType;
  readonly hasDefault: boolean;
  readonly default: JsonValue;
}

export interface StatementInfo {
  readonly index: number;
  readonly label: string | null;
  readonly construct: string;
  readonly kind: ResultKind;
  readonly parameters: readonly string[];
  readonly findings: readonly Diagnostic[];
  readonly provenance: readonly ProvenanceEntry[];
}

/** SPEC 6.6, item 2. range is null when unbounded, unknown or native; a null end is an infinite bound. */
export interface ScoreInfo {
  readonly form: "similarity" | "native" | null;
  readonly higherIsBetter: boolean | null;
  readonly range: readonly [number | null, number | null] | null;
  readonly metric: string | null;
}

export interface ColumnInfo {
  readonly name: string;
  readonly type: string;
}

/** SPEC 6.6, item 1. */
export interface Hit {
  readonly key: string | number;
  readonly keyField: string;
  readonly score: number | null;
  /** Set exactly when prepare requested it and the driver declares features().nativeScore (SPEC 6.6, item 2, D8). */
  readonly nativeScore: number | null;
  readonly fields: Readonly<Record<string, JsonValue>>;
  readonly vectors: Readonly<Record<string, readonly number[]>> | null;
  readonly highlight: JsonValue;
  readonly explanation: JsonValue;
}

export interface Group {
  readonly value: JsonValue;
  readonly hits: readonly Hit[];
}

// ---------------------------------------------------------------- capabilities (SPEC 7)

export interface SdkInfo {
  readonly package: string;
  readonly installed: string | null;
  readonly supported: string;
}

/** SPEC 7.1. */
export interface Versions {
  readonly vdbc: string;
  readonly core: string;
  readonly toolchain: string;
  readonly vecdslRange: string;
  readonly ir: string;
  /** The Node version (SPEC 6.3, item 11). */
  readonly host: string;
  readonly driver: string | null;
  readonly sdk: SdkInfo | null;
  readonly server: string | null;
}

export interface CoverageSummary {
  readonly vendor: string;
  readonly source: string;
  readonly sha256: string;
  readonly rows: number;
  readonly byStatus: Readonly<Record<CoverageStatus, number>>;
  readonly pending: number;
}

/**
 * SPEC 7.4. In 0.1 transactions is "none" (D6), streaming is false (D7) and nativeScore is false unless the driver
 * declares it (D8).
 */
export interface DriverFeatures {
  readonly transactions: "none" | "connection";
  readonly nativeScore: boolean;
  readonly streaming: boolean;
  readonly cancel: boolean;
  readonly timeout: "vendor" | "core";
  readonly async: "native" | "executor" | "none";
  readonly windowedTotals: boolean;
  readonly sessionSettings: readonly string[];
  /** Whole numbers beyond 2^53 - 1 that the vendor SDK carries exactly as BigInt: those of integer fields, or also those
   * inside JSON values. Absent: none, and the core refuses such a number. */
  readonly wideIntegers?: "none" | "fields" | "all";
}

export interface StatementReport {
  readonly index: number;
  readonly label: string | null;
  readonly construct: string;
  readonly runnable: boolean;
  readonly native: readonly CoverageRow[];
  readonly concealed: readonly CoverageRow[];
  readonly unsupported: readonly CoverageRow[];
  readonly pending: readonly CoverageRow[];
  readonly notApplicable: readonly CoverageRow[];
  readonly diagnostics: readonly Diagnostic[];
}

/** The answer to "can this program run here, and how" (SPEC 7.3). */
export interface ProgramReport {
  readonly target: string;
  readonly runnable: boolean;
  readonly diagnostics: readonly Diagnostic[];
  readonly statements: readonly StatementReport[];
}

export interface Capabilities {
  target(): string;
  versions(): Promise<Versions>;
  coverage(): CoverageSummary;
  status(construct: string): CoverageRow | null;
  rows(filter?: { status?: CoverageStatus | "pending"; prefix?: string }): CoverageRow[];
  check(program: string | PreparedProgram): Promise<ProgramReport>;
  /** null at level VDBC Core. */
  features(): DriverFeatures | null;
}

// ---------------------------------------------------------------- prepared programs and statements (SPEC 6.4)

export type StatementSelector = string | number;

export interface PrepareOptions {
  readonly concealed?: ConcealedPolicy;
  /** Rejects with CapabilityError (VC007) when the driver does not declare features().nativeScore (D8). */
  readonly nativeScore?: boolean;
}

export interface ExecuteOptions {
  readonly onError?: OnError;
}

/** Detached preparation (SPEC 6.1, item 5): inspect, never execute. */
export interface PreparedProgram {
  readonly target: string;
  readonly text: string | null;
  diagnostics(): readonly Diagnostic[];
  ir(): JsonValue;
  parameters(): readonly ParameterInfo[];
  statements(): readonly StatementInfo[];
  statement(selector: StatementSelector): StatementInfo;
  columns(selector: StatementSelector): readonly ColumnInfo[];
  report(): ProgramReport;
}

export type ParameterValue =
  | readonly number[] | Float32Array | SparseVector | readonly (readonly number[])[] | string | number | bigint | boolean
  | readonly string[] | readonly Readonly<Record<string, unknown>>[] | JsonInput;

/** A value of a `json` parameter: JSON, with BigInt for whole numbers. */
export type JsonInput = JsonValue | bigint | readonly JsonInput[] | { readonly [key: string]: JsonInput };

export interface PreparedStatement extends PreparedProgram {
  /** Raises BindingError (VB001, VB002, VB005). */
  bind(name: string, value: ParameterValue): this;
  bindAll(parameters: Readonly<Record<string, ParameterValue>>): this;
  clearBindings(): void;
  setTimeout(milliseconds: number | null): void;
  /** Caps the rows of a scroll statement (SPEC 6.6, item 4, D7). */
  setMaxRows(rows: number | null): void;
  /** May be called from another task; rejects with CapabilityError (VC007) when the driver cannot cancel. */
  cancel(): Promise<void>;
  /**
   * Every statement in document order after the pre-flight check, stopping at the first failure with ExecutionError
   * (SPEC 6.4, Execution, D5). onError "continue" is refused with VC007 unless the program is read-only.
   */
  execute(options?: ExecuteOptions): Promise<ExecutionResult>;
  /** One statement, by label or 0-based index, after the pre-flight check. */
  execute(statement: StatementSelector, parameters?: Readonly<Record<string, ParameterValue>>, options?: ExecuteOptions): Promise<StatementResult>;
  close(): Promise<void>;
}

// ---------------------------------------------------------------- results (SPEC 6.5, 6.6)

/** The rows of one ROWS result, materialized when the statement returned (SPEC 6.6, D7). */
export interface ResultSet extends AsyncIterable<Hit> {
  /** A hint, as in JDBC. */
  fetchSize: number;
  scoreInfo(): ScoreInfo;
  columns(): readonly ColumnInfo[];
  rowCount(): number;
  next(): Promise<Hit | null>;
  fetchMany(size?: number): Promise<Hit[]>;
  fetchAll(): Promise<Hit[]>;
  groups(): readonly Group[] | null;
  total(): number | null;
  aggregations(): Readonly<Record<string, JsonValue>> | null;
  close(): Promise<void>;
}

interface StatementResultBase {
  readonly index: number;
  readonly label: string | null;
  readonly construct: string;
  readonly provenance: readonly ProvenanceEntry[];
  readonly elapsedMs: number;
}

export interface RowsResult extends StatementResultBase { readonly kind: "ROWS"; readonly rows: ResultSet }
export interface CountResult extends StatementResultBase {
  readonly kind: "COUNT";
  readonly count: number;
  readonly counts: Readonly<Record<string, number>>;
  /** The keys the target gave the records of an insert into an auto-id collection, in the order of the records; empty for every
   * other write. */
  readonly generatedKeys: readonly (string | number)[];
}
export interface ValueResult extends StatementResultBase { readonly kind: "VALUE"; readonly value: JsonValue }
export interface DoneResult extends StatementResultBase {
  readonly kind: "DONE";
  readonly applied: boolean | null;
  readonly details: Readonly<Record<string, JsonValue>>;
}
export interface BatchResult extends StatementResultBase { readonly kind: "BATCH"; readonly items: readonly StatementResult[] }
export interface SkippedResult extends StatementResultBase { readonly kind: "SKIPPED"; readonly reason: string }

/** SPEC 6.5: a discriminated union on kind. */
export type StatementResult = RowsResult | CountResult | ValueResult | DoneResult | BatchResult | SkippedResult;

/** One position of an execution run with onError "continue": a result or an error (SPEC 6.5). */
export interface ExecutionEntry {
  readonly index: number;
  readonly label: string | null;
  readonly result: StatementResult | null;
  readonly error: VdbcError | null;
  readonly failed: boolean;
}

export interface ExecutionResult extends AsyncIterable<StatementResult> {
  /** The counterpart of JDBC getMoreResults, ODBC SQLMoreResults and DB-API nextset; rejects with the entry's error when the position holds one. */
  nextResult(): Promise<StatementResult | null>;
  results(): Promise<StatementResult[]>;
  /** Every position, result or error, in statement order. */
  entries(): Promise<ExecutionEntry[]>;
  get(selector: StatementSelector): Promise<StatementResult>;
}

// ---------------------------------------------------------------- connection, driver, registry (SPEC 6.1 to 6.3)

export interface Driver {
  vendor(): string;
  version(): string;
  vdbcVersion(): string;
  vecdslRange(): string;
  sdk(): SdkInfo;
  conformance(): Conformance;
  features(): DriverFeatures;
  accepts(url: string): boolean;
}

export interface Connection {
  readonly closed: boolean;
  target(): string;
  capabilities(): Capabilities;
  /**
   * SPEC 6.4. Rejects with PrepareError when the program has an error (the editor's errors, plus VC004). The first
   * prepare of the process starts the toolchain process (SPEC 3.2, D15).
   */
  prepare(text: string, options?: PrepareOptions): Promise<PreparedStatement>;
  prepareIr(document: JsonValue, options?: PrepareOptions): Promise<PreparedStatement>;
  execute(text: string, parameters?: Readonly<Record<string, ParameterValue>>): Promise<ExecutionResult>;
  /** No operation: a connection is always in autocommit mode (SPEC 6.3, item 8, D6). */
  commit(): Promise<void>;
  /** Rejects with CapabilityError (VC007): autocommit only in 0.1 (SPEC 6.3, item 8, D6). */
  rollback(): Promise<void>;
  isValid(timeoutMs?: number): Promise<boolean>;
  /** The vendor client. */
  unwrap<T = unknown>(): T;
  addListener(listener: Listener): void;
  close(): Promise<void>;
}

/** Core options (SPEC 6.1, item 6; D1, D15). They apply to the whole process on first use. */
export interface ToolchainOptions {
  /** The command that starts the toolchain process (`vecdsl serve`); by default the order of D19: the bundled
   * `@vecdsl/toolchain-<platform>-<arch>` package, then Java 21 from JAVA_HOME or the PATH with `jar`. */
  readonly command?: readonly string[];
  readonly startTimeoutMs?: number;
  /** The vecdsl-cli jar run with a found Java 21 when no bundled runtime is installed; VECDSL_CLI_JAR gives the same
   * value (SPEC 6.1, item 6; D20). */
  readonly jar?: string;
  /** The content-addressed module cache (SPEC 3.1, item 3); by default the per-user cache directory. */
  readonly cacheDir?: string;
  /** A directory of ahead-of-time generated modules with manifests (SPEC 3.1, item 4). */
  readonly aotDir?: string;
}

export interface ConnectOptions {
  /** Driver to use instead of the registry (npm has no plugin discovery; SPEC 6.1, item 1, D11). */
  readonly driver?: VendorDriver;
  readonly toolchain?: ToolchainOptions;
  /** Vendor options; may name environment variables (for example apiKeyEnv), never carry secrets (SPEC 10). */
  readonly options?: Readonly<Record<string, unknown>>;
  /** Resolves env("V") and named variables; the default reads process.env. */
  readonly env?: (name: string) => string | undefined;
}

/** Open a connection that owns its vendor client, from vecdsl:<vendor>:<vendor-part> (SPEC 6.1, item 3). */
export declare function connect(url: string, options?: ConnectOptions): Promise<Connection>;
/** Open a connection over the application's vendor client, which the connection does not own (SPEC 6.3, item 2). */
export declare function wrap(client: unknown, target: string, options?: ConnectOptions): Promise<Connection>;
/** Detached preparation (SPEC 6.1, item 7). */
export declare function prepare(text: string, target: string, toolchain?: ToolchainOptions): Promise<PreparedProgram>;
/** Detached preparation of an IR document (SPEC 6.4, "Preparing IR"; the builders, BUILDERS.md). */
export declare function prepareIr(document: JsonValue, target: string, toolchain?: ToolchainOptions): Promise<PreparedProgram>;
/** Capabilities without a connection, at level VDBC Core (SPEC 7). */
export declare function capabilities(target: string): Capabilities;
export declare function registerDriver(driver: VendorDriver): void;
export declare function drivers(): readonly Driver[];
export declare function driver(vendor: string): Driver;
/** SPEC 13, D13. The core has no OpenTelemetry dependency; the adapter is the separate package @vecdsl/otel. */
export declare function addListener(listener: Listener): void;

// ---------------------------------------------------------------- instrumentation (SPEC 13)

export interface VdbcEvent {
  readonly name:
    | "prepare.start" | "prepare.end" | "execute.start" | "statement.end" | "error" | "connection.open" | "connection.close"
    | "toolchain.start" | "toolchain.exit";
  readonly timestampNs: bigint;
  readonly target: string;
  readonly programSha256: string | null;
  /** Only when the listener sets includeProgramText. */
  readonly programText: string | null;
  readonly statementIndex: number | null;
  readonly construct: string | null;
  readonly kind: ResultKind | null;
  readonly size: number | null;
  readonly durationMs: number | null;
  readonly codes: readonly string[];
}

export interface Listener {
  readonly includeProgramText: boolean;
  onEvent(event: VdbcEvent): void;
}

// ---------------------------------------------------------------- errors (SPEC 8.3)

export declare class VdbcError extends Error {
  readonly code: string;
  /** For binding errors (VB), the parameter's name; null otherwise. */
  readonly parameter: string | null;
  readonly category: ErrorCategory;
  readonly transient: boolean;
  readonly diagnostics: readonly Diagnostic[];
}
export declare class PrepareError extends VdbcError {}
export declare class CapabilityError extends VdbcError {}
export declare class BindingError extends VdbcError {}
export declare class VendorError extends VdbcError {}
export declare class ConnectionError extends VdbcError {}
export declare class TimeoutError extends VdbcError {}
export declare class StateError extends VdbcError {}
export declare class InternalError extends VdbcError {}
/** The failure of one statement of a multi-statement execution, with the results that completed (SPEC 6.4, Execution, item 4, D5). The failure is `cause`. */
export declare class ExecutionError extends VdbcError {
  readonly failedIndex: number;
  readonly failedLabel: string | null;
  readonly completed: readonly StatementResult[];
}

// ---------------------------------------------------------------- Driver SPI (SPEC 9)

export interface Descriptor {
  readonly vendor: string;
  readonly driverVersion: string;
  readonly vdbcVersion: string;
  readonly vecdslRange: string;
  readonly sdk: SdkInfo;
  readonly conformance: Conformance;
  /** A Node version above the minimum of SPEC 5, item 7, when the SDK requires one. */
  readonly nodeMin?: string;
}

/** A vendor client adopted or opened by the driver (SPEC 9.1). */
export interface Session {
  readonly owned: boolean;
  /** The vendor's own client: what Connection.unwrap() returns. */
  readonly client: unknown;
  /** The client object of the generated runtime library, which the generated functions take (plan.compiled). */
  readonly runtimeClient: unknown;
  /** The session settings the driver changed on a wrapped client (a subset of features().sessionSettings). */
  readonly settings: readonly string[];
}

export interface CollectionInfo {
  readonly name: string;
  readonly keyField: string;
  readonly keyType: string;
  readonly vectorFields: Readonly<Record<string, Readonly<Record<string, JsonValue>>>>;
}

export interface StatementPlan {
  readonly index: number;
  readonly label: string | null;
  readonly construct: string;
  readonly kind: ResultKind;
  /** The IR node of the statement. */
  readonly ir: JsonValue;
  readonly collections: Readonly<Record<string, CollectionInfo>>;
  readonly parameters: readonly string[];
  readonly provenance: readonly ProvenanceEntry[];
  /**
   * The generated function of the statement, loaded from the generated module (SPEC 3.1, 9.3, D1). Always present.
   * compiled(runtimeClient, bindings) builds the generated program class over the session's runtime client and calls
   * the statement's method with the bound values, mapped to the method's argument names (D22).
   */
  readonly compiled: (runtimeClient: unknown, bindings: Readonly<Record<string, ParameterValue>>) => Promise<unknown>;
}

export interface ExecutionContext {
  readonly timeoutMs: number | null;
  readonly nativeScore: boolean;
  readonly signal: AbortSignal;
  readonly env: (name: string) => string | undefined;
}

export interface CandidateHit {
  readonly key: string | number;
  readonly score: number | null;
  readonly nativeScore?: number | null;
  readonly fields: Readonly<Record<string, JsonValue>>;
  readonly vectors?: Readonly<Record<string, readonly number[]>>;
  readonly highlight?: JsonValue;
  readonly explanation?: JsonValue;
}

/** SPEC 9.3. The plan's kind tells the core which shape to expect. */
export type RawResult =
  | readonly CandidateHit[]
  | { readonly groups: readonly { group: JsonValue; hits: readonly CandidateHit[] }[] }
  | { readonly hits: readonly CandidateHit[]; readonly total?: number; readonly aggregations?: JsonValue }
  | Readonly<Record<string, number>>
  | JsonValue
  | readonly RawResult[]
  | undefined;

export interface VendorFailure {
  readonly code: "VE000" | "VE001" | "VE002" | "VE003" | "VN000" | "VN001" | "VT000" | "VT001";
  readonly transient: boolean;
  readonly vendorCode: string | null;
  readonly vendorMessage: string;
}

/**
 * What a vendor implements once (SPEC 9.1). A vendor driver is the separate package @vecdsl/driver-<vendor> (D11),
 * registered with registerDriver or passed to connect. It never depends on the toolchain (SPEC 9.4, rule 5). It is
 * shared by every connection of the process; a Session is used by one task at a time.
 */
export interface VendorDriver {
  descriptor(): Descriptor;
  features(): DriverFeatures;
  accepts(url: string): boolean;
  open(url: string, options: Readonly<Record<string, unknown>>, env: (name: string) => string | undefined): Promise<Session>;
  wrap(client: unknown, options: Readonly<Record<string, unknown>>): Promise<Session>;
  /** Calls plan.compiled on the session's client with the bound arguments, with the semantics of SEMANTICS.md (SPEC 9.1, 9.4). */
  execute(session: Session, plan: StatementPlan, bindings: Readonly<Record<string, ParameterValue>>, context: ExecutionContext): Promise<RawResult>;
  translate(error: unknown): VendorFailure;
  /** A positive check of the client (SPEC 6.3, item 4, 9.1). */
  isValid(session: Session, timeoutMs?: number | null): Promise<boolean>;
  serverVersion(session: Session): Promise<string | null>;
  close(session: Session): Promise<void>;
  /** The generated runtime libraries the driver ships, with the text it installed and the module it loaded, and the
   * resolver of the vendor SDK: the core loads a generated program only when each library's text equals the generated
   * copy (SPEC 9.1, D22). */
  runtime?(): RuntimeSupport;
}

export interface RuntimeLibrary {
  /** The file name the generator gives the library, for example vecdslDuckdbRuntime.ts. */
  readonly file: string;
  readonly source: string;
  readonly module: unknown;
}

export interface RuntimeSupport {
  readonly libraries: readonly RuntimeLibrary[];
  readonly require?: (specifier: string) => unknown;
}

/**
 * Thrown by execute for a refusal the runtime raised at run time; the core reports VC003 with the runtime's message
 * (SPEC 9.4, rule 2).
 */
export declare class RuntimeRefusal extends Error {}

// The helpers of the SPI (SPEC 9.1, D22), the counterparts of sdk_info, driver_features, driver_error and kind_of of
// vecdsl.spi.

/** SdkInfo with the installed version of the npm package (null when it is not installed). */
export declare function sdkInfo(packageName: string, supported: string): SdkInfo;
/** DriverFeatures of a 0.1 driver: transactions "none" (D6), streaming false (D7), async "native" (D4). */
export declare function driverFeatures(features: {
  readonly cancel: boolean;
  readonly timeout: "vendor" | "core";
  readonly windowedTotals: boolean;
  readonly sessionSettings?: readonly string[];
  readonly nativeScore?: boolean;
}): DriverFeatures;
/** A VDBC error of the class of code (SPEC 8.3, 11), source driver, with cause as its `cause`. */
export declare function driverError(code: string, message: string, cause?: unknown): VdbcError;
/** The result kind of the IR node of a statement, by the table of SPEC 6.5 ("SKIPPED" for a connection statement):
 * plan.kind of a statement, and for a driver the kind of each child of a BATCH plan (SPEC 9.3, D40); vecdsl.spi's
 * kind_of. */
export declare function kindOf(node: Readonly<Record<string, JsonValue>>): ResultKind;
