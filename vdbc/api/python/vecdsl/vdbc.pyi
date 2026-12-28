"""VDBC 0.1 for Python: typing stubs, DB-API flavored.

A direct rendering of SPEC.md. Section numbers in comments refer to SPEC.md, "Dn" names a decision of DECISIONS.md.
Python 3.11 or later (SPEC 5, item 7). No implementation.

Thread safety (SPEC 6.3, item 12): threadsafety is 1, so the module, the registry, the module cache and the toolchain
process are shared by every thread, and a Connection with the PreparedStatement, ExecutionResult and ResultSet objects
it produced is used from one thread at a time. PreparedStatement.cancel is the one method another thread may call.
The asynchronous facade is vecdsl.aio (SPEC 11, D4).
"""

from __future__ import annotations

import enum
import os
from collections.abc import Callable, Iterator, Mapping, Sequence
from types import TracebackType
from typing import Any, Literal, overload

# ---------------------------------------------------------------- module globals (SPEC 11, PEP 249)

apilevel: Literal["vdbc-0.1"]
threadsafety: Literal[1]
paramstyle: Literal["named"]

JsonValue = Any
"""A JSON value: None, bool, int, float, str, list of JSON values, or dict of str to JSON value."""

# ---------------------------------------------------------------- enumerations


class Severity(enum.Enum):
    ERROR = "error"
    WARNING = "warning"
    INFORMATION = "information"


class CoverageStatus(enum.Enum):
    """The statuses of COVERAGE.md and the coverage index (SPEC 2)."""

    NATIVE = "native"
    CONCEALED = "concealed"
    UNSUPPORTED = "unsupported"
    NOT_APPLICABLE = "not-applicable"


class Pending(enum.Enum):
    NONE = "none"
    PART = "part"
    CONSTRUCT = "construct"


class ResultKind(enum.Enum):
    """SPEC 6.5."""

    ROWS = "ROWS"
    COUNT = "COUNT"
    VALUE = "VALUE"
    DONE = "DONE"
    BATCH = "BATCH"
    SKIPPED = "SKIPPED"


class ParamType(enum.Enum):
    """EParamType of the IR schema (SPEC 6.4)."""

    VECTOR = "vector"
    SPARSE_VECTOR = "sparse_vector"
    MULTI_VECTOR = "multi_vector"
    TEXT = "text"
    INT = "int"
    FLOAT = "float"
    BOOL = "bool"
    STRING_LIST = "string_list"
    RECORDS = "records"
    JSON = "json"


class Conformance(enum.Enum):
    """SPEC 4."""

    CORE = "VDBC Core"
    EXECUTE = "VDBC Execute"
    CONFORMANT = "VDBC Conformant"


class OnError(enum.Enum):
    """SPEC 6.4, Execution, item 5 (D5). CONTINUE is allowed for read-only programs only."""

    STOP = "stop"
    CONTINUE = "continue"


class ConcealedPolicy(enum.Enum):
    """SPEC 6.4, Rejection (D9). Default ALLOW: concealed constructs appear in the provenance only."""

    ALLOW = "allow"
    WARN = "warn"
    DENY = "deny"


# ---------------------------------------------------------------- value objects


class SparseVector:
    indices: Sequence[int]
    values: Sequence[float]
    def __init__(self, indices: Sequence[int], values: Sequence[float]) -> None: ...


class SourceRange:
    """1-based line and column as `vecdsl check` prints them; offset and length in UTF-16 code units (SPEC 8.1)."""

    offset: int
    length: int
    line: int
    column: int
    end_line: int
    end_column: int


class CoverageRow:
    """One row of a vendor's coverage index (SPEC 2, 6.7)."""

    vendor: str
    construct: str
    status: CoverageStatus
    pending: Pending
    reason: str | None
    reference: str | None
    calls: Mapping[Literal["python", "typescript", "java"], str]
    index_source: str
    index_sha256: str


class VendorDetail:
    """The vendor's own error data, preserved (SPEC 8.3)."""

    code: str | None
    message: str
    exception_type: str


class Diagnostic:
    """SPEC 8.1."""

    severity: Severity
    code: str
    detail: str | None
    source: Literal["parser", "linker", "validator", "coverage", "planner", "binder", "driver", "vendor"]
    message: str
    statement_index: int | None
    statement_label: str | None
    construct: str | None
    ir_path: str | None
    range: SourceRange | None
    coverage: CoverageRow | None
    vendor: VendorDetail | None
    def to_ir_diagnostic(self) -> dict[str, JsonValue]:
        """Projection 1 of SPEC 8.1: severity, code (from detail), message, line, column."""
    def to_lsp_diagnostic(self) -> dict[str, JsonValue]:
        """Projection 2 of SPEC 8.1."""


