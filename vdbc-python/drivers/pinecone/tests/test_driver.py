"""Tests of vecdsl-driver-pinecone: the SPI parts, the URL, the API key from the resolver (never echoed), the error
translation, the shipped runtime, wrap, the hits, the visibility waits of the runtime (D26) and statements through the
core (with VECDSL_CLI_JAR set) against `pinecone_stub.py`, an in-memory Pinecone of API 2026-07 that lags like on
Pinecone (searches trail the write's log position, filtered fetches see a namespace as it was STUB_FILTER_LAG seconds
earlier; written for the generator). The stub listens on a port the operating system hands out (never a fixed one) and
every index it creates gets the next ports; it lives in a process of its own that the fixture ends. Against Pinecone
when VECDSL_TEST_PINECONE_URL names a control plane (with the key in VECDSL_PINECONE_API_KEY): that test creates one
index with a name of its own and deletes it in a finally block."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import types
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pinecone import Pinecone
from pinecone.errors import ApiError, NotFoundError

import vecdsl_pinecone_runtime as runtime
from vecdsl import vdbc
from vecdsl_driver_pinecone import SUPPORTED, VISIBILITY, _adapt, driver

ROOT = Path(__file__).resolve().parents[4]
GENERATOR = ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/pinecone"
STUB = Path(__file__).resolve().parent / "pinecone_stub.py"
JAR = os.environ.get("VECDSL_CLI_JAR")
SERVER = os.environ.get("VECDSL_TEST_PINECONE_URL")
SECRET = "pcsk_s3cr3t-Pinecone-value"


def free_port(span: int = 1) -> int:
    """A port the operating system hands out, with `span - 1` free ports after it (the stub's index ports)."""
    for _ in range(50):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = int(probe.getsockname()[1])
        if port + span >= 65535:
            continue
        free = True
        for offset in range(1, span):
            with socket.socket() as other:
                try:
                    other.bind(("127.0.0.1", port + offset))
                except OSError:
                    free = False
                    break
        if free:
            return port
    raise RuntimeError("no free block of ports")


@pytest.fixture()
def stub(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """A fresh stub on free ports; yields its control-plane URL."""
    port = free_port(20)
    env = {**os.environ, "STUB_FILTER_LAG": "0.6"}
    process = subprocess.Popen([sys.executable, "-I", str(STUB), str(port)], env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                request = urllib.request.Request(url + "/indexes", headers={"Api-Key": "probe"})
                with urllib.request.urlopen(request, timeout=1):
                    break
            except Exception:  # noqa: BLE001 - not listening yet
                time.sleep(0.1)
        else:
            raise RuntimeError("the Pinecone stub did not start")
        monkeypatch.setenv("VECDSL_PINECONE_WAIT_SECONDS", "20")
        monkeypatch.setenv("VECDSL_PINECONE_INDEX_TIMEOUT", "20")
        yield url
    finally:
        process.terminate()
        process.wait(timeout=10)


def resolver(values: dict[str, str]) -> Any:
    return lambda name: values.get(name)


KEY = resolver({"VECDSL_PINECONE_API_KEY": SECRET})


def test_descriptor_and_features() -> None:
    descriptor = driver.descriptor()
    assert descriptor.vendor == "pinecone" and descriptor.vdbc_version == "0.1"
    assert descriptor.sdk.package == "pinecone" and descriptor.sdk.supported == SUPPORTED == runtime.requirement()
    assert descriptor.conformance is vdbc.Conformance.EXECUTE
    features = driver.features()
    assert features.transactions == "none" and features.streaming is False and features.native_score is False
    assert features.cancel is False and features.timeout == "core" and features.windowed_totals is False
    assert tuple(features.session_settings) == ()


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_runtime_is_the_generators_with_the_pinned_range() -> None:
    properties = dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", (GENERATOR / "pinecone.properties").read_text(
        encoding="utf-8"), re.M))
    template = (GENERATOR / "python/vecdsl_pinecone_runtime.py").read_text(encoding="utf-8")
    rendered = re.sub(r"\{\{([\w.]+)\}\}", lambda m: properties[m.group(1)], template)
    assert Path(runtime.__file__).read_text(encoding="utf-8") == rendered
    assert SUPPORTED == f"pinecone>={properties['sdk.python.min']},<{properties['sdk.python.max']}"


