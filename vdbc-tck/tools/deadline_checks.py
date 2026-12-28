"""T-EXEC-8 and T-CONN-6 in the Python adapter (D33): core-owned deadlines measured through a real driver.

The cases are `vdbc-tck/tcklib/deadlines.py`'s; `python_adapter.py` registers the two checks with one line each
and hands over its helpers (`Fresh`, `program_of`, `slow_rows`, `vendor_of`, `server_options`, `RAISED`). The TypeScript
(`vdbc-typescript/tck/execute_deadlines.mjs`) and Java (`vdbc-java/tck/.../Deadlines.java`) adapters do the same steps
with the same bounds.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

try:
    from vecdsl import vdbc
except ImportError:  # pragma: no cover - a tool that only imports python_adapter (ci/test_platform_fixes.py)
    vdbc = None  # type: ignore[assignment]  # the adapter process, which runs the checks, has the core

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from tcklib import execute as tck_execute  # noqa: E402
from tcklib import servers  # noqa: E402
from tcklib.deadlines import BOUND_MS, CLOSE_GRACE_MS, STALL_DEADLINES, VENDOR_GRACE_MS  # noqa: E402

TRANSIENT_STOPS = ("VT000", "VT001", "VN000", "VN001", "VE001")
"""What a call that cannot reach its server may raise: the core's deadline (VT000, VT001), or the SDK's own transient
error when the SDK gave up first."""


class StallProxy:
    """`tools/stall_proxy.py` as a child process; a `grpcPort` among the options is proxied too (`--also`)."""

    def __init__(self, url: str, mode: str, options: dict[str, Any] | None = None) -> None:
        self.options = dict(options or {})
        also = ["--also", str(self.options["grpcPort"])] if isinstance(self.options.get("grpcPort"), int) else []
        self.process = subprocess.Popen([sys.executable, str(HERE / "stall_proxy.py"), "--url", url, "--mode", mode,
                                         *also], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        assert self.process.stdout is not None
        self.answer = json.loads(self.process.stdout.readline() or '{"error": "the proxy did not start"}')
        mapped = (self.answer.get("also") or {}).get(str(self.options.get("grpcPort")))
        if mapped is not None:
            self.options["grpcPort"] = mapped

    @property
    def url(self) -> str | None:
        return self.answer.get("url")

    def freeze(self) -> None:
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.write("freeze\n")
        self.process.stdin.flush()
        self.process.stdout.readline()

    def stop(self) -> None:
        try:
            if self.process.stdin is not None:
                self.process.stdin.close()
            self.process.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            self.process.kill()


def _grpc(url: str, h: Any) -> dict[str, Any]:
    """The gRPC port option a Weaviate connection of the adapter gets (Fresh.connect's rule), to be proxied as well."""
    if h.vendor_of(url) == "weaviate":
        return {"grpcPort": h.weaviate_grpc_port()}
    return {}


def _ms(started: float) -> float:
    return (time.monotonic() - started) * 1000


def _raise(h: Any, error: vdbc.Error) -> None:
    h.RAISED.append((error.code, type(error).__name__, error.transient, error.category))


def _timed_close(connection: Any) -> float:
    started = time.monotonic()
    connection.close()
    return _ms(started)


def check_exec8(url: str, case: str, h: Any) -> tuple[str, str]:
    target = h.vendor_of(url)
    if case.startswith("slow"):
        return _slow(url, target, h)
    return _stall(url, target, h)


def _slow(url: str, target: str, h: Any) -> tuple[str, str]:
    with h.Fresh(url) as fresh:
        fresh.chdir({"big.jsonl": h.slow_rows()})
        connection = fresh.connect(options={"deadline.closeMs": STALL_DEADLINES["deadline.closeMs"]})
        mode = connection.capabilities().features().timeout
        prepared = connection.prepare(h.program_of("tck_slow"))
        prepared.execute("dropItems")
        prepared.execute("createItems")
        prepared.set_timeout(100)
        started = time.monotonic()
        try:
            prepared.execute("bulkLoad")
            connection.close()
            return "fail", "the import finished within 100 ms; the check needs a slower statement"
        except vdbc.Error as error:
            _raise(h, error)
            elapsed = _ms(started)
            failure = error
        closing = _timed_close(connection)
    limit = 100 + (VENDOR_GRACE_MS if mode == "vendor" else 0) + BOUND_MS
    close_limit = STALL_DEADLINES["deadline.closeMs"] + CLOSE_GRACE_MS + BOUND_MS
    detail = failure.diagnostics[0].detail if failure.diagnostics else None
    ok = (failure.code == "VT000" and failure.transient is True and elapsed <= limit and closing <= close_limit)
    return ("pass" if ok else "fail",
            f"{target} (features().timeout {mode}): a bulk import of 100000 rows with setTimeout(100) raised "
            f"{failure.code} (detail {detail}, transient {failure.transient}) after {elapsed:.0f} ms (bound "
            f"{limit} ms); close() returned after {closing:.0f} ms (bound {close_limit} ms)")


def _stall(url: str, target: str, h: Any) -> tuple[str, str]:
    if not servers.is_server(url):
        return "skip", (f"{target} at {url.split(':', 2)[2]!r} is embedded: there is no network to stall "
                        "(slow@ covers it)")
    proxy = StallProxy(url, "forward", {**_grpc(url, h), **(h.server_options(url) or {}), **STALL_DEADLINES})
    try:
        if proxy.url is None:
            return "skip", f"the URL names no host and port to proxy: {proxy.answer.get('error')}"
        connection = vdbc.connect(proxy.url, options=proxy.options)
        prepared = connection.prepare(tck_execute.PROGRAMS[tck_execute.readonly_program(target)])
        first = prepared.statements()[0].label
        prepared.execute(first)  # the client's connection to the server goes through the proxy now
        proxy.freeze()
        started = time.monotonic()
        try:
            prepared.execute(first)
            elapsed = _ms(started)
            connection.close()
            return "skip", (f"{target}: {first} completed in {elapsed:.0f} ms with the proxy frozen: the SDK reached "
                            "the server on a port the proxy does not carry")
        except vdbc.Error as error:
            _raise(h, error)
            elapsed = _ms(started)
            failure = error
        closing = _timed_close(connection)
    finally:
        proxy.stop()
    limit = STALL_DEADLINES["deadline.statementMs"] + BOUND_MS
    close_limit = STALL_DEADLINES["deadline.closeMs"] + CLOSE_GRACE_MS + BOUND_MS
    detail = failure.diagnostics[0].detail if failure.diagnostics else None
    ok = (failure.code in TRANSIENT_STOPS and failure.transient is True and elapsed <= limit
          and closing <= close_limit)
    return ("pass" if ok else "fail",
            f"{target}: {first} with the server's answers stopped (no setTimeout, deadline.statementMs "
            f"{STALL_DEADLINES['deadline.statementMs']}) raised {failure.code} (detail {detail}) after "
            f"{elapsed:.0f} ms "
            f"(bound {limit} ms); close() returned after {closing:.0f} ms (bound {close_limit} ms)")


def check_conn6(url: str, case: str, h: Any) -> tuple[str, str]:
    target = h.vendor_of(url)
    if case.startswith("bounded"):
        return _bounded(url, target, h)
    if not servers.is_server(url):
        return "skip", f"{target} is embedded: there is no server to hold the connection (bounded@ covers it)"
    proxy = StallProxy(url, "blackhole", {**_grpc(url, h), **(h.server_options(url) or {}), **STALL_DEADLINES})
    try:
        if proxy.url is None:
            return "skip", f"the URL names no host and port to proxy: {proxy.answer.get('error')}"
        started = time.monotonic()
        try:
            connection = vdbc.connect(proxy.url, options=proxy.options)
        except vdbc.Error as error:
            _raise(h, error)
            elapsed = _ms(started)
            limit = STALL_DEADLINES["deadline.connectMs"] + BOUND_MS
            ok = error.code in TRANSIENT_STOPS and error.transient is True and elapsed <= limit
            return ("pass" if ok else "fail",
                    f"{target}: connect to a server that never answers raised {error.code} after {elapsed:.0f} ms "
                    f"(bound {limit} ms)")
        opened = _ms(started)
        started = time.monotonic()
        valid = connection.is_valid()
        checked = _ms(started)
        closing = _timed_close(connection)
    finally:
        proxy.stop()
    if valid is True:
        return "skip", (f"{target}: connect and isValid() succeeded through a proxy that never answers: the SDK "
                        "reached the server on a port the proxy does not carry (a gRPC or config port named apart "
                        "from the URL)")
    valid_limit = STALL_DEADLINES["deadline.validMs"] + BOUND_MS
    close_limit = STALL_DEADLINES["deadline.closeMs"] + CLOSE_GRACE_MS + BOUND_MS
    ok = valid is False and checked <= valid_limit and closing <= close_limit
    return ("pass" if ok else "fail",
            f"{target}: connect to a server that never answers returned after {opened:.0f} ms (the SDK connects "
            f"lazily); isValid() was {valid} after {checked:.0f} ms (bound {valid_limit} ms); close() returned after "
            f"{closing:.0f} ms (bound {close_limit} ms)")


def _bounded(url: str, target: str, h: Any) -> tuple[str, str]:
    with h.Fresh(url) as fresh:
        started = time.monotonic()
        connection = fresh.connect(options=dict(STALL_DEADLINES))
        opened = _ms(started)
        started = time.monotonic()
        valid = connection.is_valid(1000)
        checked = _ms(started)
        closing = _timed_close(connection)
    limits = (STALL_DEADLINES["deadline.connectMs"] + BOUND_MS, 1000 + BOUND_MS,
              STALL_DEADLINES["deadline.closeMs"] + CLOSE_GRACE_MS + BOUND_MS)
    ok = valid is True and opened <= limits[0] and checked <= limits[1] and closing <= limits[2]
    return ("pass" if ok else "fail",
            f"{target}: connect {opened:.0f} ms (bound {limits[0]}), isValid(1000) {valid} after {checked:.0f} ms "
            f"(bound {limits[1]}), close() {closing:.0f} ms (bound {limits[2]})")
