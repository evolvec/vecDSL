"""Core-owned deadlines (SPEC 6.3, item 13; 6.4, "Execution", item 6; D33).

Every API entry point that can block on a vendor SDK runs the SDK call on a worker thread and waits for it with a
deadline the core owns. On expiry the caller gets its error at once and the call is abandoned: the worker thread goes
on until the SDK returns (Python cannot interrupt a thread blocked in a socket read), its result is discarded, and the
connection remembers it so that the next call on the connection waits for it within its own deadline instead of
running a second call on the same client (a connection is used from one thread at a time, SPEC 6.3, item 12).

Cost of an abandoned call: one daemon thread (its stack is reserved, a few tens of KB resident) and the vendor's socket,
until the SDK returns or the owned client is closed by `close()`. A connection never has more than one abandoned
execute or probe and one abandoned close, because a call does not start while an earlier one still runs.

The statements and probes of a connection run on one worker thread the connection keeps (`Worker`), because starting a
thread per statement costs more than the rest of the core. The thread an abandoned call holds is never reused: the
connection gives it up and the next call runs on a new one. The connection's `close()` ends the thread.
"""

from __future__ import annotations

import contextlib
import contextvars
import queue
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

DEFAULTS: dict[str, int] = {
    "deadline.connectMs": 60_000,
    "deadline.statementMs": 600_000,
    "deadline.validMs": 30_000,
    "deadline.closeMs": 30_000,
    "deadline.prepareMs": 300_000,
}
"""The default deadlines (milliseconds). A connection option of the same name overrides one for that connection."""

KEYS = tuple(DEFAULTS)
VENDOR_GRACE_MS = 2_000
"""When the driver passes `setTimeout` to the SDK (`features().timeout` "vendor"), the core waits this much longer, so
the vendor's own timeout error, with its cause, reaches the caller when the SDK keeps its word."""
CANCEL_GRACE_MS = 2_000
"""After `cancel()`, the time the driver has to stop the vendor call before the core abandons it with VT002."""
CLOSE_GRACE_MS = 2_000
"""The time `close()` waits for an abandoned call before it closes the client under it."""
POLL_S = 0.02


class Deadlines:
    """The deadlines of one connection (milliseconds)."""

    def __init__(self, options: Mapping[str, Any] | None = None) -> None:
        values = dict(DEFAULTS)
        for key in KEYS:
            if options and options.get(key) is not None:
                value = options[key]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                    raise ValueError(f"the option {key} is a positive number of milliseconds, not {value!r}")
                values[key] = int(value)
        self.connect_ms = values["deadline.connectMs"]
        self.statement_ms = values["deadline.statementMs"]
        self.valid_ms = values["deadline.validMs"]
        self.close_ms = values["deadline.closeMs"]
        self.prepare_ms = values["deadline.prepareMs"]


class Call:
    """One blocking call on a daemon thread: a thread of its own, or the thread of the `worker` given."""

    def __init__(self, work: Callable[[], Any], name: str, worker: Worker | None = None) -> None:
        self._work = work
        self.finished = threading.Event()
        self._lock = threading.Lock()
        self._late: Callable[[Any], None] | None = None
        self.abandoned = False
        self.value: Any = None
        self.error: BaseException | None = None
        self.thread = worker.run(self) if worker is not None else self._own_thread(name)

    def _own_thread(self, name: str) -> threading.Thread:
        thread = threading.Thread(target=self.execute, name=name, daemon=True)
        thread.start()
        return thread

    def execute(self) -> None:
        """The body of the call, on its thread."""
        try:
            self.value = self._work()
        except BaseException as error:  # noqa: BLE001 - carried to the caller
            self.error = error
        finally:
            with self._lock:
                self.finished.set()
                late = self._late if self.abandoned else None
            if late is not None and self.error is None:
                with contextlib.suppress(Exception):  # reclaiming a late result never raises anywhere
                    late(self.value)

    @property
    def done(self) -> bool:
        return self.finished.is_set()

    def wait_until(self, end: float, cancelled: Callable[[], bool] | None = None) -> str:
        """Wait until the call ends ("done"), `end` passes ("deadline") or, after `cancelled()` turned true, the cancel
        grace passes ("cancelled")."""
        cancel_end: float | None = None
        while True:
            now = time.monotonic()
            if cancelled is not None and cancel_end is None and cancelled():
                cancel_end = now + CANCEL_GRACE_MS / 1000.0
            limit = end if cancel_end is None else min(end, cancel_end)
            step = max(0.0, limit - now)
            if cancelled is not None and cancel_end is None:
                step = min(step, POLL_S)
            if self.finished.wait(step):
                return "done"
            now = time.monotonic()
            if cancel_end is not None and now >= cancel_end:
                return "cancelled"
            if now >= end:
                return "deadline"

    def abandon(self, late: Callable[[Any], None] | None = None) -> None:
        """Discard the result; `late` receives a value that arrives after this (to release a late session)."""
        with self._lock:
            self.abandoned = True
            self._late = late
            finished = self.finished.is_set()
        if finished and late is not None and self.error is None:
            with contextlib.suppress(Exception):  # reclaiming a late result never raises anywhere
                late(self.value)

    def result(self) -> Any:
        if self.error is not None:
            raise self.error
        return self.value