def test_url_refusals_and_options() -> None:
    cases = {"VN000": ["vecdsl:pinecone:http://api.pinecone.io", "vecdsl:pinecone:https://api.pinecone.io/v1",
                       "vecdsl:pinecone:https://api.pinecone.io?x=1", "vecdsl:pinecone:https://me@api.pinecone.io",
                       "vecdsl:pinecone:api.pinecone.io"],
             "VN002": [f"vecdsl:pinecone:https://me:{SECRET}@api.pinecone.io"]}
    for code, urls in cases.items():
        for url in urls:
            with pytest.raises(vdbc.Error) as raised:
                vdbc.connect(url, env=KEY)
            assert raised.value.code == code, url
            assert SECRET not in str(raised.value)
    for options in ({"apiKey": SECRET}, {"api_key": SECRET}):
        with pytest.raises(vdbc.Error) as raised:
            vdbc.connect("vecdsl:pinecone:https://api.pinecone.io", options=options)
        assert raised.value.code == "VN002" and SECRET not in str(raised.value)
    with pytest.raises(vdbc.Error) as raised:
        vdbc.connect("vecdsl:pinecone:https://api.pinecone.io", options={"region": "x"}, env=KEY)
    assert raised.value.code == "VN000" and "unknown Pinecone connection options" in str(raised.value)
    with pytest.raises(vdbc.Error) as raised:
        vdbc.connect("vecdsl:pinecone:https://api.pinecone.io", env=resolver({}))
    assert raised.value.code == "VN000" and "VECDSL_PINECONE_API_KEY" in str(raised.value)
    with pytest.raises(vdbc.Error) as raised:
        vdbc.connect("vecdsl:pinecone:https://api.pinecone.io", options={"indexHost": "http://10.0.0.5:5081"}, env=KEY)
    assert raised.value.code == "VN000" and "loopback" in str(raised.value)


def test_a_control_plane_that_does_not_answer_is_a_connect_error() -> None:
    port = free_port()
    with pytest.raises(vdbc.Error) as raised:
        vdbc.connect(f"vecdsl:pinecone:http://127.0.0.1:{port}", options={"timeoutSeconds": 3}, env=KEY)
    assert raised.value.code in ("VN000", "VT001") and SECRET not in str(raised.value)


def test_connect_reads_the_key_through_the_resolver_and_checks_the_control_plane(stub: str) -> None:
    with vdbc.connect(f"vecdsl:pinecone:{stub}", options={"timeoutSeconds": 7}, env=KEY) as connection:
        session = connection._session
        assert session.runtime_client.api_key == SECRET and session.runtime_client.timeout == 7.0
        assert isinstance(connection.unwrap(), Pinecone) and SECRET not in repr(connection)
        assert connection.capabilities().versions().server == "API 2026-07"
        assert connection.is_valid()
    assert not driver.is_valid(session)
    named = resolver({"MY_KEY": SECRET})
    with vdbc.connect(f"vecdsl:pinecone:{stub}", options={"apiKeyEnv": "MY_KEY"}, env=named) as connection:
        assert connection._session.runtime_client.api_key == SECRET


def test_translate_by_status() -> None:
    cases = [
        (ApiError("bad request", 400, body={"error": {"code": "INVALID_ARGUMENT"}}), "VE000", "HTTP 400 INVALID_ARGUMENT"),
        (ApiError("unauthorized", 401), "VN000", "HTTP 401"),
        (NotFoundError("No index named 'x'", 404, body={"error": {"code": "NOT_FOUND"}}), "VE003", "HTTP 404 NOT_FOUND"),
        (ApiError("exists", 409, body={"error": {"code": "ALREADY_EXISTS"}}), "VE002", "HTTP 409 ALREADY_EXISTS"),
        (ApiError("slow down", 429), "VE001", "HTTP 429"),
        (ApiError("unavailable", 503), "VE001", "HTTP 503"),
        (ApiError("plan limit", 402), "VE000", "HTTP 402"),
        (runtime.PineconeError(404, "GET https://x/indexes/y returned 404: {}"), "VE003", "HTTP 404"),
        (runtime.PineconeError(500, "POST https://x returned 500"), "VE001", "HTTP 500"),
        (TimeoutError("items did not reach log position 7"), "VT000", VISIBILITY),
        (TimeoutError("filtered reads of items do not see the last write yet"), "VT000", VISIBILITY),
        (TimeoutError("timed out"), "VT000", "TimeoutError"),
        (ValueError("2 records already exist in items"), "VE002", "ValueError"),
        (KeyError("index items does not exist"), "VE003", "KeyError"),
        (RuntimeError("Cannot send a request, as the client has been closed."), "VN001", "RuntimeError"),
    ]
    for error, code, vendor in cases:
        failure = driver.translate(error)
        assert (failure.code, failure.vendor_code) == (code, vendor), (error, failure)
        assert failure.vendor_message == str(error)


