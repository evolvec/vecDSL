"""Tests of vecdsl-driver-duckdb: the SPI parts without the toolchain, then one program through the core (with
VECDSL_CLI_JAR set)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import duckdb
import pytest

import vecdsl_duckdb_runtime as runtime
from vecdsl import _driver, vdbc
from vecdsl_driver_duckdb import SUPPORTED, driver

ROOT = Path(__file__).resolve().parents[4]
GENERATOR = ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/duckdb"
JAR = os.environ.get("VECDSL_CLI_JAR")


def test_descriptor_and_features() -> None:
    descriptor = driver.descriptor()
    assert descriptor.vendor == "duckdb" and descriptor.vdbc_version == "0.1"
    assert descriptor.sdk.supported == SUPPORTED == runtime.requirement()
    assert descriptor.sdk.installed == duckdb.__version__
    assert descriptor.conformance is vdbc.Conformance.EXECUTE
    features = driver.features()
    assert features.transactions == "none" and features.streaming is False and features.native_score is False
    assert features.cancel is True and features.timeout == "vendor" and features.async_style == "executor"
    assert driver.accepts("vecdsl:duckdb::memory:") and not driver.accepts("vecdsl:duckdb:")
    assert not driver.accepts("vecdsl:lancedb:/x")


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_runtime_is_the_generators_with_the_pinned_range() -> None:
    template = (GENERATOR / "python" / "vecdsl_duckdb_runtime.py").read_text(encoding="utf-8")
    properties = dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", (GENERATOR / "duckdb.properties").read_text(
        encoding="utf-8"), re.M))
    expected = re.sub(r"\{\{([\w.]+)\}\}", lambda m: properties[m.group(1)], template)
    assert Path(runtime.__file__).read_text(encoding="utf-8") == expected


def test_open_close_and_options(tmp_path: Path) -> None:
    session = driver.open("vecdsl:duckdb::memory:", {}, os.environ.get)
    assert session.owned and isinstance(session.client, duckdb.DuckDBPyConnection)
    assert driver.is_valid(session) and driver.server_version(session) is None
    driver.close(session)
    assert not driver.is_valid(session)
    path = tmp_path / "file.duckdb"
    session = driver.open(f"vecdsl:duckdb:{path}", {"readOnly": False}, os.environ.get)
    driver.close(session)
    assert path.is_file()
    for url, options in (("vecdsl:duckdb:", {}), ("vecdsl:duckdb::memory:", {"password": "x"})):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            driver.open(url, options, os.environ.get)
        assert raised.value.code == "VN000"


def test_a_stopped_call_leaves_no_aborted_transaction() -> None:
    """A call stopped at its deadline inside a transaction whose ROLLBACK did not run (it lost the race with the
    interrupt) leaves the connection usable for the next statement, and the transaction rolled back."""
    session = driver.open("vecdsl:duckdb::memory:", {}, os.environ.get)

    def compiled(client: Any, bindings: Any) -> Any:
        connection = client.connection
        connection.execute("BEGIN TRANSACTION")
        connection.execute("CREATE TABLE stopped_inside (a INTEGER)")
        # interrupted at the deadline; the error leaves the transaction aborted, no ROLLBACK follows
        return connection.execute("SELECT count(*) FROM range(100000000000) AS r(x)").fetchall()

    plan = types.SimpleNamespace(compiled=compiled)
    context = types.SimpleNamespace(timeout_ms=200, cancelled=lambda: False, env=os.environ.get)
    try:
        with pytest.raises(vdbc.Error) as raised:
            driver.execute(session, plan, {}, context)
        assert raised.value.code == "VT000"
        assert session.client.execute("SELECT 1").fetchall() == [(1,)]
        tables = session.client.execute("SELECT count(*) FROM duckdb_tables() WHERE table_name = 'stopped_inside'")
        assert tables.fetchall() == [(0,)]
    finally:
        driver.close(session)



def test_wrap_reports_its_settings_and_leaves_the_client_open() -> None:
    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        driver.wrap(object(), {})
    assert raised.value.code == "VN004"
    client = duckdb.connect(":memory:")
    session = driver.wrap(client, {})
    assert not session.owned and session.client is client and session.runtime_client.connection is client
    assert sorted(session.settings) == sorted(driver.features().session_settings)
    assert client.execute("SELECT current_setting('hnsw_enable_experimental_persistence')").fetchone()[0] is True
    driver.close(session)
    assert client.execute("SELECT 1").fetchone()[0] == 1
    again = driver.wrap(client, {})
    assert "extension vss loaded" not in again.settings
    client.close()


def test_translate_keeps_the_vendor_message() -> None:
    client = duckdb.connect(":memory:")
    try:
        client.execute("SELECT * FROM nowhere")
    except duckdb.Error as error:
        failure = driver.translate(error)
        assert failure.code == "VE003" and failure.vendor_message == str(error)
        assert failure.vendor_code == type(error).__name__
    client.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    client.execute("INSERT INTO t VALUES (1)")
    try:
        client.execute("INSERT INTO t VALUES (1)")
    except duckdb.Error as error:
        assert driver.translate(error).code == "VE002"
    assert driver.translate(ValueError("other")).code == "VE000"


def plan(kind: vdbc.ResultKind, node: dict[str, Any]) -> Any:
    collection = types.SimpleNamespace(key_field="sku", vector_fields={"v": {}})
    return types.SimpleNamespace(kind=kind, ir=node, collections={"items": collection})


def test_hits_are_split_into_key_score_and_fields() -> None:
    from vecdsl_driver_duckdb import _adapt

    scored = {"$type": "VectorSearch", "collection": "items", "$norm": {"score": {}}, "withVectors": True}
    hits = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"id": 7, "score": 0.5, "title": "a", "v": [1.0]}])
    assert hits[0].key == 7 and hits[0].score == 0.5 and hits[0].fields == {"title": "a"}
    assert hits[0].vectors == {"v": [1.0]}
    unscored = {"$type": "Scroll", "collection": "items"}
    rows = _adapt(plan(vdbc.ResultKind.ROWS, unscored), [{"sku": 1, "score": 3}])
    assert rows[0].score is None and rows[0].fields == {"score": 3}
    grouped = _adapt(plan(vdbc.ResultKind.ROWS, scored), {"hits": [{"id": 1, "score": 1}], "total": 4})
    assert grouped["total"] == 4 and grouped["hits"][0].key == 1
    groups = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"group": "g", "hits": [{"id": 2, "score": 1}]}])
    assert groups[0]["hits"][0].key == 2
    batch = {"$type": "BatchQuery", "queries": [scored, {"$type": "Count", "collection": "items"}]}
    items = _adapt(plan(vdbc.ResultKind.BATCH, batch), [[{"id": 3, "score": 1}], 5])
    assert items[0][0].key == 3 and items[1] == 5
    assert _adapt(plan(vdbc.ResultKind.COUNT, {"$type": "Insert"}), {"insert_count": 1}) == {"insert_count": 1}


def test_sdk_outside_the_range_is_vn003() -> None:
    script = ("import importlib.metadata as m\nreal = m.version\n"
              "m.version = lambda p: '1.5.6' if p == 'duckdb' else real(p)\n"
              "from vecdsl import vdbc\n"
              "try:\n    vdbc.connect('vecdsl:duckdb::memory:')\nexcept vdbc.Error as e:\n    print(e.code, e)\n")
    completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
    assert completed.stdout.startswith("VN003 duckdb 1.5.6 is not supported"), completed.stderr


@pytest.mark.skipif(not JAR or not (ROOT / "spec/conformance").is_dir(), reason="set VECDSL_CLI_JAR")
def test_demo_through_the_core() -> None:
    text = (ROOT / "spec/conformance/duckdb_demo/program.vecDSL").read_text(encoding="utf-8")
    with vdbc.connect("vecdsl:duckdb::memory:") as connection:
        statement = connection.prepare(text)
        result = statement.execute()
        similar = result["similar"].rows().fetch_all()
        assert [h.key for h in similar] == [1, 2, 4] and similar[1].score == pytest.approx(0.977841)
        assert result["seed"].counts() == {"insert_count": 4} and result["remaining"].value() == 3
        assert result["connectLocal"].skipped_reason() == "connection statements are not executed under VDBC"
        assert connection.capabilities().versions().driver == "0.1.0"
        _ = _driver


def test_an_auto_id_insert_returns_its_keys_in_order() -> None:
    """The sequence gives the keys, in the order of the records; a record that brings one rolls the insert back."""
    session = driver.open("vecdsl:duckdb::memory:", {}, os.environ.get)
    client = session.runtime_client
    runtime.execute(client, [{"sql": "CREATE SEQUENCE s"}, {"sql": "CREATE TABLE notes (id BIGINT DEFAULT nextval('s') PRIMARY KEY, title VARCHAR)"}])
    sql = ("INSERT INTO notes (id, title) SELECT e.r.id, e.r.title FROM (SELECT unnest(json_transform($1::JSON, "
           "'[{\"id\": \"BIGINT\", \"title\": \"VARCHAR\"}]')) AS r) e")
    keys = {"field": "id", "sql": "SELECT to_json(nextval('s')) FROM range(CAST($1 AS BIGINT))"}
    for first in (1, 4):
        result = runtime.change(client, sql, "insert_count", [[{"title": f"t{number}"} for number in range(first, first + 3)]], keys=keys)
        assert result == {"insert_count": 3, "generated_keys": [first, first + 1, first + 2]}
    with pytest.raises(ValueError, match="a record with the key id for an auto-id collection"):
        runtime.change(client, sql, "insert_count", [[{"id": 9, "title": "own"}]], keys=keys)
    rows = runtime.query(client, "SELECT to_json(title) FROM notes ORDER BY id")
    assert rows == [f"t{number}" for number in range(1, 7)]
    driver.close(session)


def test_a_read_is_one_statement_and_a_write_is_a_transaction() -> None:
    """A read opens no transaction around its one statement and gives the session its settings back, also after an error."""
    sent: list[str] = []
    session = driver.open("vecdsl:duckdb::memory:", {}, os.environ.get)
    client: Any = types.SimpleNamespace(connection=types.SimpleNamespace(execute=lambda sql, *values: sent.append(sql) or session.client.execute(sql, *values)))
    try:
        settings = {"threads": "1"}
        assert runtime.query(client, "SELECT to_json(41 + 1)", settings=settings) == [42]
        assert sent == ["SET threads = 1", "SELECT to_json(41 + 1)", "RESET threads"]
        sent.clear()
        with pytest.raises(Exception, match="missing_table"):
            runtime.query(client, "SELECT * FROM missing_table", settings=settings)
        assert sent[-1] == "RESET threads"
        sent.clear()
        runtime.execute(client, [{"sql": "CREATE TABLE written (a INTEGER)"}])
        assert sent == ["BEGIN TRANSACTION", "CREATE TABLE written (a INTEGER)", "COMMIT"]
    finally:
        driver.close(session)
