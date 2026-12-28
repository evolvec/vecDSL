"""Tests of vecdsl-driver-pgvector: the SPI parts that need no server (URL and options, translate, hits, the SDK range),
then, when VECDSL_TEST_PGVECTOR_URL names a PostgreSQL server with pgvector (for example
postgresql://postgres@127.0.0.1:5432/vecdsl, password in VECDSL_PGVECTOR_PASSWORD), open, wrap, cancel and one program
through the core (with VECDSL_CLI_JAR set)."""

from __future__ import annotations

import contextlib
import os
import re
import subprocess
import sys
import threading
import time
import types
from pathlib import Path
from typing import Any

import psycopg
import pytest

import vecdsl_pgvector_runtime as runtime
from vecdsl import _driver, vdbc
from vecdsl_driver_pgvector import SESSION_SETTINGS, SUPPORTED, _adapt, driver

ROOT = Path(__file__).resolve().parents[4]
GENERATOR = ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/pgvector"
JAR = os.environ.get("VECDSL_CLI_JAR")
SERVER = os.environ.get("VECDSL_TEST_PGVECTOR_URL")
needs_server = pytest.mark.skipif(not SERVER, reason="set VECDSL_TEST_PGVECTOR_URL (and VECDSL_PGVECTOR_PASSWORD)")


def test_descriptor_and_features() -> None:
    descriptor = driver.descriptor()
    assert descriptor.vendor == "pgvector" and descriptor.vdbc_version == "0.1"
    assert descriptor.sdk.package == "psycopg" and descriptor.sdk.supported == SUPPORTED == runtime.requirement()
    assert descriptor.conformance is vdbc.Conformance.EXECUTE
    features = driver.features()
    assert features.transactions == "none" and features.streaming is False and features.native_score is False
    assert features.cancel is True and features.timeout == "vendor" and features.async_style == "executor"
    assert features.session_settings == SESSION_SETTINGS
    assert driver.accepts("vecdsl:pgvector:postgresql://postgres@localhost:5432/vecdsl")
    assert driver.accepts("vecdsl:pgvector:postgres://u@h/d")
    assert not driver.accepts("vecdsl:pgvector:") and not driver.accepts("vecdsl:pgvector:mysql://h/d")


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_runtime_is_the_generators_with_the_pinned_range() -> None:
    template = (GENERATOR / "python" / "vecdsl_pgvector_runtime.py").read_text(encoding="utf-8")
    properties = dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", (GENERATOR / "pgvector.properties").read_text(
        encoding="utf-8"), re.M))
    expected = re.sub(r"\{\{([\w.]+)\}\}", lambda m: properties[m.group(1)], template)
    assert Path(runtime.__file__).read_text(encoding="utf-8") == expected


def test_url_options_and_secrets() -> None:
    for url, options in (("vecdsl:pgvector:", {}), ("vecdsl:pgvector:postgresql://p@h/d", {"unknown": 1}),
                         ("vecdsl:pgvector:mysql://p@127.0.0.1:9/d", {})):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            driver.open(url, options, lambda name: None)
        assert raised.value.code == "VN000"
    secret = "pa55-w0rd-value"
    with pytest.raises(vdbc.VdbcConnectionError) as userinfo:
        vdbc.connect(f"vecdsl:pgvector:postgresql://postgres:{secret}@127.0.0.1:9/vecdsl")
    assert userinfo.value.code == "VN002" and secret not in str(userinfo.value)
    with pytest.raises(vdbc.VdbcConnectionError) as option:
        vdbc.connect("vecdsl:pgvector:postgresql://postgres@127.0.0.1:9/vecdsl", options={"password": secret})
    assert option.value.code == "VN002" and secret not in str(option.value)
    # nothing listens on port 9: refused at once on Linux (VN000); on Windows psycopg only sees the connect timeout (VT001)
    with pytest.raises((vdbc.VdbcConnectionError, vdbc.VdbcTimeoutError)) as down:
        vdbc.connect("vecdsl:pgvector:postgresql://postgres@127.0.0.1:9/vecdsl?connect_timeout=2",
                     options={"passwordEnv": "MY_PW"}, env=lambda name: secret if name == "MY_PW" else None)
    assert down.value.code in ("VN000", "VT001") and down.value.transient and secret not in str(down.value)
    assert isinstance(down.value.__cause__, psycopg.OperationalError)


