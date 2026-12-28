"""Tests of vecdsl-driver-milvus: the SPI parts on Milvus Lite (an embedded engine, no server needed),
then one program through the core (with VECDSL_CLI_JAR set), and the same against a server when VECDSL_TEST_MILVUS_URL
names one (for example http://localhost:19530; a token, if the server needs one, in VECDSL_MILVUS_TOKEN)."""

from __future__ import annotations

import logging
import os
import re
import types
from pathlib import Path
from typing import Any

import pytest

import vecdsl_milvus_runtime as runtime
from vecdsl import vdbc
from vecdsl_driver_milvus import LITE_SUPPORTED, SUPPORTED, _adapt, _is_lite, driver

ROOT = Path(__file__).resolve().parents[4]
GENERATOR = ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/milvus"
JAR = os.environ.get("VECDSL_CLI_JAR")
SERVER = os.environ.get("VECDSL_TEST_MILVUS_URL")
try:
    import milvus_lite  # noqa: F401

    LITE = True
except ImportError:  # milvus-lite is optional (the [lite] extra)
    LITE = False
needs_lite = pytest.mark.skipif(not LITE, reason="needs milvus-lite (pip install 'vecdsl-driver-milvus[lite]')")
logging.getLogger("pymilvus").setLevel(logging.CRITICAL)  # pymilvus logs every failed call it re-raises


def lite_url(folder: Path, name: str = "t") -> str:
    return f"vecdsl:milvus:lite:{(folder / f'{name}.db').as_posix()}"


def test_descriptor_and_features() -> None:
    descriptor = driver.descriptor()
    assert descriptor.vendor == "milvus" and descriptor.vdbc_version == "0.1"
    assert descriptor.sdk.package == "pymilvus" and descriptor.sdk.supported == SUPPORTED == runtime.requirement()
    assert descriptor.conformance is vdbc.Conformance.EXECUTE
    features = driver.features()
    assert features.transactions == "none" and features.streaming is False and features.native_score is False
    assert features.cancel is False and features.timeout == "core" and features.async_style == "executor"
    assert features.session_settings == ()
    for url in ("vecdsl:milvus:http://localhost:19530", "vecdsl:milvus:https://m.example:443",
                "vecdsl:milvus:lite:/tmp/m.db", "vecdsl:milvus:lite:C:/Users/x/m.db", "vecdsl:milvus:lite:m.db"):
        assert driver.accepts(url), url
    for url in ("vecdsl:milvus:", "vecdsl:milvus:lite:", "vecdsl:milvus:lite:.db", "vecdsl:milvus:lite:/tmp/m",
                "vecdsl:milvus:localhost:19530", "vecdsl:milvus:http://", "vecdsl:qdrant::memory:"):
        assert not driver.accepts(url), url


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_runtime_is_the_generators_with_the_pinned_ranges() -> None:
    template = (GENERATOR / "python" / "vecdsl_milvus_runtime.py").read_text(encoding="utf-8")
    properties = dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", (GENERATOR / "milvus.properties").read_text(
        encoding="utf-8"), re.M))
    expected = re.sub(r"\{\{([\w.]+)\}\}", lambda m: properties[m.group(1)], template)
    assert Path(runtime.__file__).read_text(encoding="utf-8") == expected
    assert LITE_SUPPORTED == f"{properties['lite.package']}>={properties['lite.min']},<{properties['lite.max']}"


@needs_lite
def test_open_close_and_options_on_lite(tmp_path: Path) -> None:
    session = driver.open(lite_url(tmp_path), {}, os.environ.get)
    assert session.owned and session.runtime_client is session.client
    assert driver.is_valid(session) and _is_lite(session.client)
    assert str(driver.server_version(session)).startswith("milvus_lite")
    assert id(session.client) in runtime._endpoints  # opened through the runtime's connect (its REST endpoint)
    key = id(session.client)
    driver.close(session)
    assert not driver.is_valid(session)
    assert key not in runtime._endpoints and key not in runtime._server_versions
    assert (tmp_path / "t.db").exists()
    session = driver.open(lite_url(tmp_path), {"database": "default", "timeoutSeconds": 30}, os.environ.get)
    assert session.client.list_databases() == ["default"]
    driver.close(session)
    for url, options in (("vecdsl:milvus:", {}), (lite_url(tmp_path), {"unknown": 1}),
                         (lite_url(tmp_path), {"tokenEnv": "X"}), ("vecdsl:milvus:lite:/tmp/no-suffix", {})):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            driver.open(url, options, os.environ.get)
        assert raised.value.code == "VN000"


