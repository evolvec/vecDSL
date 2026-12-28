"""Core-owned deadlines (D33): every entry point that can block on a vendor SDK returns within its deadline
plus a small bound, whatever the driver does, and an abandoned call never blocks `close()`.

The fake driver below never returns from the call a test chooses (it waits on an event the test releases at the end),
as the Java Milvus insert and the Weaviate request of a sleeping machine did. Each test runs the API call
on a watchdog thread, so a regression fails the test after a few seconds instead of hanging the run."""

from __future__ import annotations

import json
import sys
import textwrap
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from vecdsl import _coverage, _deadline, _driver, _toolchain, vdbc

BOUND_S = 1.5
"""What the core may add to a deadline (thread start, the poll of a cancel, scheduling on a loaded CI machine)."""


class Hang:
    """Releases every call the fake driver holds when the test ends."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.entered = threading.Event()

    def block(self) -> None:
        self.entered.set()
        self.release.wait(120)


class NeverReturns:
    """A driver whose `hang` operations block until released; the others answer at once."""

    def __init__(self, hang: Hang, *operations: str, timeout: str = "core", cancel: bool = False) -> None:
        self.hang = hang
        self.operations = set(operations)
        self.timeout = timeout
        self.cancel = cancel
        self.closed: list[Any] = []
        self.valid = True
        self.calls: list[str] = []

    def _maybe(self, operation: str) -> None:
        self.calls.append(operation)
        if operation in self.operations:
            self.hang.block()

    def descriptor(self) -> _driver.Descriptor:
        return _driver.Descriptor("pinecone", "0.0.1", _driver.sdk_info("pinecone", "pinecone>=7.0,<8"),
                                  vdbc_version="0.1", vecdsl_range=">=1.0,<2.0")

    def features(self) -> vdbc.DriverFeatures:
        timeout: Any = self.timeout
        return _driver.features(cancel=self.cancel, timeout=timeout, windowed_totals=True)

    def accepts(self, url: str) -> bool:
        return url.startswith("vecdsl:pinecone:")

    def open(self, url: str, options: Any, env: Any) -> _driver.Session:
        self._maybe("open")
        return _driver.Session(True, {"id": len(self.calls)}, None)

    def wrap(self, client: Any, options: Any) -> _driver.Session:
        self._maybe("wrap")
        return _driver.Session(False, client, client)

    def execute(self, session: Any, plan: Any, bindings: Any, context: Any) -> Any:
        self._maybe("execute")
        return 7

    def is_valid(self, session: Any, timeout_ms: Any) -> bool:
        self._maybe("is_valid")
        return self.valid

    def translate(self, error: BaseException) -> _driver.VendorFailure:
        return _driver.VendorFailure("VE000", False, None, str(error))

    def server_version(self, session: Any) -> str | None:
        self._maybe("server_version")
        return "fake 1"

    def close(self, session: Any) -> None:
        self._maybe("close")
        self.closed.append(session)


@pytest.fixture
def hang() -> Iterator[Hang]:
    state = Hang()
    yield state
    state.release.set()


def install(monkeypatch: pytest.MonkeyPatch, fake: NeverReturns) -> None:
    monkeypatch.setattr(vdbc, "_driver_for", lambda vendor: vdbc._new(vdbc.Driver)._init(fake)
                        if vendor == "pinecone" else None)


def timed(action: Callable[[], Any], limit_s: float) -> tuple[float, Any, BaseException | None]:
    """Run `action` on a watchdog thread; fail when it has not returned after `limit_s` (the regression this file
    guards against is a call that never returns)."""
    box: dict[str, Any] = {}

    def run() -> None:
        try:
            box["value"] = action()
        except BaseException as error:  # noqa: BLE001
            box["error"] = error

    started = time.monotonic()
    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(limit_s)
    elapsed = time.monotonic() - started
    assert not worker.is_alive(), f"the call did not return within {limit_s:.1f} s"
    return elapsed, box.get("value"), box.get("error")


def info(kind: vdbc.ResultKind = vdbc.ResultKind.ROWS, index: int = 0) -> vdbc.StatementInfo:
    return vdbc._new(vdbc.StatementInfo)._init(index, f"s{index}", "VectorSearch", kind, (), (), ())


def call(connection: vdbc.Connection, *, timeout_ms: int | None = None, kind: vdbc.ResultKind = vdbc.ResultKind.ROWS,
         cancel: threading.Event | None = None) -> Any:
    driver = connection._driver
    assert driver is not None
    context = vdbc._Context(timeout_ms, False, connection._env, cancel or threading.Event())
    return connection._call_driver(driver, object(), {}, context, info(kind))  # type: ignore[arg-type]


# ---------------------------------------------------------------- execute


def test_a_statement_that_never_returns_gets_vt000_at_the_connection_deadline(monkeypatch: pytest.MonkeyPatch,
                                                                             hang: Hang) -> None:
    fake = NeverReturns(hang, "execute")
    install(monkeypatch, fake)
    connection = vdbc.connect("vecdsl:pinecone:x", options={"deadline.statementMs": 300})
    elapsed, _, error = timed(lambda: call(connection), 300 / 1000 + BOUND_S + 3)
    assert isinstance(error, vdbc.VdbcTimeoutError) and error.code == "VT000" and error.transient is True
    assert error.diagnostics[0].detail == "vecdsl.deadline"
    assert 0.3 <= elapsed <= 0.3 + BOUND_S


def test_no_timeout_set_is_not_unbounded_even_when_the_driver_says_vendor(monkeypatch: pytest.MonkeyPatch,
                                                                         hang: Hang) -> None:
    """Before D33 the core waited forever when `features().timeout` was "vendor" or no timeout was set (AS probe:
    a cancelled Milvus insert had not returned after 210 s)."""
    fake = NeverReturns(hang, "execute", timeout="vendor")
    install(monkeypatch, fake)
    connection = vdbc.connect("vecdsl:pinecone:x", options={"deadline.statementMs": 200})
    elapsed, _, error = timed(lambda: call(connection), 0.2 + BOUND_S + 3)
    assert isinstance(error, vdbc.Error) and error.code == "VT000"
    assert elapsed <= 0.2 + BOUND_S


def test_a_vendor_enforced_timeout_gets_its_grace_then_the_core_stops(monkeypatch: pytest.MonkeyPatch,
                                                                     hang: Hang) -> None:
    fake = NeverReturns(hang, "execute", timeout="vendor")
    install(monkeypatch, fake)
    connection = vdbc.connect("vecdsl:pinecone:x")
    elapsed, _, error = timed(lambda: call(connection, timeout_ms=100), 0.1 + 2 + BOUND_S + 3)
    assert isinstance(error, vdbc.Error) and error.code == "VT000"
    assert 0.1 + _deadline.VENDOR_GRACE_MS / 1000 - 0.05 <= elapsed <= 0.1 + _deadline.VENDOR_GRACE_MS / 1000 + BOUND_S


def test_close_returns_after_an_abandoned_call(monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    fake = NeverReturns(hang, "execute")
    install(monkeypatch, fake)
    connection = vdbc.connect("vecdsl:pinecone:x", options={"deadline.closeMs": 500})
    _, _, error = timed(lambda: call(connection, timeout_ms=100), 0.1 + BOUND_S + 3)
    assert isinstance(error, vdbc.Error) and error.code == "VT000"
    elapsed, _, error = timed(connection.close, 0.5 + BOUND_S + 3)
    assert error is None and connection.closed
    assert elapsed <= min(0.5, _deadline.CLOSE_GRACE_MS / 1000) + BOUND_S
    end = time.monotonic() + 1
    while not fake.closed and time.monotonic() < end:  # closeMs is used up by the wait, so the client closes just after
        time.sleep(0.01)
    assert fake.closed, "the owned client is closed under the abandoned call"


def test_close_returns_when_the_driver_close_never_returns(monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    fake = NeverReturns(hang, "close")
    install(monkeypatch, fake)
    connection = vdbc.connect("vecdsl:pinecone:x", options={"deadline.closeMs": 300})
    elapsed, _, error = timed(connection.close, 0.3 + BOUND_S + 3)
    assert error is None and connection.closed and elapsed <= 0.3 + BOUND_S


def test_the_next_call_waits_for_an_abandoned_one_only_within_its_own_deadline(monkeypatch: pytest.MonkeyPatch,
                                                                              hang: Hang) -> None:
    fake = NeverReturns(hang, "execute")
    install(monkeypatch, fake)
    connection = vdbc.connect("vecdsl:pinecone:x")
    timed(lambda: call(connection, timeout_ms=100), 0.1 + BOUND_S + 3)
    elapsed, _, error = timed(lambda: call(connection, timeout_ms=200), 0.2 + BOUND_S + 3)
    assert isinstance(error, vdbc.Error) and error.code == "VT000" and "did not start" in str(error)
    assert elapsed <= 0.2 + BOUND_S
    assert fake.calls.count("execute") == 1, "no second vendor call runs on a client that is still busy"
    hang.release.set()
    _, value, error = timed(lambda: call(connection, timeout_ms=2000), 2 + BOUND_S + 3)
    assert error is None and value == 7, "once the abandoned call ends, the connection works again"


def test_an_abandoned_write_makes_the_next_statement_revalidate(monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    fake = NeverReturns(hang, "execute")
    install(monkeypatch, fake)
    connection = vdbc.connect("vecdsl:pinecone:x")
    _, _, error = timed(lambda: call(connection, timeout_ms=100, kind=vdbc.ResultKind.COUNT), 0.1 + BOUND_S + 3)
    assert isinstance(error, vdbc.Error) and error.code == "VT000" and "may or may not be applied" in str(error)
    assert connection._dirty
    hang.release.set()
    fake.operations.clear()
    fake.valid = False
    _, _, error = timed(lambda: call(connection, timeout_ms=1000), 1 + BOUND_S + 3)
    assert isinstance(error, vdbc.Error) and error.code == "VN001"
    assert error.diagnostics[0].detail == "vecdsl.deadline.dirty"
    fake.valid = True
    _, value, error = timed(lambda: call(connection, timeout_ms=1000), 1 + BOUND_S + 3)
    assert error is None and value == 7 and not connection._dirty


def test_an_abandoned_read_does_not_make_the_connection_dirty(monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    fake = NeverReturns(hang, "execute")
    install(monkeypatch, fake)
    connection = vdbc.connect("vecdsl:pinecone:x")
    timed(lambda: call(connection, timeout_ms=100, kind=vdbc.ResultKind.ROWS), 0.1 + BOUND_S + 3)
    assert not connection._dirty


def test_cancel_of_a_call_that_ignores_it_gets_vt002_after_the_grace(monkeypatch: pytest.MonkeyPatch,
                                                                    hang: Hang) -> None:
    """The TypeScript Weaviate case of T-EXEC-6 waited for hours with a request in flight: cancel is now bounded."""
    fake = NeverReturns(hang, "execute", cancel=True)
    install(monkeypatch, fake)
    connection = vdbc.connect("vecdsl:pinecone:x")
    cancel = threading.Event()
    threading.Timer(0.2, cancel.set).start()
    elapsed, _, error = timed(lambda: call(connection, cancel=cancel), 0.2 + 2 + BOUND_S + 3)
    assert isinstance(error, vdbc.VdbcTimeoutError) and error.code == "VT002"
    assert error.diagnostics[0].detail == "vecdsl.cancelled"
    assert elapsed <= 0.2 + _deadline.CANCEL_GRACE_MS / 1000 + BOUND_S


# ---------------------------------------------------------------- connect, wrap, isValid, capabilities


def test_connect_that_never_returns_gets_vt001_and_a_late_session_is_closed(monkeypatch: pytest.MonkeyPatch,
                                                                           hang: Hang) -> None:
    fake = NeverReturns(hang, "open")
    install(monkeypatch, fake)
    elapsed, _, error = timed(lambda: vdbc.connect("vecdsl:pinecone:x", options={"deadline.connectMs": 300}),
                              0.3 + BOUND_S + 3)
    assert isinstance(error, vdbc.VdbcTimeoutError) and error.code == "VT001" and error.transient is True
    assert elapsed <= 0.3 + BOUND_S
    hang.release.set()
    for _ in range(100):
        if fake.closed:
            break
        time.sleep(0.02)
    assert fake.closed, "the session the driver opened after the deadline is closed by the core"


def test_wrap_that_never_returns_gets_vt001(monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    fake = NeverReturns(hang, "wrap")
    install(monkeypatch, fake)
    elapsed, _, error = timed(lambda: vdbc.wrap(object(), "pinecone", options={"deadline.connectMs": 200}),
                              0.2 + BOUND_S + 3)
    assert isinstance(error, vdbc.Error) and error.code == "VT001" and elapsed <= 0.2 + BOUND_S


def test_deadline_options_are_not_passed_to_the_driver_and_are_checked(monkeypatch: pytest.MonkeyPatch,
                                                                      hang: Hang) -> None:
    seen: list[Any] = []
    fake = NeverReturns(hang)
    original = fake.open
    def recording(url: str, options: Any, env: Any) -> _driver.Session:
        seen.append(dict(options))
        return original(url, options, env)

    fake.open = recording  # type: ignore[method-assign]
    install(monkeypatch, fake)
    vdbc.connect("vecdsl:pinecone:x", options={"deadline.statementMs": 50, "region": "eu"}).close()
    assert seen == [{"region": "eu"}]
    with pytest.raises(vdbc.VdbcConnectionError):
        vdbc.connect("vecdsl:pinecone:x", options={"deadline.statementMs": 0})


def test_is_valid_that_never_answers_is_false_within_its_timeout(monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    fake = NeverReturns(hang, "is_valid")
    install(monkeypatch, fake)
    connection = vdbc.connect("vecdsl:pinecone:x")
    elapsed, value, error = timed(lambda: connection.is_valid(200), 0.2 + BOUND_S + 3)
    assert error is None and value is False and elapsed <= 0.2 + BOUND_S
    elapsed, _, error = timed(connection.close, 2 + BOUND_S + 3)
    assert error is None


def test_is_valid_without_a_timeout_uses_the_connection_deadline(monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    fake = NeverReturns(hang, "is_valid")
    install(monkeypatch, fake)
    connection = vdbc.connect("vecdsl:pinecone:x", options={"deadline.validMs": 250})
    elapsed, value, _ = timed(connection.is_valid, 0.25 + BOUND_S + 3)
    assert value is False and elapsed <= 0.25 + BOUND_S


def test_a_server_version_that_never_answers_is_unknown(monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    fake = NeverReturns(hang, "server_version")
    install(monkeypatch, fake)
    monkeypatch.setitem(_deadline.DEFAULTS, "deadline.validMs", 200)
    connection = vdbc.connect("vecdsl:pinecone:x")
    driver = connection._driver
    assert driver is not None
    elapsed, value, _ = timed(lambda: driver._server_version(connection._session), 0.2 + BOUND_S + 3)
    assert value is None and elapsed <= 0.2 + BOUND_S


# ---------------------------------------------------------------- prepare (the toolchain process)


SILENT = textwrap.dedent('''
    import json, sys
    answer = json.load(open(sys.argv[1]))
    for line in sys.stdin:
        request = json.loads(line)
        if request["method"] == "initialize":
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": answer}) + "\\n")
            sys.stdout.flush()
        # every other request is never answered: the process is alive and silent
''')


def initialize_answer() -> dict[str, Any]:
    return {"protocol": "1", "toolchain": "0.1.0", "language": "1.1", "build": "silent",
            "ir": {"writes": ["1.1"], "reads": ["1.1"]},
            "targets": [{"id": v, "coverageSha256": _coverage.load(v).file_sha256} for v in _coverage.vendors()]}


@pytest.fixture
def silent_toolchain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_toolchain.Toolchain]:
    script = tmp_path / "silent.py"
    script.write_text(SILENT, encoding="utf-8")
    answer = tmp_path / "answer.json"
    answer.write_text(json.dumps(initialize_answer()), encoding="utf-8")
    bridge = _toolchain.Toolchain()
    bridge.configure(_toolchain.Settings((sys.executable, str(script), str(answer)), None, 30_000))
    bridge.set_validator(vdbc._validate_toolchain)
    monkeypatch.setattr(vdbc, "BRIDGE", bridge)
    monkeypatch.setattr(vdbc, "_fix_options", lambda: None)
    monkeypatch.setattr(vdbc, "_apply_core_options", lambda *a, **k: None)
    monkeypatch.setattr(vdbc._cache, "lookup", lambda *a, **k: None, raising=False)
    yield bridge
    bridge.shutdown()


def test_a_request_the_toolchain_never_answers_stops_at_the_deadline(silent_toolchain: _toolchain.Toolchain) -> None:
    silent_toolchain.initialize()
    pid = silent_toolchain.pid
    end = _deadline.end_after(400)
    elapsed, _, error = timed(lambda: silent_toolchain.request("prepare", {"text": "x"}, end), 0.4 + BOUND_S + 3)
    assert isinstance(error, _toolchain.ToolchainFailure) and error.detail == "vecdsl.deadline"
    assert elapsed <= 0.4 + BOUND_S
    assert silent_toolchain.pid is None and pid is not None, "the silent process is stopped; the next starts one"


def test_prepare_on_a_silent_toolchain_raises_vt000(silent_toolchain: _toolchain.Toolchain) -> None:
    text = "script s\ncreate collection c { primary id field id type int } if-not-exists\n"
    connection = vdbc.wrap(None, "pinecone", options={"deadline.prepareMs": 1500})  # level Core (conftest)
    elapsed, _, error = timed(lambda: connection.prepare(text), 1.5 + BOUND_S + 5)
    assert isinstance(error, vdbc.VdbcTimeoutError) and error.code == "VT000", repr(error)
    assert error.diagnostics[0].detail == "vecdsl.deadline"
    assert elapsed <= 1.5 + BOUND_S


def test_a_second_prepare_waits_for_the_first_only_within_its_own_deadline(
        silent_toolchain: _toolchain.Toolchain) -> None:
    text = "script s\ncreate collection c { primary id field id type int } if-not-exists\n"
    slow = vdbc.wrap(None, "pinecone", options={"deadline.prepareMs": 3000})
    quick = vdbc.wrap(None, "pinecone", options={"deadline.prepareMs": 300})
    first = threading.Thread(target=lambda: timed(lambda: slow.prepare(text), 10), daemon=True)
    first.start()
    time.sleep(0.5)
    elapsed, _, error = timed(lambda: quick.prepare(text), 0.3 + BOUND_S + 3)
    assert isinstance(error, vdbc.Error) and error.code == "VT000" and elapsed <= 0.3 + BOUND_S
    first.join(10)
