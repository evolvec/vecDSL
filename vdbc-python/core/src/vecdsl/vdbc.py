"""VDBC 0.1 for Python: the core, levels VDBC Core and VDBC Execute.

The registry, connections, the preparation pipeline (through the toolchain process), parameter metadata and binding,
the pre-flight check, capabilities from the shipped coverage index, provenance, diagnostics, the error taxonomy and the
instrumentation events. With a vendor driver installed (entry point group `vecdsl.drivers`), a connection loads the
generated module of each prepared program, plans its statements, hands the plans to the driver through the SPI and
normalizes the raw results (SPEC 3.1, 6.4 to 6.7, 9). Without a driver, `execute` runs the pre-flight check and then
raises VC005 (level VDBC Core), as before.

Thread safety: threadsafety is 1. The module, the registry, the module cache and the toolchain process are shared by
every thread; a Connection and the objects it produced are used from one thread at a time.
"""

from __future__ import annotations

import enum
import hashlib
import json
import math
import os
import platform
import re
import secrets
import struct
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from importlib import metadata
from pathlib import Path
from types import TracebackType
from typing import Any, Literal, Self, TypeVar, cast, overload

from . import _cache, _coverage, _deadline, _ir, _load
from ._toolchain import BRIDGE, DEADLINE_DETAIL, DEFAULT_START_TIMEOUT_MS, Settings, ToolchainFailure

# ---------------------------------------------------------------- module globals

apilevel: Literal["vdbc-0.1"] = "vdbc-0.1"
threadsafety: Literal[1] = 1
paramstyle: Literal["named"] = "named"

JsonValue = Any
"""A JSON value: None, bool, int, float, str, list of JSON values, or dict of str to JSON value."""

_VDBC_VERSION = "0.1"
_VECDSL_RANGE = ">=1.0,<2.0"
_IR_VERSION = "1.0"
"""The IR version the core reports before the toolchain answered; the core reads every IR 1.x (>=1.0,<2.0)."""
_TOOLCHAIN_IR: list[str] = []
"""The IR version the running toolchain writes, once its `initialize` answer was accepted."""
_HOST = "python"
_LOCK = threading.RLock()
_PREPARE_LOCK = threading.Lock()


def _core_version() -> str:
    try:
        return metadata.version("vecdsl")
    except metadata.PackageNotFoundError:
        return "0.2.0"


def _in_range(version: str) -> bool:
    """Whether a vecDSL or IR version `x.y` lies in the core's range >=1.0,<2.0."""
    match = re.fullmatch(r"(\d+)\.(\d+)(?:\.\d+)?", version.strip())
    if not match:
        return False
    major, minor = int(match.group(1)), int(match.group(2))
    return (major, minor) >= (1, 0) and major < 2


_T = TypeVar("_T")


def _new(cls: type[_T]) -> _T:
    """An instance without running __init__: the API objects are built by the core, not by applications."""
    return cls.__new__(cls)


# ---------------------------------------------------------------- enumerations


class Severity(enum.Enum):
    ERROR = "error"
    WARNING = "warning"
    INFORMATION = "information"


class CoverageStatus(enum.Enum):
    """The statuses of COVERAGE.md and the coverage index."""

    NATIVE = "native"
    CONCEALED = "concealed"
    UNSUPPORTED = "unsupported"
    NOT_APPLICABLE = "not-applicable"


class Pending(enum.Enum):
    NONE = "none"
    PART = "part"
    CONSTRUCT = "construct"


class ResultKind(enum.Enum):
    ROWS = "ROWS"
    COUNT = "COUNT"
    VALUE = "VALUE"
    DONE = "DONE"
    BATCH = "BATCH"
    SKIPPED = "SKIPPED"


class ParamType(enum.Enum):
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
    CORE = "VDBC Core"
    EXECUTE = "VDBC Execute"
    CONFORMANT = "VDBC Conformant"


class OnError(enum.Enum):
    """CONTINUE is allowed for read-only programs only."""

    STOP = "stop"
    CONTINUE = "continue"


class ConcealedPolicy(enum.Enum):
    """Default ALLOW: concealed constructs appear in the provenance only."""

    ALLOW = "allow"
    WARN = "warn"
    DENY = "deny"


# ---------------------------------------------------------------- value objects


class SparseVector:
    def __init__(self, indices: Sequence[int], values: Sequence[float]) -> None:
        self.indices = indices
        self.values = values

    def __repr__(self) -> str:
        return f"SparseVector(indices={list(self.indices)!r}, values={list(self.values)!r})"

    def __eq__(self, other: object) -> bool:
        return (isinstance(other, SparseVector) and list(self.indices) == list(other.indices)
                and list(self.values) == list(other.values))

    __hash__ = None  # type: ignore[assignment]


class SourceRange:
    """1-based line and column as `vecdsl check` prints them; offset and length in UTF-16 code units."""

    def _init(self, offset: int, length: int, line: int, column: int, end_line: int, end_column: int) -> Self:
        self.offset = offset
        self.length = length
        self.line = line
        self.column = column
        self.end_line = end_line
        self.end_column = end_column
        return self

    def __repr__(self) -> str:
        return (f"SourceRange(offset={self.offset}, length={self.length}, line={self.line}, column={self.column}, "
                f"end_line={self.end_line}, end_column={self.end_column})")


class CoverageRow:
    """One row of a vendor's coverage index."""

    def _init(self, vendor: str, construct: str, status: CoverageStatus, pending: Pending, reason: str | None,
                 reference: str | None, calls: Mapping[Literal["python", "typescript", "java"], str],
                 index_source: str, index_sha256: str) -> Self:
        self.vendor = vendor
        self.construct = construct
        self.status = status
        self.pending = pending
        self.reason = reason
        self.reference = reference
        self.calls = calls
        self.index_source = index_source
        self.index_sha256 = index_sha256
        return self

    def _as_json(self) -> dict[str, JsonValue]:
        return {"vendor": self.vendor, "construct": self.construct, "status": self.status.value,
                "pending": self.pending.value, "reason": self.reason, "reference": self.reference,
                "sha256": self.index_sha256}

    def __repr__(self) -> str:
        return f"CoverageRow({self.vendor!r}, {self.construct!r}, {self.status.value}, pending {self.pending.value})"


class VendorDetail:
    """The vendor's own error data, preserved."""

    def _init(self, code: str | None, message: str, exception_type: str) -> Self:
        self.code = code
        self.message = message
        self.exception_type = exception_type
        return self


_Source = Literal["parser", "linker", "validator", "coverage", "planner", "binder", "driver", "vendor"]
_LSP_SEVERITY = {Severity.ERROR: 1, Severity.WARNING: 2, Severity.INFORMATION: 3}


class Diagnostic:
    """One finding of preparation or execution."""

    def _init(self, severity: Severity, code: str, detail: str | None, source: _Source, message: str, *,
                 statement_index: int | None = None, statement_label: str | None = None,
                 construct: str | None = None, ir_path: str | None = None, range: SourceRange | None = None,
                 coverage: CoverageRow | None = None, vendor: VendorDetail | None = None) -> Self:
        self.severity = severity
        self.code = code
        self.detail = detail if detail is not None else code
        self.source: _Source = source
        self.message = message
        self.statement_index = statement_index
        self.statement_label = statement_label
        self.construct = construct
        self.ir_path = ir_path
        self.range = range
        self.coverage = coverage
        self.vendor = vendor
        return self

    def to_ir_diagnostic(self) -> dict[str, JsonValue]:
        """Projection 1: severity, code (from detail), message, line, column."""
        return {"severity": self.severity.value, "code": self.detail, "message": self.message,
                "line": self.range.line if self.range else None, "column": self.range.column if self.range else None}

    def to_lsp_diagnostic(self) -> dict[str, JsonValue]:
        """Projection 2: an LSP Diagnostic with a zero-based range, the detail as code and the VDBC data."""
        if self.range is not None:
            start = {"line": self.range.line - 1, "character": self.range.column - 1}
            end = {"line": self.range.end_line - 1, "character": self.range.end_column - 1}
        else:
            start = end = {"line": 0, "character": 0}
        return {"range": {"start": start, "end": end}, "severity": _LSP_SEVERITY[self.severity],
                "code": self.detail, "source": "vecdsl", "message": self.message,
                "data": {"vdbc": self.code, "construct": self.construct,
                         "coverage": self.coverage._as_json() if self.coverage else None}}

    def __repr__(self) -> str:
        where = f" {self.range.line}:{self.range.column}" if self.range else ""
        return f"Diagnostic({self.severity.value} {self.code} {self.detail}{where}: {self.message})"


class ProvenanceEntry:
    def _init(self, construct: str, ir_path: str, range: SourceRange | None, status: CoverageStatus,
                 pending: Pending, reason: str | None, reference: str | None,
                 calls: Mapping[Literal["python", "typescript", "java"], str], coverage: CoverageRow,
                 generation_pending: bool = False) -> Self:
        self.construct = construct
        self.ir_path = ir_path
        self.range = range
        self.status = status
        self.pending = pending
        self.reason = reason
        self.reference = reference
        self.calls = calls
        self.coverage = coverage
        self._generation_pending = generation_pending
        return self

    def __repr__(self) -> str:
        return f"ProvenanceEntry({self.construct!r}, {self.status.value})"


class ParameterInfo:
    def _init(self, name: str, type: ParamType, has_default: bool, default: JsonValue) -> Self:
        self.name = name
        self.type = type
        self.has_default = has_default
        self.default = default
        return self

    def __repr__(self) -> str:
        return f"ParameterInfo({self.name!r}, {self.type.value}, has_default={self.has_default})"


class StatementInfo:
    def _init(self, index: int, label: str | None, construct: str, kind: ResultKind, parameters: Sequence[str],
                 findings: Sequence[Diagnostic], provenance: Sequence[ProvenanceEntry]) -> Self:
        self.index = index
        self.label = label
        self.construct = construct
        self.kind = kind
        self.parameters = parameters
        self.findings = findings
        self.provenance = provenance
        return self

    def __repr__(self) -> str:
        return f"StatementInfo({self.index}, {self.label!r}, {self.construct!r}, {self.kind.value})"


class ScoreInfo:
    def _init(self, form: Literal["similarity", "native"] | None, higher_is_better: bool | None,
                 range: tuple[float | None, float | None] | None, metric: str | None) -> Self:
        self.form = form
        self.higher_is_better = higher_is_better
        self.range = range
        self.metric = metric
        return self


class ColumnInfo:
    def _init(self, name: str, type: str) -> Self:
        self.name = name
        self.type = type
        return self

    def __repr__(self) -> str:
        return f"ColumnInfo({self.name!r}, {self.type!r})"


class Hit:
    def _init(self, key: str | int, key_field: str, score: float | None, native_score: float | None,
                 fields: Mapping[str, JsonValue], vectors: Mapping[str, Sequence[float]] | None = None,
                 highlight: JsonValue = None, explanation: JsonValue = None) -> Self:
        self.key = key
        self.key_field = key_field
        self.score = score
        self.native_score = native_score
        self.fields = fields
        self.vectors = vectors
        self.highlight = highlight
        self.explanation = explanation
        return self


class Group:
    def _init(self, value: JsonValue, hits: Sequence[Hit]) -> Self:
        self.value = value
        self.hits = hits
        return self


# ---------------------------------------------------------------- capabilities


class SdkInfo:
    def _init(self, package: str, installed: str | None, supported: str) -> Self:
        self.package = package
        self.installed = installed
        self.supported = supported
        return self


class Versions:
    def _init(self, vdbc: str, core: str, toolchain: str, vecdsl_range: str, ir: str, host: str,
                 driver: str | None, sdk: SdkInfo | None, server: str | None) -> Self:
        self.vdbc = vdbc
        self.core = core
        self.toolchain = toolchain
        self.vecdsl_range = vecdsl_range
        self.ir = ir
        self.host = host
        self.driver = driver
        self.sdk = sdk
        self.server = server
        return self


class CoverageSummary:
    def _init(self, vendor: str, source: str, sha256: str, rows: int, by_status: Mapping[CoverageStatus, int],
                 pending: int) -> Self:
        self.vendor = vendor
        self.source = source
        self.sha256 = sha256
        self.rows = rows
        self.by_status = by_status
        self.pending = pending
        return self


class DriverFeatures:
    def _init(self, transactions: Literal["none", "connection"] = "none", native_score: bool = False,
                 streaming: bool = False, cancel: bool = False, timeout: Literal["vendor", "core"] = "core",
                 async_style: Literal["native", "executor", "none"] = "executor", windowed_totals: bool = True,
                 session_settings: Sequence[str] = ()) -> Self:
        self.transactions = transactions
        self.native_score = native_score
        self.streaming = streaming
        self.cancel = cancel
        self.timeout = timeout
        self.async_style = async_style
        self.windowed_totals = windowed_totals
        self.session_settings = session_settings
        return self


class StatementReport:
    def _init(self, index: int, label: str | None, construct: str, runnable: bool, native: Sequence[CoverageRow],
                 concealed: Sequence[CoverageRow], unsupported: Sequence[CoverageRow], pending: Sequence[CoverageRow],
                 not_applicable: Sequence[CoverageRow], diagnostics: Sequence[Diagnostic]) -> Self:
        self.index = index
        self.label = label
        self.construct = construct
        self.runnable = runnable
        self.native = native
        self.concealed = concealed
        self.unsupported = unsupported
        self.pending = pending
        self.not_applicable = not_applicable
        self.diagnostics = diagnostics
        return self


class ProgramReport:
    def _init(self, target: str, runnable: bool, diagnostics: Sequence[Diagnostic],
                 statements: Sequence[StatementReport]) -> Self:
        self.target = target
        self.runnable = runnable
        self.diagnostics = diagnostics
        self.statements = statements
        return self