def test_token_comes_from_the_resolver_and_is_never_echoed(monkeypatch: pytest.MonkeyPatch) -> None:
    import pymilvus

    secret = "root:s3cr3t-token"
    built: list[dict[str, Any]] = []

    class Recorder:
        def __init__(self, **options: Any) -> None:
            built.append(options)

        def close(self) -> None:
            pass

    monkeypatch.setattr(pymilvus, "MilvusClient", Recorder)
    seen: list[str] = []

    def resolver(name: str) -> str | None:
        seen.append(name)
        return secret if name == "MY_TOKEN" else None

    session = driver.open("vecdsl:milvus:http://127.0.0.1:19530", {"tokenEnv": "MY_TOKEN", "database": "d",
                                                                   "timeoutSeconds": 7}, resolver)
    assert seen == ["MY_TOKEN"]
    assert built[-1] == {"uri": "http://127.0.0.1:19530", "token": secret, "db_name": "d", "timeout": 7.0}
    driver.close(session)
    session = driver.open("vecdsl:milvus:http://127.0.0.1:19530", {}, lambda name: None)
    assert "token" not in built[-1]  # an unset variable means no token
    driver.close(session)
    with pytest.raises(vdbc.VdbcConnectionError) as refused:
        vdbc.connect("vecdsl:milvus:http://127.0.0.1:19530", options={"token": secret})
    assert refused.value.code == "VN002" and secret not in str(refused.value)


def test_a_refused_server_is_vn000_at_once() -> None:
    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        vdbc.connect("vecdsl:milvus:http://127.0.0.1:9", env=lambda name: "tok3n-value" if "TOKEN" in name else None)
    error = raised.value
    # never dependent on how fast the port refuses (about 2 s on Windows): a refusal or a timeout
    assert error.code in ("VN000", "VT000", "VT001") and error.transient
    assert "tok3n-value" not in str(error) and isinstance(error.__cause__, Exception)


@needs_lite
def test_wrap_changes_nothing_and_leaves_the_client_open(tmp_path: Path) -> None:
    from pymilvus import MilvusClient

    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        driver.wrap(object(), {})
    assert raised.value.code == "VN004"
    client = MilvusClient(uri=str(tmp_path / "w.db"))
    session = driver.wrap(client, {})
    assert not session.owned and session.client is client and session.runtime_client is client
    assert session.settings == []
    driver.close(session)
    assert client.list_collections() == []
    with pytest.raises(vdbc.VdbcConnectionError):
        driver.wrap(client, {"timeoutSeconds": 3})
    client.close()


@needs_lite
def test_translate_keeps_the_vendor_message_and_code(tmp_path: Path) -> None:
    from pymilvus import MilvusClient
    from pymilvus.exceptions import MilvusException

    client = MilvusClient(uri=str(tmp_path / "e.db"))
    with pytest.raises(MilvusException) as missing:
        client.describe_collection("nowhere")
    failure = driver.translate(missing.value)
    assert failure.code == "VE003" and failure.vendor_code == "100" and failure.vendor_message == str(missing.value)
    client.create_collection("c", dimension=2)
    client.create_alias("c", "a")
    with pytest.raises(MilvusException) as twice:
        client.create_alias("c", "a")
    assert driver.translate(twice.value).code == "VE002"
    client.close()
    with pytest.raises(MilvusException) as closed:
        client.list_collections()
    assert driver.translate(closed.value).code == "VN001"
    assert driver.translate(MilvusException(code=2, message="Fail connecting to server")).code == "VN000"
    busy = driver.translate(MilvusException(code=8, message="rate limit exceeded"))
    assert busy.code == "VE001" and busy.transient
    assert driver.translate(MilvusException(code=1100, message="database already exist: a")).code == "VE002"
    assert driver.translate(MilvusException(code=800, message="database not found")).code == "VE003"
    assert driver.translate(MilvusException(code=65535, message="other")).code == "VE000"
    assert driver.translate(KeyError("record 9 not found in c")).code == "VE003"
    assert driver.translate(ValueError("2 records already exist in c: ['1', '2']")).code == "VE002"
    assert driver.translate(TimeoutError("compaction 1 did not finish within 5 s")).code == "VT000"
    assert driver.translate(RuntimeError("other")).code == "VE000"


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
    batch = {"$type": "BatchQuery", "queries": [scored, {"$type": "Count", "collection": "items"}]}
    items = _adapt(plan(vdbc.ResultKind.BATCH, batch), [[{"id": 3, "score": 1}], 5])
    assert items[0][0].key == 3 and items[1] == 5
    assert _adapt(plan(vdbc.ResultKind.COUNT, {"$type": "Insert"}), {"insert_count": 1}) == {"insert_count": 1}


def cleanup_program(text: str) -> str:
    """The demo up to its seed, then a drop: the demo leaves its collection behind, and a drop needs the collection
    declared in the same program. Run after the demo, so that a recording or a TCK run starts on an empty server (a
    leftover "products" was recorded into elasticsearch_full's list collections)."""
    return text.split("\nseed:")[0] + "\n\ndropProducts: drop products if-exists\n"


def demo(url: str) -> dict[str, Any]:
    text = (ROOT / "spec/conformance/milvus_demo/program.vecDSL").read_text(encoding="utf-8")
    with vdbc.connect(url) as connection:
        try:
            executed = connection.prepare(text).execute()
            return {"similar": [(h.key, round(h.score, 6)) for h in executed["similar"].rows()],
                    "byId": [h.key for h in executed["byId"].rows()], "remaining": executed["remaining"].value(),
                    "server": connection.capabilities().versions().server}
        finally:
            connection.prepare(cleanup_program(text)).execute()