def test_translate_by_sqlstate() -> None:
    def failure(state: str, message: str = "m") -> Exception:
        error = psycopg.errors.lookup(state)(message)
        return error

    assert driver.translate(failure("42P01", 'relation "items" does not exist')).code == "VE003"
    unique = driver.translate(failure("23505", "duplicate key value"))
    assert unique.code == "VE002" and unique.vendor_code == "23505" and unique.vendor_message == "duplicate key value"
    assert driver.translate(failure("42P07")).code == "VE002"
    serialization = driver.translate(failure("40001"))
    assert serialization.code == "VE001" and serialization.transient
    assert driver.translate(failure("57014")).code == "VE000"
    assert driver.translate(failure("57P01")).code == "VN001"
    assert driver.translate(psycopg.OperationalError("the connection is closed")).code == "VN001"
    assert driver.translate(ValueError("other")).code == "VE000"


def plan(kind: vdbc.ResultKind, node: dict[str, Any]) -> Any:
    collection = types.SimpleNamespace(key_field="sku", vector_fields={"v": {}})
    return types.SimpleNamespace(kind=kind, ir=node, collections={"items": collection})


def test_hits_are_split_into_key_score_and_fields() -> None:
    scored = {"$type": "VectorSearch", "collection": "items", "$norm": {"score": {}}, "withVectors": True}
    hits = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"sku": 7, "score": 0.5, "title": "a", "v": [1.0]}])
    assert hits[0].key == 7 and hits[0].score == 0.5 and hits[0].fields == {"title": "a"}
    assert hits[0].vectors == {"v": [1.0]}
    unscored = {"$type": "Scroll", "collection": "items"}
    rows = _adapt(plan(vdbc.ResultKind.ROWS, unscored), [{"sku": 1, "score": 3}])
    assert rows[0].score is None and rows[0].fields == {"score": 3}
    grouped = _adapt(plan(vdbc.ResultKind.ROWS, scored), {"hits": [{"sku": 1, "score": 1}], "total": 4})
    assert grouped["total"] == 4 and grouped["hits"][0].key == 1
    groups = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"group": "g", "hits": [{"sku": 2, "score": 1}]}])
    assert groups[0]["hits"][0].key == 2
    batch = {"$type": "Transaction", "methods": [scored, {"$type": "Count", "collection": "items"}]}
    items = _adapt(plan(vdbc.ResultKind.BATCH, batch), [[{"sku": 3, "score": 1}], 5])
    assert items[0][0].key == 3 and items[1] == 5


def test_sdk_outside_the_range_is_vn003() -> None:
    script = ("import importlib.metadata as m\nreal = m.version\n"
              "m.version = lambda p: '3.2.0' if p == 'psycopg' else real(p)\n"
              "from vecdsl import vdbc\n"
              "try:\n    vdbc.connect('vecdsl:pgvector:postgresql://postgres@127.0.0.1:9/vecdsl')\n"
              "except vdbc.Error as e:\n    print(e.code, e)\n")
    completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
    assert completed.stdout.startswith("VN003 psycopg 3.2.0 is not supported"), completed.stderr


def _connect() -> psycopg.Connection[Any]:
    assert SERVER is not None
    return psycopg.connect(SERVER, password=os.environ.get("VECDSL_PGVECTOR_PASSWORD"))


@needs_server
def test_open_close_and_versions() -> None:
    session = driver.open(f"vecdsl:pgvector:{SERVER}", {}, os.environ.get)
    assert session.owned and isinstance(session.client, psycopg.Connection)
    assert driver.is_valid(session) and "pgvector" in str(driver.server_version(session))
    driver.close(session)
    assert not driver.is_valid(session) and session.client.closed


@needs_server
def test_wrap_reports_autocommit_and_leaves_the_connection_open() -> None:
    client = _connect()
    assert client.autocommit is False
    session = driver.wrap(client, {})
    assert not session.owned and session.client is client and client.autocommit is True
    assert set(session.settings) <= set(SESSION_SETTINGS) and "autocommit" in session.settings
    driver.close(session)
    assert client.execute("SELECT 1").fetchone() == (1,)
    client.execute("BEGIN")
    with pytest.raises(vdbc.VdbcConnectionError):
        driver.wrap(client, {})
    client.execute("ROLLBACK")
    client.close()


@needs_server
def test_watch_cancels_a_running_query() -> None:
    session = driver.open(f"vecdsl:pgvector:{SERVER}", {}, os.environ.get)
    cancelled = threading.Event()
    compiled = lambda client, bindings: runtime.value(client, "SELECT pg_sleep(5)")  # noqa: E731
    fake_plan = types.SimpleNamespace(kind=vdbc.ResultKind.VALUE, ir={}, collections={}, compiled=compiled)
    context = types.SimpleNamespace(timeout_ms=200, cancelled=cancelled.is_set, env=os.environ.get)
    started = time.monotonic()
    with pytest.raises(vdbc.Error) as raised:
        driver.execute(session, fake_plan, {}, context)
    assert raised.value.code == "VT000" and time.monotonic() - started < 3
    assert driver.is_valid(session)
    context = types.SimpleNamespace(timeout_ms=None, cancelled=cancelled.is_set, env=os.environ.get)
    threading.Timer(0.2, cancelled.set).start()
    with pytest.raises(psycopg.errors.QueryCanceled):
        driver.execute(session, fake_plan, {}, context)
    driver.close(session)
    _ = _driver


