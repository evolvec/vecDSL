"""Tests of vecdsl-driver-weaviate. On fakes: the SPI parts; what `open` passes to weaviate-client (a stand-in for
`weaviate.connect_to_custom` records the call, so no server and no port timing is involved); the error translation from
weaviate-client's, httpx's and the runtime's own exceptions; `wrap` over a client that is never connected; the hit
shapes. Against a server when VECDSL_TEST_WEAVIATE_URL names one (for example http://127.0.0.1:8080, gRPC on 50051 or
VECDSL_TEST_WEAVIATE_GRPC_PORT): one program through the core with a failing statement, the demo, a REST operation."""

from __future__ import annotations

import os
import re
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import vecdsl_weaviate_runtime as runtime
from vecdsl import vdbc
from vecdsl_driver_weaviate import DEFAULT_GRPC_PORT, SUPPORTED, _adapt, driver

ROOT = Path(__file__).resolve().parents[4]
GENERATOR = ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/weaviate"
JAR = os.environ.get("VECDSL_CLI_JAR")
SERVER = os.environ.get("VECDSL_TEST_WEAVIATE_URL")
GRPC = int(os.environ.get("VECDSL_TEST_WEAVIATE_GRPC_PORT", str(DEFAULT_GRPC_PORT)))
SECRET = "s3cr3t-api-key-value"


class FakeClient:
    """What `open` needs of a WeaviateClient: hashable (the runtime's endpoint table is weak-keyed), closable."""

    def __init__(self, **arguments: Any) -> None:
        self.arguments = arguments
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def is_connected(self) -> bool:
        return not self.closed

    def get_meta(self) -> dict[str, str]:
        if self.closed:
            raise RuntimeError("closed")
        return {"version": "1.40.4"}


@pytest.fixture()
def calls(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[FakeClient]]:
    import weaviate

    made: list[FakeClient] = []

    def connect_to_custom(**arguments: Any) -> FakeClient:
        made.append(FakeClient(**arguments))
        return made[-1]

    monkeypatch.setattr(weaviate, "connect_to_custom", connect_to_custom)
    yield made


def test_descriptor_and_features() -> None:
    descriptor = driver.descriptor()
    assert descriptor.vendor == "weaviate" and descriptor.vdbc_version == "0.1"
    assert descriptor.sdk.package == "weaviate-client" and descriptor.sdk.supported == SUPPORTED == runtime.requirement()
    assert descriptor.conformance is vdbc.Conformance.EXECUTE
    features = driver.features()
    assert features.transactions == "none" and features.streaming is False and features.native_score is False
    assert features.cancel is False and features.timeout == "core" and features.async_style == "executor"
    assert features.session_settings == () and features.windowed_totals is False
    for url in ("vecdsl:weaviate:http://127.0.0.1:8080", "vecdsl:weaviate:https://cluster.weaviate.cloud"):
        assert driver.accepts(url), url
    for url in ("vecdsl:weaviate:", "vecdsl:weaviate:127.0.0.1:8080", "vecdsl:weaviate:http://",
                "vecdsl:weaviate:embedded:", "vecdsl:chroma:http://127.0.0.1:8000"):
        assert not driver.accepts(url), url


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_runtime_is_the_generators_with_the_pinned_range() -> None:
    template = (GENERATOR / "python" / "vecdsl_weaviate_runtime.py").read_text(encoding="utf-8")
    properties = dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", (GENERATOR / "weaviate.properties").read_text(
        encoding="utf-8"), re.M))
    expected = re.sub(r"\{\{([\w.]+)\}\}", lambda m: properties[m.group(1)], template)
    assert Path(runtime.__file__).read_text(encoding="utf-8") == expected


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_the_result_shape_module_is_the_generators_and_the_runtime_calls_it() -> None:
    """The Weaviate runtime imports the shared result-shape module, which the driver ships beside it."""
    import vecdsl_shapes

    shapes = (GENERATOR.parent / "common" / "shapes" / "python" / "vecdsl_shapes.py").read_text(encoding="utf-8")
    assert Path(vecdsl_shapes.__file__).read_text(encoding="utf-8") == shapes
    assert runtime.vecdsl_shapes is vecdsl_shapes
    candidates = [{"id": 2, "score": 0.5, "title": "b", "genre": "x"}, {"id": 1, "score": 0.9, "title": "a", "genre": "x"}]
    spec = {"offset": None, "limit": 1, "cursor": None, "bounds": None, "score": "similarity", "boost": None, "mmr": None,
            "group": None, "sort": [], "withTotal": True, "aggregations": [], "output": ["title"], "exclude": [],
            "withVectors": False, "keyField": "id"}
    assert runtime.shape(None, candidates, spec, []) == {"hits": [{"id": 1, "score": 0.9, "title": "a"}], "total": 2}


