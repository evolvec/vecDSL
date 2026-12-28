// Diagnostics and the error taxonomy (SPEC 8.1 to 8.3, 11; D14). The behavior is the Python core's
// (vdbc-python/core/src/vecdsl/vdbc.py, "exceptions"); the classes are those vdbc.d.ts declares.
import type {
  CoverageRow, Diagnostic as DiagnosticShape, ErrorCategory, JsonValue, Severity, SourceRange, StatementResult,
  VendorDetail,
} from "./api.js";

export type Source = DiagnosticShape["source"];

const LSP_SEVERITY: Record<Severity, number> = { error: 1, warning: 2, information: 3 };

/** One finding of preparation or execution (SPEC 8.1). `detail` is always set (D14). */
export class Diagnostic implements DiagnosticShape {
  readonly severity: Severity;
  readonly code: string;
  readonly detail: string;
  readonly source: Source;
  readonly message: string;
  statementIndex: number | null;
  statementLabel: string | null;
  construct: string | null;
  irPath: string | null;
  readonly range: SourceRange | null;
  coverage: CoverageRow | null;
  readonly vendor: VendorDetail | null;

  /** @internal Built by the core; applications receive diagnostics, they do not construct them. */
  constructor(severity: Severity, code: string, detail: string | null, source: Source, message: string,
    extra: {
      statementIndex?: number | null; statementLabel?: string | null; construct?: string | null;
      irPath?: string | null; range?: SourceRange | null; coverage?: CoverageRow | null; vendor?: VendorDetail | null;
    } = {}) {
    this.severity = severity;
    this.code = code;
    this.detail = detail ?? code;
    this.source = source;
    this.message = message;
    this.statementIndex = extra.statementIndex ?? null;
    this.statementLabel = extra.statementLabel ?? null;
    this.construct = extra.construct ?? null;
    this.irPath = extra.irPath ?? null;
    this.range = extra.range ?? null;
    this.coverage = extra.coverage ?? null;
    this.vendor = extra.vendor ?? null;
  }

  /** Projection 1 of SPEC 8.1: severity, code (from detail), message, line, column. */
  toIrDiagnostic(): { severity: "error"; code: string | null; message: string; line: number | null; column: number | null } {
    return {
      severity: this.severity as "error", code: this.detail, message: this.message,
      line: this.range ? this.range.line : null, column: this.range ? this.range.column : null,
    };
  }

  /** Projection 2 of SPEC 8.1: an LSP Diagnostic with a zero-based range, the detail as code and the VDBC data. */
  toLspDiagnostic(): JsonValue {
    const start = this.range ? { line: this.range.line - 1, character: this.range.column - 1 } : { line: 0, character: 0 };
    const end = this.range ? { line: this.range.endLine - 1, character: this.range.endColumn - 1 } : { line: 0, character: 0 };
    return {
      range: { start, end }, severity: LSP_SEVERITY[this.severity], code: this.detail, source: "vecdsl",
      message: this.message,
      data: { vdbc: this.code, construct: this.construct, coverage: this.coverage ? coverageJson(this.coverage) : null },
    };
  }

  toString(): string {
    const where = this.range ? ` ${this.range.line}:${this.range.column}` : "";
    return `Diagnostic(${this.severity} ${this.code} ${this.detail}${where}: ${this.message})`;
  }
}

export function coverageJson(row: CoverageRow): { [key: string]: JsonValue } {
  return {
    vendor: row.vendor, construct: row.construct, status: row.status, pending: row.pending, reason: row.reason,
    reference: row.reference, sha256: row.indexSha256,
  };
}

// ---------------------------------------------------------------- codes (SPEC 8.2)

export const CATEGORY: Record<string, ErrorCategory> = {
  VP: "parse", VV: "validation", VC: "capability", VB: "binding", VE: "vendor", VN: "connection", VT: "timeout",
  VS: "state", VI: "internal",
};
export const TRANSIENT: ReadonlySet<string> = new Set(["VE001", "VN000", "VN001", "VT000", "VT001", "VT002"]);
export const CODES: ReadonlySet<string> = new Set([
  "VP000", "VV000", "VV001", "VV002", "VC001", "VC002", "VC003", "VC004", "VC005", "VC006", "VC007", "VB001", "VB002",
  "VB003", "VB004", "VB005", "VE000", "VE001", "VE002", "VE003", "VN000", "VN001", "VN002", "VN003", "VN004", "VT000",
  "VT001", "VT002", "VS000", "VS001", "VI000",
]);

