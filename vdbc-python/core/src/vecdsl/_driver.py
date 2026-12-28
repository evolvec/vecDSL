"""The driver toolkit: what a vendor driver needs from the core besides the protocols of `vecdsl.spi`.

`vecdsl.spi` (and `spi.pyi`) define what a driver implements. The objects a driver returns through those protocols are
core classes that applications never construct (`SdkInfo`, `DriverFeatures`, the error classes), so the core builds them
here for the driver. Nothing here is vendor-specific. Every name is a candidate for `spi.pyi`; until the interface
sketch has them, the module is private (`_driver`), and only the vendor drivers of this repository use it.

| name | for |
|---|---|
| `Descriptor`, `Session`, `Candidate`, `VendorFailure` | plain implementations of the protocols of `vecdsl.spi` |
| `sdk_info`, `features`, `installed_version` | the objects `descriptor().sdk` and `features()` return |
| `error(code, message, cause)` | a VDBC error of the class SPEC 8.3 and 11 give the code (for example VN003, VN004) |
| `RuntimeRefusal` | raised by a driver for a refusal its runtime raises at run time; the core reports VC003 (SPEC 9.4, rule 2) |
| `use_env`, `env_scope` | route a generated runtime's `env(name)` through the connection's resolver (SPEC 6.4, Binding, item 6) |
| `Watch` | a thread that interrupts a vendor call at the deadline or on `cancel()` (SPEC 6.4, Execution, item 6) |
"""

from __future__ import annotations

import contextlib
import contextvars
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from importlib import metadata
from types import ModuleType
from typing import Any, Literal

from . import _deadline, vdbc
from .vdbc import Conformance, DriverFeatures, JsonValue, SdkInfo

VDBC_VERSION = "0.1"
VECDSL_RANGE = ">=1.0,<2.0"
"""The core's own values. A driver declares its own in its Descriptor; the defaults are empty, not these (D40)."""


@dataclass
class Descriptor:
    """`spi.Descriptor`."""

    vendor: str
    driver_version: str
    sdk: SdkInfo
    conformance: Conformance = Conformance.EXECUTE
    vdbc_version: str = ""
    """The VDBC version the driver implements, a value of the driver's own (SPEC 5, item 10). Empty when the driver
    declares none: the core refuses such a driver (VI000, D40). Never the core's VDBC_VERSION."""
    vecdsl_range: str = ""
    """The vecDSL range the driver implements, a value of the driver's own; empty is refused like vdbc_version."""
    python_min: str | None = None


@dataclass
class Session:
    """`spi.Session`. `client` is the vendor's own client (what `Connection.unwrap()` returns); `runtime_client` is the
    client object of the generated runtime library, which the generated methods take; `settings` lists the session
    settings the driver changed on a wrapped client."""

    owned: bool
    client: Any
    runtime_client: Any
    settings: list[str] = field(default_factory=list)


@dataclass
class Candidate:
    """`spi.CandidateHit`."""

    key: str | int
    score: float | None
    fields: Mapping[str, JsonValue]
    native_score: float | None = None
    vectors: Mapping[str, Sequence[float]] | None = None
    highlight: JsonValue = None
    explanation: JsonValue = None


@dataclass
class VendorFailure:
    """`spi.VendorFailure`."""

    code: Literal["VE000", "VE001", "VE002", "VE003", "VN000", "VN001", "VT000", "VT001"]
    transient: bool
    vendor_code: str | None
    vendor_message: str


class RuntimeRefusal(Exception):
    """A refusal the generated runtime raised at run time (its `UnsupportedFeature`); the core reports VC003 with the
    runtime's message and the runtime's exception as the cause."""


def installed_version(package: str) -> str | None:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def sdk_info(package: str, supported: str) -> SdkInfo:
    """`SdkInfo` with the installed version of the package (None when it is not installed)."""
    return vdbc._new(SdkInfo)._init(package, installed_version(package), supported)