@needs_lite
@pytest.mark.skipif(not JAR, reason="needs the toolchain (VECDSL_CLI_JAR)")
def test_the_demo_program_through_the_core_on_lite(tmp_path: Path) -> None:
    result = demo(lite_url(tmp_path, "demo"))
    assert [key for key, _score in result["similar"]] == [1, 2, 4] and result["similar"][0][1] == 1.0
    assert result["byId"] == [1, 2] and result["remaining"] == 3


@pytest.mark.skipif(not (JAR and SERVER), reason="needs a Milvus server (VECDSL_TEST_MILVUS_URL) and the toolchain")
def test_the_demo_program_through_the_core_on_a_server() -> None:
    result = demo(f"vecdsl:milvus:{SERVER}")
    assert [key for key, _score in result["similar"]] == [1, 2, 4] and result["remaining"] == 3
    assert result["server"] is None or not str(result["server"]).startswith("milvus_lite")


# ---------------------------------------------------------------- D32: introspection values and rounding

D32_INDEX = {"M": "16", "efConstruction": "200", "metric_type": "COSINE", "index_type": "HNSW", "field_name": "embedding",
             "index_name": "embeddingIndex", "total_rows": 2, "indexed_rows": 2, "pending_index_rows": 0, "state": "Finished"}
"""pymilvus's flattened describe_index on Milvus 3.0.4 (milvus_full vectorsReady)."""
D32_COLLECTION = {
    "collection_name": "books", "description": "Books about databases", "aliases": ["stacks", "shelf"], "collection_id": 1,
    "properties": {"collection.ttl.seconds": "86400"},
    "fields": [{"name": "title", "type": 21, "params": {"max_length": 256, "enable_match": "true", "enable_analyzer": "true"}},
               {"name": "id", "type": 5, "params": {}, "is_primary": True},
               {"name": "tags", "type": 22, "params": {"max_length": 65535, "max_capacity": 8}, "element_type": 21},
               {"name": "embedding", "type": 101, "params": {"dim": 4}, "nullable": True}],
    "functions": [{"name": "titleBm25", "type": 1, "input_field_names": "['title']", "output_field_names": "['titleSparse']"}]}


def test_d32_await_index_has_the_canonical_keys_and_the_answer_in_vendor() -> None:
    view = {**runtime.index_view(D32_INDEX), "vendor": D32_INDEX}
    assert {k: v for k, v in view.items() if k != "vendor"} == {
        "index": "embeddingIndex", "field": "embedding", "type": "HNSW", "metric": "COSINE",
        "params": {"M": "16", "efConstruction": "200"}, "state": "finished", "total_rows": 2, "indexed_rows": 2,
        "pending_index_rows": 0}
    assert runtime.index_view({"index_type": "AUTOINDEX", "field_name": "price", "index_name": "priceRange"})["metric"] is None


def test_d32_describe_has_the_canonical_keys_sorted_and_the_answers_in_vendor() -> None:
    vendor = {"collection": D32_COLLECTION, "stats": {"row_count": 9}, "indexes": {"embeddingIndex": D32_INDEX}}
    value = runtime.describe_view(vendor)
    assert list(value) == ["collection", "count", "indexes", "vendor"] and value["count"] == 9 and value["vendor"] is vendor
    collection = value["collection"]
    assert collection["aliases"] == ["shelf", "stacks"] and collection["ttlSeconds"] == 86400
    assert [(f["name"], f["type"], f["element"], f["dim"], f["maxLength"], f["maxCapacity"], f["primary"], f["nullable"],
             f["analyzer"], f["match"]) for f in collection["fields"]] == [
        ("embedding", "FloatVector", None, 4, None, None, False, True, False, False),
        ("id", "Int64", None, None, None, None, True, False, False, False),
        ("tags", "Array", "VarChar", None, 65535, 8, False, False, False, False),
        ("title", "VarChar", None, None, 256, None, False, False, True, True)]
    assert collection["functions"] == [{"name": "titleBm25", "type": "BM25", "input": ["title"], "output": ["titleSparse"]}]


def test_d32_vendor_is_json_never_the_text_of_an_object() -> None:
    class Answer:  # an SDK object: its attributes, never its repr
        def __init__(self) -> None:
            self.name, self.rows, self._private = "books", [1, 2], "hidden"

        def __repr__(self) -> str:
            return "Answer{name='books'}"

    assert runtime._json({"a": Answer(), "b": b"x", "c": (1, 2)}) == {"a": {"name": "books", "rows": [1, 2]}, "b": "x", "c": [1, 2]}
    text = __import__("json").dumps(runtime.describe_view({"collection": D32_COLLECTION, "indexes": {"e": D32_INDEX}}))
    assert not re.search(r'"[A-Za-z_$][\w$.]*\{', text)