def _row(index: _coverage.Index, row: _coverage.Row) -> CoverageRow:
    calls = cast(Mapping[Literal["python", "typescript", "java"], str],
                 {k: v for k, v in row.calls.items() if k in ("python", "typescript", "java")})
    return _new(CoverageRow)._init(row.vendor, row.construct, CoverageStatus(row.status), Pending(row.pending), row.reason,
                       row.reference, calls, index.source, index.source_sha256)


def _index(target: str) -> _coverage.Index:
    try:
        return _coverage.load(target)
    except KeyError:
        raise CapabilityError(f"no vendor {target!r}: the core has a coverage index for "
                              f"{', '.join(_coverage.vendors())}", _code="VC005") from None


class Capabilities:
    """What a target can do, from the coverage index the core ships (and, for programs, from preparation)."""

    def _init(self, target: str, driver: Driver | None = None, session: Any = None) -> Self:
        self._target = target
        self._index = _index(target)
        self._driver = driver
        self._session = session
        self._rows: list[CoverageRow] | None = None
        return self

    def target(self) -> str:
        return self._target

    def versions(self) -> Versions:
        toolchain = _toolchain_initialize()
        driver = self._driver
        server = driver._server_version(self._session) if driver is not None and self._session is not None else None
        return _new(Versions)._init(_VDBC_VERSION, _core_version(), str(toolchain.get("toolchain")), _VECDSL_RANGE,
                                    _TOOLCHAIN_IR[0] if _TOOLCHAIN_IR else _IR_VERSION, platform.python_version(),
                                    driver.version() if driver else None, driver.sdk() if driver else None, server)

    def _all(self) -> list[CoverageRow]:
        if self._rows is None:
            self._rows = [_row(self._index, row) for row in self._index.rows]
        return self._rows

    def coverage(self) -> CoverageSummary:
        counts = {status: 0 for status in CoverageStatus}
        pending = 0
        for row in self._index.rows:
            if row.pending == Pending.CONSTRUCT.value:
                pending += 1
            else:
                counts[CoverageStatus(row.status)] += 1
        return _new(CoverageSummary)._init(self._index.vendor, self._index.source, self._index.source_sha256,
                               len(self._index.rows), counts, pending)

    def status(self, construct: str) -> CoverageRow | None:
        row = self._index.by_construct.get(construct)
        return _row(self._index, row) if row else None

    def rows(self, *, status: CoverageStatus | Literal["pending"] | None = None,
             prefix: str | None = None) -> list[CoverageRow]:
        found = []
        for row in self._all():
            if status == "pending" and row.pending is Pending.NONE:
                continue
            if isinstance(status, CoverageStatus) and row.status is not status:
                continue
            if prefix is not None and not row.construct.startswith(prefix):
                continue
            found.append(row)
        return found

    def check(self, program: str | PreparedProgram) -> ProgramReport:
        if isinstance(program, PreparedProgram):
            return program.report()
        try:
            prepared = prepare(program, self._target)
        except PrepareError as error:
            return _new(ProgramReport)._init(self._target, False, list(error.diagnostics), [])
        return prepared.report()

    def features(self) -> DriverFeatures | None:
        """None at level VDBC Core, where no vendor driver is installed."""
        return self._driver.features() if self._driver else None


# ---------------------------------------------------------------- instrumentation


_EventName = Literal["prepare.start", "prepare.end", "execute.start", "statement.end", "error", "connection.open",
                     "connection.close", "toolchain.start", "toolchain.exit"]


_Outcome = Literal["ok", "failed", "skipped", "refused"]
_Cache = Literal["hit", "miss", "aot"]


class Event:
    """One instrumentation event (SPEC 13). It never holds bound values, vectors, records, hit keys or fields,
    credentials, environment values, URLs, host names or vendor error messages (SPEC 13, items 3 and 5)."""

    def _init(self, name: _EventName, target: str = "", *, program_sha256: str | None = None,
                 program_text: str | None = None, statement_index: int | None = None, construct: str | None = None,
                 kind: ResultKind | None = None, size: int | None = None, duration_ms: float | None = None,
                 codes: Sequence[str] = (), label: str | None = None, outcome: _Outcome | None = None,
                 provenance: Mapping[str, int] | None = None, calls: Sequence[str] = (), cache: _Cache | None = None,
                 driver: str | None = None, driver_version: str | None = None, transient: bool | None = None,
                 vendor_error_type: str | None = None, vendor_error_code: str | None = None) -> Self:
        self.name: _EventName = name
        self.timestamp_ns = time.time_ns()
        self.target = target
        self.program_sha256 = program_sha256
        self.program_text = program_text
        self.statement_index = statement_index
        self.construct = construct
        self.kind = kind
        self.size = size
        self.duration_ms = duration_ms
        self.codes = codes
        self.label = label
        self.outcome = outcome
        self.provenance = provenance
        self.calls = calls
        self.cache = cache
        self.driver = driver
        self.driver_version = driver_version
        self.transient = transient
        self.vendor_error_type = vendor_error_type
        self.vendor_error_code = vendor_error_code
        return self

    def _as_json(self) -> dict[str, JsonValue]:
        value: dict[str, JsonValue] = {
            "name": self.name, "timestamp_ns": self.timestamp_ns, "target": self.target,
            "program_sha256": self.program_sha256, "program_text": self.program_text,
            "statement_index": self.statement_index, "construct": self.construct,
            "kind": self.kind.value if self.kind else None, "size": self.size, "duration_ms": self.duration_ms,
            "codes": list(self.codes)}
        # the fields of SPEC 13, item 5, only where the event has them
        extra: dict[str, JsonValue] = {
            "label": self.label, "outcome": self.outcome,
            "provenance": dict(self.provenance) if self.provenance is not None else None,
            "calls": list(self.calls) if self.calls else None, "cache": self.cache, "driver": self.driver,
            "driver_version": self.driver_version, "transient": self.transient,
            "vendor_error_type": self.vendor_error_type, "vendor_error_code": self.vendor_error_code}
        value.update({k: v for k, v in extra.items() if v is not None})
        return value


class Listener:
    """Receives the core's events. Program text is included only when include_program_text is True."""

    include_program_text: bool = False

    def on_event(self, event: Event) -> None:
        return None


RECORDER_FORMAT = 1
"""The value of `v` on every line the JSON Lines recorder writes (SPEC 13, item 5)."""

_SESSION = secrets.token_hex(8)
"""A random id per host process: the `session` of every recorded line."""


class JsonLinesRecorder(Listener):
    """The core's opt-in recorder (SPEC 13, item 5): one JSON object per event and line, appended to a local file,
    each with `v` (RECORDER_FORMAT), `session` (a random id per host process) and `seq` (1, 2, ... per recorder).
    Register it with `add_listener` (every connection) or `Connection.add_listener`, or set the environment variable
    `VECDSL_EVENTS` to the file. Program text is written only when this constructor gets include_program_text=True,
    the participant's consent in the study's code; there is no environment variable for it."""

    def __init__(self, path: str | os.PathLike[str], include_program_text: bool = False) -> None:
        self._path = os.fspath(path)
        self.include_program_text = bool(include_program_text)
        self._lock = threading.Lock()
        self._seq = 0

    @property
    def path(self) -> str:
        return self._path

    def on_event(self, event: Event) -> None:
        with self._lock:
            self._seq += 1
            line: dict[str, JsonValue] = {"v": RECORDER_FORMAT, "session": _SESSION, "seq": self._seq}
            line.update(event._as_json())
            with open(self._path, "a", encoding="utf-8", newline="") as handle:
                handle.write(json.dumps(line, ensure_ascii=False) + "\n")


_JsonLinesRecorder = JsonLinesRecorder
"""The earlier private name; kept for code that imported it."""


_LISTENERS: list[Listener] = []
_EVENTS_ENV = "VECDSL_EVENTS"


def add_listener(listener: Listener) -> None:
    """Register an instrumentation listener for every connection of the process."""
    with _LOCK:
        _LISTENERS.append(listener)


def _emit(listeners: Sequence[Listener], name: _EventName, target: str = "", *, text: str | None = None,
          **fields: Any) -> None:
    every = list(_LISTENERS) + [listener for listener in listeners if listener not in _LISTENERS]
    for listener in every:
        event = _new(Event)._init(name, target, **fields)
        if text is not None:
            event.program_sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if listener.include_program_text:
                event.program_text = text
        try:
            listener.on_event(event)
        except Exception:  # noqa: BLE001 - a failing listener never changes the outcome of an operation
            pass


def _error_fields(error: Error) -> dict[str, Any]:
    """The fields of an `error` event (SPEC 13, item 5): the code, the transient flag, and of a vendor error its type
    and code, never its message (vendor messages often quote data)."""
    vendor = next((d.vendor for d in error.diagnostics if d.vendor is not None), None)
    return {"codes": [error.code], "transient": error.transient,
            "vendor_error_type": vendor.exception_type if vendor is not None else None,
            "vendor_error_code": vendor.code if vendor is not None and vendor.code else None}


_CACHE_OF_HIT: dict[str, _Cache] = {"cache.hit": "hit", "cache.miss": "miss", "cache.aot": "aot"}


def _statement_fields(info: StatementInfo, host: str = "python") -> dict[str, Any]:
    """The statement part of a `statement.end` event: label, construct, kind, the provenance summary (how many of its
    constructs are native and how many concealed) and the calls the coverage rows name for the host. These are the
    documented calls of the rows, not observed traffic (drivers emit nothing, SPEC 13, item 1)."""
    native = sum(1 for p in info.provenance if p.status is CoverageStatus.NATIVE)
    concealed = sum(1 for p in info.provenance if p.status is CoverageStatus.CONCEALED)
    calls: list[str] = []
    for entry in info.provenance:
        call = entry.calls.get(cast(Literal["python", "typescript", "java"], host))
        if call and call not in calls:
            calls.append(call)
    return {"statement_index": info.index, "label": info.label, "construct": info.construct, "kind": info.kind,
            "provenance": {"native": native, "concealed": concealed}, "calls": calls}


def _toolchain_event(name: str, data: dict[str, Any]) -> None:
    if name in ("toolchain.start", "toolchain.exit"):
        _emit((), cast(_EventName, name), "", size=data.get("pid"))


BRIDGE.on_event(_toolchain_event)
if os.environ.get(_EVENTS_ENV):
    add_listener(JsonLinesRecorder(os.environ[_EVENTS_ENV]))


# ---------------------------------------------------------------- core options and the toolchain


class ToolchainOptions:
    """Core options. They apply to the whole process on first use."""

    def __init__(self, *, command: Sequence[str] | None = None, start_timeout_ms: int = DEFAULT_START_TIMEOUT_MS,
                 cache_dir: str | None = None, aot_dir: str | None = None) -> None:
        self.command = command
        self.start_timeout_ms = start_timeout_ms
        self.cache_dir = cache_dir
        self.aot_dir = aot_dir


class _CoreOptions:
    def __init__(self) -> None:
        self.command: tuple[str, ...] | None = None
        self.jar: str | None = None
        self.start_timeout_ms = DEFAULT_START_TIMEOUT_MS
        self.cache_dir: str | None = None
        self.aot_dir: str | None = None
        self.fixed = False

    def values(self) -> tuple[Any, ...]:
        return self.command, self.jar, self.start_timeout_ms, self.cache_dir, self.aot_dir


_OPTIONS = _CoreOptions()
_OPTION_KEYS = ("toolchain.command", "toolchain.jar", "toolchain.startTimeoutMs", "cache.dir", "aot.dir")


def _apply_core_options(toolchain: ToolchainOptions | None, options: Mapping[str, Any] | None) -> None:
    """Fix the core options on their first use; a later call that names different values raises VI000."""
    given: dict[str, Any] = {}
    if toolchain is not None:
        given.update({"toolchain.command": tuple(toolchain.command) if toolchain.command else None,
                      "toolchain.startTimeoutMs": toolchain.start_timeout_ms, "cache.dir": toolchain.cache_dir,
                      "aot.dir": toolchain.aot_dir})
    for key in _OPTION_KEYS:
        if options and key in options:
            value = options[key]
            if key == "toolchain.command" and value is not None:
                value = tuple(value.split()) if isinstance(value, str) else tuple(str(v) for v in value)
            given[key] = value
    with _LOCK:
        candidate = _CoreOptions()
        candidate.command, candidate.jar, candidate.start_timeout_ms, candidate.cache_dir, candidate.aot_dir = (
            _OPTIONS.values())
        if given:
            candidate.command = given.get("toolchain.command", candidate.command)
            candidate.jar = given.get("toolchain.jar", candidate.jar)
            candidate.start_timeout_ms = int(given.get("toolchain.startTimeoutMs", candidate.start_timeout_ms))
            candidate.cache_dir = given.get("cache.dir", candidate.cache_dir)
            candidate.aot_dir = given.get("aot.dir", candidate.aot_dir)
        if _OPTIONS.fixed:
            if given and candidate.values() != _OPTIONS.values():
                raise DriverInternalError("core options are fixed on first use; this call names different values",
                                          _code="VI000")
            return
        if given:
            (_OPTIONS.command, _OPTIONS.jar, _OPTIONS.start_timeout_ms, _OPTIONS.cache_dir,
             _OPTIONS.aot_dir) = candidate.values()
            _OPTIONS.fixed = True
        BRIDGE.configure(Settings(_OPTIONS.command, _OPTIONS.jar, _OPTIONS.start_timeout_ms))


def _fix_options() -> None:
    with _LOCK:
        _OPTIONS.fixed = True
        BRIDGE.configure(Settings(_OPTIONS.command, _OPTIONS.jar, _OPTIONS.start_timeout_ms))


