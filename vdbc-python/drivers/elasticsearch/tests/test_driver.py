"""Tests of vecdsl-driver-elasticsearch on fakes: the SPI parts, the credentials the client sends, the error translation
and one program through the core (with VECDSL_CLI_JAR set) against `fake_es.FakeElasticsearch`, a small in-memory model
of the REST API (no Elasticsearch engine is needed). Against a server when VECDSL_TEST_ELASTICSEARCH_URL
names one (for example http://127.0.0.1:9200, with the password of user elastic in VECDSL_ELASTICSEARCH_PASSWORD)."""

from __future__ import annotations

import base64
import os
import re
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import vecdsl_elasticsearch_runtime as runtime
from vecdsl import vdbc
from vecdsl_driver_elasticsearch import SUPPORTED, _adapt, driver

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_es import VERSION, FakeElasticsearch  # noqa: E402

ROOT = Path(__file__).resolve().parents[4]
GENERATOR = ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/elasticsearch"
JAR = os.environ.get("VECDSL_CLI_JAR")
SERVER = os.environ.get("VECDSL_TEST_ELASTICSEARCH_URL")
SECRET = "s3cr3t-pass-value"


@pytest.fixture()
def fake() -> Iterator[FakeElasticsearch]:
    server = FakeElasticsearch()
    try:
        yield server
    finally:
        server.close()


def test_descriptor_and_features() -> None:
    descriptor = driver.descriptor()
    assert descriptor.vendor == "elasticsearch" and descriptor.vdbc_version == "0.1"
    assert descriptor.sdk.package == "elasticsearch" and descriptor.sdk.supported == SUPPORTED == runtime.requirement()
    assert descriptor.conformance is vdbc.Conformance.EXECUTE
    features = driver.features()
    assert features.transactions == "none" and features.streaming is False and features.native_score is False
    assert features.cancel is False and features.timeout == "core" and features.async_style == "executor"
    assert features.session_settings == ()
    for url in ("vecdsl:elasticsearch:http://127.0.0.1:9200", "vecdsl:elasticsearch:https://es.example:443"):
        assert driver.accepts(url), url
    for url in ("vecdsl:elasticsearch:", "vecdsl:elasticsearch:127.0.0.1:9200", "vecdsl:elasticsearch:http://",
                "vecdsl:qdrant::memory:"):
        assert not driver.accepts(url), url


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_runtime_is_the_generators_with_the_pinned_range() -> None:
    template = (GENERATOR / "python" / "vecdsl_elasticsearch_runtime.py").read_text(encoding="utf-8")
    properties = dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", (GENERATOR / "elasticsearch.properties").read_text(
        encoding="utf-8"), re.M))
    expected = re.sub(r"\{\{([\w.]+)\}\}", lambda m: properties[m.group(1)], template)
    assert Path(runtime.__file__).read_text(encoding="utf-8") == expected


def test_credentials_come_from_the_resolver_and_are_never_echoed(fake: FakeElasticsearch) -> None:
    url = f"vecdsl:elasticsearch:{fake.url}"
    seen: list[str] = []

    def resolver(name: str) -> str | None:
        seen.append(name)
        return SECRET if name == "MY_PASSWORD" else None

    session = driver.open(url, {"passwordEnv": "MY_PASSWORD", "user": "reader"}, resolver)
    assert driver.is_valid(session) and driver.server_version(session) == VERSION
    assert seen == ["VECDSL_ELASTICSEARCH_API_KEY", "MY_PASSWORD"]  # an API key first, as the runtime does
    sent = fake.requests[-1][2]
    assert sent == "Basic " + base64.b64encode(f"reader:{SECRET}".encode()).decode()
    driver.close(session)
    keyed = driver.open(url, {"apiKeyEnv": "MY_KEY"}, lambda name: "k3y-value" if name == "MY_KEY" else SECRET)
    driver.server_version(keyed)
    assert fake.requests[-1][2] == "ApiKey k3y-value"
    driver.close(keyed)
    anonymous = driver.open(url, {}, lambda name: None)
    driver.server_version(anonymous)
    assert fake.requests[-1][2] is None  # an unset variable means no credential
    driver.close(anonymous)
    for bad_url, options in ((url, {"unknown": 1}), ("vecdsl:elasticsearch:", {}),
                             ("vecdsl:elasticsearch:http://reader@127.0.0.1:9200", {})):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            driver.open(bad_url, options, os.environ.get)
        assert raised.value.code == "VN000"
    for refused in (lambda: vdbc.connect(url, options={"password": SECRET}),
                    lambda: vdbc.connect(f"vecdsl:elasticsearch:http://elastic:{SECRET}@127.0.0.1:9200")):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            refused()
        assert raised.value.code == "VN002" and SECRET not in str(raised.value)