def test_d32_result_values_are_rounded_once_at_the_end_half_to_even() -> None:
    assert runtime._value([{"id": 7, "score": 0.1234565, "v": [0.5000005, 2.0000004999], "n": 3}]) == [
        {"id": 7, "score": 0.123456, "v": [0.5, 2], "n": 3}]
    assert [runtime._value(x) for x in (0.0000025, -0.0000035, 0.0000015, 1.0000025)] == [0.000003, -0.000003, 0.000002, 1.000002]
    hits = runtime.hits([[{"id": 1, "distance": 0.30000000000000004, "entity": {"price": 12.989999771118164}}]], "COSINE")
    assert hits == [{"id": 1, "score": 0.3, "price": 12.99}]


@needs_lite
def test_d32_describe_and_await_index_on_lite(tmp_path: Path) -> None:
    from pymilvus import DataType, MilvusClient

    client = MilvusClient(str(tmp_path / "d32.db"))
    try:
        schema = client.create_schema(auto_id=False)
        schema.add_field("id", DataType.INT64, is_primary=True)
        schema.add_field("embedding", DataType.FLOAT_VECTOR, dim=4)
        index = client.prepare_index_params()
        index.add_index("embedding", index_type="HNSW", metric_type="COSINE", params={"M": 16, "efConstruction": 200})
        client.create_collection("books", schema=schema, index_params=index)
        client.insert("books", [{"id": i, "embedding": [0.1 * i, 0.2, 0.3, 0.4]} for i in range(1, 6)])
        client.flush("books")
        ready = runtime.await_index(client, "books", "embedding", "embedding", timeout=60)
        described = runtime.describe(client, "books", stats=True, index_progress=True)
    finally:
        client.close()
    assert ready["field"] == "embedding" and ready["type"] == "HNSW" and ready["metric"] == "COSINE" and "vendor" in ready
    assert described["count"] == 5 and [i["field"] for i in described["indexes"]] == ["embedding"]
    text = __import__("json").dumps({"ready": ready, "described": described})
    assert not re.search(r'"[A-Za-z_$][\w$.]*\{', text)


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_the_result_shape_module_is_the_generators_and_the_runtime_calls_it() -> None:
    """The Milvus runtime imports the shared result-shape module, which the driver ships beside it; rt.shape
    turns search hits ({id, score, fields}) into the module's candidates and keeps a carried vector out of the fields
    unless the output names it (MAPPING.md note 6)."""
    import vecdsl_shapes

    shapes = (GENERATOR.parent / "common" / "shapes" / "python" / "vecdsl_shapes.py").read_text(encoding="utf-8")
    assert Path(vecdsl_shapes.__file__).read_text(encoding="utf-8") == shapes
    assert runtime.vecdsl_shapes is vecdsl_shapes
    candidates = [{"id": 2, "score": 0.5, "title": "b", "price": 3.0, "embedding": [0.0, 1.0]},
                  {"id": 1, "score": 0.9, "title": "a", "price": 7.0, "embedding": [1.0, 0.0]}]
    spec = {"offset": None, "limit": 2, "cursor": None, "bounds": None, "score": "similarity", "boost": None, "mmr": None,
            "group": None, "sort": [{"field": ["price"], "direction": "asc"}], "withTotal": False,
            "aggregations": [{"name": "most", "kind": "max", "field": ["price"], "interval": None, "size": None}],
            "output": ["title"], "exclude": [], "withVectors": False, "keyField": "id"}
    result = runtime.shape(candidates, spec, ["embedding"])
    assert result == {"hits": [{"id": 2, "score": 0.5, "title": "b"}, {"id": 1, "score": 0.9, "title": "a"}],
                      "aggregations": {"most": 7}}
    with pytest.raises(runtime.UnsupportedFeature):
        runtime.shape(candidates, {**spec, "mmr": {"lambda": 2, "candidates": None, "vectorField": "embedding",
                                                   "metric": "cosine"}}, ["embedding"])


def test_update_appends_and_removes_array_items() -> None:
    """Array-append keeps the stored elements, then adds the items; array-remove drops every equal element in
    order (MAPPING.md note 8). A fake client stands in for Milvus: get returns the stored rows, upsert records the rows."""
    stored = {1: {"id": 1, "tags": ["a", "b", "a"]}, 2: {"id": 2, "tags": None}}
    written: list[dict[str, Any]] = []

    class Fake:
        def get(self, collection_name: str, ids: list[Any], output_fields: list[str], **_: Any) -> list[dict[str, Any]]:
            return [dict(stored[i]) for i in ids]

        def describe_collection(self, collection_name: str) -> dict[str, Any]:
            return {"functions": []}

        def upsert(self, collection_name: str, data: list[dict[str, Any]], **_: Any) -> dict[str, Any]:
            written.extend(data)
            return {"upsert_count": len(data)}

    runtime.update_rows(Fake(), "c", "id", ids=[1, 2], values={"tags": ["c"]}, append=["tags"])
    assert [row["tags"] for row in written] == [["a", "b", "a", "c"], ["c"]]
    written.clear()
    runtime.update_rows(Fake(), "c", "id", ids=[1, 2], values={"tags": "a"}, pull=["tags"])
    assert [row["tags"] for row in written] == [["b"], []]
    with pytest.raises(ValueError):
        runtime.update_rows(Fake(), "c", "id", ids=[1], values={}, append=["tags"])


