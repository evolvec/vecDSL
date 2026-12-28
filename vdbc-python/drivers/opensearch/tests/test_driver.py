"""Tests of vecdsl-driver-opensearch on fakes: the SPI parts, the credentials the client sends, the error translation,
the shipped runtime and result-shape module, and one program through the core (with VECDSL_CLI_JAR set) against
`fake_os.FakeOpenSearch`, a small in-memory model of the REST API (no OpenSearch engine is needed).
Against a server when VECDSL_TEST_OPENSEARCH_URL names one (for example http://127.0.0.1:9201, the compose file's port,
with the password of user admin in VECDSL_OPENSEARCH_PASSWORD)."""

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

import vecdsl_opensearch_runtime as runtime
import vecdsl_shapes
from vecdsl import vdbc
from vecdsl_driver_opensearch import SUPPORTED, _adapt, driver

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_os import VERSION, FakeOpenSearch  # noqa: E402

ROOT = Path(__file__).resolve().parents[4]
GENERATORS = ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator"
GENERATOR = GENERATORS / "opensearch"
JAR = os.environ.get("VECDSL_CLI_JAR")
SERVER = os.environ.get("VECDSL_TEST_OPENSEARCH_URL")
SECRET = "s3cr3t-Pass-value!"


@pytest.fixture()
def fake() -> Iterator[FakeOpenSearch]:
    server = FakeOpenSearch()
    try:
        yield server
    finally:
        server.close()


def test_descriptor_and_features() -> None:
    descriptor = driver.descriptor()
    assert descriptor.vendor == "opensearch" and descriptor.vdbc_version == "0.1"
    assert descriptor.sdk.package == "opensearch-py" and descriptor.sdk.supported == SUPPORTED == runtime.requirement()
    assert descriptor.conformance is vdbc.Conformance.EXECUTE
    features = driver.features()
    assert features.transactions == "none" and features.streaming is False and features.native_score is False
    assert features.cancel is False and features.timeout == "core" and features.async_style == "executor"
    assert features.session_settings == () and features.windowed_totals is False
    for url in ("vecdsl:opensearch:http://127.0.0.1:9201", "vecdsl:opensearch:https://search.example:443"):
        assert driver.accepts(url), url
    for url in ("vecdsl:opensearch:", "vecdsl:opensearch:127.0.0.1:9201", "vecdsl:opensearch:http://",
                "vecdsl:elasticsearch:http://127.0.0.1:9200", "vecdsl:qdrant::memory:"):
        assert not driver.accepts(url), url


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_runtime_and_shapes_are_the_generators_with_the_pinned_range() -> None:
    template = (GENERATOR / "python" / "vecdsl_opensearch_runtime.py").read_text(encoding="utf-8")
    properties = dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", (GENERATOR / "opensearch.properties").read_text(
        encoding="utf-8"), re.M))
    expected = re.sub(r"\{\{([\w.]+)\}\}", lambda m: properties[m.group(1)], template)
    assert Path(runtime.__file__).read_text(encoding="utf-8") == expected
    shapes = (GENERATORS / "common" / "shapes" / "python" / "vecdsl_shapes.py").read_text(encoding="utf-8")
    assert Path(vecdsl_shapes.__file__).read_text(encoding="utf-8") == shapes


def test_credentials_come_from_the_resolver_and_are_never_echoed(fake: FakeOpenSearch) -> None:
    url = f"vecdsl:opensearch:{fake.url}"
    seen: list[str] = []

    def resolver(name: str) -> str | None:
        seen.append(name)
        return SECRET if name == "MY_PASSWORD" else None

    session = driver.open(url, {"passwordEnv": "MY_PASSWORD", "user": "reader"}, resolver)
    assert driver.is_valid(session) and driver.server_version(session) == VERSION
    assert seen == ["MY_PASSWORD"]  # the user is the option's, so VECDSL_OPENSEARCH_USER is not read
    sent = fake.requests[-1][2]
    assert sent == "Basic " + base64.b64encode(f"reader:{SECRET}".encode()).decode()
    driver.close(session)
    named: list[str] = []

    def default_resolver(name: str) -> str | None:
        named.append(name)
        return SECRET if "PASSWORD" in name else None

    default_user = driver.open(url, {}, default_resolver)
    driver.server_version(default_user)
    assert named == ["VECDSL_OPENSEARCH_PASSWORD", "VECDSL_OPENSEARCH_USER"]
    assert fake.requests[-1][2] == "Basic " + base64.b64encode(f"admin:{SECRET}".encode()).decode()
    driver.close(default_user)
    anonymous = driver.open(url, {}, lambda name: None)
    driver.server_version(anonymous)
    assert fake.requests[-1][2] is None  # an unset variable means no credential
    driver.close(anonymous)
    for bad_url, options in ((url, {"unknown": 1}), (url, {"apiKeyEnv": "K"}), ("vecdsl:opensearch:", {}),
                             ("vecdsl:opensearch:http://reader@127.0.0.1:9201", {})):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            driver.open(bad_url, options, os.environ.get)
        assert raised.value.code == "VN000"
    for refused in (lambda: vdbc.connect(url, options={"password": SECRET}),
                    lambda: vdbc.connect(f"vecdsl:opensearch:http://admin:{SECRET}@127.0.0.1:9201")):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            refused()
        assert raised.value.code == "VN002" and SECRET not in str(raised.value)