def _validate_toolchain(answer: dict[str, Any]) -> None:
    """Refuse a toolchain whose language is outside the core's range or whose coverage index differs from the core's."""
    language = str(answer.get("language"))
    if not _in_range(language):
        raise ToolchainFailure(f"the toolchain implements vecDSL {language}, outside the core's range {_VECDSL_RANGE}",
                               "vecdsl.toolchain.version")
    writes = [str(w) for w in (answer.get("ir") or {}).get("writes") or []]
    readable = [w for w in writes if _in_range(w)]
    if not readable:
        raise ToolchainFailure(f"the toolchain writes IR {writes}, the core reads IR {_VECDSL_RANGE}",
                               "vecdsl.toolchain.version")
    served = {str(t.get("id")): str(t.get("coverageSha256")) for t in answer.get("targets") or []}
    shipped = _coverage.vendors()
    if sorted(served) != shipped:
        raise ToolchainFailure(f"the toolchain serves the targets {sorted(served)}, the core ships indexes for {shipped}",
                               "vecdsl.toolchain.coverage")
    differ = [v for v in shipped if _coverage.load(v).file_sha256 != served[v]]
    if differ:
        raise ToolchainFailure("the coverage index of the toolchain differs from the core's (SHA-256) for "
                               + ", ".join(differ), "vecdsl.toolchain.coverage")
    _TOOLCHAIN_IR[:] = [max(readable, key=lambda w: tuple(int(p) for p in w.split(".")[:2]))]


BRIDGE.set_validator(_validate_toolchain)


def _internal(failure: ToolchainFailure) -> DriverInternalError:
    diagnostic = _new(Diagnostic)._init(Severity.ERROR, "VI000", failure.detail, "planner", str(failure))
    error = DriverInternalError(str(failure), _code="VI000", _diagnostics=[diagnostic])
    error.__cause__ = failure
    return error


def _toolchain_failure(failure: ToolchainFailure) -> Error:
    """VI000 for a toolchain failure; VT000 for a request stopped at the deadline of its prepare (D33)."""
    if failure.detail == DEADLINE_DETAIL:
        error = _error("VT000", f"prepare did not finish before its deadline: {failure}", source="planner",
                       detail=DEADLINE_DETAIL)
        error.__cause__ = failure
        return error
    return _internal(failure)


def _toolchain_initialize() -> dict[str, Any]:
    _fix_options()
    try:
        return BRIDGE.initialize(_deadline.prepare_end())
    except ToolchainFailure as failure:
        raise _toolchain_failure(failure) from failure


def _toolchain_request(method: str, params: dict[str, Any]) -> dict[str, Any]:
    _fix_options()
    try:
        return BRIDGE.request(method, params, _deadline.prepare_end())
    except ToolchainFailure as failure:
        raise _toolchain_failure(failure) from failure


# ---------------------------------------------------------------- the preparation pipeline

_SYNTAX = "org.eclipse.xtext.diagnostics.Diagnostic.Syntax"
_LINKING = "org.eclipse.xtext.diagnostics.Diagnostic.Linking"
_COVERAGE = "vecdsl.coverage.unsupported"
_READ_ONLY = (ResultKind.ROWS, ResultKind.VALUE)
_REFUSALS = ("VC001", "VC002", "VC003")
_TOOLCHAIN_STEP_FAILED = -32000


class _Statement:
    """The core's plan of one statement (SPEC 9.3) before a driver sees it."""

    def __init__(self, info: StatementInfo, method: dict[str, Any], score: ScoreInfo | None,
                 columns: list[ColumnInfo], env: list[str]) -> None:
        self.info = info
        self.method = method
        self.score = score
        self.columns = columns
        self.env = env


class _Prepared:
    def __init__(self, target: str, text: str | None, ir: dict[str, Any], ir_hash: str,
                 diagnostics: list[Diagnostic], statements: list[_Statement], parameters: list[ParameterInfo],
                 module: _cache.Module | None, policy: ConcealedPolicy, toolchain: str, build: str = "") -> None:
        self.target = target
        self.text = text
        self.ir = ir
        self.ir_hash = ir_hash
        self.diagnostics = diagnostics
        self.statements = statements
        self.parameters = parameters
        self.module = module
        self.policy = policy
        self.toolchain = toolchain
        self.build = build
        self.vector_uses = _ir.query_vector_uses(ir["program"])
        self.null_compared = _ir.null_compared(ir["program"])
        self.binary32_fields = _ir.binary32_fields(ir["program"])
        self.plans: list[_Plan] | None = None
        """The statement plans (SPEC 9.3), built when a connection with a driver prepared the program."""


class _Positions:
    """Line and column positions of UTF-16 offsets in a program text."""

    def __init__(self, text: str) -> None:
        self._starts = [0]
        offset = 0
        for character in text:
            offset += 2 if ord(character) > 0xFFFF else 1
            if character == "\n":
                self._starts.append(offset)
        self.text = text

    def at(self, offset: int) -> tuple[int, int]:
        low, high = 0, len(self._starts) - 1
        while low < high:
            middle = (low + high + 1) // 2
            if self._starts[middle] <= offset:
                low = middle
            else:
                high = middle - 1
        return low + 1, offset - self._starts[low] + 1

    def range(self, line: int, column: int, length: int = 0) -> SourceRange:
        offset = _ir.offset_of(self.text, line, column)
        end_line, end_column = self.at(offset + length)
        return _new(SourceRange)._init(offset, length, line, column, end_line, end_column)

    def span(self, span: Mapping[str, Any]) -> SourceRange:
        offset, length = int(span["offset"]), int(span["length"])
        line, column = self.at(offset)
        end_line, end_column = self.at(offset + length)
        return _new(SourceRange)._init(offset, length, line, column, end_line, end_column)


def _concealed_policy(value: ConcealedPolicy | str) -> ConcealedPolicy:
    return value if isinstance(value, ConcealedPolicy) else ConcealedPolicy(str(value))


def _source_of(code: str) -> _Source:
    if code == _SYNTAX:
        return "parser"
    if code == _LINKING:
        return "linker"
    if code == _COVERAGE:
        return "coverage"
    return "validator"


def _vdbc_code(code: str) -> str:
    if code == _SYNTAX:
        return "VP000"
    if code == _LINKING:
        return "VV001"
    if code == _COVERAGE:
        return "VC001"
    return "VV000"


def _pipeline(target: str, *, text: str | None = None, ir_document: Mapping[str, Any] | None = None,
              policy: ConcealedPolicy = ConcealedPolicy.ALLOW, native_score: bool = False,
              driver: Driver | None = None, listeners: Sequence[Listener] = ()) -> _Prepared:
    index = _index(target)
    if native_score and (driver is None or not driver.features().native_score):
        raise CapabilityError("the native score was requested, and no driver for "
                              f"{target} declares the feature nativeScore", _code="VC007")
    if ir_document is not None:
        version = str(ir_document.get("vecdsl-ir"))
        if not _in_range(version):
            diagnostic = _new(Diagnostic)._init(Severity.ERROR, "VV002", "VV002", "validator",
                                    f"the IR document has vecdsl-ir {version}, outside the core's range "
                                    f"{_VECDSL_RANGE}")
            raise PrepareError(diagnostic.message, _code="VV002", _diagnostics=[diagnostic])
    end = _deadline.prepare_end()
    if not _PREPARE_LOCK.acquire(timeout=-1 if end is None else max(0.0, end - time.monotonic())):
        raise _error("VT000", "prepare did not finish before its deadline: another prepare held the toolchain",
                     source="planner", detail=DEADLINE_DETAIL)
    try:
        started = time.monotonic()
        _emit(listeners, "prepare.start", target, text=text)
        hit = "cache.none"
        try:
            prepared, hit = _prepare_locked(target, index, text, ir_document, policy)
        except Error as error:
            _emit(listeners, "error", target, text=text, **_error_fields(error))
            _emit(listeners, "prepare.end", target, text=text, codes=[d.code for d in error.diagnostics] + [hit],
                  duration_ms=(time.monotonic() - started) * 1000, size=len(error.diagnostics),
                  cache=_CACHE_OF_HIT.get(hit))
            raise
        _emit(listeners, "prepare.end", target, text=prepared.text,
              codes=[d.code for d in prepared.diagnostics] + [hit],
              duration_ms=(time.monotonic() - started) * 1000, size=len(prepared.diagnostics),
              cache=_CACHE_OF_HIT.get(hit))
        return prepared
    finally:
        _PREPARE_LOCK.release()


def _prepare_locked(target: str, index: _coverage.Index, text: str | None, ir_document: Mapping[str, Any] | None,
                    policy: ConcealedPolicy) -> tuple[_Prepared, str]:
    described = _toolchain_initialize()
    toolchain = str(described.get("toolchain"))
    build = str(described.get("build") or "")
    params: dict[str, Any] = {"target": target}
    if ir_document is not None:
        params["ir"] = dict(ir_document)
    else:
        params["text"] = text
    try:
        answer = _toolchain_request("prepare", params)
    except DriverInternalError as error:
        linking = _ir_linking(error) if ir_document is not None else None
        if linking is None:
            raise
        raise PrepareError(f"the program has 1 error(s): {linking.message}", _code="VV001",
                           _diagnostics=[linking]) from error
    if ir_document is not None:
        text = str(answer.get("text") or "")
    assert text is not None
    positions = _Positions(text)
    diagnostics: list[Diagnostic] = []
    for item in answer.get("diagnostics") or []:
        code = str(item.get("code"))
        severity = Severity(str(item.get("severity", "error")))
        line, column = int(item.get("line") or 1), int(item.get("column") or 1)
        diagnostics.append(_new(Diagnostic)._init(severity, _vdbc_code(code), code, _source_of(code), str(item.get("message")),
                                      range=positions.range(line, column)))
    if not answer.get("admitted", True):
        diagnostics.append(_new(Diagnostic)._init(Severity.ERROR, "VC004", "VC004", "coverage",
                                      f"the program's targets list excludes the target {target}"))
    if any(d.severity is Severity.ERROR for d in diagnostics):
        errors = [d for d in diagnostics if d.severity is Severity.ERROR]
        code = errors[0].code if all(e.code == errors[0].code for e in errors) else (
            "VC004" if any(e.code == "VC004" for e in errors) else errors[0].code)
        raise PrepareError(f"the program has {len(errors)} error(s): {errors[0].message}", _code=code,
                           _diagnostics=diagnostics)
    ir = answer.get("ir")
    ir_hash = str(answer.get("irHash"))
    if not isinstance(ir, dict):
        raise DriverInternalError("the toolchain returned no IR for a program without errors", _code="VI000")
    program = ir["program"]
    methods: list[dict[str, Any]] = list(program.get("methods", []))
    listed = list(answer.get("statements") or [])
    if len(listed) != len(methods):
        raise DriverInternalError(f"the toolchain explained {len(listed)} statements, the IR has {len(methods)}",
                                  _code="VI000")
    labels: list[str | None] = [m.get("name") if isinstance(m.get("name"), str) else None for m in methods]

    module, hit, generation_failure = _module(target, toolchain, build, ir_hash, params, labels)
    refusals = module.refusals if module else []
    if generation_failure is not None:
        diagnostics.append(_new(Diagnostic)._init(
            Severity.WARNING, "VI000", "vecdsl.toolchain.generation", "planner",
            f"the toolchain could not generate the Python module of the program for {target}, so no statement can be "
            f"planned or executed: {generation_failure}"))

    spans: dict[str, Any] = ir.get("spans") or {}
    secrets = _ir.secret_literals(program)
    declared = _ir.collections(program)
    statements: list[_Statement] = []
    for number, (method, explained) in enumerate(zip(methods, listed)):
        base = f"/methods/{number}"
        span = spans.get(base)
        statement_range = positions.span(span) if span else None
        label = labels[number]
        provenance: list[ProvenanceEntry] = []
        for construct in explained.get("constructs") or []:
            vendor_rows = construct.get("vendors") or [{}]
            cell = vendor_rows[0]
            construct_id = str(construct.get("construct"))
            row = index.by_construct.get(str(cell.get("row") or construct_id))
            if row is None:
                raise DriverInternalError(f"the coverage index of {target} has no row {construct_id}", _code="VI000")
            pointer = _pointer(method, base, construct_id)
            entry_span = spans.get(pointer)
            coverage_row = _row(index, row)
            provenance.append(_new(ProvenanceEntry)._init(
                construct_id, pointer, positions.span(entry_span) if entry_span else statement_range,
                CoverageStatus(str(cell.get("status", row.status))), Pending(row.pending), row.reason, row.reference,
                coverage_row.calls, coverage_row, bool(cell.get("generationPending"))))
        findings: list[Diagnostic] = []
        for diagnostic in diagnostics:
            # By offset, not by line: the text the toolchain prints from an IR document (prepare_ir) holds the
            # whole program on one line, so every statement's line range would contain every diagnostic.
            if diagnostic.range and statement_range and diagnostic.statement_index is None and (
                    statement_range.offset <= diagnostic.range.offset
                    <= statement_range.offset + statement_range.length):
                diagnostic.statement_index, diagnostic.statement_label = number, label
                if diagnostic.code == "VC001":
                    _attribute_coverage(diagnostic, provenance, target)
                findings.append(diagnostic)
        added: list[Diagnostic] = []
        for entry in provenance:
            if entry._generation_pending and not any(d.code == "VC002" and d.construct == entry.construct
                                                     for d in added):
                added.append(_new(Diagnostic)._init(
                    Severity.WARNING, "VC002", "VC002", "coverage",
                    f"{entry.construct} is supported by {target}, and its generation is pending",
                    statement_index=number, statement_label=label, construct=entry.construct, ir_path=entry.ir_path,
                    range=entry.range, coverage=entry.coverage))
        for refusal in refusals:
            if refusal.get("index") == number:
                added.append(_new(Diagnostic)._init(Severity.WARNING, "VC003", str(refusal.get("feature")), "planner",
                                        str(refusal.get("message")), statement_index=number, statement_label=label,
                                        construct=str(explained.get("statement")), ir_path=base,
                                        range=statement_range))
        if policy is not ConcealedPolicy.ALLOW:
            for entry in provenance:
                if entry.status is CoverageStatus.CONCEALED and not any(
                        d.code == "VC006" and d.construct == entry.construct for d in added):
                    verb = "refused" if policy is ConcealedPolicy.DENY else "allowed with a warning"
                    added.append(_new(Diagnostic)._init(
                        Severity.WARNING, "VC006", "VC006", "coverage",
                        f"{entry.construct} is concealed on {target} and {verb} by the policy {policy.value}",
                        statement_index=number, statement_label=label, construct=entry.construct,
                        ir_path=entry.ir_path, range=entry.range, coverage=entry.coverage))
        for statement_index, pointer, attribute, connection in secrets:
            if statement_index == number:
                span_of = spans.get(pointer)
                added.append(_new(Diagnostic)._init(
                    Severity.WARNING, "VN002", "VN002", "planner",
                    f"a string literal in {attribute} of connection {connection}: credentials are never read from "
                    "program text; use env(...)", statement_index=number, statement_label=label,
                    construct="Concept Connection", ir_path=pointer,
                    range=positions.span(span_of) if span_of else statement_range))
        diagnostics.extend(added)
        findings.extend(added)
        info = _new(StatementInfo)._init(number, label, str(explained.get("statement")), ResultKind(_ir.kind(method)),
                             _ir.slots(method), findings, provenance)
        statements.append(_Statement(info, method, _score_info(method), _columns(declared, method),
                                     _ir.slots(method, "env")))
    parameters = [_new(ParameterInfo)._init(str(p["name"]), ParamType(str(p["type"])), p.get("defaultValue") is not None,
                                _ir.literal(p.get("defaultValue")) if p.get("defaultValue") is not None else None)
                  for p in program.get("parameters", [])]
    return _Prepared(target, text, ir, ir_hash, diagnostics, statements, parameters, module, policy, toolchain,
                     build), hit


