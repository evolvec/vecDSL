"""Tests of vecdsl-driver-oracledb on a fake connection (`fake_oracle.FakeConnection`): the SPI parts, the URL and the
credentials the connection receives, the error translation by ORA- code, the shipped runtime, cancellation and the
statement timeout through a break, wrap, the hits, and a program through the core (with VECDSL_CLI_JAR set). No Oracle
server is needed; against a server when VECDSL_TEST_ORACLEDB_URL names one (for example
127.0.0.1:1521/FREEPDB1, the compose file's, with the password of VECDSL in VECDSL_ORACLEDB_PASSWORD). The server test
leaves the schema as it found it: it creates one table with a name of its own and drops it in a finally block."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import types
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import oracledb
import pytest
from oracledb import errors

import vecdsl_oracledb_runtime as runtime
from vecdsl import vdbc
from vecdsl_driver_oracledb import SUPPORTED, _adapt, driver

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_oracle import VERSION, FakeConnection, ora  # noqa: E402

ROOT = Path(__file__).resolve().parents[4]
GENERATOR = ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/oracledb"
JAR = os.environ.get("VECDSL_CLI_JAR")
SERVER = os.environ.get("VECDSL_TEST_ORACLEDB_URL")
SECRET = "s3cr3t-Oracle-value!"
URL = "vecdsl:oracledb:127.0.0.1:1521/FREEPDB1"


@pytest.fixture()
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[FakeConnection]]:
    """Every connection the driver opens is a FakeConnection; the list holds them in order."""
    made: list[FakeConnection] = []

    def connect(**arguments: Any) -> FakeConnection:
        connection = FakeConnection(**arguments)
        made.append(connection)
        return connection

    monkeypatch.setattr(oracledb, "connect", connect)
    yield made


def resolver(values: dict[str, str]) -> Any:
    return lambda name: values.get(name)


def test_descriptor_and_features() -> None:
    descriptor = driver.descriptor()
    assert descriptor.vendor == "oracledb" and descriptor.vdbc_version == "0.1"
    assert descriptor.sdk.package == "oracledb" and descriptor.sdk.supported == SUPPORTED == runtime.requirement()
    assert descriptor.conformance is vdbc.Conformance.EXECUTE
    features = driver.features()
    assert features.transactions == "none" and features.streaming is False and features.native_score is False
    assert features.cancel is True and features.timeout == "vendor" and features.windowed_totals is False
    assert tuple(features.session_settings) == ()


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_runtime_is_the_generators_with_the_pinned_range() -> None:
    properties = dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", (GENERATOR / "oracledb.properties").read_text(
        encoding="utf-8"), re.M))
    template = (GENERATOR / "python/vecdsl_oracledb_runtime.py").read_text(encoding="utf-8")
    rendered = re.sub(r"\{\{([\w.]+)\}\}", lambda m: properties[m.group(1)], template)
    assert Path(runtime.__file__).read_text(encoding="utf-8") == rendered
    assert SUPPORTED == f"oracledb>={properties['sdk.python.min']},<{properties['sdk.python.max']}"


def test_url_refusals_and_options() -> None:
    cases = {"VN000": ["vecdsl:oracledb:VECDSL@127.0.0.1:1521/FREEPDB1", "vecdsl:oracledb:127.0.0.1/FREEPDB1",
                       "vecdsl:oracledb:127.0.0.1:1521", "vecdsl:oracledb:oracle://127.0.0.1:1521/FREEPDB1"],
             "VN002": [f"vecdsl:oracledb:VECDSL/{SECRET}@127.0.0.1:1521/FREEPDB1",
                       f"vecdsl:oracledb:VECDSL:{SECRET}@127.0.0.1:1521/FREEPDB1"]}
    for code, urls in cases.items():
        for url in urls:
            with pytest.raises(vdbc.Error) as raised:
                vdbc.connect(url, env=resolver({"VECDSL_ORACLEDB_PASSWORD": "x"}))
            assert raised.value.code == code, url
            assert SECRET not in str(raised.value)
    with pytest.raises(vdbc.Error) as raised:
        vdbc.connect(URL, options={"password": SECRET})
    assert raised.value.code == "VN002" and SECRET not in str(raised.value)
    with pytest.raises(vdbc.Error) as raised:
        vdbc.connect(URL, options={"schema": "OTHER"}, env=resolver({"VECDSL_ORACLEDB_PASSWORD": "x"}))
    assert raised.value.code == "VN000" and "unknown Oracle connection options" in str(raised.value)
    with pytest.raises(vdbc.Error) as raised:
        vdbc.connect(URL, env=resolver({}))
    assert raised.value.code == "VN000" and "VECDSL_ORACLEDB_PASSWORD" in str(raised.value)
    assert driver.accepts(URL) and not driver.accepts("vecdsl:oracledb:") and not driver.accepts("vecdsl:pgvector:x")


def test_credentials_come_from_the_resolver_and_are_never_echoed(fake: list[FakeConnection]) -> None:
    values = {"VECDSL_ORACLEDB_PASSWORD": SECRET}
    with vdbc.connect(URL, env=resolver(values)) as connection:
        made = fake[-1]
        assert made.arguments["user"] == "VECDSL" and made.arguments["password"] == SECRET
        assert made.arguments["dsn"] == "127.0.0.1:1521/FREEPDB1" and made.call_timeout == 60000
        assert SECRET not in repr(connection) and connection.unwrap() is made
        assert connection.capabilities().versions().server == VERSION
        assert connection.is_valid()
    assert made.closed
    values = {"VECDSL_ORACLEDB_USER": "APP", "MY_PW": SECRET}
    with vdbc.connect(URL, options={"passwordEnv": "MY_PW", "timeoutSeconds": 5}, env=resolver(values)):
        assert fake[-1].arguments["user"] == "APP" and fake[-1].call_timeout == 5000
        assert fake[-1].arguments["tcp_connect_timeout"] == 5.0
    with vdbc.connect(URL, options={"user": "OTHER"}, env=resolver({"VECDSL_ORACLEDB_PASSWORD": SECRET})):
        assert fake[-1].arguments["user"] == "OTHER"


def test_a_listener_that_does_not_answer_is_a_connect_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(**arguments: Any) -> Any:
        raise oracledb.OperationalError(errors._create_err(errors.ERR_CONNECTION_FAILED, connection_id="x"))

    monkeypatch.setattr(oracledb, "connect", refuse)
    with pytest.raises(vdbc.Error) as raised:
        vdbc.connect(URL, env=resolver({"VECDSL_ORACLEDB_PASSWORD": SECRET}))
    assert raised.value.code in ("VN000", "VT001") and "DPY-6005" in str(raised.value)
    assert SECRET not in str(raised.value)

    def wrong(**arguments: Any) -> Any:
        raise ora(1017, "invalid credential or not authorized; logon denied")

    monkeypatch.setattr(oracledb, "connect", wrong)
    with pytest.raises(vdbc.Error) as raised:
        vdbc.connect(URL, env=resolver({"VECDSL_ORACLEDB_PASSWORD": SECRET}))
    assert raised.value.code == "VN000" and "ORA-01017" in str(raised.value) and SECRET not in str(raised.value)


def test_a_closed_port_is_refused_at_connect() -> None:
    """A real thin-mode connect to a port nobody listens on (any free port of this machine, never a fixed one)."""
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with pytest.raises(vdbc.Error) as raised:
        vdbc.connect(f"vecdsl:oracledb:127.0.0.1:{port}/FREEPDB1", options={"timeoutSeconds": 3},
                     env=resolver({"VECDSL_ORACLEDB_PASSWORD": SECRET}))
    assert raised.value.code in ("VN000", "VT001") and SECRET not in str(raised.value)


def test_translate_by_ora_code() -> None:
    cases = {
        ora(1, "unique constraint (VECDSL.SYS_C1) violated"): ("VE002", "ORA-00001", False),
        ora(955, "name is already used by an existing object"): ("VE002", "ORA-00955", False),
        ora(942, "table or view does not exist"): ("VE003", "ORA-00942", False),
        ora(1418, "specified index does not exist"): ("VE003", "ORA-01418", False),
        ora(60, "deadlock detected while waiting for resource"): ("VE001", "ORA-00060", True),
        ora(54, "resource busy and acquire with NOWAIT specified"): ("VE001", "ORA-00054", True),
        ora(1017, "invalid credential"): ("VN000", "ORA-01017", True),
        ora(3113, "end-of-file on communication channel"): ("VN001", "DPY-4011", True),  # python-oracledb: DPY-4011
        ora(1013, "user requested cancel of current operation"): ("VT000", "ORA-01013", True),
        ora(51833, "dense vector into a sparse column"): ("VE000", "ORA-51833", False),
        oracledb.OperationalError(errors._create_err(errors.ERR_CALL_TIMEOUT_EXCEEDED, timeout=5)):
            ("VT000", "DPY-4024", True),
        oracledb.InterfaceError(errors._create_err(errors.ERR_NOT_CONNECTED)): ("VN001", "DPY-1001", True),
    }
    for error, (code, vendor, transient) in cases.items():
        failure = driver.translate(error)
        assert (failure.code, failure.vendor_code, failure.transient) == (code, vendor, transient), vendor
        assert failure.vendor_message.startswith(vendor)
    wrapped = RuntimeError("wrapped")
    wrapped.__cause__ = ora(942, "table or view does not exist")
    assert driver.translate(wrapped).code == "VE003"
    assert driver.translate(KeyError("environment variable X is not set")).code == "VE000"


def test_wrap_changes_nothing_and_refuses_a_connection_with_pending_work(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(oracledb, "Connection", FakeConnection)
    client = FakeConnection(user="APP", dsn="db:1521/S")
    client.call_timeout = 1234
    with vdbc.wrap(client, "oracledb") as connection:
        assert connection.unwrap() is client and connection.is_valid()
        session = connection._session
        assert session.settings == [] and session.runtime_client._connection is client
        assert session.runtime_client.call_timeout == 1234
    assert not client.closed and client.call_timeout == 1234
    with pytest.raises(vdbc.Error) as raised:
        vdbc.wrap(object(), "oracledb")
    assert raised.value.code == "VN004"
    client.in_transaction = True
    with pytest.raises(vdbc.Error) as raised:
        vdbc.wrap(client, "oracledb")
    assert raised.value.code == "VN000" and "transaction" in str(raised.value)


def _plan(compiled: Any) -> Any:
    return types.SimpleNamespace(kind=vdbc.ResultKind.VALUE, ir={}, collections={}, compiled=compiled)


def test_the_statement_timeout_and_cancel_break_the_call_and_roll_back(fake: list[FakeConnection]) -> None:
    session = driver.open(URL, {}, resolver({"VECDSL_ORACLEDB_PASSWORD": SECRET}))
    connection = fake[-1]
    connection.tables.add("t")
    connection.sleep_on = "SLOW"
    plan = _plan(lambda client, bindings: runtime.query(client, 'SELECT SLOW FROM "t"'))
    cancelled = threading.Event()
    context = types.SimpleNamespace(timeout_ms=200, cancelled=cancelled.is_set, env=lambda name: None)
    started = time.monotonic()
    with pytest.raises(vdbc.Error) as raised:
        driver.execute(session, plan, {}, context)
    assert raised.value.code == "VT000" and "ORA-01013" in str(raised.value) and time.monotonic() - started < 3
    assert connection.cancels == 1 and connection.rollbacks >= 1 and not connection.transaction_in_progress
    context = types.SimpleNamespace(timeout_ms=None, cancelled=cancelled.is_set, env=lambda name: None)
    threading.Timer(0.2, cancelled.set).start()
    with pytest.raises(oracledb.DatabaseError) as broken:
        driver.execute(session, plan, {}, context)
    assert driver.translate(broken.value).vendor_code == "ORA-01013" and connection.cancels == 2
    driver.close(session)
    assert connection.closed and not driver.is_valid(session)


def test_every_call_commits_so_the_next_statement_sees_it(fake: list[FakeConnection]) -> None:
    """D26 on Oracle: the runtime ends every call with COMMIT (DDL commits by itself), so nothing waits."""
    session = driver.open(URL, {}, resolver({"VECDSL_ORACLEDB_PASSWORD": SECRET}))
    connection = fake[-1]
    connection.tables.add("items")
    context = types.SimpleNamespace(timeout_ms=None, cancelled=lambda: False, env=lambda name: None)
    write = _plan(lambda client, bindings: runtime.modify(client, 'INSERT INTO "items" ("id") VALUES (:1)',
                                                           "insert_count", [1]))
    assert driver.execute(session, write, {}, context) == {"insert_count": 1}
    assert connection.commits == 1 and not connection.transaction_in_progress
    driver.close(session)


def test_text_above_4000_bytes_is_bound_as_clob(fake: list[FakeConnection]) -> None:
    """SQL takes at most 4000 bytes in a VARCHAR2 (MAX_STRING_SIZE STANDARD); the size counts UTF-8 bytes, not characters. JSON
    text is a CLOB of any length. The server refuses a string bind above 32767 bytes with ORA-01460, as the fake does."""
    session = driver.open(URL, {}, resolver({"VECDSL_ORACLEDB_PASSWORD": SECRET}))
    connection = fake[-1]
    context = types.SimpleNamespace(timeout_ms=None, cancelled=lambda: False, env=lambda name: None)
    texts = ["a" * 4000, "a" * 4001, "\u010d" * 2001, "a" * 40000]
    records = [{"id": 1, "body": "a" * 40000}]
    write = _plan(lambda client, bindings: runtime.modify(client, 'UPDATE "items" SET "a" = :1, "b" = :2, "c" = :3, "d" = :4, "e" = :5',
                                                           "update_count", [*texts, records]))
    assert driver.execute(session, write, {}, context) == {"update_count": 1}
    assert connection.bind_types[-1] == [str, *[oracledb.DB_TYPE_CLOB] * 4]
    assert connection.statements[-1][1] == [*texts, json.dumps(records, separators=(",", ":"))]
    driver.close(session)


def test_hits_take_the_key_score_and_highlight() -> None:
    info = types.SimpleNamespace(key_field="id", vector_fields={"embedding": {}})
    node = {"collection": "products", "$norm": {"score": True}, "highlighted": True}
    plan = types.SimpleNamespace(kind=vdbc.ResultKind.ROWS, ir=node, collections={"products": info})
    hits = _adapt(plan, [{"id": 1, "score": 0.9, "title": "a", "highlight": {"title": ["<b>a</b>"]}}])
    assert (hits[0].key, hits[0].score, dict(hits[0].fields), hits[0].highlight) == (
        1, 0.9, {"title": "a"}, {"title": ["<b>a</b>"]})
    plan = types.SimpleNamespace(kind=vdbc.ResultKind.ROWS, ir={"collection": "products"},
                                 collections={"products": info})
    rows = _adapt(plan, [{"id": 2, "title": "b"}])
    assert (rows[0].key, rows[0].score, dict(rows[0].fields)) == (2, None, {"title": "b"})


def test_sdk_outside_the_range_is_vn003() -> None:
    script = ("import importlib.metadata as m\nreal = m.version\n"
              "m.version = lambda p: '26.0.1' if p == 'oracledb' else real(p)\n"
              "from vecdsl import vdbc\n"
              "try:\n    vdbc.connect('vecdsl:oracledb:127.0.0.1:9/FREEPDB1', env=lambda n: 'x')\n"
              "except vdbc.Error as e:\n    print(e.code, e)\n")
    completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
    assert completed.stdout.startswith("VN003 oracledb 26.0.1 is not supported"), completed.stderr


@pytest.mark.skipif(not JAR, reason="needs the toolchain (VECDSL_CLI_JAR)")
def test_programs_through_the_core_on_the_fake(fake: list[FakeConnection]) -> None:
    """tck_order through the core: the drop reaches the fake as generated, the count of the dropped table fails with
    ORA-00942 (VE003, the vendor's message and code kept), and nothing after it runs."""
    sys.path.insert(0, str(ROOT / "vdbc-tck"))
    from tcklib.execute import PROGRAMS

    with vdbc.connect(URL, env=resolver({"VECDSL_ORACLEDB_PASSWORD": SECRET})) as connection:
        prepared = connection.prepare(PROGRAMS["tck_order"])
        assert prepared.report().runnable
        with pytest.raises(vdbc.Error) as raised:
            prepared.execute()
        assert raised.value.code == "VE003" and "ORA-00942" in str(raised.value)
        statements = [sql for sql, _ in fake[-1].statements]
        assert statements[0].startswith('DROP TABLE IF EXISTS "items"')
        assert not any(sql.startswith("CREATE TABLE") for sql in statements)


@pytest.mark.parametrize(("text", "arguments", "query"), [
    ("Vec sto", {"mode": "all", "prefix": True}, "Vec% AND sto%"),
    ("vec, sto", {"mode": "any", "prefix": True}, "vec% ACCUM sto%"),
    ("vector and", {"mode": "any"}, "vector ACCUM {and}"),
    ("graph_data", {"mode": "all"}, "graph AND data"),
    (" d?t*se ", {"mode": "wildcard"}, "d_t%se"),
])
def test_the_words_of_a_text_query(text: str, arguments: dict[str, Any], query: str) -> None:
    """The underscore is a wildcard of Oracle Text and divides words in the index, so no word of a query holds one."""
    assert runtime.text_query(None, text, **arguments) == query


@pytest.mark.parametrize(("text", "arguments", "message"), [
    ("or", {"mode": "any", "prefix": True}, "'or' is a reserved word"),
    ("near*", {"mode": "wildcard"}, "'near' is a reserved word"),
    ("a b*", {"mode": "wildcard"}, "one word"),
    ("*", {"mode": "wildcard"}, "one word"),
    ("a%", {"mode": "wildcard"}, "one word"),
])
def test_a_wildcard_oracle_would_misread_is_refused(text: str, arguments: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        runtime.text_query(None, text, **arguments)


@pytest.mark.skipif(not (JAR and SERVER), reason="needs an Oracle server (VECDSL_TEST_ORACLEDB_URL) and the toolchain")
def test_the_demo_through_the_core_on_a_server() -> None:
    """oracledb_demo through the core, on a table of its own name; the inventory of the user's schema is taken
    before and every object the run created (the table, its indexes, an Oracle Text preference the demo adds when it is
    missing) is dropped after it, so the schema is left as it was found."""
    sys.path.insert(0, str(ROOT / "vdbc-tck"))
    from tcklib import servers

    own = f"tck_{uuid.uuid4().hex[:8]}"
    text = (ROOT / "spec/conformance/oracledb_demo/program.vecDSL").read_text(encoding="utf-8")
    text = re.sub(r"\bproducts\b", own, text)
    url = f"vecdsl:oracledb:{SERVER}"
    with servers.clean(url) as dropped:
        with vdbc.connect(url) as connection:
            executed = connection.prepare(text).execute()
            assert [h.key for h in executed["similar"].rows()][:1] == [1]
            assert str(connection.capabilities().versions().server).startswith("23.")
    assert any(own in item for item in dropped)
    assert servers.inventory(url) == servers.inventory(url)


def test_an_auto_id_insert_draws_its_keys_in_the_transaction_of_the_records(fake: list[FakeConnection]) -> None:
    """One query draws the keys, the insert writes them, one commit ends both; a record that brings a key writes nothing."""
    session = driver.open(URL, {}, resolver({"VECDSL_ORACLEDB_PASSWORD": SECRET}))
    client, connection = session.runtime_client, fake[-1]
    connection.answers.append([("7",), ("8",)])
    commits = connection.commits
    keys = {"field": "id", "sql": "SELECT TO_CHAR(s.NEXTVAL) FROM dual CONNECT BY LEVEL <= :1", "rows": 0}
    result = runtime.modify(client, "INSERT INTO notes SELECT 1", "insert_count", [[{"title": "a"}, {"title": "b"}]], keys=keys)
    assert result["generated_keys"] == [7, 8] and connection.commits == commits + 1
    (draw, count), (insert, written) = connection.statements[-2:]
    assert (draw, count, insert) == (keys["sql"], [2], "INSERT INTO notes SELECT 1")
    assert json.loads(written[0]) == [{"id": 7, "title": "a"}, {"id": 8, "title": "b"}]
    sent = len(connection.statements)
    with pytest.raises(ValueError, match="a record with the key id for an auto-id collection"):
        runtime.modify(client, "INSERT INTO notes SELECT 1", "insert_count", [[{"id": 1}]], keys=keys)
    assert len(connection.statements) == sent and not connection.in_transaction
    driver.close(session)
