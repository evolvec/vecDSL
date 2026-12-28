"""Tests of vecdsl-driver-chroma. On fakes: the SPI parts, the headers chromadb-client sends (`fake_chroma.FakeChroma`,
the requests a client makes when it is built), the error translation from chromadb's and httpx's own exception classes
(no timing of a real port is involved), `wrap`, the hit shapes. Against a server when VECDSL_TEST_CHROMA_URL names one
(for example http://127.0.0.1:8000, from `docker compose up -d` in generated/chroma or `chroma run`): one program
through the core with a failing statement, the demo, a refused port."""

from __future__ import annotations

import os
import re
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import vecdsl_chroma_runtime as runtime
from vecdsl import vdbc
from vecdsl_driver_chroma import SUPPORTED, _adapt, driver

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_chroma import VERSION, FakeChroma  # noqa: E402

ROOT = Path(__file__).resolve().parents[4]
GENERATOR = ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/chroma"
JAR = os.environ.get("VECDSL_CLI_JAR")
SERVER = os.environ.get("VECDSL_TEST_CHROMA_URL")
SECRET = "s3cr3t-token-value"


@pytest.fixture()
def fake() -> Iterator[FakeChroma]:
    server = FakeChroma()
    try:
        yield server
    finally:
        server.close()


def test_descriptor_and_features() -> None:
    descriptor = driver.descriptor()
    assert descriptor.vendor == "chroma" and descriptor.vdbc_version == "0.1"
    assert descriptor.sdk.package == "chromadb-client" and descriptor.sdk.supported == SUPPORTED == runtime.requirement()
    assert descriptor.conformance is vdbc.Conformance.EXECUTE
    features = driver.features()
    assert features.transactions == "none" and features.streaming is False and features.native_score is False
    assert features.cancel is False and features.timeout == "core" and features.async_style == "executor"
    assert features.session_settings == () and features.windowed_totals is False
    for url in ("vecdsl:chroma:http://127.0.0.1:8000", "vecdsl:chroma:https://chroma.example"):
        assert driver.accepts(url), url
    for url in ("vecdsl:chroma:", "vecdsl:chroma:127.0.0.1:8000", "vecdsl:chroma:http://", "vecdsl:chroma::memory:",
                "vecdsl:qdrant::memory:"):
        assert not driver.accepts(url), url


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_runtime_is_the_generators_with_the_pinned_range() -> None:
    template = (GENERATOR / "python" / "vecdsl_chroma_runtime.py").read_text(encoding="utf-8")
    properties = dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", (GENERATOR / "chroma.properties").read_text(
        encoding="utf-8"), re.M))
    expected = re.sub(r"\{\{([\w.]+)\}\}", lambda m: properties[m.group(1)], template)
    assert Path(runtime.__file__).read_text(encoding="utf-8") == expected


def test_no_token_by_default_and_the_open_asks_once(fake: FakeChroma) -> None:
    seen: list[str] = []

    def resolver(name: str) -> str | None:
        seen.append(name)
        return None

    session = driver.open(f"vecdsl:chroma:{fake.url}", {}, resolver)
    assert seen == ["VECDSL_CHROMA_TOKEN"]
    assert [path for _, path, _, _ in fake.requests] == [
        "/api/v2/auth/identity", "/api/v2/tenants/default_tenant",
        "/api/v2/tenants/default_tenant/databases/default_database"]
    assert all(auth is None and token is None for _, _, auth, token in fake.requests)
    assert type(session.runtime_client) is runtime.Client  # without a token: the runtime's own client
    assert session.owned and session.client is session.runtime_client.db()
    assert driver.is_valid(session) and driver.server_version(session) == VERSION
    driver.close(session)
    assert session.runtime_client._clients == {}


def test_a_token_comes_from_the_resolver_and_is_never_echoed() -> None:
    for header, options, sent in (
            ("Authorization", {"tokenEnv": "MY_TOKEN"}, f"Bearer {SECRET}"),
            ("X-Chroma-Token", {"tokenEnv": "MY_TOKEN", "tokenHeader": "X-Chroma-Token"}, SECRET)):
        fake = FakeChroma()
        try:
            session = driver.open(f"vecdsl:chroma:{fake.url}", {**options, "database": "analytics"},
                                  lambda name: SECRET if name == "MY_TOKEN" else None)
            assert fake.requests[-1][1] == "/api/v2/tenants/default_tenant/databases/analytics"
            got = [auth if header == "Authorization" else token for _, _, auth, token in fake.requests]
            assert got == [sent] * 3, header
            session.runtime_client.db("default_database")  # a second database's client sends the header too
            assert (fake.requests[-1][2] if header == "Authorization" else fake.requests[-1][3]) == sent
            assert isinstance(session.runtime_client, runtime.Client)
            assert SECRET not in repr(session.runtime_client.__dict__.get("database"))
            driver.close(session)
        finally:
            fake.close()
    url = "vecdsl:chroma:http://127.0.0.1:8000"
    for bad_url, options in ((url, {"unknown": 1}), (url, {"tokenHeader": "Cookie"}), ("vecdsl:chroma:", {}),
                             ("vecdsl:chroma:http://reader@127.0.0.1:8000", {})):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            driver.open(bad_url, options, lambda name: None)
        assert raised.value.code == "VN000"
    for refused in (lambda: vdbc.connect(url, options={"token": SECRET}),
                    lambda: vdbc.connect(f"vecdsl:chroma:http://user:{SECRET}@127.0.0.1:8000")):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            refused()
        assert raised.value.code == "VN002" and SECRET not in str(raised.value)


