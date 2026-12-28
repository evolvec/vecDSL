"""The reset retry: after a timeout the whole reset runs again, lists
the server again and drops only what is still new, so a delete that timed out and then succeeded is never sent twice;
an answer of the server (a missing object) is not retried; vendors outside RESET_RETRY_VENDORS are unchanged; the
clients of Redis and MongoDB carry explicit timeouts and no retry of their own."""

from __future__ import annotations

import importlib.util
from typing import Any

import pytest

from tcklib import servers


class FakeServer:
    """A server whose first delete times out after it took effect (a late success), as a busy engine does."""

    def __init__(self, late_successes: int = 1) -> None:
        self.objects = {"books", "shelf"}
        self.deletes: list[str] = []
        self.late = late_successes

    def inventory(self, url: str) -> dict[str, list[str]]:
        return {"indexes": sorted(self.objects)}

    def reset(self, url: str, before: dict[str, list[str]]) -> list[str]:
        now = self.inventory(url)
        dropped = []
        for name in [n for n in now["indexes"] if n not in before["indexes"]]:
            if name not in self.objects:
                raise ValueError(f"Unknown index name {name}")  # what a second FT.DROPINDEX answers
            self.objects.discard(name)
            self.deletes.append(name)
            if self.late:
                self.late -= 1
                raise TimeoutError("Timeout reading from socket")
            dropped.append(f"index {name}")
        return dropped


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeServer:
    server = FakeServer()
    monkeypatch.setattr(servers, "_inventory_once", server.inventory)
    monkeypatch.setattr(servers, "_reset_once", server.reset)
    monkeypatch.setattr(servers, "RESET_PAUSE_SECONDS", 0.0)
    return server


def test_a_late_success_is_not_deleted_twice(fake: FakeServer) -> None:
    dropped = servers.reset("vecdsl:redis:redis://127.0.0.1:6379", {"indexes": []})
    assert fake.deletes == ["books", "shelf"]  # each once
    assert fake.objects == set()
    assert dropped[-1] == "(the reset ran again after TimeoutError)"


def test_an_answer_of_the_server_is_not_retried(fake: FakeServer) -> None:
    fake.late = 0
    fake.objects = {"books"}

    def refusing(url: str, before: dict[str, list[str]]) -> list[str]:
        fake.deletes.append("refused")
        raise ValueError("Unknown index name books")

    servers._reset_once = refusing  # monkeypatch restores it
    with pytest.raises(ValueError):
        servers.reset("vecdsl:redis:redis://127.0.0.1:6379", {"indexes": []})
    assert fake.deletes == ["refused"]


def test_the_retry_gives_up_after_the_last_attempt(fake: FakeServer) -> None:
    attempts: list[int] = []

    def hanging(url: str, before: dict[str, list[str]]) -> list[str]:
        attempts.append(1)
        raise TimeoutError("Read timed out")

    servers._reset_once = hanging  # monkeypatch restores it
    with pytest.raises(TimeoutError) as raised:
        servers.reset("vecdsl:opensearch:http://127.0.0.1:9201", {"indexes": []})
    assert len(attempts) == 3
    assert "attempt 3 of 3" in str(raised.value)


def test_other_vendors_are_unchanged(fake: FakeServer) -> None:
    with pytest.raises(TimeoutError):
        servers.reset("vecdsl:qdrant:http://127.0.0.1:6333", {"indexes": []})
    assert fake.deletes == ["books"]  # one attempt only


def test_the_inventory_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def flaky(url: str) -> dict[str, list[str]]:
        calls.append(1)
        if len(calls) == 1:
            raise ConnectionResetError("connection reset by peer")
        return {"indexes": []}

    monkeypatch.setattr(servers, "_inventory_once", flaky)
    monkeypatch.setattr(servers, "RESET_PAUSE_SECONDS", 0.0)
    assert servers.inventory("vecdsl:mongodb:mongodb://127.0.0.1:27017/") == {"indexes": []}
    assert len(calls) == 2


def test_transient_errors_are_told_apart() -> None:
    class ConnectionTimeout(Exception):
        pass

    class VespaError(Exception):
        pass

    assert servers._transient(ConnectionTimeout("read timed out"))
    assert servers._transient(VespaError("DELETE http://127.0.0.1:19071/... failed: timed out"))
    assert servers._transient(TimeoutError())
    assert not servers._transient(ValueError("Unknown index name books"))
    assert not servers._transient(VespaError("collection books does not exist"))


@pytest.mark.skipif(importlib.util.find_spec("redis") is None or importlib.util.find_spec("pymongo") is None,
                    reason="redis and pymongo are installed in the drivers job's venv")
def test_the_clients_carry_explicit_timeouts() -> None:
    client: Any = servers._redis("redis://127.0.0.1:6379")
    try:
        kwargs = client.connection_pool.connection_kwargs
        assert kwargs["socket_timeout"] == 60 and kwargs["socket_connect_timeout"] == 30
        assert client.get_retry().get_retries() == 0
    finally:
        client.close()
    mongo: Any = servers._mongo("mongodb://127.0.0.1:27017/")
    try:
        pool = mongo.options.pool_options
        assert pool.socket_timeout == 120 and pool.connect_timeout == 30
        assert mongo.options.retry_writes is False and mongo.options.retry_reads is False
    finally:
        mongo.close()