_IR_REFERENCE = re.compile(r"IR reference '(?P<name>[^']*)' does not name exactly one (?P<type>\w+) \((?P<count>\d+) candidates\)")


def _ir_linking(error: DriverInternalError) -> Diagnostic | None:
    """An IR document whose reference names no target (or several) is refused by the toolchain's IR reader with
    JSON-RPC -32602 before validation. For text the same program is the linking error VV001; report it so, with the
    validator's message, until the toolchain reports it as a diagnostic itself."""
    match = _IR_REFERENCE.search(str(error))
    if match is None:
        return None
    message = (f"Couldn't resolve reference to {match['type']} '{match['name']}'." if match["count"] == "0" else
               f"The reference to {match['type']} '{match['name']}' names {match['count']} targets.")
    return _new(Diagnostic)._init(Severity.ERROR, "VV001", _LINKING, "validator", message)


def _pointer(method: dict[str, Any], base: str, construct: str) -> str:
    """The JSON pointer of the object a construct id names inside a statement."""
    if construct.startswith("Method "):
        return base
    if " " in construct:
        found = _ir.first_pointer(method, base, construct.split(" ", 1)[1])
        return found or base
    feature = construct.split(".", 1)[1] if "." in construct else ""
    return f"{base}/{feature}" if feature in method else base


def _attribute_coverage(diagnostic: Diagnostic, provenance: list[ProvenanceEntry], target: str) -> None:
    prefix = f"unsupported on {target}: "
    reason = diagnostic.message[len(prefix):] if diagnostic.message.startswith(prefix) else diagnostic.message
    candidates = [e for e in provenance if e.status is CoverageStatus.UNSUPPORTED]
    chosen = next((e for e in candidates if (e.reason or "") == reason), None)
    if chosen is None:
        chosen = next((e for e in candidates if reason.startswith((e.reason or "").rstrip(". "))), None)
    if chosen is None and len(candidates) == 1:
        chosen = candidates[0]
    if chosen is not None:
        diagnostic.construct = chosen.construct
        diagnostic.coverage = chosen.coverage
        diagnostic.ir_path = chosen.ir_path


def _module(target: str, toolchain: str, build: str, ir_hash: str, params: dict[str, Any],
            labels: list[str | None], use_cache: bool = True) -> tuple[_cache.Module | None, str, str | None]:
    """The generated module of the program for the target and Python: from the cache, an ahead-of-time directory, or
    the toolchain's generator (then stored in the cache). With `use_cache` false the generator is asked even when the
    key is cached or in the ahead-of-time directory (a cached module that failed the runtime identity check)."""
    key = _cache.Key(ir_hash, target, _HOST, toolchain, build)
    cache_dir = Path(_OPTIONS.cache_dir) if _OPTIONS.cache_dir else _cache.default_dir()
    cached = _cache.lookup(cache_dir, key) if use_cache else None
    if cached is not None:
        return cached, "cache.hit", None
    if _OPTIONS.aot_dir and use_cache:
        found = _cache.lookup_aot(Path(_OPTIONS.aot_dir), key)
        if found is not None:
            folder, manifest = found
            return _cache.Module(folder, manifest, _cache.scan_refusals(folder, manifest, target, labels), "aot"), (
                "cache.aot"), None
    _fix_options()
    try:
        answer = BRIDGE.request("prepare", {**params, "host": _HOST, "generate": True})
    except ToolchainFailure as failure:
        if failure.rpc_code == _TOOLCHAIN_STEP_FAILED:
            return None, "cache.none", str(failure)
        raise _internal(failure) from failure
    generated = answer.get("module")
    if not isinstance(generated, dict):
        raise DriverInternalError("the toolchain generated no module for an admitted program", _code="VI000")
    refusals = list(answer.get("refusals") or [])
    files = list(generated.get("files") or [])
    manifest = dict(generated.get("manifest") or {})
    if manifest.get("irHash") != ir_hash:
        raise DriverInternalError("the generated module's manifest names another IR hash", _code="VI000")
    try:
        return _cache.store(cache_dir, key, files, manifest, refusals), "cache.miss", None
    except OSError:
        fallback = Path(tempfile.gettempdir()) / "vecdsl-modules"
        return _cache.store(fallback, key, files, manifest, refusals), "cache.miss", None


def _score_info(method: dict[str, Any]) -> ScoreInfo | None:
    norm = method.get("$norm")
    if not isinstance(norm, dict) or "score" not in norm:
        return None
    score = norm["score"] or {}
    bounds = score.get("range")
    form = score.get("form")
    return _new(ScoreInfo)._init(cast(Literal["similarity", "native"] | None, form if form in ("similarity", "native") else None),
                     score.get("higherIsBetter"),
                     (bounds[0], bounds[1]) if isinstance(bounds, list) and len(bounds) == 2 else None,
                     norm.get("metric"))


def _columns(declared: dict[str, dict[str, Any]], method: dict[str, Any]) -> list[ColumnInfo]:
    output = method.get("output")
    if not isinstance(output, dict):
        return []
    collection_name = method.get("collection")
    collection = declared.get(str(collection_name)) if collection_name else None
    types: dict[str, str] = {}
    if collection:
        for field in collection.get("fields", []):
            if isinstance(field, dict) and isinstance(field.get("name"), str):
                types[str(field["name"])] = str(field.get("type"))
    if output.get("allFields"):
        return [_new(ColumnInfo)._init(name, kind) for name, kind in types.items()]
    columns = []
    for qualified in output.get("fields") or []:
        name = str(qualified).split(".", 1)[-1]
        columns.append(_new(ColumnInfo)._init(name, types.get(name, "unknown")))
    return columns


# ---------------------------------------------------------------- binding


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and (
        not isinstance(value, float) or math.isfinite(value))


def _is_sequence(value: Any) -> bool:
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray))


def _is_json(value: Any, depth: int = 0) -> bool:
    if depth > 200:
        return False
    if value is None or isinstance(value, (bool, str)):
        return True
    if isinstance(value, (int, float)):
        return not isinstance(value, float) or math.isfinite(value)
    if isinstance(value, (list, tuple)):
        return all(_is_json(v, depth + 1) for v in value)
    if isinstance(value, Mapping):
        return all(isinstance(k, str) and _is_json(v, depth + 1) for k, v in value.items())
    return False


def _type_ok(kind: ParamType, value: Any) -> bool:
    if kind is ParamType.VECTOR:
        return _is_sequence(value) and all(_is_number(v) for v in value)
    if kind is ParamType.SPARSE_VECTOR:
        if isinstance(value, SparseVector):
            return (len(value.indices) == len(value.values) and all(isinstance(i, int) and not isinstance(i, bool)
                                                                    for i in value.indices)
                    and all(_is_number(v) for v in value.values))
        return isinstance(value, Mapping) and all(isinstance(k, int) and not isinstance(k, bool) and _is_number(v)
                                                  for k, v in value.items())
    if kind is ParamType.MULTI_VECTOR:
        return _is_sequence(value) and all(_is_sequence(row) and all(_is_number(v) for v in row) for row in value)
    if kind is ParamType.TEXT:
        return isinstance(value, str)
    if kind is ParamType.INT:
        return isinstance(value, int) and not isinstance(value, bool)
    if kind is ParamType.FLOAT:
        return _is_number(value)
    if kind is ParamType.BOOL:
        return isinstance(value, bool)
    if kind is ParamType.STRING_LIST:
        return _is_sequence(value) and all(isinstance(v, str) for v in value)
    if kind is ParamType.RECORDS:
        return _is_sequence(value) and all(isinstance(r, Mapping) and all(isinstance(k, str) for k in r)
                                           for r in value)
    return _is_json(value)


def _python_type(value: Any) -> str:
    return type(value).__name__


# ---------------------------------------------------------------- prepared programs and statements


class PreparedProgram:
    """A prepared program that can be inspected but not executed (detached preparation)."""

    def _init(self, prepared: _Prepared) -> Self:
        self._prepared = prepared
        self._closed = False
        return self

    def _state(self) -> _Prepared:
        if self._closed:
            raise StateError("the prepared statement is closed", _code="VS000")
        return self._prepared

    @property
    def target(self) -> str:
        return self._prepared.target

    @property
    def text(self) -> str | None:
        return self._prepared.text

    def diagnostics(self) -> list[Diagnostic]:
        return list(self._state().diagnostics)

    def ir(self) -> dict[str, JsonValue]:
        """The IR document (vecdsl-ir 1.0)."""
        return cast(dict[str, JsonValue], json.loads(json.dumps(self._state().ir)))

    def _ir_hash(self) -> str:
        """The IR hash of the program: SHA-256 of the canonical JSON of the IR's program member."""
        return self._state().ir_hash

    def parameters(self) -> list[ParameterInfo]:
        return list(self._state().parameters)

    def statements(self) -> list[StatementInfo]:
        return [s.info for s in self._state().statements]

    def _select(self, selector: str | int) -> _Statement:
        statements = self._state().statements
        if isinstance(selector, int) and not isinstance(selector, bool):
            if 0 <= selector < len(statements):
                return statements[selector]
            raise IndexError(f"the program has no statement {selector} (it has {len(statements)})")
        for statement in statements:
            if statement.info.label == selector:
                return statement
        raise KeyError(f"the program has no statement labeled {selector!r}")

    def statement(self, selector: str | int) -> StatementInfo:
        return self._select(selector).info

    def columns(self, selector: str | int) -> list[ColumnInfo]:
        return list(self._select(selector).columns)

    def _score_info(self, selector: str | int) -> ScoreInfo | None:
        return self._select(selector).score

    def report(self) -> ProgramReport:
        prepared = self._state()
        reports = []
        for statement in prepared.statements:
            info = statement.info
            split: dict[str, list[CoverageRow]] = {"native": [], "concealed": [], "unsupported": [], "pending": [],
                                                   "not-applicable": []}
            for entry in info.provenance:
                bucket = "pending" if entry._generation_pending else entry.status.value
                split[bucket].append(entry.coverage)
            runnable = not any(_refuses(d, prepared.policy) or d.severity is Severity.ERROR for d in info.findings)
            reports.append(_new(StatementReport)._init(info.index, info.label, info.construct, runnable, split["native"],
                                           split["concealed"], split["unsupported"], split["pending"],
                                           split["not-applicable"], list(info.findings)))
        runnable = all(r.runnable for r in reports) and _unplanned(prepared) is None and not any(
            d.severity is Severity.ERROR for d in prepared.diagnostics)
        return _new(ProgramReport)._init(prepared.target, runnable, list(prepared.diagnostics), reports)

    def __repr__(self) -> str:
        return f"<{type(self).__name__} target={self._prepared.target} statements={len(self._prepared.statements)}>"


def _refuses(diagnostic: Diagnostic, policy: ConcealedPolicy) -> bool:
    return diagnostic.code in _REFUSALS or (diagnostic.code == "VC006" and policy is ConcealedPolicy.DENY)


def _unplanned(prepared: _Prepared) -> Diagnostic | None:
    """The finding of a program whose generated module the toolchain could not produce, if any."""
    return next((d for d in prepared.diagnostics if d.code == "VI000"), None)