def test_a_missing_database_fails_at_connect_with_the_vendor_error(fake: FakeChroma) -> None:
    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        vdbc.connect(f"vecdsl:chroma:{fake.url}", options={"database": "nowhere"}, env=lambda name: None)
    error = raised.value
    assert error.code == "VN000" and "nowhere" in str(error)
    vendor = error.diagnostics[0].vendor
    assert vendor is not None and vendor.code == "HTTP 404 NotFoundError"
    assert type(error.__cause__).__name__ == "NotFoundError"


def test_translate_chroma_errors_by_status_and_name() -> None:
    from chromadb import errors

    expected = {errors.NotFoundError("Collection [x] does not exist"): ("VE003", False, "HTTP 404 NotFoundError"),
                errors.UniqueConstraintError("Collection x already exists"): ("VE002", False,
                                                                              "HTTP 409 UniqueConstraintError"),
                errors.IDAlreadyExistsError("id 1 already exists"): ("VE002", False, "HTTP 409 IDAlreadyExists"),
                errors.RateLimitError("slow down"): ("VE001", True, "HTTP 429 RateLimitError"),
                errors.AuthorizationError("no"): ("VN000", True, "HTTP 401 AuthorizationError"),
                errors.InvalidArgumentError("bad where"): ("VE000", False, "HTTP 400 InvalidArgument"),
                errors.InternalError("boom"): ("VE000", False, "HTTP 500 InternalError")}
    for error, (code, transient, vendor_code) in expected.items():
        failure = driver.translate(error)
        assert (failure.code, failure.transient, failure.vendor_code) == (code, transient, vendor_code), error
        assert failure.vendor_message == str(error)
    wrapped = RuntimeError("statement failed")
    wrapped.__cause__ = errors.NotFoundError("Collection [items] does not exist")
    assert driver.translate(wrapped).code == "VE003"


def test_translate_transport_errors_without_a_real_port() -> None:
    import httpx

    request = httpx.Request("GET", "http://127.0.0.1:8000/api/v2/heartbeat")
    cases = {httpx.ConnectError("[Errno 111] Connection refused", request=request): ("VN000", "ConnectError"),
             httpx.ConnectTimeout("timed out", request=request): ("VT001", "ConnectTimeout"),
             httpx.ReadTimeout("timed out", request=request): ("VT000", "ReadTimeout"),
             httpx.RemoteProtocolError("closed", request=request): ("VN000", "RemoteProtocolError")}
    for error, (code, vendor_code) in cases.items():
        failure = driver.translate(error)
        assert (failure.code, failure.vendor_code, failure.transient) == (code, vendor_code, True), error
    assert driver.translate(KeyError("environment variable X is not set")).code == "VE003"
    assert driver.translate(ValueError("collection items already exists")).code == "VE002"
    assert driver.translate(RuntimeError("other")).code == "VE000"


def test_a_closed_port_is_a_connection_failure_whatever_the_os_does() -> None:
    import socket

    with socket.socket() as probe:  # a port that was free a moment ago; nothing listens on it
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        vdbc.connect(f"vecdsl:chroma:http://127.0.0.1:{port}", env=lambda name: None)
    # refused at once (Linux), or after a while (Windows refuses a closed local port after about 2 s): never timed here
    assert raised.value.code in ("VN000", "VT001") and raised.value.transient


def test_wrap_changes_nothing_and_leaves_the_client_open(fake: FakeChroma) -> None:
    import chromadb

    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        driver.wrap(object(), {})
    assert raised.value.code == "VN004"
    client = chromadb.HttpClient(host="127.0.0.1", port=fake.port, database="analytics")
    session = driver.wrap(client, {})
    assert not session.owned and session.client is client and session.settings == []
    assert session.runtime_client.db() is client and session.runtime_client.database == "analytics"
    assert session.runtime_client.port == fake.port and type(session.runtime_client) is runtime.Client
    other = session.runtime_client.db("default_database")
    assert other is not client
    driver.close(session)
    assert client.heartbeat() == 1  # the application's client is still open
    with pytest.raises(vdbc.VdbcConnectionError):
        driver.wrap(client, {"database": "x"})
    with_headers = chromadb.HttpClient(host="127.0.0.1", port=fake.port, headers={"X-Chroma-Token": "app"})
    adopted = driver.wrap(with_headers, {}).runtime_client
    adopted.db("analytics")
    assert fake.requests[-1][3] == "app"  # the application's headers for the other databases too