def test_open_makes_one_call_with_the_url_the_grpc_port_and_no_key_by_default(calls: list[FakeClient]) -> None:
    seen: list[str] = []

    def resolver(name: str) -> str | None:
        seen.append(name)
        return None

    session = driver.open("vecdsl:weaviate:http://db.example:8081", {}, resolver)
    assert seen == ["VECDSL_WEAVIATE_API_KEY"] and len(calls) == 1
    assert calls[0].arguments == {"http_host": "db.example", "http_port": 8081, "http_secure": False,
                                  "grpc_host": "db.example", "grpc_port": DEFAULT_GRPC_PORT, "grpc_secure": False}
    assert session.owned and session.client is calls[0] and session.runtime_client is calls[0]
    assert runtime._ENDPOINTS[calls[0]] == ("http://db.example:8081", None)  # for the runtime's REST calls
    assert driver.is_valid(session) and driver.server_version(session) == "1.40.4"
    driver.close(session)
    assert calls[0].closed and not driver.is_valid(session)
    secure = driver.open("vecdsl:weaviate:https://cluster.example/", {"grpcPort": "443", "timeoutSeconds": 7},
                         lambda name: None)
    arguments = calls[1].arguments
    assert (arguments["http_port"], arguments["http_secure"], arguments["grpc_port"], arguments["grpc_secure"]) == (
        443, True, 443, True)
    timeout = arguments["additional_config"].timeout
    assert (timeout.query, timeout.insert) == (7.0, 7.0)
    assert runtime._ENDPOINTS[calls[1]] == ("https://cluster.example", None)
    driver.close(secure)


def test_an_api_key_comes_from_the_resolver_and_is_never_echoed(calls: list[FakeClient]) -> None:
    session = driver.open("vecdsl:weaviate:http://127.0.0.1:8080", {"apiKeyEnv": "MY_KEY"},
                          lambda name: SECRET if name == "MY_KEY" else None)
    credentials = calls[0].arguments["auth_credentials"]
    assert credentials.api_key == SECRET and runtime._ENDPOINTS[calls[0]][1] == SECRET
    driver.close(session)
    url = "vecdsl:weaviate:http://127.0.0.1:8080"
    for bad_url, options in ((url, {"unknown": 1}), (url, {"grpcPort": "x"}), (url, {"grpcPort": 0}),
                             ("vecdsl:weaviate:", {}), ("vecdsl:weaviate:http://key@127.0.0.1:8080", {})):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            driver.open(bad_url, options, lambda name: None)
        assert raised.value.code == "VN000"
    assert len(calls) == 1  # none of them reached weaviate-client
    for refused in (lambda: vdbc.connect(url, options={"apiKey": SECRET}),
                    lambda: vdbc.connect(f"vecdsl:weaviate:http://user:{SECRET}@127.0.0.1:8080")):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            refused()
        assert raised.value.code == "VN002" and SECRET not in str(raised.value)


def test_a_failed_connect_is_one_attempt_and_a_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import weaviate
    from weaviate.exceptions import WeaviateConnectionError

    attempts: list[dict[str, Any]] = []

    def refuse(**arguments: Any) -> Any:
        attempts.append(arguments)
        raise WeaviateConnectionError("Connection refused")

    monkeypatch.setattr(weaviate, "connect_to_custom", refuse)
    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        vdbc.connect("vecdsl:weaviate:http://127.0.0.1:8080", env=lambda name: None)
    assert len(attempts) == 1  # the runtime's connect would retry for 120 s
    assert raised.value.code == "VN000" and raised.value.transient
    assert type(raised.value.__cause__).__name__ == "WeaviateConnectionError"