class PreparedStatement(PreparedProgram):
    """A prepared program of a connection: bound and executed any number of times."""

    def _attach(self, prepared: _Prepared, connection: Connection) -> Self:
        self._init(prepared)
        self._connection = connection
        self._bindings: dict[str, Any] = {}
        self._timeout_ms: int | None = None
        self._max_rows: int | None = None
        self._native_score = False
        self._cancel = threading.Event()
        return self

    def _check_open(self) -> _Prepared:
        self._connection._check_open()
        return self._state()

    def bind(self, name: str, value: Any) -> PreparedStatement:
        """Bind a value to $name. Raises BindingError (VB001 unknown name), BindingDataError (VB002 type, VB005
        dimension)."""
        prepared = self._check_open()
        parameter = next((p for p in prepared.parameters if p.name == name), None)
        if parameter is None:
            declared = ", ".join(p.name for p in prepared.parameters) or "none"
            raise _binding_error(BindingError, "VB001", f"the program declares no parameter ${name} "
                                 f"(declared: {declared})", name)
        if not _type_ok(parameter.type, value):
            raise _binding_error(BindingDataError, "VB002", f"${name} is declared {parameter.type.value}; a "
                                 f"{_python_type(value)} value cannot be bound to it", name)
        if parameter.type is ParamType.VECTOR:
            for statement_index, used, field, dimension in prepared.vector_uses:
                if used == name and len(value) != dimension:
                    statement = prepared.statements[statement_index].info
                    raise _binding_error(BindingDataError, "VB005", f"${name} has {len(value)} elements; statement "
                                         f"{statement.label or statement_index} uses it as the query vector of "
                                         f"{field}, which has dimension {dimension}", name, statement)
        self._bindings[name] = _binary32_value(parameter, value, prepared.binary32_fields.get(name, []), name)
        return self

    def bind_all(self, parameters: Mapping[str, Any]) -> PreparedStatement:
        for name, value in parameters.items():
            self.bind(name, value)
        return self

    def clear_bindings(self) -> None:
        self._check_open()
        self._bindings.clear()

    def _effective_bindings(self, selector: str | int) -> dict[str, Any]:
        """The values a statement would receive: the bound value, else the declared default."""
        prepared = self._check_open()
        statement = self._select(selector)
        defaults = {p.name: p for p in prepared.parameters}
        values: dict[str, Any] = {}
        for name in statement.info.parameters:
            if name in self._bindings:
                values[name] = self._bindings[name]
            elif name in defaults and defaults[name].has_default:
                values[name] = _binary32_value(defaults[name], defaults[name].default,
                                               prepared.binary32_fields.get(name, []), name)
        return values

    def set_timeout(self, milliseconds: int | None) -> None:
        self._check_open()
        self._timeout_ms = milliseconds

    def set_max_rows(self, rows: int | None) -> None:
        """Caps the rows of a scroll statement."""
        self._check_open()
        self._max_rows = rows

    def cancel(self) -> None:
        """May be called from another thread; raises CapabilityError (VC007) when the driver cannot cancel.

        Cancels the statement running now, if any, and the statements of the same execution that have not started;
        the cancelled statement raises VT002 with the vendor's interrupt error as the cause (SPEC 6.4, item 6)."""
        driver = self._connection._driver
        if driver is None or not driver.features().cancel:
            raise CapabilityError("the connection's driver cannot cancel a statement", _code="VC007")
        self._cancel.set()

    @overload
    def execute(self, statement: None = None, parameters: Mapping[str, Any] | None = None, *,
                on_error: OnError = ...) -> ExecutionResult: ...

    @overload
    def execute(self, statement: str | int, parameters: Mapping[str, Any] | None = None, *,
                on_error: OnError = ...) -> StatementResult: ...

    def execute(self, statement: str | int | None = None, parameters: Mapping[str, Any] | None = None, *,
                on_error: OnError = OnError.STOP) -> ExecutionResult | StatementResult:
        """Run the pre-flight check for the statements to run, then execute them through the driver in document order
        (D5). At level VDBC Core there is no driver, so a program that passes the pre-flight check gets VC005."""
        prepared = self._check_open()
        listeners = self._connection._listeners
        if parameters:
            self.bind_all(parameters)
        chosen = [self._select(statement)] if statement is not None else list(prepared.statements)
        _emit(listeners, "execute.start", prepared.target, text=prepared.text, size=len(chosen))
        try:
            on_error = OnError(on_error)
            self._preflight(prepared, chosen, on_error)
            unplanned = _unplanned(prepared)
            if unplanned is not None:
                raise DriverInternalError(unplanned.message, _code="VI000", _diagnostics=[unplanned])
            driver = self._connection._driver
            if driver is None:
                raise CapabilityError(
                    f"no executing driver for the target {prepared.target}: this is level VDBC Core; install "
                    f"vecdsl-driver-{prepared.target} to execute", _code="VC005")
            if prepared.plans is None:
                raise DriverInternalError("the program has no statement plans (SPEC 9.3)", _code="VI000")
        except Error as error:
            _emit(listeners, "error", prepared.target, **_error_fields(error))
            raise
        self._cancel.clear()
        entries: list[ExecutionEntry] = []
        completed: list[StatementResult] = []
        for chosen_statement in chosen:
            info = chosen_statement.info
            try:
                result = self._run_one(prepared, driver, chosen_statement)
            except Error as error:
                _emit(listeners, "error", prepared.target, **_error_fields(error))
                if statement is not None:
                    raise
                if on_error is OnError.CONTINUE:
                    entries.append(_new(ExecutionEntry)._init(info.index, info.label, None, error))
                    continue
                failure = ExecutionError(
                    f"statement {info.label or info.index} failed: {error}", _code=error.code,
                    _diagnostics=error.diagnostics, _transient=error.transient, _failed_index=info.index,
                    _failed_label=info.label, _completed=tuple(completed))
                failure.__cause__ = error
                raise failure from error
            completed.append(result)
            entries.append(_new(ExecutionEntry)._init(info.index, info.label, result, None))
            if statement is not None:
                return result
        return _new(ExecutionResult)._init(entries)

    def _run_one(self, prepared: _Prepared, driver: Driver, statement: _Statement) -> StatementResult:
        """One statement through the driver (SPEC 9.1): the plan, the bound values, the context; the raw result
        normalized to the statement's kind (SPEC 6.5, 6.6)."""
        info = statement.info
        listeners = self._connection._listeners
        started = time.monotonic()
        if info.kind is ResultKind.SKIPPED:
            result = _new(StatementResult)._init(info, _SKIPPED_REASON, 0.0)
            _emit(listeners, "statement.end", prepared.target, duration_ms=0.0, codes=["status.skipped"],
                  outcome="skipped", **_statement_fields(info))
            return result
        assert prepared.plans is not None
        plan = prepared.plans[info.index]
        bindings = self._effective_bindings(info.index)
        native = self._native_score and driver.features().native_score
        connection = self._connection
        context = _Context(self._timeout_ms, native, connection._env, self._cancel)
        try:
            if self._cancel.is_set():
                raise _error("VT002", "the execution was cancelled before the statement started", source="driver",
                             detail="vecdsl.cancelled", statement=info)
            raw = connection._call_driver(driver, plan, bindings, context, info)
            elapsed = (time.monotonic() - started) * 1000
            result = _result(plan, statement, raw, elapsed, self._max_rows, native)
        except Error as error:
            # a refusal at run time (a value the runtime refuses, VC003) is "refused"; any other error "failed"
            _emit(listeners, "statement.end", prepared.target, duration_ms=(time.monotonic() - started) * 1000,
                  outcome="refused" if error.code.startswith("VC") else "failed",
                  **_statement_fields(info), **{**_error_fields(error), "codes": ["status.failed", error.code]})
            raise
        _emit(listeners, "statement.end", prepared.target, size=_size(result), duration_ms=elapsed,
              codes=["status.ok"], outcome="ok", **_statement_fields(info))
        return result

    def _preflight(self, prepared: _Prepared, chosen: list[_Statement], on_error: OnError) -> None:
        defaults = {p.name: p for p in prepared.parameters}
        resolve = self._connection._env
        for statement in chosen:
            info = statement.info
            if info.kind is ResultKind.SKIPPED:
                continue
            for name in info.parameters:
                parameter = defaults.get(name)
                if name not in self._bindings and not (parameter and parameter.has_default):
                    raise _binding_error(BindingError, "VB003", f"${name} has no value and no default; statement "
                                         f"{info.label or info.index} reads it", name, info)
            for name in prepared.null_compared.get(info.index, ()):
                # A null bound to a parameter of eq, neq, in or not_in is the comparison with null
                # that check refuses (wf.cmp.nullLiteral): the same code and message, before any vendor call
                value = self._bindings[name] if name in self._bindings else defaults[name].default if name in defaults else 0
                if value is None or (isinstance(value, (list, tuple)) and any(item is None for item in value)):
                    raise _error("VV000", _NULL_COMPARISON, source="validator", detail=_NULL_COMPARISON_CODE, statement=info)
            for variable in statement.env:
                if resolve(variable) is None:
                    raise _binding_error(BindingError, "VB004", f"the environment variable {variable} is not set; "
                                         f"statement {info.label or info.index} reads it", variable, info)
            for finding in info.findings:
                if _refuses(finding, prepared.policy):
                    error = CapabilityError(f"statement {info.label or info.index} is refused: {finding.message}",
                                            _code=finding.code, _diagnostics=[finding])
                    raise error
            if on_error is OnError.CONTINUE and info.kind not in _READ_ONLY:
                diagnostic = _new(Diagnostic)._init(Severity.ERROR, "VC007", "VC007", "planner",
                                        f"onError continue needs a read-only program; statement "
                                        f"{info.label or info.index} has kind {info.kind.value}",
                                        statement_index=info.index, statement_label=info.label)
                raise CapabilityError(diagnostic.message, _code="VC007", _diagnostics=[diagnostic])

    def close(self) -> None:
        self._closed = True
        self._bindings.clear()

    def __enter__(self) -> PreparedStatement:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 tb: TracebackType | None) -> None:
        self.close()


_NULL_COMPARISON_CODE = "wf.cmp.nullLiteral"
_NULL_COMPARISON = "comparison with null is constant; use is_null or is_not_null"
"""The validator's refusal of a comparison with null (VecDSLValidator.CMP_NULL_LITERAL, NULL_LITERAL_MESSAGE), which
the pre-flight check gives for a null bound to a compared parameter."""


def _binary32(number: Any, name: str) -> Any:
    """The nearest binary32 value of a number, widened to a float; a finite number outside the binary32
    range is VB002, as every typed engine refuses it."""
    if isinstance(number, bool) or not isinstance(number, (int, float)):
        return number
    try:
        if not math.isfinite(number):
            return number
        rounded = struct.unpack("<f", struct.pack("<f", number))[0]
    except OverflowError:  # a finite number that rounds past the largest binary32 value
        raise _binding_error(BindingDataError, "VB002", f"${name} holds {number!r}, which is outside the range of "
                             "float (binary32, at most 3.4028235e38 in magnitude)", name) from None
    return number if rounded == number else rounded


def _binary32_value(parameter: ParameterInfo, value: Any, fields: Sequence[str], name: str) -> Any:
    """A bound value as the program receives it: a `float` parameter is rounded to the
    nearest binary32 value; a `records` parameter has the values of the `float` fields (and the items of `array` fields
    of element type `float`) of the collections it is written into rounded the same way. Python's struct, TypeScript's
    Math.fround and Java's cast to float give the same value."""
    if parameter.type is ParamType.FLOAT:
        return _binary32(value, name)
    if parameter.type is not ParamType.RECORDS or not fields:
        return value
    records: list[Any] = []
    for record in value:
        copied = dict(record)
        for field in fields:
            item = copied.get(field)
            if isinstance(item, (list, tuple)):
                copied[field] = [_binary32(element, name) for element in item]
            elif item is not None:
                copied[field] = _binary32(item, name)
        records.append(copied)
    return records


def _binding_error(cls: type[Error], code: str, message: str, parameter: str,
                   statement: StatementInfo | None = None) -> Error:
    diagnostic = _new(Diagnostic)._init(Severity.ERROR, code, code, "binder", message,
                            statement_index=statement.index if statement else None,
                            statement_label=statement.label if statement else None)
    error = cls(message, _code=code, _diagnostics=[diagnostic])
    error.parameter = parameter
    return error


# ---------------------------------------------------------------- results


class ResultSet:
    """The rows of one ROWS result, materialized when the statement returned."""

    def _init(self, hits: Sequence[Hit] = (), *, score_info: ScoreInfo | None = None,
                 columns: Sequence[ColumnInfo] = (), groups: Sequence[Group] | None = None,
                 total: int | None = None, aggregations: Mapping[str, JsonValue] | None = None) -> Self:
        self._hits = list(hits)
        self._position = 0
        self._score_info = score_info or _new(ScoreInfo)._init(None, None, None, None)
        self._columns = list(columns)
        self._groups = list(groups) if groups is not None else None
        self._total = total
        self._aggregations = aggregations
        self._closed = False
        self.fetch_size = 100
        return self

    def _open(self) -> None:
        if self._closed:
            raise StateError("the result set is closed", _code="VS000")

    def score_info(self) -> ScoreInfo:
        return self._score_info

    def columns(self) -> list[ColumnInfo]:
        return list(self._columns)

    def row_count(self) -> int:
        return len(self._hits)

    def next(self) -> Hit | None:
        self._open()
        if self._position >= len(self._hits):
            return None
        hit = self._hits[self._position]
        self._position += 1
        return hit

    def fetch_many(self, size: int | None = None) -> list[Hit]:
        self._open()
        count = self.fetch_size if size is None else size
        rows = self._hits[self._position:self._position + count]
        self._position += len(rows)
        return rows

    def fetch_all(self) -> list[Hit]:
        self._open()
        rows = self._hits[self._position:]
        self._position = len(self._hits)
        return rows

    def groups(self) -> list[Group] | None:
        return list(self._groups) if self._groups is not None else None

    def total(self) -> int | None:
        return self._total

    def aggregations(self) -> Mapping[str, JsonValue] | None:
        return self._aggregations

    def close(self) -> None:
        self._closed = True

    def __iter__(self) -> Iterator[Hit]:
        while True:
            hit = self.next()
            if hit is None:
                return
            yield hit