class Worker:
    """A daemon thread that runs the calls of one connection one after another.

    `call` never waits for another call: when the thread still runs one (an abandoned call, or a call of another thread),
    the thread is left to it and the new call gets a new thread. The thread ends with `stop()` or when the Worker is
    collected, after the call it runs. It does not refer to its Worker, and neither keeps anything of a finished call.
    """

    def __init__(self, name: str) -> None:
        self._name = name
        self._lock = threading.Lock()
        self._calls: queue.SimpleQueue[Call | None] | None = None
        self._last: threading.Event | None = None
        self._thread: threading.Thread | None = None
        self._stopped = False

    def call(self, work: Callable[[], Any]) -> Call:
        return Call(work, self._name, self)

    def run(self, call: Call) -> threading.Thread:
        with self._lock:
            thread, calls = self._thread, self._calls
            if thread is None or calls is None or not thread.is_alive() or not self._idle():
                if calls is not None:
                    calls.put(None)
                calls = queue.SimpleQueue()
                thread = threading.Thread(target=_serve, args=(calls,), name=self._name, daemon=True)
                thread.start()
                self._thread, self._calls = thread, calls
            self._last = call.finished
            calls.put(call)
            if self._stopped:
                calls.put(None)
                self._thread, self._calls = None, None
            return thread

    def _idle(self) -> bool:
        return self._last is None or self._last.is_set()

    def stop(self) -> None:
        """End the thread after the call it runs. An idle thread has ended when this returns."""
        with self._lock:
            self._stopped = True
            thread, calls = self._thread, self._calls
            idle = self._idle()
            self._thread, self._calls = None, None
        if calls is not None:
            calls.put(None)
        if thread is not None and idle and thread is not threading.current_thread():
            thread.join(CLOSE_GRACE_MS / 1000.0)

    def __del__(self) -> None:
        calls = getattr(self, "_calls", None)
        if calls is not None:
            calls.put(None)


def _serve(calls: queue.SimpleQueue[Call | None]) -> None:
    """The loop of a worker thread. Each call has an empty context, as on a thread of its own, so that no context
    variable a call sets reaches the next one."""
    while True:
        call = calls.get()
        if call is None:
            return
        contextvars.Context().run(call.execute)
        del call


def end_after(milliseconds: float) -> float:
    return time.monotonic() + milliseconds / 1000.0


def left_ms(end: float) -> float:
    return max(0.0, (end - time.monotonic()) * 1000.0)


_SCOPE = threading.local()


def prepare_end() -> float | None:
    """The end of the prepare deadline of the calling thread, when one is running (set by `scope`)."""
    return getattr(_SCOPE, "end", None)


class scope:  # noqa: N801 - used as a context manager
    """The prepare deadline of the calling thread, read by the toolchain requests it makes."""

    def __init__(self, milliseconds: float) -> None:
        self._end = end_after(milliseconds)
        self._saved: float | None = None

    def __enter__(self) -> float:
        self._saved = getattr(_SCOPE, "end", None)
        _SCOPE.end = self._end if self._saved is None else min(self._saved, self._end)
        return float(_SCOPE.end)

    def __exit__(self, *exc: object) -> None:
        _SCOPE.end = self._saved