def test_translate_weaviate_rest_grpc_and_transport_errors() -> None:
    import httpx
    from weaviate import exceptions

    def status(code: int, text: str = "") -> BaseException:
        response = httpx.Response(code, json={"error": [{"message": text}]},
                                  request=httpx.Request("GET", "http://127.0.0.1:8080/v1/schema/Items"))
        return exceptions.UnexpectedStatusCodeError("Collection may not exist", response)

    request = httpx.Request("GET", "http://127.0.0.1:8080/v1/meta")
    cases: dict[BaseException, tuple[str, bool, str | None]] = {
        status(404): ("VE003", False, "HTTP 404"),
        status(422, "class name Items already exists"): ("VE002", False, "HTTP 422"),
        status(422, "property not found"): ("VE003", False, "HTTP 422"),
        status(422, "invalid"): ("VE000", False, "HTTP 422"),
        status(503): ("VE001", True, "HTTP 503"),
        status(401): ("VN000", True, "HTTP 401"),
        status(500): ("VE000", False, "HTTP 500"),
        RuntimeError("PUT /schema/Items/properties/price/index/rangeFilters failed with 404: {}"): (
            "VE003", False, "HTTP 404"),
        exceptions.WeaviateQueryError("could not find class Items in schema", "GRPC"): ("VE003", False,
                                                                                        "WeaviateQueryError"),
        exceptions.WeaviateQueryError("StatusCode.UNAVAILABLE connection refused", "GRPC"): (
            "VN000", True, "WeaviateQueryError"),
        exceptions.WeaviateQueryError("Deadline Exceeded", "GRPC"): ("VT000", True, "WeaviateQueryError"),
        exceptions.WeaviateTimeoutError("read"): ("VT000", True, "WeaviateTimeoutError"),
        exceptions.WeaviateConnectionError("refused"): ("VN000", True, "WeaviateConnectionError"),
        exceptions.WeaviateStartUpError("not ready"): ("VN000", True, "WeaviateStartUpError"),
        exceptions.WeaviateClosedClientError(): ("VN001", True, "WeaviateClosedClientError"),
        exceptions.ObjectAlreadyExistsError("1"): ("VE002", False, "ObjectAlreadyExistsError"),
        httpx.ConnectTimeout("timed out", request=request): ("VT001", True, "ConnectTimeout"),
        httpx.ConnectError("[Errno 111] Connection refused", request=request): ("VN000", True, "ConnectError"),
        KeyError("environment variable X is not set"): ("VE003", False, "KeyError"),
        ValueError("other"): ("VE000", False, "ValueError"),
    }
    for error, (code, transient, vendor_code) in cases.items():
        failure = driver.translate(error)
        assert (failure.code, failure.transient, failure.vendor_code) == (code, transient, vendor_code), repr(error)
        assert failure.vendor_message == str(error)
    wrapped = RuntimeError("statement failed")
    wrapped.__cause__ = status(404)
    assert driver.translate(wrapped).code == "VE003"


def test_wrap_changes_nothing_and_records_the_endpoint() -> None:
    import weaviate
    from weaviate.classes.init import Auth
    from weaviate.connect.base import ConnectionParams

    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        driver.wrap(object(), {})
    assert raised.value.code == "VN004"
    params = ConnectionParams.from_url("http://127.0.0.1:8090", 50061)
    client = weaviate.WeaviateClient(connection_params=params, auth_client_secret=Auth.api_key(SECRET),
                                     skip_init_checks=True)  # never connected: no server is needed
    session = driver.wrap(client, {})
    assert not session.owned and session.client is client and session.runtime_client is client
    assert session.settings == [] and runtime._ENDPOINTS[client] == ("http://127.0.0.1:8090", SECRET)
    with pytest.raises(vdbc.VdbcConnectionError):
        driver.wrap(client, {"grpcPort": 1})
    driver.close(session)  # a wrapped client is not closed by the connection
    assert client._connection._client is None or not client._connection._client.is_closed