class StatementResult:
    def _init(self, info: StatementInfo, payload: Any, elapsed_ms: float = 0.0) -> Self:
        self._info = info
        self._payload = payload
        self._elapsed_ms = elapsed_ms
        return self

    @property
    def index(self) -> int:
        return self._info.index

    @property
    def label(self) -> str | None:
        return self._info.label

    @property
    def construct(self) -> str:
        return self._info.construct

    @property
    def kind(self) -> ResultKind:
        return self._info.kind

    @property
    def provenance(self) -> Sequence[ProvenanceEntry]:
        return self._info.provenance

    @property
    def elapsed_ms(self) -> float:
        return self._elapsed_ms

    def _expect(self, kind: ResultKind) -> Any:
        if self._info.kind is not kind:
            raise StateError(f"statement {self._info.label or self._info.index} has kind {self._info.kind.value}, "
                             f"not {kind.value}", _code="VS001")
        return self._payload

    def rows(self) -> ResultSet:
        """kind ROWS; raises StateError otherwise."""
        return cast(ResultSet, self._expect(ResultKind.ROWS))

    def count(self) -> int:
        counts = self.counts()
        return int(next(iter(counts.values()))) if counts else 0

    def counts(self) -> Mapping[str, int]:
        return cast(Mapping[str, int], self._expect(ResultKind.COUNT)["counts"])

    def generated_keys(self) -> Sequence[str | int]:
        return cast(Sequence[str | int], self._expect(ResultKind.COUNT)["generated_keys"])

    def value(self) -> JsonValue:
        return self._expect(ResultKind.VALUE)

    def applied(self) -> bool | None:
        payload = self._expect(ResultKind.DONE) or {}
        return cast(bool | None, payload.get("applied"))

    def details(self) -> Mapping[str, JsonValue]:
        payload = self._expect(ResultKind.DONE) or {}
        return cast(Mapping[str, JsonValue], payload.get("details") or {})

    def items(self) -> Sequence[StatementResult]:
        return cast(Sequence[StatementResult], self._expect(ResultKind.BATCH))

    def skipped_reason(self) -> str:
        return str(self._expect(ResultKind.SKIPPED))


class ExecutionEntry:
    """One position of an execution run with on_error=CONTINUE: a result or an error."""

    def _init(self, index: int, label: str | None, result: StatementResult | None, error: Error | None) -> Self:
        self.index = index
        self.label = label
        self.result = result
        self.error = error
        return self

    def failed(self) -> bool:
        return self.error is not None


class ExecutionResult:
    def _init(self, entries: Sequence[ExecutionEntry]) -> Self:
        self._entries = list(entries)
        self._position = 0
        return self

    def next_result(self) -> StatementResult | None:
        if self._position >= len(self._entries):
            return None
        entry = self._entries[self._position]
        self._position += 1
        if entry.error is not None:
            raise entry.error
        return entry.result

    def results(self) -> list[StatementResult]:
        return [e.result for e in self._entries if e.result is not None]

    def entries(self) -> list[ExecutionEntry]:
        return list(self._entries)

    def __getitem__(self, selector: str | int) -> StatementResult:
        for entry in self._entries:
            if (entry.index == selector or entry.label == selector) and entry.result is not None:
                return entry.result
        raise KeyError(selector)

    def __iter__(self) -> Iterator[StatementResult]:
        return iter(self.results())


# ---------------------------------------------------------------- plans, execution and normalization (SPEC 9)


_SKIPPED_REASON = "connection statements are not executed under VDBC"


class _CollectionInfo:
    """`spi.CollectionInfo`: what the generated code passes to the runtime about a collection (SPEC 9.3)."""

    def __init__(self, name: str, key_field: str, key_type: str,
                 vector_fields: Mapping[str, Mapping[str, JsonValue]]) -> None:
        self.name = name
        self.key_field = key_field
        self.key_type = key_type
        self.vector_fields = vector_fields

    def _as_json(self) -> dict[str, JsonValue]:
        return {"name": self.name, "keyField": self.key_field, "keyType": self.key_type,
                "vectorFields": {k: dict(v) for k, v in self.vector_fields.items()}}

    def __repr__(self) -> str:
        return f"CollectionInfo({self.name!r}, key={self.key_field!r} {self.key_type})"


def _collection_info(collection: Mapping[str, Any]) -> _CollectionInfo:
    name = str(collection.get("name"))
    primary = collection.get("primaryKey")
    key_field = str(primary).split(".", 1)[-1] if isinstance(primary, str) and primary else "id"
    key_type = str(collection.get("idType") or "")
    vectors: dict[str, dict[str, JsonValue]] = {}
    for field in collection.get("fields", []):
        if not isinstance(field, dict):
            continue
        if field.get("name") == key_field and not key_type:
            key_type = str(field.get("type"))
        if field.get("$type") == "VectorField":
            vectors[str(field.get("name"))] = {"dimension": field.get("dimension"), "metric": field.get("metric"),
                                               "type": field.get("type")}
    return _CollectionInfo(name, key_field, key_type or "unknown", vectors)


def _referenced_collections(method: Mapping[str, Any], declared: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The names of the declared collections a statement refers to (its own, lookups, steps), in document order."""
    found: list[str] = []
    for _path, node in _ir.walk(method):
        if node.get("$type") == "VectorCollection" and isinstance(node.get("name"), str):
            names = [str(node["name"])]
        else:
            names = []
            for key, value in node.items():
                if key in ("collection", "lookupCollection", "targetCollection", "into", "from") and isinstance(
                        value, str):
                    names.append(value.split(".", 1)[0])
        for name in names:
            if name in declared and name not in found:
                found.append(name)
    return found


class _Plan:
    """`spi.StatementPlan`: produced by the core for one statement (SPEC 9.3)."""

    def __init__(self, statement: _Statement, collections: Mapping[str, _CollectionInfo],
                 compiled: _load.Compiled) -> None:
        info = statement.info
        self.index = info.index
        self.label = info.label
        self.construct = info.construct
        self.kind = info.kind
        self.ir: Mapping[str, JsonValue] = statement.method
        self.collections = collections
        self.parameters: Sequence[str] = info.parameters
        self.provenance: Sequence[ProvenanceEntry] = info.provenance
        self.compiled: Callable[..., Any] = compiled

    def _collection(self) -> _CollectionInfo | None:
        """The statement's own collection (the `collection` of its IR node), else the first it refers to."""
        own = self.ir.get("collection")
        if isinstance(own, str) and own in self.collections:
            return self.collections[own]
        return next(iter(self.collections.values()), None)

    def __repr__(self) -> str:
        return f"<StatementPlan {self.index} {self.label} {self.construct} {self.kind.value}>"


def _regenerate(prepared: _Prepared) -> _cache.Module:
    """Drop the prepared program's cached module and ask the toolchain's generator for it again."""
    assert prepared.module is not None
    _cache.drop(prepared.module)
    methods: list[dict[str, Any]] = list(prepared.ir["program"].get("methods", []))
    labels: list[str | None] = [m.get("name") if isinstance(m.get("name"), str) else None for m in methods]
    try:
        module, _hit, failure = _module(prepared.target, prepared.toolchain, prepared.build, prepared.ir_hash,
                                        {"target": prepared.target, "ir": dict(prepared.ir)}, labels, use_cache=False)
    except Error as error:
        raise _load.LoadFailure(f"the toolchain could not generate the module again: {error}",
                                "vecdsl.toolchain.generation") from error
    if module is None:
        raise _load.LoadFailure(f"the toolchain could not generate the module again: {failure}",
                                "vecdsl.toolchain.generation")
    prepared.module = module
    return module


def _attach_plans(prepared: _Prepared) -> None:
    """Load the generated module (SPEC 3.1, item 2) and plan every statement (SPEC 6.4, step 6; 9.3). A module that
    cannot be loaded is a VI000 warning finding, as a generation failure is (D20): the program stays prepared and
    execution refuses it after the pre-flight check."""
    if prepared.module is None or prepared.plans is not None or _unplanned(prepared) is not None:
        return
    key = _cache.Key(prepared.ir_hash, prepared.target, _HOST, prepared.toolchain, prepared.build)
    try:
        try:
            loaded = _load.load(prepared.module, key)
        except _load.LoadFailure as failure:
            if failure.detail != "vecdsl.core.runtime" or prepared.module is None or prepared.module.origin != "cache":
                raise
            # A module from the cache whose runtime library differs from the installed one (a cache filled by another
            # build of the toolchain, or before the driver's runtime was synchronized): drop it and generate the module
            # once more; a second difference is the VI000 finding below (SPEC 3.1, item 3).
            loaded = _load.load(_regenerate(prepared), key)
        if len(loaded.calls) != len(prepared.statements):
            raise _load.LoadFailure(f"the generated run function calls {len(loaded.calls)} methods, the program has "
                                    f"{len(prepared.statements)} statements")
    except _load.LoadFailure as failure:
        prepared.diagnostics.append(_new(Diagnostic)._init(
            Severity.WARNING, "VI000", failure.detail, "planner",
            f"the generated Python module of the program for {prepared.target} cannot be loaded, so no statement can "
            f"be executed: {failure}"))
        return
    declared = _ir.collections(prepared.ir["program"])
    plans = []
    for statement, call in zip(prepared.statements, loaded.calls):
        names = _referenced_collections(statement.method, declared)
        collections = {name: _collection_info(declared[name]) for name in names}
        plans.append(_Plan(statement, collections, _load.Compiled(loaded, call)))
    prepared.plans = plans


class _Context:
    """`spi.ExecutionContext`."""

    def __init__(self, timeout_ms: int | None, native_score: bool, env: Callable[[str], str | None],
                 cancel: threading.Event) -> None:
        self.timeout_ms = timeout_ms
        self.native_score = native_score
        self.env = env
        self._cancel = cancel

    def cancelled(self) -> bool:
        return self._cancel.is_set()


def _get(item: Any, name: str, default: Any = None) -> Any:
    if isinstance(item, Mapping):
        return item.get(name, default)
    return getattr(item, name, default)


def _hit(item: Any, key_field: str, native: bool) -> Hit:
    if not isinstance(item, Mapping) and not hasattr(item, "key"):
        raise DriverInternalError(f"the driver returned a hit that is not a candidate hit: {item!r}", _code="VI000")
    score = _get(item, "score")
    native_score = _get(item, "native_score", _get(item, "nativeScore")) if native else None
    fields = _get(item, "fields") or {}
    return _new(Hit)._init(_get(item, "key"), key_field, None if score is None else float(score),
                           None if native_score is None else float(native_score), dict(fields), _get(item, "vectors"),
                           _get(item, "highlight"), _get(item, "explanation"))


def _rows(raw: Any, plan: _Plan, statement: _Statement, max_rows: int | None, native: bool) -> ResultSet:
    collection = plan._collection()
    key_field = collection.key_field if collection else "id"
    groups: list[Group] | None = None
    total: int | None = None
    aggregations: Mapping[str, JsonValue] | None = None
    if isinstance(raw, Mapping):
        items = list(raw.get("hits") or [])
        total = raw.get("total")
        aggregations = raw.get("aggregations")
        if raw.get("groups") is not None:
            raw = list(raw["groups"])
            items = []
        else:
            raw = items
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise DriverInternalError(f"statement {plan.label or plan.index} of kind ROWS returned {type(raw).__name__}, "
                                  "not a list of hits", _code="VI000")
    hits: list[Hit] = []
    if raw and all(isinstance(g, Mapping) and "group" in g and "hits" in g for g in raw):
        groups = []
        for group in raw:
            members = [_hit(h, key_field, native) for h in group["hits"]]
            groups.append(_new(Group)._init(group["group"], members))
            hits.extend(members)
    else:
        hits = [_hit(h, key_field, native) for h in raw]
    if max_rows is not None and plan.construct == "Method Scroll":
        hits = hits[:max_rows]
    return _new(ResultSet)._init(hits, score_info=statement.score, columns=statement.columns, groups=groups,
                                 total=None if total is None else int(total), aggregations=aggregations)


def _child_kinds(method: Mapping[str, Any]) -> list[ResultKind]:
    """The kinds of the contained queries (BatchQuery) or steps (Transaction) of a BATCH statement."""
    steps = method.get("queries") if method.get("$type") == "BatchQuery" else method.get("methods")
    return [ResultKind(_ir.kind(step)) if isinstance(step, dict) else ResultKind.VALUE for step in steps or []]


def _payload(kind: ResultKind, raw: Any, plan: _Plan, statement: _Statement, max_rows: int | None,
             native: bool) -> Any:
    if kind is ResultKind.ROWS:
        return _rows(raw, plan, statement, max_rows, native)
    if kind is ResultKind.COUNT:
        if isinstance(raw, Mapping):
            counts = {str(k): int(v) for k, v in raw.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
            return {"counts": counts, "generated_keys": tuple(raw.get("generated_keys") or ())}
        if isinstance(raw, int) and not isinstance(raw, bool):
            return {"counts": {"count": raw}, "generated_keys": ()}
        raise DriverInternalError(f"statement {plan.label or plan.index} of kind COUNT returned {raw!r}",
                                  _code="VI000")
    if kind is ResultKind.VALUE:
        return raw
    if kind is ResultKind.DONE:
        if raw is None:
            return {"applied": None, "details": {}}
        if isinstance(raw, Mapping):
            applied = raw.get("applied")
            return {"applied": applied if isinstance(applied, bool) else None,
                    "details": {str(k): v for k, v in raw.items()}}
        if isinstance(raw, bool):
            return {"applied": raw, "details": {}}
        return {"applied": None, "details": {"value": raw}}
    raise DriverInternalError(f"no payload for kind {kind.value}", _code="VI000")


def _result(plan: _Plan, statement: _Statement, raw: Any, elapsed_ms: float, max_rows: int | None,
            native: bool) -> StatementResult:
    info = statement.info
    if info.kind is ResultKind.BATCH:
        kinds = _child_kinds(statement.method)
        items: list[StatementResult] = []
        values = list(raw) if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)) else []
        for position, value in enumerate(values):
            kind = kinds[position] if position < len(kinds) else ResultKind.VALUE
            child = _new(StatementInfo)._init(info.index, info.label, f"Method {statement.method.get('$type')}", kind,
                                              (), (), ())
            try:
                payload = _payload(kind, value, plan, statement, max_rows, native)
            except DriverInternalError:
                child = _new(StatementInfo)._init(info.index, info.label, child.construct, ResultKind.VALUE, (), (),
                                                  ())
                payload = value
            items.append(_new(StatementResult)._init(child, payload))
        return _new(StatementResult)._init(info, items, elapsed_ms)
    return _new(StatementResult)._init(info, _payload(info.kind, raw, plan, statement, max_rows, native), elapsed_ms)