def test_translate_by_status_and_error_type(fake: FakeElasticsearch) -> None:
    session = driver.open(f"vecdsl:elasticsearch:{fake.url}", {}, lambda name: SECRET)
    client = session.runtime_client
    expected = {404: ("VE003", False), 409: ("VE002", False), 400: ("VE002", False), 429: ("VE001", True),
                503: ("VE001", True), 401: ("VN000", True), 500: ("VE000", False)}
    for status, (code, transient) in expected.items():
        with pytest.raises(runtime.ElasticsearchFailure) as raised:
            runtime.request(client, "GET", f"/_status/{status}")
        failure = driver.translate(raised.value)
        assert (failure.code, failure.transient) == (code, transient), status
        assert failure.vendor_code is not None and failure.vendor_code.startswith(f"HTTP {status}")
        assert failure.vendor_message == str(raised.value) and SECRET not in failure.vendor_message
    with pytest.raises(runtime.ElasticsearchFailure) as missing:
        runtime.request(client, "POST", "/nowhere/_count", body={"query": {"match_all": {}}})
    assert driver.translate(missing.value).vendor_code == "HTTP 404 index_not_found_exception"
    driver.close(session)
    gone = driver.open("vecdsl:elasticsearch:http://127.0.0.1:9", {"timeoutSeconds": 5}, lambda name: SECRET)
    assert not driver.is_valid(gone)
    with pytest.raises(runtime.ElasticsearchFailure) as refused:
        runtime.request(gone.runtime_client, "GET", "/")
    failure = driver.translate(refused.value)
    # a refusal, or a timeout where the port is slow to refuse (about 2 s on Windows); never dependent on its speed
    assert failure.code in ("VN000", "VT000") and failure.transient and SECRET not in failure.vendor_message
    driver.close(gone)
    assert driver.translate(KeyError("environment variable X is not set")).code == "VE003"
    assert driver.translate(RuntimeError("other")).code == "VE000"


def test_wrap_changes_nothing_and_leaves_the_client_open(fake: FakeElasticsearch) -> None:
    from elasticsearch import Elasticsearch

    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        driver.wrap(object(), {})
    assert raised.value.code == "VN004"
    client = Elasticsearch(fake.url)
    session = driver.wrap(client, {})
    assert not session.owned and session.client is client and session.runtime_client.es is client
    assert session.settings == [] and session.runtime_client.url.startswith("http://127.0.0.1")
    driver.close(session)
    assert client.info()["version"]["number"] == VERSION
    with pytest.raises(vdbc.VdbcConnectionError):
        driver.wrap(client, {"timeoutSeconds": 3})
    client.close()


def plan(kind: vdbc.ResultKind, node: dict[str, Any]) -> Any:
    collection = types.SimpleNamespace(key_field="sku", vector_fields={"v": {}})
    return types.SimpleNamespace(kind=kind, ir=node, collections={"items": collection})