def plan(kind: vdbc.ResultKind, node: dict[str, Any]) -> Any:
    collection = types.SimpleNamespace(key_field="sku", vector_fields={"v": {}})
    return types.SimpleNamespace(kind=kind, ir=node, collections={"items": collection})


def test_hits_take_id_and_score_or_the_key_field() -> None:
    scored = {"$type": "HybridSearch", "collection": "items", "$norm": {"score": {}}, "withVectors": True}
    hits = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"id": 7, "score": 0.5, "title": "a", "v": [1.0]}])
    assert hits[0].key == 7 and hits[0].score == 0.5 and hits[0].fields == {"title": "a"}
    assert hits[0].vectors == {"v": [1.0]}
    unscored = {"$type": "Get", "collection": "items"}
    rows = _adapt(plan(vdbc.ResultKind.ROWS, unscored), [{"sku": 1, "id": "x"}])
    assert rows[0].key == 1 and rows[0].score is None and rows[0].fields == {"id": "x"}
    batch = {"$type": "BatchQuery", "queries": [scored, {"$type": "Count"}]}
    adapted = _adapt(types.SimpleNamespace(kind=vdbc.ResultKind.BATCH, ir=batch,
                                           collections=plan(vdbc.ResultKind.ROWS, scored).collections),
                     [[{"id": 2, "score": 1.0}], 3])
    assert adapted[0][0].key == 2 and adapted[1] == 3


@pytest.mark.skipif(not (JAR and SERVER), reason="needs a Weaviate server (VECDSL_TEST_WEAVIATE_URL) and the "
                                                 "toolchain (VECDSL_CLI_JAR)")
def test_a_failing_statement_through_the_core_keeps_the_vendor_error() -> None:
    sys.path.insert(0, str(ROOT / "vdbc-tck"))
    from tcklib.execute import PROGRAMS

    with vdbc.connect(f"vecdsl:weaviate:{SERVER}", options={"grpcPort": GRPC}) as connection:
        prepared = connection.prepare(PROGRAMS["tck_order"])
        with pytest.raises(vdbc.ExecutionError) as raised:
            prepared.execute()
        error = raised.value
        assert error.failed_label == "countMissing" and [r.label for r in error.completed] == ["dropItems"]
        cause = error.__cause__
        assert isinstance(cause, vdbc.Error) and cause.__cause__ is not None
        vendor = cause.diagnostics[0].vendor
        assert vendor is not None and vendor.message == str(cause.__cause__)
        assert prepared.execute("createItems").kind is vdbc.ResultKind.DONE
        assert prepared.execute("countMissing").value() == 0
        assert str(connection.capabilities().versions().server).startswith("1.40")
        prepared.execute("dropItems")


@pytest.mark.skipif(not (JAR and SERVER), reason="needs a Weaviate server (VECDSL_TEST_WEAVIATE_URL) and the toolchain")
def test_the_demo_program_through_the_core_on_a_server() -> None:
    text = (ROOT / "spec/conformance/weaviate_demo/program.vecDSL").read_text(encoding="utf-8")
    with vdbc.connect(f"vecdsl:weaviate:{SERVER}", options={"grpcPort": GRPC}) as connection:
        prepared = connection.prepare(text)
        try:
            executed = prepared.execute()
            assert [h.key for h in executed["similar"].rows()] == [1, 2, 4]
        finally:
            prepared.execute("dropOld")  # the server is shared with the TCK: leave nothing behind