def test_wrap_adopts_the_applications_client_and_leaves_it_open(stub: str) -> None:
    client = Pinecone(api_key=SECRET, host=stub)
    with vdbc.wrap(client, "pinecone") as connection:
        assert connection.unwrap() is client and connection.is_valid()
        assert connection._session.settings == [] and connection._session.runtime_client.uri == stub
    assert list(client.indexes.list()) == []  # still open
    client.close()
    with vdbc.wrap(client, "pinecone") as connection:
        assert not connection.is_valid()  # the application closed its client
    with pytest.raises(vdbc.Error) as raised:
        vdbc.wrap(object(), "pinecone")
    assert raised.value.code == "VN004"


def _layout(name: str) -> dict[str, Any]:
    return {"name": name, "namespace": "__default__", "key": "id", "key_type": "int",
            "probe": {"type": "dense_vector", "field": "embedding", "dim": 2}}


def test_every_write_waits_until_searches_and_filtered_reads_see_it(stub: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """D26 at the runtime: with wait (every write) a filtered count right after the write sees it; the
    same write without the wait is not seen yet by the stub's lagging filtered fetch; 0 seconds disables the wait."""
    client = runtime.connect(stub, SECRET)
    try:
        runtime.create_collection(client, "items", {"embedding": {"type": "dense_vector", "dimension": 2,
                                                                  "metric": "cosine"}})
        layout = _layout("items")
        rows = [{"id": 1, "kind": "a", "embedding": [1.0, 0.0]}, {"id": 2, "kind": "a", "embedding": [0.0, 1.0]}]
        assert runtime.insert_rows(client, layout, rows, wait=True) == {"insert_count": 2, "skipped": 0}
        assert runtime.count(client, layout, {"kind": {"$eq": "a"}}) == 2
        assert runtime.update_rows(client, layout, ids=[1], values={"kind": "b"}, wait=True) == {"update_count": 1}
        assert runtime.count(client, layout, {"kind": {"$eq": "b"}}) == 1
        runtime.upsert_rows(client, layout, [{"id": 3, "kind": "c", "embedding": [1.0, 1.0]}])
        assert runtime.count(client, layout, {"kind": {"$eq": "c"}}) == 0  # without the wait: not seen yet
        monkeypatch.setenv("VECDSL_PINECONE_WAIT_SECONDS", "0")
        started = time.monotonic()
        runtime.upsert_rows(client, layout, [{"id": 4, "kind": "d", "embedding": [1.0, 1.0]}], wait=True)
        assert time.monotonic() - started < 0.5  # disabled: no polling (the API mock's setting)
    finally:
        client.close()


def test_a_wait_past_its_limit_is_vt000_visibility(stub: str, monkeypatch: pytest.MonkeyPatch) -> None:
    client = runtime.connect(stub, SECRET)
    try:
        runtime.create_collection(client, "items", {"embedding": {"type": "dense_vector", "dimension": 2,
                                                                  "metric": "cosine"}})
        monkeypatch.setenv("VECDSL_PINECONE_WAIT_SECONDS", "0.2")
        with pytest.raises(TimeoutError) as raised:
            runtime.insert_rows(client, _layout("items"), [{"id": 1, "kind": "a", "embedding": [1.0, 0.0]}], wait=True)
        failure = driver.translate(raised.value)
        assert (failure.code, failure.vendor_code, failure.transient) == ("VT000", VISIBILITY, True)
    finally:
        client.close()


def test_hits_take_id_and_score() -> None:
    info = types.SimpleNamespace(key_field="sku", vector_fields={"embedding": {}})
    node = {"collection": "products", "$norm": {"score": True}}
    plan = types.SimpleNamespace(kind=vdbc.ResultKind.ROWS, ir=node, collections={"products": info})
    hits = _adapt(plan, [{"id": 1, "score": 0.9, "title": "a"}])
    assert (hits[0].key, hits[0].score, dict(hits[0].fields)) == (1, 0.9, {"title": "a"})
    plan = types.SimpleNamespace(kind=vdbc.ResultKind.ROWS, ir={"collection": "products"},
                                 collections={"products": info})
    rows = _adapt(plan, [{"sku": 2, "title": "b"}])
    assert (rows[0].key, rows[0].score, dict(rows[0].fields)) == (2, None, {"title": "b"})
    rated = _adapt(plan, [{"sku": 3, "score": 4, "id": "x"}])  # a record may have fields of these names
    assert (rated[0].key, rated[0].score, dict(rated[0].fields)) == (3, None, {"score": 4, "id": "x"})


def test_sdk_outside_the_range_is_vn003() -> None:
    script = ("import importlib.metadata as m\nreal = m.version\n"
              "m.version = lambda p: '10.2.0' if p == 'pinecone' else real(p)\n"
              "from vecdsl import vdbc\n"
              "try:\n    vdbc.connect('vecdsl:pinecone:https://api.pinecone.io', env=lambda n: 'x')\n"
              "except vdbc.Error as e:\n    print(e.code, e)\n")
    completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
    assert completed.stdout.startswith("VN003 pinecone 10.2.0 is not supported"), completed.stderr


def _demo_module(folder: str) -> Any:
    """pinecone_demo as `vecdsl gen` writes it, imported from a temporary folder."""
    program = ROOT / "spec/conformance/pinecone_demo/program.vecDSL"
    subprocess.run(["java", "-jar", str(JAR), "gen", str(program), "--target", "pinecone", "--lang", "python", "-o",
                    folder], check=True, capture_output=True, timeout=300)
    sys.path.insert(0, str(Path(folder) / "pinecone" / "python"))
    try:
        import product_catalog
    finally:
        sys.path.pop(0)
    return product_catalog


@pytest.mark.skipif(not JAR, reason="needs the toolchain (VECDSL_CLI_JAR)")
def test_the_demo_through_the_core_on_the_stub(stub: str) -> None:
    """pinecone_demo through the core on the stub, the whole program in one execution. No statement is refused: the
    COVERAGE rows of the fields, analyzers and functions declared in a collection describe the declared case
   , so createProducts runs through VDBC too, and every statement reads its
    predecessors' writes (D26)."""
    text = (ROOT / "spec/conformance/pinecone_demo/program.vecDSL").read_text(encoding="utf-8")
    with vdbc.connect(f"vecdsl:pinecone:{stub}", env=KEY) as connection:
        prepared = connection.prepare(text)
        refused = {s.label for s in prepared.statements() if any(d.code == "VC001" for d in s.findings)}
        assert refused == set() and prepared.report().runnable
        results = prepared.execute()
        similar = list(results["similar"].rows())
        assert [hit.key for hit in similar] == [1, 2, 4] and similar[0].score == pytest.approx(1.0, abs=1e-6)
        assert results["cheapBooks"].value() == 2  # as measured on Pinecone
        assert results["remaining"].value() == 3
        assert json.dumps([hit.key for hit in list(results["byId"].rows())]) == "[1, 2]"


MOCK = os.environ.get("VECDSL_TEST_PINECONE_MOCK")
"""`<control URL>,<data URL>` of the Prism API mock started with `--errors` (an invalid request answers 422)."""


@pytest.mark.skipif(not (JAR and MOCK), reason="needs the Prism API mock (VECDSL_TEST_PINECONE_MOCK) and the toolchain")
def test_request_shapes_against_the_api_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    """pinecone_demo's requests against the API mock of 2026-07 (Prism validates each request against the OpenAPI
    specification and answers an invalid one with 422): the index is created by the generated program, every other
    statement runs through VDBC. The mock stores nothing and answers with its examples, so statements may fail after
    their request (for example on the example document "doc-1", whose id is not an integer key); none may fail with
    422. The waits are off (0 s), as the compose file's comment says."""
    control, data = MOCK.split(",") if MOCK else ("", "")
    monkeypatch.setenv("VECDSL_PINECONE_WAIT_SECONDS", "0")
    monkeypatch.setenv("VECDSL_PINECONE_INDEX_TIMEOUT", "0")
    text = (ROOT / "spec/conformance/pinecone_demo/program.vecDSL").read_text(encoding="utf-8")
    rejected: list[str] = []
    ran: list[str] = []
    with tempfile.TemporaryDirectory() as folder, vdbc.connect(
            f"vecdsl:pinecone:{control}", options={"indexHost": data}, env=KEY) as connection:
        module = _demo_module(folder)
        program = module.ProductCatalog(connection._session.runtime_client)
        try:
            program.create_products()
        except ApiError as error:
            if error.status_code == 422:
                rejected.append(f"createProducts: {error}")
        prepared = connection.prepare(text)
        for statement in prepared.statements():
            if statement.label in ("connectCloud", "createProducts"):
                continue
            try:
                prepared.execute(statement.index)
                ran.append(statement.label)
            except vdbc.Error as error:
                cause = error.__cause__
                status = getattr(cause, "status_code", getattr(cause, "status", None))
                if status == 422:
                    rejected.append(f"{statement.label}: {cause}")
                else:
                    ran.append(f"{statement.label} (after the request: {error.code})")
    assert not rejected, rejected
    assert len(ran) >= 10, ran


@pytest.mark.skipif(not (JAR and SERVER), reason="needs a Pinecone project (VECDSL_TEST_PINECONE_URL, "
                                                 "VECDSL_PINECONE_API_KEY) and the toolchain")
def test_connect_and_a_write_on_a_project() -> None:
    """One index with a name of its own, a waited write and a filtered count through the runtime the driver opened;
    the index is deleted in a finally block, so the project is left as it was found."""
    name = f"vecdsl-tck-{uuid.uuid4().hex[:8]}"
    with vdbc.connect(f"vecdsl:pinecone:{SERVER}") as connection:
        client = connection._session.runtime_client
        try:
            runtime.create_collection(client, name, {"embedding": {"type": "dense_vector", "dimension": 2,
                                                                   "metric": "cosine"}})
            runtime.insert_rows(client, _layout(name), [{"id": 1, "kind": "a", "embedding": [1.0, 0.0]}], wait=True)
            assert runtime.count(client, _layout(name), {"kind": {"$eq": "a"}}) == 1
        finally:
            runtime.drop_collection(client, name)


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


def test_the_bounds_of_a_search_apply_to_the_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """The bounds of every search drop hits of the selected page; no later record moves up (SEMANTICS.md, ScoreBounds)."""
    class Match(dict[str, Any]):
        def __init__(self, key: int, score: float) -> None:
            super().__init__(id=key)
            self.id, self.score = str(key), score

    matches = [Match(1, 1.0), Match(2, 0.8), Match(3, 0.6), Match(4, 0.0)]
    monkeypatch.setattr(runtime, "_search", lambda _client, _collection, _clause, top_k, *_rest: matches[:top_k])
    layout: dict[str, Any] = {"name": "items", "key": "id", "namespace": "", "fields": {}}
    monkeypatch.setattr(runtime, "_hit", lambda _collection, match, score, *_rest: {"id": match["id"], "score": score})
    monkeypatch.setattr(runtime, "_order", lambda _collection: int)

    def vector(limit: int, **options: Any) -> list[int]:
        return [hit["id"] for hit in runtime.vector_search(None, layout, "v", [1.0], limit, "cosine", [], **options)]  # type: ignore[arg-type]

    assert vector(2, score_max=0.9) == [2] and vector(2, score_min=-0.5, score_max=0.9) == [2]
    assert vector(2, offset=1, score_max=0.9) == [2, 3] and vector(2, score_min=0.9) == [1]
    monkeypatch.setattr(runtime, "_control", lambda *_arguments: {"data": [{"index": i, "score": 0.1 * i} for i in (2, 1, 0)]})
    rerank = {"model": "m", "query": "q", "field": "t"}
    assert vector(3, score_max=0.9, rerank=rerank) == [3, 2]
    text = runtime.keyword_search(None, layout, "red", ["t"], 2, [], offset=1, score_max=0.7)  # type: ignore[arg-type]
    assert [hit["id"] for hit in text] == [3]
    legs = [{"kind": "vector", "field": "v", "vector": [1.0], "metric": "cosine", "limit": 3}] * 2
    fused = runtime.hybrid_search(None, layout, legs, 2, "rrf", [], score_max=0.0325)  # type: ignore[arg-type]
    assert [hit["id"] for hit in fused] == [2]  # the fused scores are 0.0328, 0.0323 and 0.0317


def test_a_whole_number_that_pinecone_would_round_is_refused() -> None:
    collection = {"name": "items", "key": "id", "namespace": "__default__"}
    for exact in (-9007199254740991, 2 ** 60, 10 ** 18):
        assert runtime._document(collection, {"id": 9007199254740991, "n": exact})["n"] == exact
    for record in ({"id": 9007199254740993}, {"id": 1, "n": -9007199254740993}):
        with pytest.raises(ValueError, match="the whole number -?9007199254740993: .* varchar field"):
            runtime._document(collection, record)
    with pytest.raises(ValueError, match="the whole number 9007199254740993: .* varchar field"):
        runtime.count(None, collection, {"$and": [{"n": {"$in": [1, 9007199254740993]}}]})