def test_hits_take_the_key_field_score_highlight_and_explanation() -> None:
    scored = {"$type": "KeywordSearch", "collection": "items", "$norm": {"score": {}}, "withVectors": True,
              "highlighted": ["items.title"], "explain": True}
    hits = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"sku": 7, "score": 0.5, "title": "a", "v": [1.0],
                                                        "highlight": {"title": ["<em>a</em>"]},
                                                        "explanation": {"value": 0.5}}])
    assert hits[0].key == 7 and hits[0].score == 0.5 and hits[0].fields == {"title": "a"}
    assert hits[0].vectors == {"v": [1.0]} and hits[0].highlight == {"title": ["<em>a</em>"]}
    assert hits[0].explanation == {"value": 0.5}
    unscored = {"$type": "Scroll", "collection": "items"}
    rows = _adapt(plan(vdbc.ResultKind.ROWS, unscored), [{"sku": 1, "score": 3, "highlight": "x"}])
    assert rows[0].key == 1 and rows[0].score is None and rows[0].fields == {"score": 3, "highlight": "x"}
    shaped = _adapt(plan(vdbc.ResultKind.ROWS, scored), {"hits": [{"sku": 2, "score": 1.0}], "total": 1})
    assert shaped["hits"][0].key == 2 and shaped["total"] == 1
    groups = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"group": "g", "hits": [{"sku": 3, "score": 1}]}])
    assert groups[0]["group"] == "g" and groups[0]["hits"][0].key == 3


@pytest.mark.skipif(not JAR, reason="needs the toolchain (VECDSL_CLI_JAR)")
def test_a_failing_statement_through_the_core_keeps_the_vendor_error(fake: FakeElasticsearch) -> None:
    sys.path.insert(0, str(ROOT / "vdbc-tck"))
    from tcklib.execute import PROGRAMS

    with vdbc.connect(f"vecdsl:elasticsearch:{fake.url}", env=lambda name: SECRET if "PASSWORD" in name else None) as c:
        prepared = c.prepare(PROGRAMS["tck_order"])
        with pytest.raises(vdbc.ExecutionError) as raised:
            prepared.execute()
        error = raised.value
        assert error.code == "VE003" and error.failed_label == "countMissing"
        assert [r.label for r in error.completed] == ["dropItems"]
        cause = error.__cause__
        assert isinstance(cause, vdbc.Error) and isinstance(cause.__cause__, runtime.ElasticsearchFailure)
        vendor = cause.diagnostics[0].vendor
        assert vendor is not None and vendor.code == "HTTP 404 index_not_found_exception"
        assert vendor.message == str(cause.__cause__) and SECRET not in str(error)
        assert prepared.execute("createItems").kind is vdbc.ResultKind.DONE and "items" in fake.indices
        assert prepared.execute("countMissing").value() == 0
        assert c.capabilities().versions().server == VERSION


def cleanup_program(text: str) -> str:
    """The demo up to its seed, then a drop: the demo leaves its collection behind, and a drop needs the collection
    declared in the same program. Run after the demo, so that a recording or a TCK run starts on an empty server (a
    leftover "products" was recorded into elasticsearch_full's list collections)."""
    return text.split("\nseed:")[0] + "\n\ndropProducts: drop products if-exists\n"


@pytest.mark.skipif(not (JAR and SERVER), reason="needs an Elasticsearch server (VECDSL_TEST_ELASTICSEARCH_URL) and "
                                                 "the toolchain")
def test_the_demo_program_through_the_core_on_a_server() -> None:
    text = (ROOT / "spec/conformance/elasticsearch_demo/program.vecDSL").read_text(encoding="utf-8")
    cleanup = cleanup_program(text)
    with vdbc.connect(f"vecdsl:elasticsearch:{SERVER}") as connection:
        try:
            executed = connection.prepare(text).execute()
            assert [h.key for h in executed["similar"].rows()] == [1, 2, 4]
            assert [h.key for h in executed["byId"].rows()] == [1, 2] and executed["remaining"].value() == 3
            assert str(connection.capabilities().versions().server).startswith("9.5")
        finally:
            connection.prepare(cleanup).execute()