@pytest.mark.skipif(not SERVER, reason="needs a Weaviate server (VECDSL_TEST_WEAVIATE_URL)")
def test_a_rest_operation_works_on_an_opened_and_on_a_wrapped_client() -> None:
    import weaviate

    session = driver.open(f"vecdsl:weaviate:{SERVER}", {"grpcPort": GRPC}, lambda name: None)
    try:
        assert isinstance(runtime._rest(session.client, "GET", "/meta"), dict)
    finally:
        driver.close(session)
    host = SERVER.split("//", 1)[1].split(":")[0]
    port = int(SERVER.rsplit(":", 1)[1].rstrip("/"))
    client = weaviate.connect_to_custom(http_host=host, http_port=port, http_secure=False, grpc_host=host,
                                        grpc_port=GRPC, grpc_secure=False)
    try:
        wrapped = driver.wrap(client, {})
        assert isinstance(runtime._rest(wrapped.client, "GET", "/meta"), dict)
        driver.close(wrapped)
        assert client.is_connected() and driver.is_valid(wrapped)
    finally:
        client.close()
    assert not driver.is_valid(wrapped)  # quietly: is_ready() would print on standard output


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


WV1_PROGRAM = r"""script wv1TextEquality

dropTexts: drop texts if-exists

createTexts: create collection texts {
    primary id
    field id type int
    field tag type varchar
    vector-field embedding type float_vector dim 2 metric cosine
} if-not-exists

seed: insert into texts values [
    { id: 1, tag: "a", embedding: [1.0, 0.0] },
    { id: 2, tag: "the", embedding: [0.0, 1.0] },
    { id: 3, tag: "new york", embedding: [1.0, 1.0] },
    { id: 4, tag: "york new", embedding: [1.0, 0.5] },
    { id: 5, tag: "a new york city", embedding: [0.5, 1.0] },
    { id: 6, tag: "New York", embedding: [0.2, 1.0] }
] wait

stopword: scroll in texts limit 10 output [tag] where tag eq "a"

article: count in texts where tag eq "the"

words: scroll in texts limit 10 output [tag] where tag eq "new york"

listed: scroll in texts limit 10 output [tag] where tag in ["york new", "the"]

others: scroll in texts limit 10 output [tag] where tag neq "new york"

cased: scroll in texts limit 10 output [tag] where tag eq "New York"

starts: scroll in texts limit 10 output [tag] where tag like "new%"

edged: insert into texts values [ { id: 7, tag: " a", embedding: [1.0, 0.0] } ]
"""
"""A varchar without full-text compares whole values on Weaviate. The same program and keys in the
three hosts' driver tests; the keys are those of any SQL target (Definition 7.20)."""

WV1_KEYS = {"stopword": [1], "words": [3], "listed": [2, 4], "others": [1, 2, 4, 5, 6], "cased": [6], "starts": [3]}


@pytest.mark.skipif(not (JAR and SERVER), reason="needs a Weaviate server (VECDSL_TEST_WEAVIATE_URL) and the toolchain")
def test_wv1_eq_on_a_varchar_compares_whole_values_on_a_server() -> None:
    """A stopword value ("a", "the") is found, not refused by the engine; a multi-word value does not match records that
    share its words in another order or with other words; a value differing only in case is another value."""
    with vdbc.connect(f"vecdsl:weaviate:{SERVER}", options={"grpcPort": GRPC}) as connection:
        prepared = connection.prepare(WV1_PROGRAM)
        try:
            for label in ("dropTexts", "createTexts", "seed"):
                prepared.execute(label)
            for label, keys in WV1_KEYS.items():
                assert sorted(row.key for row in prepared.execute(label).rows().fetch_all()) == keys, label
            assert prepared.execute("article").value() == 1
            with pytest.raises(vdbc.Error, match="tag starts or ends with whitespace"):
                prepared.execute("edged")
        finally:
            prepared.execute("dropTexts")  # the server is shared with the TCK: leave nothing behind


def test_wv1_values_with_whitespace_at_an_end_are_refused_before_the_request() -> None:
    """Weaviate removes the whitespace at both ends of a field-tokenized value (tokenizeField), so the runtime refuses
    such a value in a write and in a comparison (MAPPING.md note 30); a value with inner whitespace passes."""
    layout = {"name": "Texts", "exact_text": ["tag", "tags"]}
    for record in ({"tag": " a"}, {"tag": "a\n"}, {"tag": "a\u00a0"}, {"tags": ["x", "\u3000y"]}):
        with pytest.raises(ValueError, match="starts or ends with whitespace"):
            runtime._check(layout, record)
    runtime._check(layout, {"tag": "new york", "tags": ["a b"], "other": " free "})
    for value in (" a", ["x", "y "]):
        with pytest.raises(ValueError, match="the value compared with tag starts or ends with whitespace"):
            runtime._filter({"path": "tag", "op": "eq", "value": value, "exact": True})
    assert runtime._filter({"path": "tag", "op": "eq", "value": " a"}) is not None  # a full-text field: no check
    assert runtime._filter({"path": "tag", "op": "eq", "value": "new york", "exact": True}) is not None