def test_highlight_is_a_member_of_the_hit_and_not_a_field() -> None:
    """The runtime puts a highlighting statement's fragments under "highlight" ({field: [fragments]}) and drops
    a highlighted field the output does not name; the driver moves the member out of the fields; the highlight pass of a
    hybrid search searches the fused keys once more and gives a hit without a match empty lists (MAPPING.md note 12)."""
    raw = [[{"id": 1, "distance": 0.5, "entity": {"title": "t", "blurb": "b"},
             "highlight": {"title": {"fragments": ["<em>a</em> t"], "scores": []}}}]]
    hits = runtime.hits(raw, "BM25", highlight=["title", "blurb"], hidden=["blurb"])
    assert hits == [{"id": 1, "score": 0.5, "title": "t", "highlight": {"title": ["<em>a</em> t"], "blurb": []}}]
    node = {"$type": "KeywordSearch", "collection": "items", "$norm": {"score": {}}, "highlighted": ["title"]}
    candidate = _adapt(plan(vdbc.ResultKind.ROWS, node), hits)[0]
    assert candidate.fields == {"title": "t"} and candidate.highlight == {"title": ["<em>a</em> t"], "blurb": []}
    plain = _adapt(plan(vdbc.ResultKind.ROWS, {**node, "highlighted": []}), [{"id": 2, "score": 1.0, "title": "u"}])[0]
    assert plain.highlight is None and plain.fields == {"title": "u"}
    calls: list[dict[str, Any]] = []

    class Fake:
        def search(self, collection_name: str, **options: Any) -> Any:
            calls.append({"collection_name": collection_name, **options})
            return [[{"id": 7, "highlight": {"title": {"fragments": ["x <em>db</em>"]}}}]]

    rows = runtime.highlight_hits(Fake(), "items", [{"id": 7, "score": 0.1}, {"id": 8, "score": 0.05}], "id", "embedding",
                                  [1.0, 0.0], "COSINE", ["title"], ["db"])
    assert rows == [{"id": 7, "score": 0.1, "highlight": {"title": ["x <em>db</em>"]}},
                    {"id": 8, "score": 0.05, "highlight": {"title": []}}]
    assert calls[0]["filter"] == "id in [7, 8]" and calls[0]["limit"] == 2 and calls[0]["anns_field"] == "embedding"
    assert calls[0]["highlighter"].params == {"highlight_query": [{"type": "TextMatch", "field": "title", "text": "db"}]}
    spec = {"offset": None, "limit": 1, "cursor": None, "bounds": None, "score": "similarity", "boost": None, "mmr": None,
            "group": None, "sort": [], "withTotal": False, "aggregations": [], "output": ["title"], "exclude": [],
            "withVectors": False, "keyField": "id"}
    shaped = runtime.shape(hits, spec, [])
    assert shaped == [{"id": 1, "score": 0.5, "title": "t", "highlight": {"title": ["<em>a</em> t"], "blurb": []}}]


def test_external_spec_reads_its_credentials_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The external_spec of a derived collection carries the format and extfs; the credentials come from the
    environment only, a missing one is an error that names the variables, and s3 sources need a region (MAPPING.md
    note 15)."""
    for name in (runtime.EXTFS_ACCESS_KEY_ID, runtime.EXTFS_ACCESS_KEY_VALUE, runtime.EXTFS_REGION, runtime.EXTFS_ANONYMOUS,
                 runtime.EXTFS_USE_IAM):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(KeyError, match="VECDSL_MILVUS_EXTFS_ACCESS_KEY_ID"):
        runtime.external_spec("minio://minio:9000/a-bucket/x", "parquet")
    monkeypatch.setenv(runtime.EXTFS_ACCESS_KEY_ID, "key-id")
    with pytest.raises(KeyError, match="one of them is not set"):
        runtime.external_spec("minio://minio:9000/a-bucket/x", "parquet")
    monkeypatch.setenv(runtime.EXTFS_ACCESS_KEY_VALUE, "s3cr3t-value")
    spec = runtime.external_spec("minio://minio:9000/a-bucket/x", "parquet")
    assert spec == ('{"extfs": {"access_key_id": "key-id", "access_key_value": "s3cr3t-value", "cloud_provider": "minio"}, '
                    '"format": "parquet"}')
    with pytest.raises(KeyError, match="VECDSL_MILVUS_EXTFS_REGION"):
        runtime.external_spec("s3://lake/x", "parquet")
    monkeypatch.setenv(runtime.EXTFS_REGION, "eu-west-1")
    assert '"region": "eu-west-1"' in runtime.external_spec("s3://lake/x", "parquet")
    monkeypatch.delenv(runtime.EXTFS_ACCESS_KEY_ID)
    monkeypatch.delenv(runtime.EXTFS_ACCESS_KEY_VALUE)
    monkeypatch.setenv(runtime.EXTFS_ANONYMOUS, "true")
    assert '"anonymous": "true"' in runtime.external_spec("gs://public/x", "lance-table")


def test_redact_hides_the_extfs_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """Describe results and messages never show the extfs credentials: the secret keys of an external_spec
    become ***, and the variables' values are replaced wherever they occur in text."""
    monkeypatch.setenv(runtime.EXTFS_ACCESS_KEY_ID, "key-id")
    monkeypatch.setenv(runtime.EXTFS_ACCESS_KEY_VALUE, "s3cr3t-value")
    value = {"collection": {"external_spec": runtime.external_spec("minio://m:9000/b/x", "parquet"),
                            "note": "failed with s3cr3t-value", "extfs": {"access_key_value": "s3cr3t-value"}}}
    redacted = runtime.redact(value)
    assert "s3cr3t-value" not in str(redacted) and "key-id" not in str(redacted)
    assert '"access_key_value": "***"' in redacted["collection"]["external_spec"]
    assert redacted["collection"]["note"] == "failed with ***" and redacted["collection"]["extfs"] == {"access_key_value": "***"}


