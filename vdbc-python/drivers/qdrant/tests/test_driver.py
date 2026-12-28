"""Tests of vecdsl-driver-qdrant: the SPI parts without the toolchain (qdrant-client's local mode is the engine, so no
server is needed), then one program through the core (with VECDSL_CLI_JAR set), and the same against a server when
VECDSL_TEST_QDRANT_URL names one (for example http://localhost:6333 with VECDSL_QDRANT_API_KEY set)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import UnexpectedResponse
from qdrant_client.models import Distance, VectorParams

import vecdsl_qdrant_runtime as runtime
from vecdsl import vdbc
from vecdsl_driver_qdrant import SUPPORTED, _adapt, _is_local, driver

ROOT = Path(__file__).resolve().parents[4]
GENERATOR = ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/qdrant"
JAR = os.environ.get("VECDSL_CLI_JAR")
SERVER = os.environ.get("VECDSL_TEST_QDRANT_URL")


def test_descriptor_and_features() -> None:
    descriptor = driver.descriptor()
    assert descriptor.vendor == "qdrant" and descriptor.vdbc_version == "0.1"
    assert descriptor.sdk.package == "qdrant-client" and descriptor.sdk.supported == SUPPORTED == runtime.requirement()
    assert descriptor.conformance is vdbc.Conformance.EXECUTE
    features = driver.features()
    assert features.transactions == "none" and features.streaming is False and features.native_score is False
    assert features.cancel is False and features.timeout == "core" and features.async_style == "executor"
    assert features.session_settings == ()
    for url in ("vecdsl:qdrant::memory:", "vecdsl:qdrant:http://localhost:6333", "vecdsl:qdrant:https://q.example:443",
                "vecdsl:qdrant:local:/tmp/q"):
        assert driver.accepts(url), url
    for url in ("vecdsl:qdrant:", "vecdsl:qdrant:local:", "vecdsl:qdrant:localhost:6333", "vecdsl:duckdb::memory:"):
        assert not driver.accepts(url), url


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_runtime_is_the_generators_with_the_pinned_range() -> None:
    template = (GENERATOR / "python" / "vecdsl_qdrant_runtime.py").read_text(encoding="utf-8")
    properties = dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", (GENERATOR / "qdrant.properties").read_text(
        encoding="utf-8"), re.M))
    expected = re.sub(r"\{\{([\w.]+)\}\}", lambda m: properties[m.group(1)], template)
    assert Path(runtime.__file__).read_text(encoding="utf-8") == expected


def test_open_close_and_options(tmp_path: Path) -> None:
    session = driver.open("vecdsl:qdrant::memory:", {}, os.environ.get)
    assert session.owned and isinstance(session.client, QdrantClient) and session.runtime_client is session.client
    assert _is_local(session.client) and driver.is_valid(session) and driver.server_version(session) is None
    driver.close(session)
    assert not driver.is_valid(session)
    folder = tmp_path / "local"
    session = driver.open(f"vecdsl:qdrant:local:{folder}", {}, os.environ.get)
    session.client.create_collection("c", vectors_config={})
    driver.close(session)
    assert folder.is_dir()
    for url, options in (("vecdsl:qdrant:", {}), ("vecdsl:qdrant::memory:", {"unknown": 1}),
                         ("vecdsl:qdrant::memory:", {"apiKeyEnv": "X"})):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            driver.open(url, options, os.environ.get)
        assert raised.value.code == "VN000"


def test_api_key_comes_from_the_resolver_and_is_never_echoed() -> None:
    secret = "s3cr3t-key-value"
    seen: list[str] = []

    def resolver(name: str) -> str | None:
        seen.append(name)
        return secret if name == "MY_KEY" else None

    session = driver.open("vecdsl:qdrant:http://127.0.0.1:9", {"apiKeyEnv": "MY_KEY", "timeoutSeconds": 10}, resolver)
    assert seen == ["MY_KEY"] and session.client.init_options["api_key"] == secret
    with pytest.raises(Exception) as raised:
        session.client.get_collections()
    failure = driver.translate(raised.value)
    assert failure.code == "VN000" and failure.transient and secret not in failure.vendor_message
    assert not driver.is_valid(session)
    driver.close(session)
    unset = driver.open("vecdsl:qdrant:http://127.0.0.1:9", {"apiKeyEnv": "NOT_SET"}, lambda name: None)
    assert unset.client.init_options["api_key"] is None  # an unset variable means no key, as in the programs
    driver.close(unset)
    with pytest.raises(vdbc.VdbcConnectionError) as refused:
        vdbc.connect("vecdsl:qdrant:http://127.0.0.1:9", options={"apiKey": secret})
    assert refused.value.code == "VN002" and secret not in str(refused.value)


def test_wrap_changes_nothing_and_leaves_the_client_open() -> None:
    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        driver.wrap(object(), {})
    assert raised.value.code == "VN004"
    client = QdrantClient(location=":memory:")
    session = driver.wrap(client, {})
    assert not session.owned and session.client is client and session.runtime_client is client
    assert session.settings == []
    driver.close(session)
    assert client.get_collections().collections == []
    with pytest.raises(vdbc.VdbcConnectionError):
        driver.wrap(client, {"timeoutSeconds": 3})
    client.close()


def test_translate_keeps_the_vendor_message_and_status() -> None:
    client = QdrantClient(location=":memory:")
    try:
        client.get_collection("nowhere")
    except Exception as error:  # noqa: BLE001 - local mode raises ValueError
        failure = driver.translate(error)
        assert failure.code == "VE003" and failure.vendor_message == str(error) and failure.vendor_code == "ValueError"
    client.close()
    response = UnexpectedResponse(404, "Not Found", b'{"status":{"error":"Not found: Collection `x` doesn\'t exist!"}}',
                                  types.SimpleNamespace())  # type: ignore[arg-type]
    failure = driver.translate(response)
    assert failure.code == "VE003" and failure.vendor_code == "HTTP 404" and failure.vendor_message == str(response)
    assert driver.translate(UnexpectedResponse(409, "Conflict", b"{}", types.SimpleNamespace())).code == "VE002"  # type: ignore[arg-type]
    busy = driver.translate(UnexpectedResponse(503, "Unavailable", b"{}", types.SimpleNamespace()))  # type: ignore[arg-type]
    assert busy.code == "VE001" and busy.transient
    assert driver.translate(RuntimeError("QdrantLocal instance is closed.")).code == "VN001"
    assert driver.translate(ValueError("other")).code == "VE000"


def test_a_connect_timeout_is_vt001_and_a_request_timeout_vt000() -> None:
    """SPEC 8.2: no connection within the client's timeout is VT001 (connect timeout); a request that timed out on a
    connection is VT000. Built from the exceptions qdrant-client raises, so independent of how fast the OS refuses."""
    import httpx
    from qdrant_client.http.exceptions import ResponseHandlingException

    connect = driver.translate(ResponseHandlingException(httpx.ConnectTimeout("timed out")))
    assert (connect.code, connect.transient) == ("VT001", True)
    assert connect.vendor_code == "ResponseHandlingException (ConnectTimeout)" and "timed out" in connect.vendor_message
    for request in (httpx.ReadTimeout("timed out"), httpx.WriteTimeout("timed out"), httpx.PoolTimeout("timed out")):
        failure = driver.translate(ResponseHandlingException(request))
        assert (failure.code, failure.transient) == ("VT000", True), type(request).__name__
    refused = driver.translate(ResponseHandlingException(httpx.ConnectError("[Errno 111] Connection refused")))
    assert (refused.code, refused.transient) == ("VN000", True)
    try:
        try:
            raise httpx.ConnectTimeout("timed out")
        except httpx.ConnectTimeout as cause:
            raise RuntimeError("wrapped") from cause
    except RuntimeError as wrapped:
        assert driver.translate(wrapped).code == "VT001"  # found through the cause as well


@pytest.mark.parametrize("raised, code", [("ConnectTimeout", "VT001"), ("ReadTimeout", "VT000"),
                                          ("ConnectError", "VN000")])
def test_timeouts_of_a_session_through_a_fake_transport(monkeypatch: pytest.MonkeyPatch, raised: str,
                                                        code: str) -> None:
    """A session to a server URL whose HTTP transport is a fake that raises: the failure the runtime client sees is
    translated as SPEC 8.2 says, with no network involved."""
    import httpx

    def send(self: httpx.Client, request: httpx.Request, **kwargs: Any) -> httpx.Response:
        raise getattr(httpx, raised)("timed out" if "Timeout" in raised else "Connection refused", request=request)

    monkeypatch.setattr(httpx.Client, "send", send)
    session = driver.open("vecdsl:qdrant:http://qdrant.invalid:6333", {"timeoutSeconds": 1}, lambda name: None)
    try:
        with pytest.raises(Exception) as failed:
            session.client.get_collections()
        assert driver.translate(failed.value).code == code
        assert not driver.is_valid(session)
    finally:
        driver.close(session)


def plan(kind: vdbc.ResultKind, node: dict[str, Any]) -> Any:
    collection = types.SimpleNamespace(key_field="sku", vector_fields={"v": {}})
    return types.SimpleNamespace(kind=kind, ir=node, collections={"items": collection})


def test_hits_take_the_key_from_id_or_the_key_field() -> None:
    scored = {"$type": "VectorSearch", "collection": "items", "$norm": {"score": {}}, "withVectors": True}
    hits = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"id": 7, "score": 0.5, "title": "a", "v": [1.0]}])
    assert hits[0].key == 7 and hits[0].score == 0.5 and hits[0].fields == {"title": "a"}
    assert hits[0].vectors == {"v": [1.0]}
    unscored = {"$type": "Scroll", "collection": "items"}
    rows = _adapt(plan(vdbc.ResultKind.ROWS, unscored), [{"sku": 1, "id": "x", "score": 3}])
    assert rows[0].key == 1 and rows[0].score is None and rows[0].fields == {"id": "x", "score": 3}
    groups = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"group": "g", "hits": [{"id": 2, "score": 1}]}])
    assert groups[0]["group"] == "g" and groups[0]["hits"][0].key == 2
    batch = {"$type": "BatchQuery", "queries": [scored, {"$type": "Count", "collection": "items"}]}
    items = _adapt(plan(vdbc.ResultKind.BATCH, batch), [[{"id": 3, "score": 1}], 5])
    assert items[0][0].key == 3 and items[1] == 5
    assert _adapt(plan(vdbc.ResultKind.COUNT, {"$type": "Insert"}), {"insert_count": 1}) == {"insert_count": 1}


def test_sdk_outside_the_range_is_vn003() -> None:
    script = ("import importlib.metadata as m\nreal = m.version\n"
              "m.version = lambda p: '1.19.0' if p == 'qdrant-client' else real(p)\n"
              "from vecdsl import vdbc\n"
              "try:\n    vdbc.connect('vecdsl:qdrant::memory:')\nexcept vdbc.Error as e:\n    print(e.code, e)\n")
    completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
    assert completed.stdout.startswith("VN003 qdrant-client 1.19.0 is not supported"), completed.stderr


def _demo(url: str) -> None:
    text = (ROOT / "spec/conformance/qdrant_demo/program.vecDSL").read_text(encoding="utf-8")
    with vdbc.connect(url) as connection:
        result = connection.prepare(text).execute()
        similar = result["similar"].rows().fetch_all()
        assert [h.key for h in similar] == [1, 2, 4] and similar[1].score == pytest.approx(0.977841)
        assert [h.key for h in result["byId"].rows().fetch_all()] == [1, 2]
        assert result["seed"].counts() == {"insert_count": 4, "skipped": 0} and result["remaining"].value() == 3
        assert result["connectLocal"].skipped_reason() == "connection statements are not executed under VDBC"
        assert connection.capabilities().versions().driver == "0.1.0"
        result_drop = connection.prepare(text).execute("dropOld")
        assert result_drop.kind is vdbc.ResultKind.DONE


@pytest.mark.skipif(not JAR or not (ROOT / "spec/conformance").is_dir(), reason="set VECDSL_CLI_JAR")
def test_demo_through_the_core_in_local_mode() -> None:
    _demo("vecdsl:qdrant::memory:")


@pytest.mark.skipif(not JAR or not SERVER, reason="set VECDSL_CLI_JAR and VECDSL_TEST_QDRANT_URL")
def test_demo_through_the_core_on_a_server() -> None:
    _demo(f"vecdsl:qdrant:{SERVER}")


def _boost_spec(key: str) -> dict[str, Any]:
    """A spec of the shared result-shape module with one field_value boost (price times 0.01, combine and apply sum)."""
    function = {"name": None, "kind": "field_value", "field": ["price"], "weight": 0.01, "shape": None, "origin": None,
                "scale": None, "offset": None, "rate": None, "when": None}
    return {"offset": None, "limit": 2, "cursor": None, "bounds": None, "score": "similarity",
            "boost": {"functions": [function], "combine": "sum", "apply": "sum"}, "mmr": None, "group": None, "sort": [],
            "withTotal": False, "aggregations": [], "output": ["title"], "exclude": [], "withVectors": False, "keyField": key}

def test_groups_and_boosts_in_local_mode() -> None:
    """Point groups of a recommendation (query_points_groups) and of the runtime fusion (grouped as Qdrant groups), and a
    boost through the shared result-shape module, on qdrant-client's local mode."""
    from qdrant_client import models
    client = QdrantClient(location=":memory:")
    layout = {"name": "shelf", "key": "id", "key_type": "int"}
    client.create_collection("shelf", vectors_config={"v": models.VectorParams(size=2, distance=models.Distance.COSINE)})
    rows = [(1, "databases", 10.0, [1.0, 0.0]), (2, "databases", 100.0, [0.9, 0.1]), (3, "kitchen", 5.0, [0.0, 1.0])]
    client.upsert("shelf", [models.PointStruct(id=runtime.point_id(key), vector={"v": vector},
                                               payload={"id": key, "genre": genre, "price": price, "title": f"t{key}"})
                            for key, genre, price, vector in rows], wait=True)
    grouped = runtime.recommend(client, layout, "v", [1], 2, "cosine", ["title"], group_by="genre", group_size=1)
    assert [group["group"] for group in grouped] == ["databases", "kitchen"] and grouped[0]["hits"][0]["id"] == 2
    legs = [{"kind": "vector", "field": "v", "vector": [1.0, 0.0], "metric": "cosine", "weight": 1.0, "limit": 3}]
    fused = runtime.hybrid_search(client, layout, legs, 2, "weighted", ["title"], group_by="genre", group_size=2)
    assert [(group["group"], [hit["id"] for hit in group["hits"]]) for group in fused] == [("databases", [1, 2]), ("kitchen", [3])]
    hits = runtime.vector_search(client, layout, "v", [1.0, 0.0], 3, "cosine", ["title", "price"])
    shaped = runtime.shape(client, hits, _boost_spec("id"), [])
    assert [hit["id"] for hit in shaped] == [2, 1]