def _boost_spec(key: str) -> dict[str, Any]:
    """A spec of the shared result-shape module with one field_value boost (price times 0.01, combine and apply sum)."""
    function = {"name": None, "kind": "field_value", "field": ["price"], "weight": 0.01, "shape": None, "origin": None,
                "scale": None, "offset": None, "rate": None, "when": None}
    return {"offset": None, "limit": 2, "cursor": None, "bounds": None, "score": "similarity",
            "boost": {"functions": [function], "combine": "sum", "apply": "sum"}, "mmr": None, "group": None, "sort": [],
            "withTotal": False, "aggregations": [], "output": ["title"], "exclude": [], "withVectors": False, "keyField": key}

def test_prefetch_stages_and_hybrid_boost(monkeypatch: pytest.MonkeyPatch) -> None:
    """rt.staged returns the stages' _id values in stage order, each once; rt.shape applies a boost to the fused records."""
    answers = [{"hits": {"hits": [{"_id": "4"}, {"_id": "6"}]}}, {"hits": {"hits": [{"_id": "6"}, {"_id": "1"}]}}]
    monkeypatch.setattr(runtime, "_answer", lambda client, index, body, params: answers.pop(0))
    assert runtime.staged(None, "shelf", [{"size": 2}, {"size": 2}]) == ["4", "6", "1"]  # type: ignore[arg-type]
    candidates = [{"id": 1, "score": 0.5, "title": "a", "price": 10}, {"id": 2, "score": 0.4, "title": "b", "price": 100}]
    shaped = runtime.shape(None, candidates, _boost_spec("id"), [])  # type: ignore[arg-type]
    assert [hit["id"] for hit in shaped] == [2, 1] and shaped[0]["score"] == 1.4 and "price" not in shaped[0]


def test_field_limits_are_checked_before_each_write(fake: FakeElasticsearch, monkeypatch: pytest.MonkeyPatch,
                                                                   tmp_path: Path) -> None:
    """the declared field limits (max_items of array_len, max_size of max_size) are checked by the runtime for every
    record before the first request of a write (insert, upsert, update from records, bulk import), defaults included,
    and for the values of an update with set (check_limits); nothing is sent when a record breaks a limit. The messages
    are the Qdrant and Weaviate runtimes'."""
    monkeypatch.setenv("VECDSL_ELASTICSEARCH_PASSWORD", SECRET)
    client = runtime.connect(fake.url)
    limits = {"tags": {"max_items": 2}, "body": {"max_size": 4}}
    assert runtime.write(client, "notes", [{"id": 1, "tags": ["a", "b"], "body": "abcd"}], "id", "create", "insert_count",
                         limits=limits) == {"insert_count": 1}
    sent = len(fake.requests)
    with pytest.raises(ValueError, match="tags has 3 items; at most 2 are allowed"):
        runtime.write(client, "notes", [{"id": 2, "tags": ["a"]}, {"id": 3, "tags": ["a", "b", "c"]}], "id", "create",
                      "insert_count", limits=limits)
    with pytest.raises(ValueError, match="body is larger than 4 bytes"):
        runtime.write(client, "notes", [{"id": 1, "body": "abcé"}], "id", "patch", "update_count", limits=limits)
    with pytest.raises(ValueError, match="body is larger than 4 bytes"):
        runtime.write(client, "notes", [{"id": 5}], "id", "index", "upsert_count", defaults={"body": "longer"}, limits=limits)
    records = tmp_path / "notes.jsonl"
    records.write_text('{"id": 6, "tags": ["a", "b", "c"]}\n', encoding="utf-8", newline="\n")
    with pytest.raises(ValueError, match="tags has 3 items; at most 2 are allowed"):
        runtime.import_file(client, str(records), "notes", "id", "create", "insert_count", limits=limits)
    with pytest.raises(ValueError, match="body is larger than 4 bytes"):
        runtime.check_limits(client, {"body": {"max_size": 4}}, {"body": "abcde"})
    runtime.check_limits(client, {"body": {"max_size": 4}}, {"body": "abcd"})
    assert len(fake.requests) == sent, "a write that breaks a limit sends nothing"
    failure = driver.translate(ValueError("tags has 3 items; at most 2 are allowed"))
    assert failure.code == "VE000" and not failure.transient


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