class ProvenanceEntry:
    """SPEC 6.7."""

    construct: str
    ir_path: str
    range: SourceRange | None
    status: CoverageStatus
    pending: Pending
    reason: str | None
    reference: str | None
    calls: Mapping[Literal["python", "typescript", "java"], str]
    coverage: CoverageRow


class ParameterInfo:
    name: str
    type: ParamType
    has_default: bool
    default: JsonValue
    """The declared default, or None when has_default is False."""


class StatementInfo:
    index: int
    label: str | None
    construct: str
    """The class row id, for example 'Method VectorSearch'."""
    kind: ResultKind
    parameters: Sequence[str]
    """Names of the parameters the statement reads."""
    findings: Sequence[Diagnostic]
    provenance: Sequence[ProvenanceEntry]


class ScoreInfo:
    """The statement's $norm.score and metric in force (SPEC 6.6, item 2)."""

    form: Literal["similarity", "native"] | None
    higher_is_better: bool | None
    range: tuple[float | None, float | None] | None
    """None when unbounded, unknown or native; a None end is an infinite bound."""
    metric: str | None


class ColumnInfo:
    name: str
    type: str


class Hit:
    """SPEC 6.6, item 1."""

    key: str | int
    key_field: str
    score: float | None
    native_score: float | None
    """Set exactly when prepare requested it and the driver declares features().native_score (SPEC 6.6, item 2, D8)."""
    fields: Mapping[str, JsonValue]
    vectors: Mapping[str, Sequence[float]] | None
    highlight: JsonValue
    explanation: JsonValue


class Group:
    value: JsonValue
    hits: Sequence[Hit]


# ---------------------------------------------------------------- capabilities (SPEC 7)


class SdkInfo:
    package: str
    installed: str | None
    supported: str
    """The PEP 440 range the generated code pins, for example 'duckdb>=2.0.0,<2.1'."""


class Versions:
    """SPEC 7.1."""

    vdbc: str
    core: str
    toolchain: str
    vecdsl_range: str
    ir: str
    host: str
    """The Python runtime version (SPEC 6.3, item 11)."""
    driver: str | None
    sdk: SdkInfo | None
    server: str | None


class CoverageSummary:
    vendor: str
    source: str
    sha256: str
    rows: int
    by_status: Mapping[CoverageStatus, int]
    pending: int


class DriverFeatures:
    """SPEC 7.4. In 0.1 transactions is "none" (D6), streaming is False (D7) and native_score is False unless the
    driver declares it (D8)."""

    transactions: Literal["none", "connection"]
    native_score: bool
    streaming: bool
    cancel: bool
    timeout: Literal["vendor", "core"]
    async_style: Literal["native", "executor", "none"]
    windowed_totals: bool
    session_settings: Sequence[str]


class StatementReport:
    index: int
    label: str | None
    construct: str
    runnable: bool
    native: Sequence[CoverageRow]
    concealed: Sequence[CoverageRow]
    unsupported: Sequence[CoverageRow]
    pending: Sequence[CoverageRow]
    not_applicable: Sequence[CoverageRow]
    diagnostics: Sequence[Diagnostic]


class ProgramReport:
    """The answer to 'can this program run here, and how' (SPEC 7.3)."""

    target: str
    runnable: bool
    diagnostics: Sequence[Diagnostic]
    statements: Sequence[StatementReport]


class Capabilities:
    def target(self) -> str: ...
    def versions(self) -> Versions: ...
    def coverage(self) -> CoverageSummary: ...
    def status(self, construct: str) -> CoverageRow | None: ...
    def rows(self, *, status: CoverageStatus | Literal["pending"] | None = None, prefix: str | None = None) -> list[CoverageRow]: ...
    def check(self, program: str | PreparedProgram) -> ProgramReport: ...
    def features(self) -> DriverFeatures | None:
        """None at level VDBC Core, where no vendor driver is installed."""


# ---------------------------------------------------------------- prepared programs and statements (SPEC 6.4)