def _size(result: StatementResult) -> int | None:
    kind = result.kind
    if kind is ResultKind.ROWS:
        return result.rows().row_count()
    if kind is ResultKind.COUNT:
        return result.count()
    if kind is ResultKind.BATCH:
        return len(result.items())
    return None


def _error_class(code: str) -> type[Error]:
    if code in ("VB002", "VB005"):
        return BindingDataError
    if code == "VE002":
        return VendorConflictError
    return {"VP": PrepareError, "VV": PrepareError, "VC": CapabilityError, "VB": BindingError, "VE": VendorError,
            "VN": VdbcConnectionError, "VT": VdbcTimeoutError, "VS": StateError}.get(code[:2], DriverInternalError)


def _error(code: str, message: str, *, source: _Source = "driver", detail: str | None = None,
           statement: StatementInfo | None = None, vendor: VendorDetail | None = None,
           transient: bool | None = None) -> Error:
    """An error of the class of `code` with one diagnostic (SPEC 8.1, 8.3)."""
    diagnostic = _new(Diagnostic)._init(Severity.ERROR, code, detail or code, source, message,
                                        statement_index=statement.index if statement else None,
                                        statement_label=statement.label if statement else None,
                                        construct=statement.construct if statement else None, vendor=vendor)
    return _error_class(code)(message, _code=code, _diagnostics=[diagnostic], _transient=transient)


def _vendor_error(driver: Driver, failure: BaseException, statement: StatementInfo | None) -> Error:
    """A vendor exception translated by the driver (SPEC 8.3, "Vendor errors"): the VDBC code and transient flag are
    the driver's; the message, the vendor code and the exception stay the vendor's, the exception is the cause."""
    try:
        translated = driver._impl.translate(failure)
        code = str(translated.code)
        if code[:2] not in ("VE", "VN", "VT") or code not in _CODES:
            raise ValueError(f"translate returned the code {code}")
    except Exception as error:  # noqa: BLE001 - a broken translation is an internal error of the driver
        internal = _error("VI000", f"the driver could not translate a vendor error ({type(failure).__name__}: "
                          f"{failure}): {error}", statement=statement)
        internal.__cause__ = failure
        return internal
    vendor = _new(VendorDetail)._init(translated.vendor_code, str(translated.vendor_message),
                                      f"{type(failure).__module__}.{type(failure).__qualname__}")
    result = _error(code, str(translated.vendor_message), source="vendor", detail=translated.vendor_code or code,
                    statement=statement, vendor=vendor, transient=bool(translated.transient))
    result.__cause__ = failure
    return result


# ---------------------------------------------------------------- driver, connection, registry


class Driver:
    """The application-facing view of a vendor driver found through the entry point group vecdsl.drivers."""

    def _init(self, implementation: Any) -> Self:
        self._impl = implementation
        return self

    def vendor(self) -> str:
        return str(self._impl.descriptor().vendor)

    def version(self) -> str:
        return str(self._impl.descriptor().driver_version)

    def vdbc_version(self) -> str:
        return str(self._impl.descriptor().vdbc_version)

    def vecdsl_range(self) -> str:
        return str(self._impl.descriptor().vecdsl_range)

    def sdk(self) -> SdkInfo:
        return cast(SdkInfo, self._impl.descriptor().sdk)

    def conformance(self) -> Conformance:
        return cast(Conformance, self._impl.descriptor().conformance)

    def features(self) -> DriverFeatures:
        return cast(DriverFeatures, self._impl.features())

    def accepts(self, url: str) -> bool:
        return bool(self._impl.accepts(url))

    def _server_version(self, session: Any) -> str | None:
        """The server's version, or None when it cannot be read within the default validity deadline (D33)."""
        call = _deadline.Call(lambda: self._impl.server_version(session), "vecdsl-server-version")
        if call.wait_until(_deadline.end_after(_deadline.DEFAULTS["deadline.validMs"])) != "done":
            call.abandon()
            return None
        try:
            version = call.result()
        except Exception:  # noqa: BLE001 - an unreadable server version is reported as unknown
            return None
        return None if version is None else str(version)

    def _check(self) -> None:
        """Refuse a driver that implements another VDBC version, a vecDSL range that excludes the core's, or needs a
        newer Python (SPEC 5, items 3, 7 and 10); a driver that declares no VDBC version or vecDSL range of its own
        is refused too (D40)."""
        descriptor = self._impl.descriptor()
        if not str(descriptor.vdbc_version or "") or not str(descriptor.vecdsl_range or ""):
            raise DriverInternalError(f"the driver {descriptor.vendor} {descriptor.driver_version} declares no VDBC "
                                      "version or no vecDSL range of its own (SPEC 5, item 10)", _code="VI000")
        if str(descriptor.vdbc_version) != _VDBC_VERSION:
            raise DriverInternalError(f"the driver {descriptor.vendor} {descriptor.driver_version} implements VDBC "
                                      f"{descriptor.vdbc_version}, the core VDBC {_VDBC_VERSION}", _code="VI000")
        low = re.search(r">=\s*(\d+\.\d+)", str(descriptor.vecdsl_range))
        if low is None or not _in_range(low.group(1)):
            raise DriverInternalError(f"the driver {descriptor.vendor} declares the vecDSL range "
                                      f"{descriptor.vecdsl_range}, outside the core's {_VECDSL_RANGE}", _code="VI000")
        minimum = descriptor.python_min
        if minimum:
            wanted = tuple(int(p) for p in str(minimum).split(".")[:2])
            if tuple(int(p) for p in platform.python_version_tuple()[:2]) < wanted:
                raise DriverInternalError(f"the driver {descriptor.vendor} needs Python {minimum} or later",
                                          _code="VI000")


_URL = re.compile(r"^vecdsl:([a-z][a-z0-9_-]*):(.*)$", re.DOTALL)
_SECRET_OPTION = re.compile(r"(?i)^(api[-_]?key|password|token|secret|credential)s?$")
_USERINFO_SECRET = re.compile(r"^[a-z][a-z0-9+.-]*://[^/@:]*:[^/@]+@", re.IGNORECASE)


def _parse_url(url: str) -> tuple[str, str]:
    match = _URL.match(url)
    if not match:
        raise VdbcConnectionError(f"not a VDBC URL (vecdsl:<vendor>:<vendor-part>): {url!r}", _code="VN000")
    return match.group(1), match.group(2)


def _check_secrets(url_part: str | None, options: Mapping[str, Any] | None) -> None:
    if url_part is not None and _USERINFO_SECRET.match(url_part):
        raise VdbcConnectionError("the URL carries a secret in its user information; name an environment variable "
                                  "in the options instead", _code="VN002")
    for key, value in (options or {}).items():
        if _SECRET_OPTION.match(str(key)) and value is not None:
            raise VdbcConnectionError(f"the option {key} carries a secret value; options may only name environment "
                                      f"variables (for example {key}Env)", _code="VN002")


def _driver_for(vendor: str) -> Driver | None:
    for found in drivers():
        try:
            if found.vendor() == vendor:
                return found
        except Exception:  # noqa: BLE001 - a broken driver package is not the driver of this vendor
            continue
    return None


class Connection:
    """A connection to one target: at level VDBC Core without a driver and a vendor client, at level VDBC Execute over
    the session a vendor driver opened (from a URL, owning its client) or adopted (`wrap`, not owning it)."""

    def _init(self, target: str, driver: Driver | None, session: Any, env: Callable[[str], str | None]) -> Self:
        self._target = target
        self._driver = driver
        self._session = session
        self._client = getattr(session, "client", None)
        self._owned = bool(getattr(session, "owned", False))
        self._env = env
        self._closed = False
        self._listeners: list[Listener] = []
        self._deadlines = _deadline.Deadlines()
        self._worker = _deadline.Worker("vecdsl-connection")
        self._busy: _deadline.Call | None = None
        """An abandoned vendor call that may still run on the session (D33)."""
        self._dirty = False
        """True after an abandoned write: the next execution re-validates the connection first (D33)."""
        return self

    def _check_open(self) -> None:
        if self._closed:
            raise StateError("the connection is closed", _code="VS000")

    def target(self) -> str:
        self._check_open()
        return self._target

    def capabilities(self) -> Capabilities:
        self._check_open()
        return _new(Capabilities)._init(self._target, self._driver, self._session)

    def prepare(self, text: str, *, concealed: ConcealedPolicy = ConcealedPolicy.ALLOW,
                native_score: bool = False) -> PreparedStatement:
        """Prepare a program for the connection's target. The first prepare of the process starts the toolchain.
        Bounded by the connection option `deadline.prepareMs`; on expiry VT000 (D33)."""
        self._check_open()
        with _deadline.scope(self._deadlines.prepare_ms):
            prepared = _pipeline(self._target, text=text, policy=_concealed_policy(concealed),
                                 native_score=native_score, driver=self._driver, listeners=self._listeners)
            return self._statement(prepared, native_score)

    def prepare_ir(self, document: Mapping[str, JsonValue], *, concealed: ConcealedPolicy = ConcealedPolicy.ALLOW,
                   native_score: bool = False) -> PreparedStatement:
        self._check_open()
        with _deadline.scope(self._deadlines.prepare_ms):
            prepared = _pipeline(self._target, ir_document=document, policy=_concealed_policy(concealed),
                                 native_score=native_score, driver=self._driver, listeners=self._listeners)
            return self._statement(prepared, native_score)

    def _statement(self, prepared: _Prepared, native_score: bool) -> PreparedStatement:
        if self._driver is not None:
            _attach_plans(prepared)
        statement = _new(PreparedStatement)._attach(prepared, self)
        statement._native_score = native_score
        return statement

    def _call_driver(self, driver: Driver, plan: _Plan, bindings: Mapping[str, Any], context: _Context,
                     info: StatementInfo) -> Any:
        """`execute` of the SPI with the error rules of SPEC 8.3 and 9.4, bounded by a deadline the core owns (SPEC 6.4,
        "Execution", item 6; D33): the statement's timeout when `setTimeout` set one (plus a grace when the driver
        passes it to the SDK), else the connection's `deadline.statementMs`. On expiry the call is abandoned and the
        caller gets VT000; after `cancel()` the driver has a grace to stop the call, then the caller gets VT002."""
        given = context.timeout_ms if context.timeout_ms and context.timeout_ms > 0 else None
        budget = float(given if given is not None else self._deadlines.statement_ms)
        if given is not None and driver.features().timeout == "vendor":
            budget += _deadline.VENDOR_GRACE_MS
        end = _deadline.end_after(budget)
        label = info.label or info.index
        if not self._await_idle(end):
            raise _error("VT000", f"statement {label} did not start before its deadline of {budget:.0f} ms: an earlier "
                         "call abandoned at its deadline still runs on the connection", source="driver",
                         detail=DEADLINE_DETAIL, statement=info)
        if self._dirty:
            self._revalidate(end, info)
        call = self._worker.call(lambda: self._driver_execute(driver, plan, bindings, context, info))
        outcome = call.wait_until(end, context.cancelled)
        if outcome == "done":
            return call.result()
        self._busy = call
        call.abandon()
        writes = info.kind not in _READ_ONLY
        if writes:
            self._dirty = True
        effect = " A write abandoned this way may or may not be applied." if writes else ""
        if outcome == "cancelled":
            raise _error("VT002", f"statement {label} was cancelled; the driver did not stop the vendor call within "
                         f"{_deadline.CANCEL_GRACE_MS} ms, so the core abandoned it.{effect}", source="driver",
                         detail="vecdsl.cancelled", statement=info)
        raise _error("VT000", f"statement {label} exceeded its deadline of {budget:.0f} ms; the vendor call goes on in "
                     f"the background and its result is discarded.{effect}", source="driver",
                     detail=DEADLINE_DETAIL, statement=info)

    def _revalidate(self, end: float, info: StatementInfo) -> None:
        """After an abandoned write the connection is possibly dirty: check it positively before the next statement;
        transactions are `none` in 0.1, so there is nothing to roll back (D33)."""
        budget = min(float(self._deadlines.valid_ms), _deadline.left_ms(end))
        if not self._probe(budget):
            raise _error("VN001", f"the connection is not valid after a write abandoned at its deadline (checked "
                         f"within {budget:.0f} ms before statement {info.label or info.index}); close it and open "
                         "a new one", source="driver", detail="vecdsl.deadline.dirty", statement=info)
        self._dirty = False

    def _driver_execute(self, driver: Driver, plan: _Plan, bindings: Mapping[str, Any], context: _Context,
                        info: StatementInfo) -> Any:
        from . import _driver as toolkit

        try:
            return driver._impl.execute(self._session, plan, bindings, context)
        except Error as error:
            if error.diagnostics and error.diagnostics[0].statement_index is None:
                for diagnostic in error.diagnostics:
                    diagnostic.statement_index, diagnostic.statement_label = info.index, info.label
                    diagnostic.construct = diagnostic.construct or info.construct
            raise
        except toolkit.RuntimeRefusal as refusal:
            message = str(refusal)
            feature = message.split(" is not supported for target ", 1)[0]
            refused = _error("VC003", message, source="driver", detail=feature, statement=info)
            raise refused from (refusal.__cause__ or refusal)
        except Exception as failure:  # noqa: BLE001 - every vendor exception goes through the driver's translation
            if context.cancelled():
                # SPEC 6.4, item 6: a statement stopped by cancel() raises VT002; the vendor's interrupt error is the cause
                cancelled = _error("VT002", f"statement {info.label or info.index} was cancelled ({type(failure).__name__}: "
                                   f"{failure})", source="driver", detail="vecdsl.cancelled", statement=info)
                raise cancelled from failure
            raise _vendor_error(driver, failure, info) from failure

    def _await_idle(self, end: float) -> bool:
        """A call abandoned at its deadline may still run on the session; the next call waits for it (a connection is
        used from one thread at a time, SPEC 6.3, item 12), until `end` at most. True when the session is idle."""
        busy = self._busy
        if busy is None:
            return True
        if busy.wait_until(end) != "done":
            return False
        self._busy = None
        return True

    def execute(self, text: str, parameters: Mapping[str, Any] | None = None) -> ExecutionResult:
        with self.prepare(text) as statement:
            return statement.execute(None, parameters)

    def commit(self) -> None:
        """No operation: a connection is always in autocommit mode."""
        self._check_open()

    def rollback(self) -> None:
        """Raises CapabilityError (VC007): autocommit only in 0.1."""
        self._check_open()
        raise CapabilityError("transactions are not supported: a connection is always in autocommit mode",
                              _code="VC007")

    def is_valid(self, timeout_ms: int | None = None) -> bool:
        """False when the connection is closed; with a driver, the driver's positive check of the vendor client. The
        check returns within `timeout_ms` (default the connection's `deadline.validMs`) plus a small bound: a check
        that does not answer in time is false, as JDBC's `isValid` is (D33)."""
        if self._closed:
            return False
        if self._driver is None:
            return True
        return self._probe(float(_positive_ms(timeout_ms, self._deadlines.valid_ms)), timeout_ms)

    def _probe(self, budget_ms: float, timeout_ms: int | None = None) -> bool:
        assert self._driver is not None
        probe = getattr(self._driver._impl, "is_valid", None)
        if probe is None:
            return True
        end = _deadline.end_after(budget_ms)
        if not self._await_idle(end):
            return False
        call = self._worker.call(lambda: probe(self._session, timeout_ms))
        if call.wait_until(end) != "done":
            self._busy = call
            call.abandon()
            return False
        try:
            return bool(call.result())
        except Exception:  # noqa: BLE001 - a failing probe means not valid
            return False

    def unwrap(self) -> Any:
        """The vendor client."""
        self._check_open()
        return self._client

    def add_listener(self, listener: Listener) -> None:
        self._listeners.append(listener)

    def close(self) -> None:
        """Releases the connection; the vendor client is closed only when the connection owns it (SPEC 6.3). Returns
        within `deadline.closeMs` plus a small bound whatever the SDK does: an abandoned call is given a short grace,
        then the client is closed under it, and a driver close that does not return is abandoned (D33)."""
        if self._closed:
            return
        self._closed = True
        try:
            if self._driver is not None and self._session is not None:
                end = _deadline.end_after(self._deadlines.close_ms)
                self._await_idle(min(end, _deadline.end_after(_deadline.CLOSE_GRACE_MS)))
                driver, session = self._driver, self._session
                call = self._worker.call(lambda: driver._impl.close(session))
                if call.wait_until(end) == "done":
                    call.result()
                else:
                    call.abandon()
        finally:
            self._worker.stop()
            _emit(self._listeners, "connection.close", self._target)

    @property
    def closed(self) -> bool:
        return self._closed

    def __enter__(self) -> Connection:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 tb: TracebackType | None) -> None:
        self.close()

    def __repr__(self) -> str:
        state = "closed" if self._closed else "open"
        level = "VDBC Core" if self._driver is None else self._driver.conformance().value
        return f"<Connection {self._target} {state} ({level})>"