def test_the_bounds_of_a_hybrid_search_apply_to_the_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """The bounds of a hybrid search drop hits of the selected page; no later record moves up (SEMANTICS.md, ScoreBounds)."""
    hits = [{"_id": str(i), "_score": 1.0 / i, "_source": {"id": i}, "fields": {"g": ["y" if i == 2 else "x"]}} for i in (1, 2, 3)]
    monkeypatch.setattr(runtime, "_send", lambda *_arguments, **_options: {"hits": {"hits": hits}})
    legs = [{"body": {}, "score": {"kind": "relevance"}, "weight": 1.0}] * 2

    def keys(size: int, offset: int, **bounds: float) -> list[int]:
        return [hit["id"] for hit in runtime.hybrid(None, "items", legs, "rrf", 60, size, offset, "id", bounds)]  # type: ignore[arg-type]

    assert keys(2, 0) == [1, 2]
    assert keys(2, 0, max=0.0325) == [2]  # the fused scores are 0.0328, 0.0323 and 0.0317
    assert keys(2, 1, max=0.0325) == [2, 3] and keys(1, 1, min=0.0325) == []

    def groups(size: int, **bounds: float) -> list[Any]:
        found = runtime.hybrid(None, "items", legs, "rrf", 60, size, 0, "id", bounds, group="g", group_size=2)  # type: ignore[arg-type]
        return [(entry["group"], [hit["id"] for hit in entry["hits"]]) for entry in found]

    assert groups(1, max=0.0325) == [("x", [3])] and groups(2, max=0.032) == [("x", [3])]
    total = runtime.hybrid(None, "items", legs, "rrf", 60, 1, 0, "id", {"max": 0.0325}, total=True)  # type: ignore[arg-type]
    assert total == {"hits": [], "total": 2}


def test_the_records_without_a_value_form_the_group_null(monkeypatch: pytest.MonkeyPatch) -> None:
    """The hit of that group has no fields, where the other hits carry the value of the collapse field."""
    hits = [{"_id": str(i), "_score": 1.0 / i, "_source": {"id": i}, **({"fields": {"g": ["x"]}} if i == 1 else {})} for i in (1, 2)]
    grouped = [{**hit, "inner_hits": {"group": {"hits": {"hits": [hit]}}}} for hit in hits]
    monkeypatch.setattr(runtime, "_send", lambda *_arguments, **_options: {"hits": {"hits": grouped}})
    leg = {"body": {}, "score": {"kind": "relevance"}, "weight": 1.0}
    found = runtime.search(None, "items", {"query": {}}, "id", {"kind": "relevance"}, group="g")  # type: ignore[arg-type]
    assert [(entry["group"], [hit["id"] for hit in entry["hits"]]) for entry in found] == [("x", [1]), (None, [2])]
    found = runtime.hybrid(None, "items", [leg, leg], "rrf", 60, 2, 0, "id", {}, group="g", group_size=1)  # type: ignore[arg-type]
    assert [(entry["group"], [hit["id"] for hit in entry["hits"]]) for entry in found] == [("x", [1]), (None, [2])]