def test_an_external_collection_is_read_by_its_declared_key() -> None:
    """On a collection derived from an external source Milvus keys the records by a virtual primary key; hits
    take the key from the source-backed field, get queries by it in the order asked for, scroll leaves the virtual key out
    (MAPPING.md note 15)."""
    raw = [[{"id": 449, "distance": 0.5, "entity": {"sku": "b-2", "title": "t", "__virtual_pk__": 449}}]]
    assert runtime.hits(raw, "COSINE", primary_key="sku", key_field="sku") == [{"id": "b-2", "score": 0.5, "title": "t"}]
    calls: list[dict[str, Any]] = []

    class Fake:
        def query(self, collection_name: str, filter: str, output_fields: list[str], **_: Any) -> list[dict[str, Any]]:
            calls.append({"filter": filter, "output_fields": output_fields})
            return [{"__virtual_pk__": 1, "sku": "a-1", "title": "x"}, {"__virtual_pk__": 2, "sku": "b-2", "title": "y"}]

        def query_iterator(self, collection_name: str, **_: Any) -> Any:
            class Iterator:
                pages = [[{"__virtual_pk__": 1, "sku": "a-1"}], []]

                def next(self) -> list[dict[str, Any]]:
                    return self.pages.pop(0)

                def close(self) -> None:
                    pass
            return Iterator()

    rows = runtime.get_rows(Fake(), "shelf", ["b-2", "a-1"], ["sku", "title"], key_field="sku")
    assert rows == [{"sku": "b-2", "title": "y"}, {"sku": "a-1", "title": "x"}]
    assert calls == [{"filter": 'sku in ["b-2", "a-1"]', "output_fields": ["sku", "title"]}]
    assert runtime.scroll(Fake(), "shelf", output_fields=["sku"], key_field="sku") == [{"sku": "a-1"}]