def _default_env(name: str) -> str | None:
    return os.environ.get(name)


def _open(target: str, driver: Driver | None, session: Any, env: Callable[[str], str | None] | None,
          deadlines: _deadline.Deadlines | None = None) -> Connection:
    connection = _new(Connection)._init(target, driver, session, env or _default_env)
    if deadlines is not None:
        connection._deadlines = deadlines
    # the driver's distribution and version; never the URL or a host name (SPEC 13, item 5)
    _emit((), "connection.open", target, driver=f"vecdsl-driver-{target}" if driver is not None else None,
          driver_version=driver.version() if driver is not None else None)
    return connection


def _deadlines_of(options: Mapping[str, Any] | None) -> _deadline.Deadlines:
    try:
        return _deadline.Deadlines(options)
    except ValueError as error:
        raise VdbcConnectionError(str(error), _code="VN000") from error


def _positive_ms(value: int | None, default: int) -> int:
    return int(value) if value is not None and value > 0 else default


def _driver_session(driver: Driver, action: Callable[[], Any], deadlines: _deadline.Deadlines | None = None) -> Any:
    """`open` or `wrap` of the SPI: a VDBC error of the driver propagates; any other exception is a connection
    failure (VN000) with the vendor's exception as the cause. Bounded by `deadline.connectMs`: on expiry VT001, and a
    session that arrives later is closed by the core (D33)."""
    budget = (deadlines or _deadline.Deadlines()).connect_ms
    call = _deadline.Call(action, "vecdsl-connect")
    if call.wait_until(_deadline.end_after(budget)) != "done":
        def release(session: Any) -> None:
            if session is not None:
                driver._impl.close(session)

        call.abandon(release)
        raise _error("VT001", f"the driver did not open the connection within its deadline of {budget} ms; a "
                     "connection it opens later is closed", source="driver", detail=DEADLINE_DETAIL)
    try:
        return call.result()
    except Error:
        raise
    except Exception as failure:  # noqa: BLE001 - reported with the vendor's message and exception
        try:
            translated = driver._impl.translate(failure)
            code = str(translated.code) if str(translated.code).startswith(("VN", "VT")) else "VN000"
            message, vendor_code = str(translated.vendor_message), translated.vendor_code
        except Exception:  # noqa: BLE001 - a driver that cannot translate an error must not hide it
            code, message, vendor_code = "VN000", f"{type(failure).__name__}: {failure}", None
        vendor = _new(VendorDetail)._init(vendor_code, message, f"{type(failure).__module__}.{type(failure).__qualname__}")
        error = _error(code, message, source="vendor", detail=vendor_code or code, vendor=vendor)
        raise error from failure


def connect(url: str, *, options: Mapping[str, Any] | None = None, env: Callable[[str], str | None] | None = None,
            toolchain: ToolchainOptions | None = None) -> Connection:
    """Open a connection from `vecdsl:<vendor>:<vendor-part>`. Options may name environment variables but never carry
    secret values. With an installed driver for the vendor the connection owns the vendor client the driver opens
    (level VDBC Execute); without one it is at level VDBC Core."""
    vendor, part = _parse_url(url)
    deadlines = _deadlines_of(options)
    vendor_options = {k: v for k, v in (options or {}).items() if k not in _OPTION_KEYS + _deadline.KEYS}
    _check_secrets(part, vendor_options)
    _apply_core_options(toolchain, options)
    driver = _driver_for(vendor)
    if driver is None and vendor not in _coverage.vendors():
        raise CapabilityError(f"no driver and no coverage index for the vendor {vendor!r} of {url!r}", _code="VC005")
    if driver is None:
        return _open(vendor, None, None, env, deadlines)
    driver._check()
    resolver = env or _default_env
    session = _driver_session(driver, lambda: driver._impl.open(url, vendor_options, resolver), deadlines)
    return _open(vendor, driver, session, resolver, deadlines)


def wrap(client: Any, target: str, *, options: Mapping[str, Any] | None = None,
         env: Callable[[str], str | None] | None = None, toolchain: ToolchainOptions | None = None) -> Connection:
    """Open a connection over the application's vendor client, which the connection does not own."""
    deadlines = _deadlines_of(options)
    vendor_options = {k: v for k, v in (options or {}).items() if k not in _OPTION_KEYS + _deadline.KEYS}
    _check_secrets(None, vendor_options)
    _apply_core_options(toolchain, options)
    driver = _driver_for(target)
    if driver is None and target not in _coverage.vendors():
        raise CapabilityError(f"no driver and no coverage index for the vendor {target!r}", _code="VC005")
    if driver is None:
        return _open(target, None, _CoreSession(client), env, deadlines)
    driver._check()
    session = _driver_session(driver, lambda: driver._impl.wrap(client, vendor_options), deadlines)
    return _open(target, driver, session, env, deadlines)


class _CoreSession:
    """The client of a level-Core `wrap`: kept for `unwrap()`, never used and never closed."""

    def __init__(self, client: Any) -> None:
        self.owned = False
        self.client = client


def _core_connection(target: str, *, env: Callable[[str], str | None] | None = None) -> Connection:
    """A connection at level VDBC Core for a vendor with a coverage index, whether or not a driver is installed: the
    TCK's "core" connection (vdbc-tck/ADAPTER.md) and tools that only prepare and inspect. Not part of the API."""
    _index(target)
    _apply_core_options(None, None)
    return _open(target, None, None, env)


def prepare(text: str, target: str, *, toolchain: ToolchainOptions | None = None) -> PreparedProgram:
    """Detached preparation: diagnostics, IR, parameters, provenance and report, no execution. Bounded by the default
    `deadline.prepareMs`, VT000 on expiry (D33)."""
    _apply_core_options(toolchain, None)
    with _deadline.scope(_deadline.DEFAULTS["deadline.prepareMs"]):
        return _new(PreparedProgram)._init(_pipeline(target, text=text))


def prepare_ir(document: Mapping[str, JsonValue], target: str, *,
               toolchain: ToolchainOptions | None = None) -> PreparedProgram:
    """Detached preparation of an IR document (SPEC 6.4, "Preparing IR"), for tools that produce IR, such as the
    generated builders (vdbc/BUILDERS.md): the same result as `prepare` for the text of the same program."""
    _apply_core_options(toolchain, None)
    with _deadline.scope(_deadline.DEFAULTS["deadline.prepareMs"]):
        return _new(PreparedProgram)._init(_pipeline(target, ir_document=document))


def capabilities(target: str) -> Capabilities:
    """Capabilities without a connection, at level VDBC Core."""
    return _new(Capabilities)._init(target, _driver_for(target))


_DRIVERS: dict[tuple[str, str], Driver] = {}


def drivers() -> list[Driver]:
    """Drivers found through the entry point group 'vecdsl.drivers'. A driver is loaded once per process and shared by
    every connection (spi.VendorDriver)."""
    found = []
    for entry in metadata.entry_points(group="vecdsl.drivers"):
        key = (entry.name, entry.value)
        with _LOCK:
            known = _DRIVERS.get(key)
        if known is None:
            try:
                loaded = entry.load()
            except Exception as error:  # noqa: BLE001 - reported as an internal error of the driver package
                raise DriverInternalError(f"the driver entry point {entry.name} could not be loaded: {error}",
                                          _code="VI000") from error
            implementation = loaded() if callable(loaded) and not hasattr(loaded, "descriptor") else loaded
            known = _new(Driver)._init(implementation)
            with _LOCK:
                known = _DRIVERS.setdefault(key, known)
        found.append(known)
    return found


def driver(vendor: str) -> Driver:
    found = _driver_for(vendor)
    if found is None:
        raise CapabilityError(f"no driver for the vendor {vendor!r} is installed (level VDBC Core)", _code="VC005")
    return found


# ---------------------------------------------------------------- exceptions

_CATEGORY = {"VP": "parse", "VV": "validation", "VC": "capability", "VB": "binding", "VE": "vendor",
             "VN": "connection", "VT": "timeout", "VS": "state", "VI": "internal"}
_TRANSIENT = frozenset({"VE001", "VN000", "VN001", "VT000", "VT001", "VT002"})
_CODES = frozenset({"VP000", "VV000", "VV001", "VV002", "VC001", "VC002", "VC003", "VC004", "VC005", "VC006", "VC007",
                    "VB001", "VB002", "VB003", "VB004", "VB005", "VE000", "VE001", "VE002", "VE003", "VN000", "VN001",
                    "VN002", "VN003", "VN004", "VT000", "VT001", "VT002", "VS000", "VS001", "VI000"})

_Category = Literal["parse", "validation", "capability", "binding", "vendor", "connection", "timeout", "state",
                    "internal"]


class Warning(Exception):  # noqa: A001 - the DB-API name
    pass


class Error(Exception):
    """The base of every VDBC error: a five-character code, its category, the transient flag and the diagnostics."""

    def __init__(self, *args: object, _code: str = "VI000", _diagnostics: Sequence[Diagnostic] | None = None,
                 _transient: bool | None = None) -> None:
        super().__init__(*args)
        message = str(args[0]) if args else ""
        self.code = _code
        self.category: _Category = cast(_Category, _CATEGORY.get(_code[:2], "internal"))
        self.transient = _code in _TRANSIENT if _transient is None else _transient
        if not _diagnostics:
            _diagnostics = [_new(Diagnostic)._init(Severity.ERROR, _code, _code, "planner", message)]
        self.diagnostics: Sequence[Diagnostic] = list(_diagnostics)
        self.parameter: str | None = None


class InterfaceError(Error):
    pass


class DatabaseError(Error):
    pass


class DataError(DatabaseError):
    pass


class OperationalError(DatabaseError):
    pass


class IntegrityError(DatabaseError):
    pass


class InternalError(DatabaseError):
    pass


class ProgrammingError(DatabaseError):
    pass


class NotSupportedError(DatabaseError):
    pass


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
    """VN. The only exported name for this class: no ConnectionError alias, which would shadow the built-in."""


class VdbcTimeoutError(OperationalError):
    """VT. The only exported name for this class: no TimeoutError alias."""


class StateError(InterfaceError):
    """VS."""


class DriverInternalError(InternalError):
    """VI."""


class ExecutionError(Error):
    """The failure of one statement of a multi-statement execution, with the results that completed. The failure is
    __cause__."""

    def __init__(self, *args: object, _code: str = "VI000", _diagnostics: Sequence[Diagnostic] | None = None,
                 _transient: bool | None = None, _failed_index: int = 0, _failed_label: str | None = None,
                 _completed: Sequence[StatementResult] = ()) -> None:
        super().__init__(*args, _code=_code, _diagnostics=_diagnostics, _transient=_transient)
        self.failed_index = _failed_index
        self.failed_label = _failed_label
        self.completed = _completed