def test_integers_that_a_64_bit_float_does_not_hold_are_refused_before_the_write() -> None:
    """Weaviate reads the integers of a write as binary64 and would store 9007199254740992 for 9007199254740993."""
    layout = {"name": "Counters", "integers": ["n", "parts.size"]}
    exact = 2**53 - 1
    runtime._check(layout, {"n": exact, "parts": [{"size": -exact}], "price": 1e300, "other": 2**60})
    for record in ({"n": exact + 2}, {"n": [1, -exact - 2]}, {"parts": [{"size": 1}, {"size": 2**63 - 1}]}):
        with pytest.raises(ValueError, match="Store such integers as text in a varchar field"):
            runtime._check(layout, record)


class _Objects:
    """The collection calls of a filtered write: a request returns or deletes at most window objects, as Weaviate does."""

    def __init__(self, total: int, window: int) -> None:
        self.left, self.window, self.requests = [f"00000000-0000-0000-0000-{i:012d}" for i in range(total)], window, 0
        self.query = self.data = self

    def fetch_objects(self, filters: Any, limit: int, **options: Any) -> Any:
        assert "offset" not in options
        excluded = set() if self.requests == 0 else set(filters.filters[1].value)
        self.requests += 1
        chosen = [key for key in self.left if key not in excluded][:min(limit, self.window)]
        return types.SimpleNamespace(objects=[types.SimpleNamespace(uuid=key, properties={"id_key": key}) for key in chosen])

    def delete_many(self, where: Any) -> Any:
        gone, self.left = self.left[:self.window], self.left[self.window:]
        return types.SimpleNamespace(matches=len(gone) + min(1, len(self.left)), successful=len(gone), failed=0)


def test_a_filtered_write_reaches_every_match_beyond_one_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime, "_WINDOW", 100)
    layout = {"name": "Crowd", "key": "id", "key_property": "id_key"}
    where = runtime._filter({"path": "f", "op": "gte", "value": 0})
    many = _Objects(250, 100)
    assert list(runtime._matching(many, layout, where)) == many.left and many.requests == 3
    monkeypatch.setattr(runtime, "_handle", lambda client, collection, *rest: many)
    assert runtime.delete_rows(None, layout, filter={"path": "f", "op": "gte", "value": 0}) == {"delete_count": 250}


def test_a_scroll_may_sort_by_a_field_named_score() -> None:
    """The records of a scroll have no score, so the names of a hit's own values are free for fields."""
    records = [{"id": 1, "score": 5, "explanation": "x"}, {"id": 2, "score": 1, "explanation": "y"}]
    spec = {"offset": None, "limit": None, "cursor": None, "bounds": None, "score": None, "boost": None, "mmr": None,
            "group": None, "sort": [{"field": ["score"], "direction": "asc"}], "withTotal": False, "aggregations": [],
            "output": ["score", "explanation"], "exclude": [], "withVectors": False, "keyField": "id"}
    assert runtime.shape(None, records, spec, []) == [records[1], records[0]]