def plan(kind: vdbc.ResultKind, node: dict[str, Any]) -> Any:
    collection = types.SimpleNamespace(key_field="sku", vector_fields={"v": {}})
    return types.SimpleNamespace(kind=kind, ir=node, collections={"items": collection})


def test_hits_take_id_and_score_or_the_key_field() -> None:
    scored = {"$type": "VectorSearch", "collection": "items", "$norm": {"score": {}}, "withVectors": True}
    hits = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"id": 7, "score": 0.5, "title": "a", "v": [1.0]}])
    assert hits[0].key == 7 and hits[0].score == 0.5 and hits[0].fields == {"title": "a"}
    assert hits[0].vectors == {"v": [1.0]}
    unscored = {"$type": "Scroll", "collection": "items"}
    rows = _adapt(plan(vdbc.ResultKind.ROWS, unscored), [{"sku": 1, "id": "x", "score": 3}])
    assert rows[0].key == 1 and rows[0].score is None and rows[0].fields == {"id": "x", "score": 3}
    groups = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"group": "g", "hits": [{"id": 3, "score": 1}]}])
    assert groups[0]["group"] == "g" and groups[0]["hits"][0].key == 3
    assert _adapt(plan(vdbc.ResultKind.COUNT, unscored), 4) == 4


@pytest.mark.skipif(not (JAR and SERVER), reason="needs a Chroma server (VECDSL_TEST_CHROMA_URL) and the toolchain "
                                                 "(VECDSL_CLI_JAR)")
def test_a_failing_statement_through_the_core_keeps_the_vendor_error() -> None:
    sys.path.insert(0, str(ROOT / "vdbc-tck"))
    from tcklib.execute import PROGRAMS

    with vdbc.connect(f"vecdsl:chroma:{SERVER}") as connection:
        prepared = connection.prepare(PROGRAMS["tck_order"])
        with pytest.raises(vdbc.ExecutionError) as raised:
            prepared.execute()
        error = raised.value
        assert error.code == "VE003" and error.failed_label == "countMissing"
        assert [r.label for r in error.completed] == ["dropItems"]
        cause = error.__cause__
        assert isinstance(cause, vdbc.Error) and cause.__cause__ is not None
        vendor = cause.diagnostics[0].vendor
        assert vendor is not None and vendor.message == str(cause.__cause__)
        assert prepared.execute("createItems").kind is vdbc.ResultKind.DONE
        assert prepared.execute("countMissing").value() == 0
        prepared.execute("dropItems")


@pytest.mark.skipif(not (JAR and SERVER), reason="needs a Chroma server (VECDSL_TEST_CHROMA_URL) and the toolchain")
def test_the_demo_program_through_the_core_on_a_server() -> None:
    text = (ROOT / "spec/conformance/chroma_demo/program.vecDSL").read_text(encoding="utf-8")
    with vdbc.connect(f"vecdsl:chroma:{SERVER}") as connection:
        prepared = connection.prepare(text)
        try:
            executed = prepared.execute()
            assert [h.key for h in executed["similar"].rows()][:1] == [1]
            assert connection.capabilities().versions().server is not None
        finally:
            prepared.execute("dropOld")  # the server is shared with the TCK: leave nothing behind


FL1_CASES = [
    ({"body": {"max_size": 4}}, "\u00e9\u00e9", None),
    ({"body": {"max_size": 4}}, "\u00e9\u00e9\u00e9", "body is larger than 4 bytes"),
    ({"body": {"max_size": 4}}, "abc\u00e9", "body is larger than 4 bytes"),
    ({"body": {"max_size": 4}}, "abcd", None),
    ({"body": {"max_length": 3}}, "\u00e9\u00e9\u00e9", None),
    ({"body": {"max_length": 3}}, "\u00e9\u00e9\u00e9\u00e9", "body is longer than 3 characters"),
]


@pytest.mark.parametrize(("limits", "value", "message"), FL1_CASES)
def test_the_field_limit_helper_at_a_multi_byte_boundary(limits: dict[str, Any], value: str,
                                                                      message: str | None) -> None:
    """max_size counts UTF-8 bytes ("\u00e9\u00e9" is 2 characters in 4 bytes, "\u00e9\u00e9\u00e9" 3 characters
    in 6 bytes), max-length characters; the messages are the Qdrant runtime's."""
    if message is None:
        runtime.check_limits(None, limits, {"body": value})
    else:
        with pytest.raises(ValueError, match=message):
            runtime.check_limits(None, limits, {"body": value})


def test_a_list_of_integers_and_floats_is_sent_as_floats() -> None:
    """Chroma refuses a list of mixed number types; integers alone and booleans keep their type."""
    where = {"$and": [{"f": {"$in": [2, 3.5]}}, {"n": {"$nin": [1, 2]}}, {"b": {"$in": [True, False]}}]}
    sent = runtime._filter({"where": where})["where"]
    assert repr(sent) == repr({"$and": [{"f": {"$in": [2.0, 3.5]}}, {"n": {"$nin": [1, 2]}}, {"b": {"$in": [True, False]}}]})
