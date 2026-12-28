"""The worker thread of a connection: one thread runs its statements, and the guarantees of the core-owned deadlines
(D33) hold as they did with a thread per statement."""

from __future__ import annotations

import contextvars
import gc
import threading
import time
import weakref
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from test_deadline import Hang, NeverReturns, call, install, timed

from vecdsl import _driver, vdbc


class Scripted(NeverReturns):
    """A driver whose `execute` runs the action the test gives it."""

    def __init__(self, hang: Hang, action: Callable[[Any], Any] = lambda context: 7) -> None:
        super().__init__(hang, timeout="vendor")
        self.action = action

    def execute(self, session: Any, plan: Any, bindings: Any, context: Any) -> Any:
        return self.action(context)


@pytest.fixture
def hang() -> Iterator[Hang]:
    state = Hang()
    yield state
    state.release.set()


def connect(monkeypatch: pytest.MonkeyPatch, fake: NeverReturns, **options: int) -> vdbc.Connection:
    install(monkeypatch, fake)
    return vdbc.connect("vecdsl:pinecone:x", options={f"deadline.{key}": value for key, value in options.items()})


def workers() -> set[threading.Thread]:
    return {t for t in threading.enumerate() if t.name in ("vecdsl-connection", "vecdsl-watch")}


def ended(threads: set[threading.Thread], limit_s: float = 2.0) -> bool:
    end = time.monotonic() + limit_s
    while any(t.is_alive() for t in threads):
        if time.monotonic() > end:
            return False
        time.sleep(0.005)
    return True


def test_the_statements_and_probes_of_a_connection_share_one_thread(monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    seen: list[threading.Thread] = []
    connection = connect(monkeypatch, Scripted(hang, lambda context: seen.append(threading.current_thread())))
    for _ in range(20):
        call(connection)
        assert connection.is_valid()
    assert len(set(seen)) == 1 and seen[0] is not threading.current_thread()
    connection.close()


def test_no_thread_is_left_after_close(monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    before = workers()
    connection = connect(monkeypatch, Scripted(hang))
    call(connection)
    assert len(workers() - before) == 1
    connection.close()
    assert not workers() - before


def test_no_thread_is_left_after_a_connection_that_was_never_closed(monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    before = workers()
    connection = connect(monkeypatch, Scripted(hang))
    call(connection)
    started = workers() - before
    del connection
    gc.collect()
    assert started and ended(started)


def test_a_statement_after_a_timeout_never_gets_the_result_of_the_abandoned_one(monkeypatch: pytest.MonkeyPatch,
                                                                              hang: Hang) -> None:
    release = threading.Event()
    first = True

    def action(context: Any) -> str:
        nonlocal first
        if first:
            first = False
            release.wait(30)
            return "late"
        return "own"

    connection = connect(monkeypatch, Scripted(hang, action))
    with pytest.raises(vdbc.Error) as failure:
        call(connection, timeout_ms=100)
    assert failure.value.code == "VT000"
    threading.Timer(0.2, release.set).start()
    assert [call(connection, timeout_ms=5_000) for _ in range(3)] == ["own"] * 3
    connection.close()


def test_a_thread_stuck_in_the_client_is_given_up_and_replaced(monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    before = workers()
    fake = NeverReturns(hang, "execute")
    connection = connect(monkeypatch, fake, closeMs=5_000)
    with pytest.raises(vdbc.Error):
        call(connection, timeout_ms=100)
    stuck = workers() - before
    elapsed, _, error = timed(connection.close, 4.0)
    assert error is None and fake.closed, "the client is closed under the stuck call, on another thread"
    assert workers() - before == stuck
    hang.release.set()
    assert ended(stuck)


def test_cancel_from_another_thread_stops_the_statement_and_keeps_the_thread(monkeypatch: pytest.MonkeyPatch,
                                                                            hang: Hang) -> None:
    seen: list[threading.Thread] = []

    def action(context: Any) -> int:
        seen.append(threading.current_thread())
        end = time.monotonic() + (30 if len(seen) == 1 else 0)
        while time.monotonic() < end:
            if context.cancelled():
                raise RuntimeError("interrupted")
            time.sleep(0.005)
        return 7

    connection = connect(monkeypatch, Scripted(hang, action))
    cancel = threading.Event()
    threading.Timer(0.1, cancel.set).start()
    elapsed, _, error = timed(lambda: call(connection, cancel=cancel), 5.0)
    assert isinstance(error, vdbc.Error) and error.code == "VT002" and elapsed < 1.5
    assert call(connection) == 7 and len(set(seen)) == 1
    connection.close()


def test_close_while_a_statement_of_another_thread_runs(monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    before = workers()
    fake = NeverReturns(hang, "execute")
    connection = connect(monkeypatch, fake)
    box: list[Any] = []
    running = threading.Thread(target=lambda: box.append(call(connection)), daemon=True)
    running.start()
    assert hang.entered.wait(5)
    elapsed, _, error = timed(connection.close, 5.0)
    assert error is None and fake.closed and not box
    left = workers() - before
    hang.release.set()
    running.join(5)
    assert box == [7], "the statement that ran got its own result"
    assert ended(left)


def test_threads_that_take_turns_and_threads_that_overlap(monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    both = threading.Barrier(2)

    connection = connect(monkeypatch, Scripted(hang, lambda context: threading.get_ident()))
    turns: list[int] = []
    for _ in range(4):
        turn = threading.Thread(target=lambda: turns.append(call(connection)))
        turn.start()
        turn.join()
    assert len(set(turns)) == 1

    fake: Any = connection._driver
    fake._impl.action = lambda context: (both.wait(5), threading.get_ident())[1]
    overlap: list[int] = []
    pair = [threading.Thread(target=lambda: overlap.append(call(connection, timeout_ms=5_000))) for _ in range(2)]
    for thread in pair:
        thread.start()
    for thread in pair:
        thread.join(6)
    assert len(set(overlap)) == 2, "a statement never waits for a running one of another thread"
    connection.close()


def test_a_statement_leaves_nothing_on_the_thread(monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    variable: contextvars.ContextVar[int] = contextvars.ContextVar("left", default=0)

    class Big:
        pass

    def action(context: Any) -> Any:
        found = variable.get()
        variable.set(found + 1)
        return found, Big()

    connection = connect(monkeypatch, Scripted(hang, action))
    found, big = call(connection)
    kept = weakref.ref(big)
    del big
    gc.collect()
    assert kept() is None, "the idle thread keeps no result"
    assert call(connection)[0] == found == 0
    connection.close()


def test_a_watch_never_interrupts_after_its_call_and_the_watcher_ends_with_the_connection(
        monkeypatch: pytest.MonkeyPatch, hang: Hang) -> None:
    before = workers()
    interrupted: list[str] = []
    reasons: list[str | None] = []

    def action(context: Any) -> int:
        with _driver.Watch(context.timeout_ms, context.cancelled, lambda: interrupted.append("x")) as watch:
            time.sleep(0.05 if len(reasons) == 0 else 0)
        reasons.append(watch.reason)
        return len(interrupted)

    connection = connect(monkeypatch, Scripted(hang, action))
    count = call(connection, timeout_ms=20)
    assert count >= 1
    for _ in range(10):
        assert call(connection, timeout_ms=5_000) == count
    assert reasons == ["timeout"] + [None] * 10
    started = workers() - before
    assert len(started) == 2
    connection.close()
    assert ended(started)