def test_timeout_option_reaches_the_runtime_client(fake: FakeOpenSearch) -> None:
    session = driver.open(f"vecdsl:opensearch:{fake.url}", {"timeoutSeconds": 7}, lambda name: None)
    assert session.runtime_client.timeout == 7.0 and session.runtime_client.os is session.client
    assert session.runtime_client.url == fake.url
    driver.close(session)


def test_translate_by_status_and_error_type(fake: FakeOpenSearch) -> None:
    session = driver.open(f"vecdsl:opensearch:{fake.url}", {}, lambda name: SECRET)
    client = session.runtime_client
    expected = {404: ("VE003", False), 409: ("VE002", False), 400: ("VE002", False), 429: ("VE001", True),
                503: ("VE001", True), 401: ("VN000", True), 500: ("VE000", False)}
    for status, (code, transient) in expected.items():
        with pytest.raises(runtime.OpenSearchFailure) as raised:
            runtime.request(client, "GET", f"/_status/{status}")
        failure = driver.translate(raised.value)
        assert (failure.code, failure.transient) == (code, transient), status
        assert failure.vendor_code is not None and failure.vendor_code.startswith(f"HTTP {status}")
        assert failure.vendor_message == str(raised.value) and SECRET not in failure.vendor_message
    with pytest.raises(runtime.OpenSearchFailure) as missing:
        runtime.request(client, "POST", "/nowhere/_count", body={"query": {"match_all": {}}})
    assert driver.translate(missing.value).vendor_code == "HTTP 404 index_not_found_exception"
    driver.close(session)
    gone = driver.open("vecdsl:opensearch:http://127.0.0.1:9", {"timeoutSeconds": 5}, lambda name: SECRET)
    assert not driver.is_valid(gone)
    with pytest.raises(runtime.OpenSearchFailure) as refused:
        runtime.request(gone.runtime_client, "GET", "/")
    failure = driver.translate(refused.value)
    # a refusal, or a timeout where the port is slow to refuse (about 2 s on Windows); never dependent on its speed
    assert failure.code in ("VN000", "VT000") and failure.transient and SECRET not in failure.vendor_message
    driver.close(gone)
    assert driver.translate(KeyError("environment variable X is not set")).code == "VE003"
    assert driver.translate(TimeoutError("index products did not reach health green")).code == "VT000"
    assert driver.translate(RuntimeError("other")).code == "VE000"


def test_wrap_changes_nothing_and_leaves_the_client_open(fake: FakeOpenSearch) -> None:
    from opensearchpy import OpenSearch

    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        driver.wrap(object(), {})
    assert raised.value.code == "VN004"
    client = OpenSearch(hosts=[fake.url])
    session = driver.wrap(client, {})
    assert not session.owned and session.client is client and session.runtime_client.os is client
    assert session.settings == [] and session.runtime_client.url.startswith("http://127.0.0.1")
    driver.close(session)
    assert client.info()["version"]["number"] == VERSION
    with pytest.raises(vdbc.VdbcConnectionError):
        driver.wrap(client, {"timeoutSeconds": 3})
    again = driver.wrap(client, {})
    assert driver.is_valid(again)
    client.close()  # opensearch-py would answer again on its next request; isValid reads the closed mark first
    assert not driver.is_valid(again)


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


def test_a_shape_of_the_shared_module_gives_the_same_record_form() -> None:
    """The runtime's `shape` hands candidates to vecdsl_shapes, which projects records of the runtime's own form
    (key field, score, fields), so the driver's hit adaptation applies to them unchanged."""
    candidates = [{"sku": 1, "score": 0.9, "title": "a", "v": [1.0, 0.0]},
                  {"sku": 2, "score": 0.4, "title": "b", "v": [0.0, 1.0]}]
    spec = {"keyField": "sku", "limit": 1, "withTotal": True}
    shaped = runtime.shape(None, candidates, spec, ["v"])
    hits = _adapt(plan(vdbc.ResultKind.ROWS, {"$type": "HybridSearch", "collection": "items", "$norm": {"score": {}}}),
                  shaped)
    assert shaped["total"] == 2 and hits["hits"][0].key == 1 and hits["hits"][0].fields == {"title": "a"}