def test_a_delete_with_a_limit_goes_on_beyond_one_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """One request selects and deletes at most 10,000 objects (MAPPING.md note 32)."""
    requests: list[int] = []

    class Objects:
        left = [f"00000000-0000-0000-0000-{i:012d}" for i in range(250)]

        def fetch_objects(self, filters: Any, limit: int, **options: Any) -> Any:
            assert limit <= 100
            requests.append(limit)
            return types.SimpleNamespace(objects=[types.SimpleNamespace(uuid=key) for key in self.left[:limit]])

        def delete_many(self, where: Any) -> Any:
            gone = min(requests[-1], len(self.left))
            self.left = self.left[gone:]
            return types.SimpleNamespace(matches=gone, successful=gone, failed=0)

    monkeypatch.setattr(runtime, "_WINDOW", 100)
    layout = {"name": "Crowd", "key": "id", "key_property": "id_key"}
    for limit, expected, sent in ((230, 230, [100, 100, 30]), (900, 250, [100, 100, 100])):
        many = Objects()
        many.query = many.data = many  # type: ignore[attr-defined]
        requests.clear()
        monkeypatch.setattr(runtime, "_handle", lambda client, collection, *rest, handle=many: handle)
        assert runtime.delete_limited(None, layout, limit=limit) == {"delete_count": expected}
        assert requests == sent and len(many.left) == 250 - expected


def test_a_restore_replaces_a_collection_only_by_a_finished_backup() -> None:
    """Weaviate restores no class that exists; the collection stays when the backup is missing (MAPPING.md note 31)."""
    def client(existing: set[str], *listed: tuple[str, str, list[str]]) -> Any:
        backups = [types.SimpleNamespace(backup_id=name, status=types.SimpleNamespace(value=status), collections=names)
                   for name, status, names in listed]
        return types.SimpleNamespace(
            backup=types.SimpleNamespace(list_backups=lambda backend: backups),
            collections=types.SimpleNamespace(exists=lambda name: name in existing, delete=existing.remove))

    existing = {"Items"}
    runtime._make_room(client(existing, ("nightly", "SUCCESS", ["Items"])), "nightly", "filesystem", ["Items"], False)
    assert existing == set()
    runtime._make_room(client(existing), "nightly", "filesystem", ["Items"], False)  # nothing to replace
    for listed, located in (((), False), ((("nightly", "FAILED", ["Items"]),), False),
                            ((("nightly", "SUCCESS", ["Others"]),), False), ((("nightly", "SUCCESS", ["Items"]),), True)):
        existing = {"Items"}
        with pytest.raises(RuntimeError, match="collection Items exists and was left as it is"):
            runtime._make_room(client(existing, *listed), "nightly", "filesystem", ["Items"], located)
        assert existing == {"Items"}


def test_an_auto_id_insert_returns_its_keys_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """The keys come back in the order of the records, and a record that brings one stops the insert before the first request."""
    written: list[Any] = []
    monkeypatch.setattr(runtime, "_handle", lambda *_arguments: None)
    monkeypatch.setattr(runtime, "_existing", lambda *_arguments: set())
    monkeypatch.setattr(runtime, "_insert", lambda _handle, objects, _size: written.extend(objects) or len(objects))
    collection = {"name": "Notes", "key": "id", "key_property": "id_key"}
    client: Any = None
    result = runtime.insert_rows(client, collection, [{"title": f"t{number}"} for number in range(3)], auto_id=True)
    keys = result["generated_keys"]
    assert result["insert_count"] == 3 and len(set(keys)) == 3
    assert [(item.uuid, item.properties["id_key"], item.properties["title"]) for item in written] == [
        (runtime.object_id(key), key, f"t{number}") for number, key in enumerate(keys)]
    with pytest.raises(ValueError, match="a record with the key id for an auto-id collection"):
        runtime.insert_rows(client, collection, [{"id": "own"}], auto_id=True)
    assert len(written) == 3


def test_a_program_asks_each_client_once_for_the_server_version() -> None:
    """The generated class checks the server when it is created, and the core creates one per statement."""
    class Client:
        def __init__(self, version: str) -> None:
            self.version, self.asked = version, 0

        def get_meta(self) -> Any:
            self.asked += 1
            return {"version": self.version}

    client: Any = Client("1.40.4")
    assert [runtime.check_server(client) for _ in range(3)] == ["1.40.4"] * 3 and client.asked == 1
    for number in range(50):  # a new client may get the address of a closed one
        other: Any = Client(f"1.40.{number}")
        assert runtime.check_server(other) == other.version
        del other