def _jwt(secret: str, claims: dict[str, Any]) -> str:
    """An HS256 JSON Web Token as Qdrant's jwt_rbac reads it (signed with the API key), built without a JWT library."""
    import base64
    import hashlib
    import hmac
    import json

    def part(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

    head = part(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = part(json.dumps(claims, separators=(",", ":")).encode())
    signature = hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{part(signature)}"


def test_a_jwt_is_the_connections_api_key() -> None:
    """role bindings are refused on Qdrant; access is scoped by a JWT signed outside the program and passed as the
    connection's api-key. qdrant-client sends it unchanged in the api-key header, which Qdrant 1.20 reads as a JWT when
    jwt_rbac is on (src/common/auth/mod.rs, extract_key and validate_request at v1.20.0)."""
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    token = _jwt("vecdsl-local-key", {"access": [{"collection": "books", "access": "r"}]})
    seen: list[str | None] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
            seen.append(self.headers.get("api-key"))
            body = {"result": {"collections": []}, "status": "ok", "time": 0.0} if self.path.startswith("/collections") \
                else {"title": "qdrant", "version": "1.20.0"}
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        client = runtime.connect(url, api_key=token)
        assert client.get_collections().collections == []
        session = driver.open(f"vecdsl:qdrant:{url}", {"apiKeyEnv": "MY_JWT"}, lambda name: token if name == "MY_JWT" else None)
        session.client.get_collections()
        driver.close(session)
    finally:
        server.shutdown()
        server.server_close()
    assert seen and all(value == token for value in seen), "every request carries the JWT as the api-key header"
    assert token.count(".") == 2


class _ShardFake:
    """The qdrant-client calls of the shard snapshot path (MAPPING.md note 21): a collection with local shards and,
    optionally, shards held only by other peers. Not an engine: snapshot files are names in lists."""

    def __init__(self, local: tuple[int, ...] = (0, 1), remote: tuple[int, ...] = ()) -> None:
        self.metadata: dict[str, Any] = {}
        self.local, self.remote = local, remote
        self.files: dict[int, list[str]] = {shard: [] for shard in local}
        self.calls: list[tuple[str, Any]] = []

    def get_collection(self, name: str) -> Any:
        metadata = dict(self.metadata)
        return types.SimpleNamespace(config=types.SimpleNamespace(metadata=metadata),
                                     model_dump=lambda **_: {"status": "green", "update_queue": {"length": 0}})

    def get_collections(self) -> Any:
        return types.SimpleNamespace(collections=[types.SimpleNamespace(name="items")])

    def update_collection(self, name: str, metadata: dict[str, Any]) -> None:
        self.metadata.update(metadata)

    def collection_cluster_info(self, name: str) -> Any:
        return types.SimpleNamespace(local_shards=[types.SimpleNamespace(shard_id=s) for s in self.local],
                                     remote_shards=[types.SimpleNamespace(shard_id=s) for s in self.remote])

    def create_shard_snapshot(self, name: str, shard: int, wait: bool = True) -> Any:
        file = f"{name}-shard-{shard}-{len(self.files[shard])}.snapshot"
        self.files[shard].append(file)
        self.calls.append(("create", shard))
        return types.SimpleNamespace(name=file)

    def list_shard_snapshots(self, name: str, shard: int) -> list[Any]:
        return [types.SimpleNamespace(name=file) for file in self.files.get(shard, [])]

    def delete_shard_snapshot(self, name: str, shard: int, snapshot_name: str, wait: bool = True) -> None:
        self.files[shard].remove(snapshot_name)
        self.calls.append(("delete", shard))

    def list_snapshots(self, name: str) -> list[Any]:
        return []


def test_shard_snapshots() -> None:
    """scope shard: one shard snapshot per shard, kept under the vecDSL name in the collection metadata, listed, dropped
    shard by shard; a restore of it and a shard without a replica on this peer are refused before any call."""
    fake = _ShardFake()
    made = runtime.create_snapshot(fake, "items", "byShard", "shard")  # type: ignore[arg-type]
    assert made == {"snapshot": "byShard", "shards": {"0": "items-shard-0-0.snapshot", "1": "items-shard-1-0.snapshot"}}
    assert fake.metadata["vecdsl_snapshots"] == {"byShard": {"shards": made["shards"]}}
    assert runtime.list_objects(fake, "snapshots", "items") == ["byShard"]  # type: ignore[arg-type]
    with pytest.raises(runtime.UnsupportedFeature, match="restoring a shard snapshot; a Qdrant restore recovers a collection snapshot"):
        runtime.restore_snapshot(fake, "items", "byShard", source="items")  # type: ignore[arg-type]
    runtime.drop_snapshot(fake, "byShard")  # type: ignore[arg-type]
    assert fake.files == {0: [], 1: []} and fake.metadata["vecdsl_snapshots"] == {}
    remote = _ShardFake(local=(0,), remote=(0, 1))
    with pytest.raises(runtime.UnsupportedFeature, match=r"shard snapshots of shards \[1\] of items, which have no replica on this peer"):
        runtime.create_snapshot(remote, "items", "byShard", "shard")  # type: ignore[arg-type]
    assert remote.calls == []


def test_field_limits_max_size() -> None:
    """max_size (UTF-8 bytes of a text value) is checked before a write, as max_items and max_length are."""
    collection = {"name": "notes", "key": "id", "limits": {"body": {"max_size": 4}, "tags": {"max_items": 2}}}
    runtime._check(collection, {"body": "abcd", "tags": ["a", "b"]})
    with pytest.raises(ValueError, match="body is larger than 4 bytes"):
        runtime._check(collection, {"body": "abcé"})  # five bytes in UTF-8, four characters
    with pytest.raises(ValueError, match="tags has 3 items; at most 2 are allowed"):
        runtime._check(collection, {"tags": ["a", "b", "c"]})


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
        runtime._check({"limits": limits}, {"body": value})
    else:
        with pytest.raises(ValueError, match=message):
            runtime._check({"limits": limits}, {"body": value})


def test_an_update_deletes_the_fields_and_the_vectors_it_sets_to_null() -> None:
    """Qdrant stores no nulls: a merge that sets a payload field to null deletes the field, one that sets a named vector to
    null deletes the vector, and the primary key cannot be null."""
    client = QdrantClient(":memory:")
    layout = {"name": "marks", "key": "id", "vectors": ["v", "w"]}
    client.create_collection("marks", vectors_config={name: VectorParams(size=2, distance=Distance.COSINE) for name in ("v", "w")})
    rows = [{"id": i, "a": "x", "b": i, "v": [1.0, 0.0], "w": [0.0, 1.0]} for i in (1, 2)]
    runtime.insert_rows(client, layout, rows)
    runtime.update_rows(client, layout, ids=[1], values={"a": None, "b": 7, "w": None})
    runtime.update_rows(client, layout, rows=[{"id": 2, "b": None}])
    points = {point.payload["id"]: point for point in client.scroll("marks", with_vectors=True)[0]}
    assert points[1].payload == {"id": 1, "b": 7} and set(points[1].vector) == {"v"}
    assert points[2].payload == {"id": 2, "a": "x"} and set(points[2].vector) == {"v", "w"}
    with pytest.raises(ValueError, match="cannot change the primary key id"):
        runtime.update_rows(client, layout, ids=[1], values={"id": None})


def test_the_threshold_of_a_lower_bound_keeps_the_bound() -> None:
    """Qdrant drops a point whose binary32 score equals the threshold, so the threshold is the nearest value outside the bound."""
    import struct

    def binary32(value: float | None) -> float:
        assert value is not None
        return float(struct.unpack("f", struct.pack("f", value))[0])

    for bound in (0.0, 0.2, 0.5, 1.0, -0.75, 1250.0):
        assert bound - 1e-6 * max(1.0, abs(bound)) < binary32(runtime._threshold("cosine", bound)) < binary32(bound)
        assert binary32(runtime._threshold("euclidean", bound)) > binary32(-bound)
    assert runtime._threshold("cosine", None) is None


def test_the_result_shape_clauses_keep_whole_numbers_beyond_2_to_the_53() -> None:
    """Two neighbours that one 64-bit floating point number stands for stay two groups, two keys and two terms; a sum is refused."""
    base = 471396613845947751
    hits = [{"id": base + i, "score": 1.0 - i / 10, "n": base + i // 2} for i in range(4)]
    spec: dict[str, Any] = {"offset": None, "limit": 10, "score": "similarity", "keyField": "id", "output": ["n"]}

    def shaped(**clause: Any) -> Any:
        return runtime.shape(None, candidates=hits, spec={**spec, **clause}, vectors=[])

    groups = shaped(group={"field": ["n"], "size": 2})
    assert [group["group"] for group in groups] == [base, base + 1]
    assert [hit["id"] for group in groups for hit in group["hits"]] == [base, base + 1, base + 2, base + 3]
    terms = shaped(aggregations=[{"name": "t", "kind": "terms", "field": ["n"]}, {"name": "m", "kind": "max", "field": ["n"]}])["aggregations"]
    assert terms == {"t": [{"key": base, "count": 2}, {"key": base + 1, "count": 2}], "m": base + 1}
    assert [hit["id"] for hit in shaped(cursor=str(base + 1))] == [base + 2, base + 3]
    with pytest.raises(NotImplementedError, match="sum over the field n, which holds whole numbers beyond 9007199254740991"):
        shaped(aggregations=[{"name": "s", "kind": "sum", "field": ["n"]}])


def test_a_range_over_whole_numbers_refuses_a_bound_that_qdrant_would_round() -> None:
    def where(bound: Any) -> Any:
        return runtime._filter({"must": [{"key": "n", "range": {"gte": bound}, "whole": True}]})

    assert where(9007199254740991).model_dump(exclude_none=True) == {"must": [{"key": "n", "range": {"gte": 9007199254740991.0}}]}
    with pytest.raises(ValueError, match="a range over n with the bound 9007199254740993; .* compare with eq or in, or .* varchar field"):
        where(9007199254740993)