class PreparedProgram:
    """A prepared program that can be inspected but not executed (detached preparation, SPEC 6.1, item 5)."""

    @property
    def target(self) -> str: ...
    @property
    def text(self) -> str | None: ...
    def diagnostics(self) -> list[Diagnostic]: ...
    def ir(self) -> dict[str, JsonValue]:
        """The IR document (vecdsl-ir 1.0)."""
    def parameters(self) -> list[ParameterInfo]: ...
    def statements(self) -> list[StatementInfo]: ...
    def statement(self, selector: str | int) -> StatementInfo: ...
    def columns(self, selector: str | int) -> list[ColumnInfo]: ...
    def report(self) -> ProgramReport: ...


class PreparedStatement(PreparedProgram):
    def bind(self, name: str, value: Any) -> PreparedStatement:
        """Bind a value to $name. Raises BindingError (VB001 unknown name, VB002 type, VB005 dimension)."""
    def bind_all(self, parameters: Mapping[str, Any]) -> PreparedStatement: ...
    def clear_bindings(self) -> None: ...
    def set_timeout(self, milliseconds: int | None) -> None: ...
    def set_max_rows(self, rows: int | None) -> None:
        """Caps the rows of a scroll statement (SPEC 6.6, item 4, D7)."""
    def cancel(self) -> None:
        """May be called from another thread; raises CapabilityError (VC007) when the driver cannot cancel."""
    @overload
    def execute(self, statement: None = None, parameters: Mapping[str, Any] | None = None, *, on_error: OnError = ...) -> ExecutionResult:
        """Run every statement in document order after the pre-flight check, stopping at the first failure with
        ExecutionError (SPEC 6.4, Execution, D5). on_error=CONTINUE is refused with VC007 unless the program is read-only."""
    @overload
    def execute(self, statement: str | int, parameters: Mapping[str, Any] | None = None, *, on_error: OnError = ...) -> StatementResult:
        """Run one statement, selected by label or 0-based index, after the pre-flight check."""
    def close(self) -> None: ...
    def __enter__(self) -> PreparedStatement: ...
    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None) -> None: ...


# ---------------------------------------------------------------- results (SPEC 6.5, 6.6)


class ResultSet:
    """The rows of one ROWS result, materialized when the statement returned (SPEC 6.6, D7)."""

    fetch_size: int
    """A hint, as in JDBC."""
    def score_info(self) -> ScoreInfo: ...
    def columns(self) -> list[ColumnInfo]: ...
    def row_count(self) -> int:
        """Number of rows, known once the statement returned (PEP 249 rowcount)."""
    def next(self) -> Hit | None: ...
    def fetch_many(self, size: int | None = None) -> list[Hit]: ...
    def fetch_all(self) -> list[Hit]: ...
    def groups(self) -> list[Group] | None: ...
    def total(self) -> int | None: ...
    def aggregations(self) -> Mapping[str, JsonValue] | None: ...
    def close(self) -> None: ...
    def __iter__(self) -> Iterator[Hit]: ...


class StatementResult:
    @property
    def index(self) -> int: ...
    @property
    def label(self) -> str | None: ...
    @property
    def construct(self) -> str: ...
    @property
    def kind(self) -> ResultKind: ...
    @property
    def provenance(self) -> Sequence[ProvenanceEntry]: ...
    @property
    def elapsed_ms(self) -> float: ...
    def rows(self) -> ResultSet:
        """kind ROWS; raises StateError otherwise."""
    def count(self) -> int:
        """kind COUNT: the primary count."""
    def counts(self) -> Mapping[str, int]:
        """kind COUNT: every named count the target reports, for example {'insert_count': 4}."""
    def generated_keys(self) -> Sequence[str | int]:
        """kind COUNT: the keys the target gave the records of an insert into an auto-id collection, in the order of the
        records; empty for every other write (SPEC 6.5)."""
    def value(self) -> JsonValue:
        """kind VALUE."""
    def applied(self) -> bool | None:
        """kind DONE."""
    def details(self) -> Mapping[str, JsonValue]:
        """kind DONE."""
    def items(self) -> Sequence[StatementResult]:
        """kind BATCH."""
    def skipped_reason(self) -> str:
        """kind SKIPPED."""


class ExecutionEntry:
    """One position of an execution run with on_error=CONTINUE: a result or an error (SPEC 6.5)."""

    index: int
    label: str | None
    result: StatementResult | None
    error: Error | None
    def failed(self) -> bool: ...


