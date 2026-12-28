"""VDBC 0.1 Driver SPI for Python: what a vendor driver implements once.

A vendor driver is a distribution of its own, vecdsl-driver-<vendor>, that depends on the core and on the vendor SDK. It
registers a factory in the entry point group 'vecdsl.drivers', for example
    [project.entry-points."vecdsl.drivers"]
    duckdb = "vecdsl_driver_duckdb:driver"
A driver never depends on the toolchain: it receives the generated method of each statement through the plan. A
VendorDriver is shared by every connection of the process and must be safe to call from several threads; a Session is
used from one thread at a time.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal, Protocol

from . import _driver as _toolkit
from . import _ir
from .vdbc import Conformance, DriverFeatures, Error, JsonValue, ProvenanceEntry, ResultKind, SdkInfo


class Descriptor(Protocol):
    vendor: str
    driver_version: str
    vdbc_version: str
    vecdsl_range: str
    sdk: SdkInfo
    conformance: Conformance
    python_min: str | None
    """A Python version above the minimum of SPEC 5, item 7, when the SDK requires one; None otherwise."""


class Session(Protocol):
    """A vendor client adopted or opened by the driver (SPEC 9.1)."""

    owned: bool
    client: Any
    """The vendor's own client: what Connection.unwrap() returns."""
    runtime_client: Any
    """The client object of the generated runtime library, which the generated methods take (plan.compiled)."""
    settings: list[str]
    """The session settings the driver changed on a wrapped client (a subset of features().session_settings)."""


class CollectionInfo(Protocol):
    """What the generated code passes to the runtime about a collection (SPEC 9.3)."""

    name: str
    key_field: str
    key_type: str
    vector_fields: Mapping[str, Mapping[str, JsonValue]]


class StatementPlan(Protocol):
    """Produced by the core for one statement (SPEC 9.3)."""

    index: int
    label: str | None
    construct: str
    kind: ResultKind
    ir: Mapping[str, JsonValue]
    """The IR node of the statement."""
    collections: Mapping[str, CollectionInfo]
    parameters: Sequence[str]
    provenance: Sequence[ProvenanceEntry]
    compiled: Callable[..., Any]
    """The generated method of the statement, loaded from the generated module (SPEC 3.1, 9.3). Always present."""


class ExecutionContext(Protocol):
    timeout_ms: int | None
    native_score: bool
    def cancelled(self) -> bool: ...
    env: Callable[[str], str | None]


class CandidateHit(Protocol):
    key: str | int
    score: float | None
    native_score: float | None
    fields: Mapping[str, JsonValue]
    vectors: Mapping[str, Sequence[float]] | None
    highlight: JsonValue
    explanation: JsonValue


RawResult = (
    Sequence[CandidateHit]
    | Mapping[Literal["hits", "total", "aggregations", "groups"], JsonValue]
    | Mapping[str, int]
    | JsonValue
    | None
)
"""The shapes of SPEC 9.3: hit list, groups or {hits, total, aggregations}; named counts, with the list `generated_keys`
after an insert into an auto-id collection; a value; nothing; for BATCH a
list of raw results. The plan's kind tells the core which shape to expect."""


class VendorFailure(Protocol):
    code: Literal["VE000", "VE001", "VE002", "VE003", "VN000", "VN001", "VT000", "VT001"]
    transient: bool
    vendor_code: str | None
    vendor_message: str


class VendorDriver(Protocol):
    def descriptor(self) -> Descriptor: ...
    def features(self) -> DriverFeatures: ...
    def accepts(self, url: str) -> bool: ...
    def open(self, url: str, options: Mapping[str, Any], env: Callable[[str], str | None]) -> Session:
        """Build an owned vendor client. Options may name environment variables, never carry secrets (SPEC 10)."""
    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        """Adopt an application's client; apply and report the session settings of features().session_settings."""
    def execute(self, session: Session, plan: StatementPlan, bindings: Mapping[str, Any], context: ExecutionContext) -> RawResult:
        """Call plan.compiled on the session's client with the bound arguments, with the semantics of SEMANTICS.md
        (SPEC 9.1, 9.4). A refusal the runtime raises at run time is translated to VC003."""
    def translate(self, error: BaseException) -> VendorFailure:
        """Map a vendor exception to a VDBC code, keeping the vendor's code and message (SPEC 8.3)."""
    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        """A positive check of the client (SPEC 6.3, item 4, 9.1)."""
    def server_version(self, session: Session) -> str | None: ...
    def close(self, session: Session) -> None: ...


class RuntimeRefusal(_toolkit.RuntimeRefusal):
    """Raised by execute for a refusal the runtime raised at run time; the core reports VC003 with the runtime's message
    (SPEC 9.4, rule 2)."""


def sdk_info(package: str, supported: str) -> SdkInfo:
    """SdkInfo with the installed version of the package (None when it is not installed)."""
    return _toolkit.sdk_info(package, supported)


def driver_features(*, cancel: bool, timeout: Literal["vendor", "core"], windowed_totals: bool,
                    session_settings: Sequence[str] = (), native_score: bool = False) -> DriverFeatures:
    """DriverFeatures of a 0.1 driver: transactions none (D6), streaming false (D7), async through the executor (D4)."""
    return _toolkit.features(cancel=cancel, timeout=timeout, windowed_totals=windowed_totals,
                             session_settings=session_settings, native_score=native_score)


def kind_of(node: Mapping[str, JsonValue]) -> ResultKind:
    """The result kind of the IR node of a statement, by the table of SPEC 6.5: SKIPPED for a connection statement,
    otherwise the kind of its construct (DONE for a construct the table does not name). The core gives a plan this kind
    as plan.kind; a driver asks it for each child of a BATCH plan (the `queries` of a BatchQuery, the `methods` of a
    Transaction, in plan.ir) to find the ROWS items whose hits it adapts (D40)."""
    return ResultKind(_ir.kind(dict(node)))


def driver_error(code: str, message: str, cause: BaseException | None = None) -> Error:
    """A VDBC error of the class of code (SPEC 8.3, 11), source driver, with cause as its __cause__."""
    return _toolkit.error(code, message, cause)