def test_refresh_waits_for_a_running_job_then_for_its_own_and_reloads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Milvus runs one refresh job per collection: a running job is waited for first; without async the new
    job is waited for and a loaded collection is loaded again; with async the call returns once the job is accepted; a
    failed job raises with its reason."""
    calls: list[str] = []
    states = {7: ["RefreshInProgress", "RefreshCompleted"], 8: ["RefreshPending", "RefreshCompleted"], 9: ["RefreshFailed"]}
    running = [types.SimpleNamespace(job_id=7, state="RefreshInProgress")]

    class Fake:
        def list_refresh_external_collection_jobs(self, collection_name: str) -> list[Any]:
            found = list(running)
            running.clear()
            return found

        def get_refresh_external_collection_progress(self, job_id: int) -> Any:
            calls.append(f"progress {job_id}")
            return types.SimpleNamespace(state=states[job_id].pop(0), reason="no such file")

        def refresh_external_collection(self, collection_name: str) -> int:
            calls.append("refresh")
            return 9 if collection_name == "broken" else 8

        def get_load_state(self, collection_name: str) -> dict[str, Any]:
            return {"state": types.SimpleNamespace(name="Loaded")}

        def release_collection(self, collection_name: str) -> None:
            calls.append("release")

        def load_collection(self, collection_name: str) -> None:
            calls.append("load")

    monkeypatch.setattr(runtime.time, "sleep", lambda _seconds: None)  # no process-wide change outlives the test
    runtime.refresh_external(Fake(), "shelf")
    assert calls == ["progress 7", "progress 7", "refresh", "progress 8", "progress 8", "release", "load"]
    calls.clear()
    runtime.refresh_external(Fake(), "shelf", wait=False)
    assert calls == ["refresh"]
    with pytest.raises(RuntimeError, match="refreshing broken failed: no such file"):
        runtime.refresh_external(Fake(), "broken")


def test_roles_and_users() -> None:
    """A role is created with one grant_privilege_v2 per privilege and dropped with its grants (force_drop);
    a user is created with the password and granted its roles; if-exists and if-not-exists ask first (MAPPING.md notes 16
    and 17)."""
    calls: list[tuple[Any, ...]] = []

    class Fake:
        def list_roles(self) -> list[str]:
            return ["admin", "public", "kept"]

        def list_users(self) -> list[str]:
            return ["root"]

        def create_role(self, role_name: str) -> None:
            calls.append(("create_role", role_name))

        def grant_privilege_v2(self, role_name: str, privilege: str, collection_name: str, db_name: str) -> None:
            calls.append(("grant", role_name, privilege, collection_name, db_name))

        def drop_role(self, role_name: str, force_drop: bool = False) -> None:
            calls.append(("drop_role", role_name, force_drop))

        def create_user(self, user_name: str, password: str) -> None:
            calls.append(("create_user", user_name, password))

        def grant_role(self, user_name: str, role_name: str) -> None:
            calls.append(("grant_role", user_name, role_name))

        def drop_user(self, user_name: str) -> None:
            calls.append(("drop_user", user_name))

    fake = Fake()
    runtime.create_role(fake, "readers", [{"privilege": "CollectionReadOnly", "collection_name": "shelf", "db_name": "default"},
                                          {"privilege": "Search", "collection_name": "*", "db_name": "default"}])
    runtime.create_role(fake, "kept", [], if_not_exists=True)
    runtime.drop_role(fake, "readers")
    runtime.drop_role(fake, "absent", if_exists=True)
    runtime.create_user(fake, "reader", "pw", roles=["readers"])
    runtime.drop_user(fake, "absent", if_exists=True)
    runtime.drop_user(fake, "root")
    assert calls == [("create_role", "readers"), ("grant", "readers", "CollectionReadOnly", "shelf", "default"),
                     ("grant", "readers", "Search", "*", "default"), ("drop_role", "readers", True),
                     ("create_user", "reader", "pw"), ("grant_role", "reader", "readers"), ("drop_user", "root")]


def test_groups_of_a_grouping_search_and_the_count_of_a_truncation() -> None:
    """Milvus returns the hits of all groups in one list, best hit first; a truncation reports no number."""
    hits = [{"id": 1, "score": 0.9, "genre": "a"}, {"id": 2, "score": 0.8, "genre": "b"}, {"id": 3, "score": 0.7, "genre": "a"}]
    assert runtime.grouped(hits, ["genre"]) == [{"group": "a", "hits": [hits[0], hits[2]]}, {"group": "b", "hits": [hits[1]]}]
    nested = [{"id": 1, "meta": {"lang": None}}, {"id": 2, "meta": {"lang": "sr"}}]
    assert runtime.grouped(nested, ["meta", "lang"], hidden=True) == [{"group": None, "hits": [{"id": 1}]},
                                                                     {"group": "sr", "hits": [{"id": 2}]}]
    calls: list[tuple[str, Any]] = []

    class Fake:
        def query(self, collection_name: str, **options: Any) -> list[dict[str, Any]]:
            calls.append(("query", options.get("consistency_level")))
            return [{"count(*)": 3}]

        def truncate_collection(self, collection_name: str) -> None:
            calls.append(("truncate", collection_name))

    assert runtime.delete_all(Fake(), "items") == {"delete_count": 3}
    assert calls == [("query", "Strong"), ("truncate", "items")]


def test_a_scroll_may_sort_by_a_field_named_score() -> None:
    """The records of a scroll have no score, so the names of a hit's own values are free for fields."""
    records = [{"id": 1, "score": 5, "highlight": "x"}, {"id": 2, "score": 1, "highlight": "y"}]
    spec = {"offset": None, "limit": None, "cursor": None, "bounds": None, "score": None, "boost": None, "mmr": None,
            "group": None, "sort": [{"field": ["score"], "direction": "asc"}], "withTotal": False, "aggregations": [],
            "output": ["score", "highlight"], "exclude": [], "withVectors": False, "keyField": "id"}
    assert runtime.shape(records, spec, []) == [records[1], records[0]]


def test_the_hits_keep_the_score_bounds() -> None:
    """The bound that cuts the start of a ranking is applied to the hits the server returned (MAPPING.md note 20)."""
    results = [[{"id": key, "distance": distance, "entity": {}} for key, distance in ((1, 1.0), (2, 0.75), (3, 0.5))]]
    assert [hit["id"] for hit in runtime.hits(results, "COSINE", max_score=0.75)] == [2, 3]
    distances = [[{"id": key, "distance": distance, "entity": {}} for key, distance in ((1, 0.5), (2, 1.0), (3, 2.0))]]
    assert [hit["id"] for hit in runtime.hits(distances, "L2", native=True, min_score=1.0)] == [2, 3]


def test_an_auto_id_insert_returns_the_keys_of_the_server() -> None:
    """The keys of the answer come back in the order of the records, over the batches; a record that brings one stops the insert before
    the first request."""
    sent: list[dict[str, Any]] = []

    def insert(collection_name: str, data: list[dict[str, Any]], **_options: Any) -> dict[str, Any]:
        sent.extend(data)
        return {"insert_count": len(data), "ids": [len(sent) - len(data) + 100 + position for position in range(len(data))]}

    client: Any = types.SimpleNamespace(insert=insert)
    result = runtime.insert_rows(client, collection_name="notes", rows=[{"title": f"t{number}"} for number in range(3)], primary_key="id", auto_id=True)
    assert (result["insert_count"], result["generated_keys"]) == (3, [100, 101, 102])
    with pytest.raises(ValueError, match="a record with the key id for an auto-id collection"):
        runtime.insert_rows(client, collection_name="notes", rows=[{"id": 7}], primary_key="id", auto_id=True)
    assert len(sent) == 3