class ExecutionResult:
    def next_result(self) -> StatementResult | None:
        """The counterpart of JDBC getMoreResults, ODBC SQLMoreResults and DB-API nextset. Raises the entry's error
        when the position holds one (on_error=CONTINUE)."""
    def results(self) -> list[StatementResult]: ...
    def entries(self) -> list[ExecutionEntry]:
        """Every position, result or error, in statement order."""
    def __getitem__(self, selector: str | int) -> StatementResult: ...
    def __iter__(self) -> Iterator[StatementResult]: ...


# ---------------------------------------------------------------- connection, driver, registry (SPEC 6.1 to 6.3)


class Driver:
    def vendor(self) -> str: ...
    def version(self) -> str: ...
    def vdbc_version(self) -> str: ...
    def vecdsl_range(self) -> str: ...
    def sdk(self) -> SdkInfo: ...
    def conformance(self) -> Conformance: ...
    def features(self) -> DriverFeatures: ...
    def accepts(self, url: str) -> bool: ...


class Connection:
    def target(self) -> str: ...
    def capabilities(self) -> Capabilities: ...
    def prepare(self, text: str, *, concealed: ConcealedPolicy = ..., native_score: bool = False) -> PreparedStatement:
        """SPEC 6.4. Raises PrepareError when the program has an error (the editor's errors, plus VC004). The first
        prepare of the process starts the toolchain process (SPEC 3.2, D15). native_score=True raises CapabilityError
        (VC007) when the driver does not declare the feature (D8)."""
    def prepare_ir(self, document: Mapping[str, JsonValue], *, concealed: ConcealedPolicy = ..., native_score: bool = False) -> PreparedStatement: ...
    def execute(self, text: str, parameters: Mapping[str, Any] | None = None) -> ExecutionResult: ...
    def commit(self) -> None:
        """No operation: a connection is always in autocommit mode (SPEC 6.3, item 8, D6)."""
    def rollback(self) -> None:
        """Raises CapabilityError (VC007): autocommit only in 0.1 (SPEC 6.3, item 8, D6)."""
    def is_valid(self, timeout_ms: int | None = None) -> bool: ...
    def unwrap(self) -> Any:
        """The vendor client."""
    def add_listener(self, listener: Listener) -> None: ...
    def close(self) -> None: ...
    @property
    def closed(self) -> bool: ...
    def __enter__(self) -> Connection: ...
    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None) -> None: ...


class ToolchainOptions:
    """Core options (SPEC 6.1, item 6; D1, D15). They apply to the whole process on first use."""

    command: Sequence[str] | None
    """The command that starts the toolchain process (`vecdsl serve`); None for the vecdsl launcher on the PATH."""
    start_timeout_ms: int
    cache_dir: str | None
    """The content-addressed module cache (SPEC 3.1, item 3); None for the per-user cache directory."""
    aot_dir: str | None
    """A directory of ahead-of-time generated modules with manifests (SPEC 3.1, item 4); None for none."""
    def __init__(
        self,
        *,
        command: Sequence[str] | None = None,
        start_timeout_ms: int = ...,
        cache_dir: str | None = None,
        aot_dir: str | None = None,
    ) -> None: ...


def connect(
    url: str,
    *,
    options: Mapping[str, Any] | None = None,
    env: Callable[[str], str | None] | None = None,
    toolchain: ToolchainOptions | None = None,
) -> Connection:
    """Open a connection that owns its vendor client, from `vecdsl:<vendor>:<vendor-part>` (SPEC 6.1, item 4).

    Options may name environment variables (for example apiKeyEnv) but never carry secret values (SPEC 10).
    `env` resolves env("V") references and named variables; the default is os.environ.get.
    """


def wrap(
    client: Any,
    target: str,
    *,
    options: Mapping[str, Any] | None = None,
    env: Callable[[str], str | None] | None = None,
    toolchain: ToolchainOptions | None = None,
) -> Connection:
    """Open a connection over the application's vendor client, which the connection does not own (SPEC 6.3, item 2)."""


def prepare(text: str, target: str, *, toolchain: ToolchainOptions | None = None) -> PreparedProgram:
    """Detached preparation (SPEC 6.1, item 7): diagnostics, IR, parameters, provenance and report, no execution."""


def prepare_ir(document: Mapping[str, JsonValue], target: str, *, toolchain: ToolchainOptions | None = None) -> PreparedProgram:
    """Detached preparation of an IR document (SPEC 6.4): the same result as `prepare` for the text of the same program;
    for tools that produce IR, such as the generated builders (vdbc/BUILDERS.md)."""