export interface ErrorInit {
  readonly code?: string;
  readonly diagnostics?: readonly Diagnostic[];
  readonly transient?: boolean;
  readonly cause?: unknown;
  /** For binding errors: the parameter's name. */
  readonly parameter?: string | null;
}

/** The base of every VDBC error: a five-character code, its category, the transient flag and the diagnostics. */
export class VdbcError extends Error {
  readonly code: string;
  readonly category: ErrorCategory;
  readonly transient: boolean;
  readonly diagnostics: readonly Diagnostic[];
  /** For binding errors (VB), the parameter's name; null otherwise. */
  readonly parameter: string | null;

  constructor(message?: string, init: ErrorInit = {}) {
    super(message ?? "", init.cause === undefined ? undefined : { cause: init.cause });
    const code = init.code ?? "VI000";
    this.code = code;
    this.category = CATEGORY[code.slice(0, 2)] ?? "internal";
    this.transient = init.transient ?? TRANSIENT.has(code);
    this.diagnostics = init.diagnostics && init.diagnostics.length > 0
      ? [...init.diagnostics] : [new Diagnostic("error", code, code, "planner", message ?? "")];
    this.parameter = init.parameter ?? null;
    this.name = new.target.name;
  }
}

/** VP, VV, and VC raised by prepare. */
export class PrepareError extends VdbcError {}
/** VC raised at execution, including the pre-flight check. */
export class CapabilityError extends VdbcError {}
/** VB001 to VB005. */
export class BindingError extends VdbcError {}
/** VE; the vendor's data in diagnostics[0].vendor and the vendor's exception as `cause`. */
export class VendorError extends VdbcError {}
/** VN. */
export class ConnectionError extends VdbcError {}
/** VT. */
export class TimeoutError extends VdbcError {}
/** VS. */
export class StateError extends VdbcError {}
/** VI. */
export class InternalError extends VdbcError {}

/** The failure of one statement of a multi-statement execution, with the results that completed. The failure is `cause`. */
export class ExecutionError extends VdbcError {
  readonly failedIndex: number;
  readonly failedLabel: string | null;
  readonly completed: readonly StatementResult[];

  constructor(message?: string, init: ErrorInit & {
    readonly failedIndex?: number; readonly failedLabel?: string | null; readonly completed?: readonly StatementResult[];
  } = {}) {
    super(message, init);
    this.failedIndex = init.failedIndex ?? 0;
    this.failedLabel = init.failedLabel ?? null;
    this.completed = [...(init.completed ?? [])];
  }
}

/** The class SPEC 8.3 and 11 give a code (TypeScript has one binding class, BindingError, for VB001 to VB005). */
export function errorClass(code: string): new (message?: string, init?: ErrorInit) => VdbcError {
  switch (code.slice(0, 2)) {
    case "VP": case "VV": return PrepareError;
    case "VC": return CapabilityError;
    case "VB": return BindingError;
    case "VE": return VendorError;
    case "VN": return ConnectionError;
    case "VT": return TimeoutError;
    case "VS": return StateError;
    default: return InternalError;
  }
}

export interface StatementRef { readonly index: number; readonly label: string | null; readonly construct: string }

/** An error of the class of `code` with one diagnostic (SPEC 8.1, 8.3). */
export function makeError(code: string, message: string, extra: {
  source?: Source; detail?: string | null; statement?: StatementRef | null; vendor?: VendorDetail | null;
  transient?: boolean; cause?: unknown; parameter?: string | null;
} = {}): VdbcError {
  const statement = extra.statement ?? null;
  const diagnostic = new Diagnostic("error", code, extra.detail ?? code, extra.source ?? "driver", message, {
    statementIndex: statement ? statement.index : null, statementLabel: statement ? statement.label : null,
    construct: statement ? statement.construct : null, vendor: extra.vendor ?? null,
  });
  const Class = errorClass(code);
  return new Class(message, {
    code, diagnostics: [diagnostic], ...(extra.transient === undefined ? {} : { transient: extra.transient }),
    cause: extra.cause, parameter: extra.parameter ?? null,
  });
}