def features(*, cancel: bool, timeout: Literal["vendor", "core"], windowed_totals: bool,
             session_settings: Sequence[str] = (), native_score: bool = False) -> DriverFeatures:
    """`DriverFeatures` of a 0.1 driver: transactions none (D6), streaming false (D7), async through the executor (D4)."""
    return vdbc._new(DriverFeatures)._init("none", native_score, False, cancel, timeout, "executor", windowed_totals,
                                            tuple(session_settings))


def error(code: str, message: str, cause: BaseException | None = None) -> vdbc.Error:
    """A VDBC error of the class of `code` (SPEC 8.3, 11), source `driver`, with `cause` as its __cause__."""
    failure = vdbc._error(code, message, source="driver")
    if cause is not None:
        failure.__cause__ = cause
    return failure


# ---------------------------------------------------------------- environment references


_RESOLVER: contextvars.ContextVar[Callable[[str], str | None] | None] = contextvars.ContextVar("vecdsl_env",
                                                                                                 default=None)


def use_env(runtime: ModuleType) -> None:
    """Make the runtime library's `env(name)` resolve through the resolver of the executing connection.

    The generated code reads an `env("V")` reference with `rt.env("V")`, which reads the process environment. The
    connection's resolver (the `env` argument of `connect` and `wrap`) must decide instead. The runtime's function is
    wrapped once; outside an execution it behaves as before.
    """
    original = getattr(runtime, "env", None)
    if original is None or getattr(original, "__vecdsl_env__", False):
        return

    def env(name: str) -> str:
        resolver = _RESOLVER.get()
        if resolver is None:
            return str(original(name))
        value = resolver(name)
        if value is None:
            raise KeyError(f"environment variable {name} is not set")
        return value

    env.__vecdsl_env__ = True  # type: ignore[attr-defined]
    env.__wrapped__ = original  # type: ignore[attr-defined]
    runtime.env = env  # type: ignore[attr-defined]


@contextlib.contextmanager
def env_scope(resolver: Callable[[str], str | None]) -> Iterator[None]:
    token = _RESOLVER.set(resolver)
    try:
        yield
    finally:
        _RESOLVER.reset(token)


# ---------------------------------------------------------------- deadline and cancellation


_WATCHER = threading.local()
"""The watcher of the calling thread: a connection runs its statements on one thread, so it keeps one watcher, which
ends with that thread."""


class Watch:
    """Interrupts a vendor call when the context's deadline passes or the statement is cancelled.

    `interrupt` is the vendor's own way to stop the running call (for DuckDB `DuckDBPyConnection.interrupt`). After the
    call, `reason` is "timeout", "cancel" or None, so the driver can report a VT000 or a cancellation rather than the
    vendor's interrupt error.
    """

    def __init__(self, timeout_ms: int | None, cancelled: Callable[[], bool], interrupt: Callable[[], Any],
                 poll_seconds: float = 0.01) -> None:
        self._deadline = None if timeout_ms is None else time.monotonic() + timeout_ms / 1000.0
        self._cancelled = cancelled
        self._interrupt = interrupt
        self._poll = poll_seconds
        self._done = threading.Event()
        self.reason: str | None = None
        self._call: _deadline.Call | None = None

    def _run(self) -> None:
        while not self._done.wait(self._poll):
            if self.reason is None:
                if self._cancelled():
                    self.reason = "cancel"
                elif self._deadline is not None and time.monotonic() >= self._deadline:
                    self.reason = "timeout"
            if self.reason is not None:
                # Repeated until the call ends: a statement made of several vendor calls (a batched import) is stopped
                # at the next call when the interrupt arrives between two of them.
                try:
                    self._interrupt()
                except Exception:  # noqa: BLE001 - an interrupt that fails leaves the call running to its end
                    pass

    def __enter__(self) -> Watch:
        watcher = getattr(_WATCHER, "worker", None)
        if watcher is None:
            watcher = _WATCHER.worker = _deadline.Worker("vecdsl-watch")
        self._call = watcher.call(self._run)
        return self

    def __exit__(self, *exc: object) -> None:
        self._done.set()
        if self._call is not None:
            self._call.finished.wait()