@needs_server
@pytest.mark.skipif(not JAR or not (ROOT / "spec/conformance").is_dir(), reason="set VECDSL_CLI_JAR")
def test_demo_through_the_core() -> None:
    text = (ROOT / "spec/conformance/pgvector_demo/program.vecDSL").read_text(encoding="utf-8")
    with vdbc.connect(f"vecdsl:pgvector:{SERVER}") as connection:
        result = connection.prepare(text).execute()
        similar = result["similar"].rows().fetch_all()
        assert [h.key for h in similar] == [1, 2, 4] and similar[1].score == pytest.approx(0.977841)
        assert result["seed"].counts() == {"insert_count": 4} and result["remaining"].value() == 3
        assert [h.key for h in result["similarToFirst"].rows().fetch_all()] == [2, 4]
        assert result["connectLocal"].skipped_reason() == "connection statements are not executed under VDBC"
        connection.prepare(text).execute("dropOld")


def test_a_short_answer_of_an_index_scan_runs_again_as_an_exact_scan() -> None:
    """rt.query with least: fewer rows than the search must return turn the index scan off and run the query again."""
    class Cursor:
        def __init__(self) -> None:
            self.sent: list[str] = []
            self.description, self.rows = None, [[(1,)], [(1,), (2,)]]

        def __enter__(self) -> Cursor:
            return self

        def __exit__(self, *_error: object) -> None:
            return None

        def execute(self, sql: str, *_values: Any) -> None:
            self.sent.append(sql)
            self.description = ["hit"] if sql.startswith("WITH") else None  # type: ignore[assignment]

        def fetchall(self) -> list[tuple[int]]:
            return self.rows.pop(0)

    class Client:
        def __init__(self) -> None:
            self.at = Cursor()

        def connection(self, _database: str | None) -> Client:
            return self

        def cursor(self) -> Cursor:
            return self.at

    off = "SELECT set_config('enable_indexscan', 'off', true)"
    client = Client()
    assert runtime.query(client, "WITH hits", least=2) == [1, 2]  # type: ignore[arg-type]
    assert client.at.sent == ["BEGIN", "WITH hits", off, "WITH hits", "COMMIT"]
    client = Client()
    assert runtime.query(client, "WITH hits") == [1] and off not in client.at.sent  # type: ignore[arg-type]
    client = Client()
    runtime.query(client, "WITH hits", settings={"hnsw.ef_search": "80", "plan_cache_mode": "force_custom_plan"})  # type: ignore[arg-type]
    assert client.at.sent == ["BEGIN", "SELECT set_config(%s, %s, true), set_config(%s, %s, true)", "WITH hits", "COMMIT"], "one round trip for the settings"


def test_an_auto_id_insert_draws_its_keys_in_the_transaction_of_the_records(monkeypatch: pytest.MonkeyPatch) -> None:
    """One query draws the keys and the insert writes them, in one transaction; a record that brings a key writes nothing."""
    sent: list[tuple[str, list[Any]]] = []

    def run(_cursor: Any, sql: str, params: Any = ()) -> list[Any]:
        sent.append((sql, list(params)))
        return [7, 8] if sql == "draw" else [{"insert_count": 2}]

    cursor = contextlib.nullcontext(types.SimpleNamespace(execute=lambda sql, *_params: sent.append((sql, []))))
    client: Any = types.SimpleNamespace(connection=lambda _database: types.SimpleNamespace(cursor=lambda: cursor))
    monkeypatch.setattr(runtime, "_run", run)
    keys = {"field": "id", "sql": "draw"}
    result = runtime.insert(client, "write", [[{"title": "a"}, {"title": "b"}]], keys)
    assert result == {"insert_count": 2, "generated_keys": [7, 8]}
    assert [sql for sql, _ in sent][-3:] == ["draw", "write", "COMMIT"] and sent[-3][1] == [2]
    assert sent[-2][1] == [[{"id": 7, "title": "a"}, {"id": 8, "title": "b"}]]
    with pytest.raises(ValueError, match="a record with the key id for an auto-id collection"):
        runtime.insert(client, "write", [[{"id": 1}]], keys)
    assert sent[-1][0] == "ROLLBACK" and [sql for sql, _ in sent].count("write") == 1