@pytest.mark.skipif(not JAR, reason="needs the toolchain (VECDSL_CLI_JAR)")
def test_a_failing_statement_through_the_core_keeps_the_vendor_error(fake: FakeOpenSearch) -> None:
    sys.path.insert(0, str(ROOT / "vdbc-tck"))
    from tcklib.execute import PROGRAMS

    with vdbc.connect(f"vecdsl:opensearch:{fake.url}", env=lambda name: SECRET if "PASSWORD" in name else None) as c:
        prepared = c.prepare(PROGRAMS["tck_order"])
        with pytest.raises(vdbc.ExecutionError) as raised:
            prepared.execute()
        error = raised.value
        assert error.code == "VE003" and error.failed_label == "countMissing"
        assert [r.label for r in error.completed] == ["dropItems"]
        cause = error.__cause__
        assert isinstance(cause, vdbc.Error) and isinstance(cause.__cause__, runtime.OpenSearchFailure)
        vendor = cause.diagnostics[0].vendor
        assert vendor is not None and vendor.code == "HTTP 404 index_not_found_exception"
        assert vendor.message == str(cause.__cause__) and SECRET not in str(error)
        assert prepared.execute("createItems").kind is vdbc.ResultKind.DONE and "items" in fake.indices
        assert prepared.execute("countMissing").value() == 0
        assert c.capabilities().versions().server == VERSION


@pytest.mark.skipif(not JAR, reason="needs the toolchain (VECDSL_CLI_JAR)")
def test_a_program_that_imports_the_shared_module_loads(fake: FakeOpenSearch) -> None:
    """opensearch_demo's generated module holds vecdsl_shapes.py next to the runtime: the core checks it against the
    installed module this driver ships instead of counting it as a second program."""
    text = (ROOT / "spec/conformance/opensearch_demo/program.vecDSL").read_text(encoding="utf-8")
    with vdbc.connect(f"vecdsl:opensearch:{fake.url}", env=lambda name: None) as connection:
        prepared = connection.prepare(text)
        try:
            prepared.execute()
        except vdbc.Error as error:
            assert error.code != "VI000", str(error)  # the fake model ends the demo somewhere; loading worked


def cleanup_program(text: str) -> str:
    """The demo up to its seed, then a drop: the demo leaves its collection behind, and a drop needs the collection
    declared in the same program. Run after the demo, so that a recording or a TCK run starts on an empty server."""
    return text.split("\nseed:")[0] + "\n\ndropProducts: drop products if-exists\n"


@pytest.mark.skipif(not (JAR and SERVER), reason="needs an OpenSearch server (VECDSL_TEST_OPENSEARCH_URL) and "
                                                 "the toolchain")
def test_the_demo_program_through_the_core_on_a_server() -> None:
    text = (ROOT / "spec/conformance/opensearch_demo/program.vecDSL").read_text(encoding="utf-8")
    cleanup = cleanup_program(text)
    with vdbc.connect(f"vecdsl:opensearch:{SERVER}") as connection:
        try:
            executed = connection.prepare(text).execute()
            assert [h.key for h in executed["similar"].rows()][:1] == [1]
            assert str(connection.capabilities().versions().server).startswith("3.9")
        finally:
            connection.prepare(cleanup).execute()


def test_prefetch_stages(monkeypatch: pytest.MonkeyPatch) -> None:
    """rt.staged returns the stages' _id values in stage order, each once (the search filters on them with an ids query)."""
    answers = [{"hits": {"hits": [{"_id": "4"}, {"_id": "6"}]}}, {"hits": {"hits": [{"_id": "6"}, {"_id": "1"}]}}]
    monkeypatch.setattr(runtime, "_answer", lambda client, index, body, params: answers.pop(0))
    assert runtime.staged(None, "shelf", [{"size": 2}, {"size": 2}]) == ["4", "6", "1"]  # type: ignore[arg-type]


def test_field_limits_are_checked_before_each_write(fake: FakeOpenSearch, monkeypatch: pytest.MonkeyPatch,
                                                                   tmp_path: Path) -> None:
    """the declared field limits (max_items of array_len, max_size of max_size) are checked by the runtime for every
    record before the first request of a write (insert, upsert, update from records, bulk import), defaults included,
    and for the values of an update with set (check_limits); nothing is sent when a record breaks a limit. The messages
    are the Qdrant and Weaviate runtimes'."""
    monkeypatch.setenv("VECDSL_OPENSEARCH_PASSWORD", SECRET)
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


def test_the_records_without_a_value_form_the_group_null(monkeypatch: pytest.MonkeyPatch) -> None:
    """The hit of that group has no fields, where the other hits carry the value of the collapse field."""
    hits = [{"_id": str(i), "_score": 1.0 / i, "_source": {"id": i}, **({"fields": {"g": ["x"]}} if i == 1 else {})} for i in (1, 2)]
    grouped = [{**hit, "inner_hits": {"group": {"hits": {"hits": [hit]}}}} for hit in hits]
    monkeypatch.setattr(runtime, "_send", lambda *_arguments, **_options: {"hits": {"hits": grouped}})
    found = runtime.search(None, "items", {"query": {}}, "id", {"kind": "relevance"}, group="g")  # type: ignore[arg-type]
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


def test_an_auto_id_insert_returns_its_keys_in_order(fake: FakeOpenSearch) -> None:
    """The keys come back in the order of the records, and a record that brings one stops the insert before the first request."""
    session = driver.open(f"vecdsl:opensearch:{fake.url}", {}, lambda name: None)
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