def test_the_sort_clauses_order_the_hits_of_the_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """The page is taken by score and then ordered by the sort clauses in a second request (SEMANTICS.md, ResultShape)."""
    hits = [{"_id": str(i), "_score": 1.0 / i, "_source": {"id": i}} for i in (1, 2, 3)]
    sent: list[dict[str, Any]] = []

    def send(_client: Any, _method: str, _path: str, _params: Any, body: dict[str, Any], *_more: Any, **_options: Any) -> dict[str, Any]:
        sent.append(body)
        return {"hits": {"hits": hits if len(sent) == 1 else [hits[2], hits[0]]}}

    monkeypatch.setattr(runtime, "_send", send)
    found = runtime.search(None, "items", {"query": {}, "size": 3}, "id", {"kind": "relevance"}, sort=[{"n": {"order": "asc"}}])  # type: ignore[arg-type]
    assert [hit["id"] for hit in found] == [3, 1, 2]  # a hit that the second request does not return stays, at the end
    assert "sort" not in sent[0] and sent[1] == {"query": {"ids": {"values": ["1", "2", "3"]}}, "sort": [{"n": {"order": "asc"}}], "size": 3, "_source": False}
    sent.clear()
    runtime.search(None, "items", {"query": {}, "size": 3}, "id", {"kind": "relevance"}, sort=[{"_score": {"order": "asc"}}])  # type: ignore[arg-type]
    assert [clause["constant_score"]["boost"] for clause in sent[1]["query"]["bool"]["should"]] == [1.0, 0.5, 1.0 / 3]


def test_an_auto_id_insert_returns_its_keys_in_order(fake: FakeElasticsearch) -> None:
    """The keys come back in the order of the records, and a record that brings one stops the insert before the first request."""
    session = driver.open(f"vecdsl:elasticsearch:{fake.url}", {}, lambda name: None)
    client = session.runtime_client
    records: list[dict[str, Any]] = [{"title": f"t{number}"} for number in range(3)]
    result = runtime.write(client, "notes", records, "id", "create", "insert_count", batch_size=2, auto_id=True)
    keys = result.pop("generated_keys")
    assert result == {"insert_count": 3} and len(set(keys)) == 3 and records[0] == {"title": "t0"}
    assert all(re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", key) for key in keys)
    assert [fake.docs["notes"][key] for key in keys] == [{"id": key, "title": f"t{number}"} for number, key in enumerate(keys)]
    sent = len(fake.requests)
    with pytest.raises(ValueError, match="a record with the key id for an auto-id collection"):
        runtime.write(client, "notes", [{"title": "a"}, {"id": "own"}], "id", "create", "insert_count", auto_id=True)
    assert len(fake.requests) == sent
    driver.close(session)


@pytest.mark.parametrize("key", [1, 471396613845947741])
def test_the_result_shape_clauses_keep_whole_numbers_beyond_2_to_the_53(key: int) -> None:
    """Two neighbours that one 64-bit floating point number stands for stay two groups, two keys and two terms, also under a
    boost; a sum is refused."""
    base = 471396613845947751
    records = [{"id": key + i, "score": 1.0 - i / 10, "n": base + i // 2} for i in range(4)]
    spec: dict[str, Any] = {"offset": None, "limit": 10, "score": "similarity", "keyField": "id", "output": ["n"]}

    def shaped(**clause: Any) -> Any:
        return runtime.shape(None, candidates=records, spec={**spec, **clause}, vectors=[])  # type: ignore[arg-type]

    boost = {"functions": [{"name": "b", "kind": "condition", "when": {"field": ["n"], "op": "eq", "value": base + 1}, "weight": 3.0}]}
    groups = shaped(group={"field": ["n"], "size": 2}, boost=boost)
    assert [group["group"] for group in groups] == [base + 1, base]
    assert [hit["id"] for group in groups for hit in group["hits"]] == [key + 2, key + 3, key, key + 1]
    terms = shaped(aggregations=[{"name": "t", "kind": "terms", "field": ["n"]}, {"name": "m", "kind": "max", "field": ["n"]}])["aggregations"]
    assert terms == {"t": [{"key": base, "count": 2}, {"key": base + 1, "count": 2}], "m": base + 1}
    with pytest.raises(NotImplementedError, match="sum over the field n, which holds whole numbers beyond 9007199254740991"):
        shaped(aggregations=[{"name": "s", "kind": "sum", "field": ["n"]}])