def capabilities(target: str) -> Capabilities:
    """Capabilities without a connection, at level VDBC Core (SPEC 7)."""


def drivers() -> list[Driver]:
    """Drivers found through the entry point group 'vecdsl.drivers' (SPEC 6.1, item 1, D11)."""


def driver(vendor: str) -> Driver: ...


def add_listener(listener: Listener) -> None:
    """Register an instrumentation listener for every connection of the process (SPEC 13, D13). The core has no
    OpenTelemetry dependency; the adapter is the separate distribution vecdsl-otel."""


# ---------------------------------------------------------------- instrumentation (SPEC 13)


class Event:
    name: Literal[
        "prepare.start", "prepare.end", "execute.start", "statement.end", "error", "connection.open", "connection.close",
        "toolchain.start", "toolchain.exit",
    ]
    timestamp_ns: int
    target: str
    program_sha256: str | None
    program_text: str | None
    """Only when the listener was created with include_program_text=True."""
    statement_index: int | None
    construct: str | None
    kind: ResultKind | None
    size: int | None
    duration_ms: float | None
    codes: Sequence[str]
    label: str | None
    """statement.end: the statement's label (SPEC 13, item 5)."""
    outcome: Literal["ok", "failed", "skipped", "refused"] | None
    """statement.end: what became of the statement."""
    provenance: Mapping[str, int] | None
    """statement.end: how many of the statement's constructs are native and how many concealed."""
    calls: Sequence[str]
    """statement.end: the calls the coverage rows of the statement name for the host (documented, not observed)."""
    cache: Literal["hit", "miss", "aot"] | None
    """prepare.end: where the generated module came from."""
    driver: str | None
    """connection.open: the driver's distribution name; never the URL or a host name."""
    driver_version: str | None
    transient: bool | None
    """error, and statement.end of a failed statement."""
    vendor_error_type: str | None
    """The vendor exception's type; the vendor's message is never recorded."""
    vendor_error_code: str | None


class Listener:
    include_program_text: bool
    def on_event(self, event: Event) -> None: ...


RECORDER_FORMAT: int
"""The value of `v` on every recorded line (SPEC 13, item 5)."""


class JsonLinesRecorder(Listener):
    """The opt-in JSON Lines recorder (SPEC 13, item 5): one object per event and line with `v`, `session` and `seq`.
    Registered with add_listener or by the environment variable VECDSL_EVENTS; program text only with
    include_program_text=True."""

    def __init__(self, path: str | os.PathLike[str], include_program_text: bool = False) -> None: ...
    @property
    def path(self) -> str: ...
    def on_event(self, event: Event) -> None: ...


# ---------------------------------------------------------------- exceptions (SPEC 8.3, 11; DB-API names as bases)


class Warning(Exception): ...


class Error(Exception):
    code: str
    category: Literal["parse", "validation", "capability", "binding", "vendor", "connection", "timeout", "state", "internal"]
    transient: bool
    diagnostics: Sequence[Diagnostic]


class InterfaceError(Error): ...
class DatabaseError(Error): ...
class DataError(DatabaseError): ...
class OperationalError(DatabaseError): ...
class IntegrityError(DatabaseError): ...
class InternalError(DatabaseError): ...
class ProgrammingError(DatabaseError): ...
class NotSupportedError(DatabaseError): ...


class PrepareError(ProgrammingError):
    """VP, VV, and VC raised by prepare."""


class CapabilityError(NotSupportedError):
    """VC raised at execution, including the pre-flight check."""


class BindingError(ProgrammingError):
    """VB001, VB003, VB004."""


class BindingDataError(DataError):
    """VB002, VB005."""


class VendorError(DatabaseError):
    """VE000, VE001, VE003; the vendor's data in diagnostics[0].vendor and as __cause__."""


class VendorConflictError(IntegrityError):
    """VE002."""


class VdbcConnectionError(OperationalError):
    """VN. The only exported name for this class: no ConnectionError alias, which would shadow the built-in (D14)."""


class VdbcTimeoutError(OperationalError):
    """VT. The only exported name for this class: no TimeoutError alias (D14)."""


class StateError(InterfaceError):
    """VS."""


class DriverInternalError(InternalError):
    """VI."""


class ExecutionError(Error):
    """The failure of one statement of a multi-statement execution, with the results that completed (SPEC 6.4,
    Execution, item 4, D5). The failure is __cause__."""

    failed_index: int
    failed_label: str | None
    completed: Sequence[StatementResult]