# the first whole number a double rounds, two neighbouring keys of a server, and the bounds of 64 bits
WIDE = [-9223372036854775808, -9007199254740993, 9007199254740993, 471396613845947751, 471396613845947752, 9223372036854775807]


def test_whole_numbers_beyond_the_doubles_are_kept_by_the_shape_clauses() -> None:
    """The shared module compares numbers as binary64, which takes neighbouring keys for one: a sort, a window, a group and an
    aggregation read ranks and return the values; a sum would round them and is refused."""
    spec: dict[str, Any] = {"keyField": "id", "output": ["stock"], "integers": ["id", "stock"]}
    rows = [{"id": key, "score": 0.5, "stock": -(key + 1)} for key in WIDE]
    ordered = runtime.shape(rows, {**spec, "sort": [{"field": ["stock"], "direction": "asc"}]}, [])
    assert [(row["id"], row["stock"]) for row in ordered] == [(key, -(key + 1)) for key in reversed(WIDE)]
    ties = runtime.shape(list(reversed(rows)), {**spec, "sort": [{"field": ["id"], "direction": "asc"}], "limit": 5}, [])
    assert [row["id"] for row in ties] == WIDE[:5]
    grouped = runtime.shape(rows, {**spec, "group": {"field": ["stock"], "size": 1}}, [])
    assert [group["group"] for group in grouped] == [row["stock"] for row in rows]
    answer = runtime.shape(rows, {**spec, "aggregations": [{"kind": "max", "field": ["id"], "name": "last"}]}, [])
    assert answer["aggregations"] == {"last": 9223372036854775807}
    with pytest.raises(runtime.UnsupportedFeature, match="sum over the field id, which holds whole numbers beyond 9007199254740991"):
        runtime.shape(rows, {**spec, "aggregations": [{"kind": "sum", "field": ["id"], "name": "total"}]}, [])


def test_the_declared_length_counts_characters() -> None:
    """Milvus counts bytes, so its column takes four for each character; the characters are counted before anything is written."""
    sent: list[dict[str, Any]] = []

    def upsert(collection_name: str, data: list[dict[str, Any]], **_options: Any) -> dict[str, Any]:
        sent.extend(data)
        return {"upsert_count": len(data)}

    client: Any = types.SimpleNamespace(upsert=upsert, get=lambda *_a, **_o: [], describe_collection=lambda *_a: {"functions": []})
    lengths: dict[str, Any] = {"title": 4, "tags": 2, "passages": {"tag": 3}}
    assert runtime.upsert_rows(client, "c", [{"id": 1, "title": "\u0161\u0111\u4e2d\U0001f600", "tags": ["ab", "c"],
                                             "passages": [{"tag": "\u010d\u0107\u017e"}, {"pages": 4}]}], lengths=lengths) == {"upsert_count": 1}
    for row, name in (({"id": 2, "title": "abcde"}, "title"), ({"id": 2, "tags": ["ab", "abc"]}, "tags")):
        with pytest.raises(ValueError, match=f"{name} is longer than {lengths[name]} characters"):
            runtime.upsert_rows(client, "c", [{"id": 1, "title": "a"}, row], lengths=lengths)
    with pytest.raises(ValueError, match="passages.tag is longer than 3 characters"):
        runtime.upsert_rows(client, "c", [{"id": 2, "passages": [{"tag": "a"}, {"tag": "abcd"}]}], lengths=lengths)
    with pytest.raises(ValueError, match="title is longer than 4 characters"):
        runtime.update_rows(client, "c", "id", ids=[1], values={"title": "abcde"}, lengths=lengths)
    assert len(sent) == 1


def test_a_snapshot_is_dropped_once_its_export_has_released_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """The server reports an export as complete a moment before it releases the pin; any other refusal is raised at once."""
    answers = [RuntimeError("active pins exist, unpin before dropping: snapshot is pinned[snapshot=s]"), None, RuntimeError("no such snapshot")]
    calls: list[tuple[str, str]] = []

    def drop(snapshot: str, collection: str) -> None:
        calls.append((snapshot, collection))
        answer = answers.pop(0)
        if answer is not None:
            raise answer

    monkeypatch.setattr(runtime.time, "sleep", lambda _seconds: None)
    client: Any = types.SimpleNamespace(drop_snapshot=drop)
    runtime.drop_snapshot(client, "s", "items")
    assert calls == [("s", "items")] * 2
    with pytest.raises(RuntimeError, match="no such snapshot"):
        runtime.drop_snapshot(client, "s", "items")
    assert len(calls) == 3


def test_a_csv_cell_longer_than_the_default_limit_of_the_csv_module_is_read(tmp_path: Path) -> None:
    file = tmp_path / "long.csv"
    file.write_text("id,note\n1," + "x" * 200_000 + "\n", encoding="utf-8")
    assert len(runtime.read_records(str(file))[0]["note"]) == 200_000
