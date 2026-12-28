"""Tests of vecdsl-driver-mongodb on fakes: the SPI parts, the URL and the credentials the client receives, the error
translation, the shipped runtime and result-shape module, the visibility waits of the runtime (D26), and programs
through the core (with VECDSL_CLI_JAR set) against `fake_mongo.FakeMongoClient`, a small in-memory model of the database
commands and of mongot's lag (no MongoDB engine is needed). Against a server when
VECDSL_TEST_MONGODB_URL names one (for example mongodb://127.0.0.1:27017/?directConnection=true, the compose file's
port, with the root user in VECDSL_MONGODB_USER and its password in VECDSL_MONGODB_PASSWORD)."""

from __future__ import annotations

import os
import re
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pymongo
import pytest
from pymongo.errors import (DuplicateKeyError, ExecutionTimeout, InvalidOperation, NetworkTimeout, OperationFailure,
                            ServerSelectionTimeoutError)

import vecdsl_mongodb_runtime as runtime
import vecdsl_shapes
from vecdsl import vdbc
from vecdsl_driver_mongodb import SUPPORTED, VISIBILITY, _adapt, driver

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_mongo import VERSION, FakeMongoClient  # noqa: E402

ROOT = Path(__file__).resolve().parents[4]
GENERATORS = ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator"
GENERATOR = GENERATORS / "mongodb"
JAR = os.environ.get("VECDSL_CLI_JAR")
SERVER = os.environ.get("VECDSL_TEST_MONGODB_URL")
SECRET = "s3cr3t-Mongo-value!"
URL = "vecdsl:mongodb:mongodb://127.0.0.1:27017/?directConnection=true"


@pytest.fixture()
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[FakeMongoClient]]:
    """Every MongoClient the driver builds is a FakeMongoClient; the list holds them in order."""
    made: list[FakeMongoClient] = []

    def build(host: Any = None, **settings: Any) -> FakeMongoClient:
        client = FakeMongoClient(host, **settings)
        made.append(client)
        return client

    monkeypatch.setattr(pymongo, "MongoClient", build)
    yield made


def test_descriptor_and_features() -> None:
    descriptor = driver.descriptor()
    assert descriptor.vendor == "mongodb" and descriptor.vdbc_version == "0.1"
    assert descriptor.sdk.package == "pymongo" and descriptor.sdk.supported == SUPPORTED == runtime.requirement()
    assert descriptor.conformance is vdbc.Conformance.EXECUTE
    features = driver.features()
    assert features.transactions == "none" and features.streaming is False and features.native_score is False
    assert features.cancel is False and features.timeout == "core" and features.async_style == "executor"
    assert features.session_settings == () and features.windowed_totals is True
    for url in (URL, "vecdsl:mongodb:mongodb://db.example:27018/", "vecdsl:mongodb:mongodb+srv://cluster.example"):
        assert driver.accepts(url), url
    for url in ("vecdsl:mongodb:", "vecdsl:mongodb:127.0.0.1:27017", "vecdsl:mongodb:mongodb://",
                "vecdsl:redis:redis://127.0.0.1:6379", "vecdsl:qdrant::memory:"):
        assert not driver.accepts(url), url


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_runtime_and_shapes_are_the_generators_with_the_pinned_range() -> None:
    template = (GENERATOR / "python" / "vecdsl_mongodb_runtime.py").read_text(encoding="utf-8")
    properties = dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", (GENERATOR / "mongodb.properties").read_text(
        encoding="utf-8"), re.M))
    expected = re.sub(r"\{\{([\w.]+)\}\}", lambda m: properties[m.group(1)], template)
    assert Path(runtime.__file__).read_text(encoding="utf-8") == expected
    shapes = (GENERATORS / "common" / "shapes" / "python" / "vecdsl_shapes.py").read_text(encoding="utf-8")
    assert Path(vecdsl_shapes.__file__).read_text(encoding="utf-8") == shapes
    assert runtime.requirement() == f"pymongo>={properties['sdk.python.min']},<{properties['sdk.python.max']}"


def test_credentials_come_from_the_resolver_and_are_never_echoed(fake: list[FakeMongoClient]) -> None:
    seen: list[str] = []

    def resolver(name: str) -> str | None:
        seen.append(name)
        return SECRET if name == "MY_PASSWORD" else None

    session = driver.open(URL, {"passwordEnv": "MY_PASSWORD", "user": "reader", "timeoutSeconds": 7}, resolver)
    client = fake[-1]
    assert seen == ["MY_PASSWORD"]  # the user is the option's, so VECDSL_MONGODB_USER is not read
    assert client.host_given == "mongodb://127.0.0.1:27017/?directConnection=true"
    assert client.settings == {"serverSelectionTimeoutMS": 7000, "connectTimeoutMS": 7000, "socketTimeoutMS": 7000,
                               "appname": "vecdsl", "username": "reader", "password": SECRET, "authSource": "admin"}
    assert client.commands[0] == ("admin", {"ping": 1})  # one ping at connect
    assert driver.is_valid(session) and driver.server_version(session) == VERSION
    assert session.runtime_client.mongo is client and session.runtime_client.timeout_seconds == 7.0
    driver.close(session)
    assert client.closed and not driver.is_valid(session)
    named: list[str] = []

    def default_resolver(name: str) -> str | None:
        named.append(name)
        return {"VECDSL_MONGODB_USER": "root", "VECDSL_MONGODB_PASSWORD": SECRET}.get(name)

    root = driver.open(URL, {}, default_resolver)
    assert named == ["VECDSL_MONGODB_USER", "VECDSL_MONGODB_PASSWORD"]
    assert fake[-1].settings["username"] == "root" and fake[-1].settings["password"] == SECRET
    driver.close(root)
    anonymous = driver.open(URL, {}, lambda name: None)
    assert "username" not in fake[-1].settings and "password" not in fake[-1].settings  # unset: no credential
    driver.close(anonymous)
    with pytest.raises(vdbc.VdbcConnectionError) as missing:
        driver.open(URL, {"user": "reader"}, lambda name: None)
    assert missing.value.code == "VN000" and "VECDSL_MONGODB_PASSWORD" in str(missing.value)
    for bad_url, options in ((URL, {"unknown": 1}), (URL, {"authSource": "other"}), ("vecdsl:mongodb:", {}),
                             ("vecdsl:mongodb:mongodb://reader@127.0.0.1:27017/", {}),
                             ("vecdsl:mongodb:mongodb+srv://cluster.example/", {}),
                             ("vecdsl:mongodb:mongodb://127.0.0.1:27017/vecdsl", {}),
                             ("vecdsl:mongodb:mongodb://127.0.0.1:port/", {})):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            driver.open(bad_url, options, os.environ.get)
        assert raised.value.code == "VN000", bad_url
    for refused in (lambda: vdbc.connect(URL, options={"password": SECRET}),
                    lambda: vdbc.connect(f"vecdsl:mongodb:mongodb://root:{SECRET}@127.0.0.1:27017/")):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            refused()
        assert raised.value.code == "VN002" and SECRET not in str(raised.value)


def test_a_server_that_does_not_answer_is_a_connect_error(fake: list[FakeMongoClient], monkeypatch: pytest.MonkeyPatch
                                                          ) -> None:
    def refuse(self: Any, document: Any, session: Any = None, **_: Any) -> Any:
        raise ServerSelectionTimeoutError("127.0.0.1:9: [Errno 111] Connection refused")

    from fake_mongo import FakeDatabase
    monkeypatch.setattr(FakeDatabase, "command", refuse)
    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        driver.open("vecdsl:mongodb:mongodb://127.0.0.1:9/", {}, lambda name: SECRET)
    assert raised.value.code == "VN000" and SECRET not in str(raised.value) and fake[-1].closed


def test_translate_by_server_code() -> None:
    def failure(code: int, name: str) -> BaseException:
        try:
            try:
                raise OperationFailure(f"{name} happened", code, {"code": code, "codeName": name, "errmsg": "x"})
            except OperationFailure as error:
                raise runtime.MongodbFailure(f"insert failed: {name}") from error
        except runtime.MongodbFailure as wrapped:
            return wrapped

    expected = {(11000, "DuplicateKey"): ("VE002", False), (48, "NamespaceExists"): ("VE002", False),
                (26, "NamespaceNotFound"): ("VE003", False), (27, "IndexNotFound"): ("VE003", False),
                (18, "AuthenticationFailed"): ("VN000", True), (13, "Unauthorized"): ("VN000", True),
                (50, "MaxTimeMSExpired"): ("VT000", True), (189, "PrimarySteppedDown"): ("VE001", True),
                (121, "DocumentValidationFailure"): ("VE000", False)}
    for (code, name), (vdbc_code, transient) in expected.items():
        error = failure(code, name)
        translated = driver.translate(error)
        assert (translated.code, translated.transient) == (vdbc_code, transient), name
        assert translated.vendor_code == f"{code} {name}" and translated.vendor_message == str(error)
    assert driver.translate(DuplicateKeyError("E11000", 11000, {"code": 11000})).code == "VE002"
    assert driver.translate(ServerSelectionTimeoutError("no servers")).code == "VN000"
    assert driver.translate(NetworkTimeout("timed out")).code == "VT000"
    assert driver.translate(ExecutionTimeout("operation exceeded time limit", 50)).code == "VT000"
    assert driver.translate(InvalidOperation("Cannot use MongoClient after close")).code == "VN001"
    waited = driver.translate(TimeoutError("search index embedding_index of vecdsl.items did not show the write"))
    assert (waited.code, waited.transient, waited.vendor_code) == ("VT000", True, VISIBILITY)  # D26
    assert driver.translate(runtime.MongodbFailure("2 records of the insert into vecdsl.items already exist")).code \
        == "VE002"
    assert driver.translate(KeyError("environment variable X is not set")).code == "VE003"
    assert driver.translate(RuntimeError("other")).code == "VE000"


def test_wrap_changes_nothing_and_leaves_the_client_open() -> None:
    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        driver.wrap(object(), {})
    assert raised.value.code == "VN004"
    client = FakeMongoClient("mongodb://127.0.0.1:27017/")
    session = driver.wrap(client, {})
    assert not session.owned and session.client is client and session.runtime_client.mongo is client
    assert session.settings == [] and client.commands == []
    driver.close(session)
    assert not client.closed and driver.is_valid(driver.wrap(client, {}))
    with pytest.raises(vdbc.VdbcConnectionError):
        driver.wrap(client, {"timeoutSeconds": 3})
    client.close()
    assert not driver.is_valid(driver.wrap(client, {}))


def test_every_write_waits_until_mongot_shows_it() -> None:
    """D26: the runtime polls each search index after a write until it shows the stamped documents, and after a delete
    until the keys are gone; a wait past its limit is a TimeoutError, which the driver reports as VT000."""
    client = FakeMongoClient()
    adopted = types.SimpleNamespace(mongo=client, url="fake", timeout_seconds=30)
    runtime.command(adopted, "vecdsl", {"create": "items"})
    runtime.command(adopted, "vecdsl", {"createSearchIndexes": "items", "indexes": [
        {"name": "v_index", "type": "vectorSearch", "definition": {"fields": []}}]})
    probes = {"probes": [{"index": "v_index", "kind": "vector", "path": "v", "dims": 2}], "timeout_seconds": 5}
    client.lag = 3
    before = client.polls
    written = runtime.write(adopted, "vecdsl", "items", [{"id": 1, "v": [1.0, 0.0]}, {"id": 2, "v": [0.0, 1.0]}],
                            "id", "insert", "insert_count", vectors=["v"], visible=probes)
    assert written == {"insert_count": 2} and client.polls - before >= 4  # three polls behind, then it shows them
    before = client.polls
    runtime.delete(adopted, "vecdsl", "items", {"_id": {"$in": [1]}}, visible=probes)
    assert client.polls - before >= 4
    client.lag = 10 ** 6
    with pytest.raises(TimeoutError) as late:
        runtime.write(adopted, "vecdsl", "items", [{"id": 3, "v": [1.0, 1.0]}], "id", "insert", "insert_count",
                      vectors=["v"], visible={**probes, "timeout_seconds": 0.6})
    assert driver.translate(late.value).vendor_code == VISIBILITY


def test_an_updated_search_index_is_awaited_on_its_new_definition() -> None:
    """D26: after updateSearchIndex the old index stays READY and queryable; update_search_index waits until mongot
    lists the new definition (latestDefinitionVersion advances), so the await_index after it sees the new index."""
    client = FakeMongoClient()
    adopted = types.SimpleNamespace(mongo=client, url="fake", timeout_seconds=30)
    runtime.command(adopted, "vecdsl", {"create": "items"})
    runtime.ensure_search_index(adopted, "vecdsl", "items", "v_index", "vectorSearch", {"fields": [{"path": "a"}]})
    client.definition_lag = 3
    runtime.update_search_index(adopted, "vecdsl", "items", "v_index", {"fields": [{"path": "b"}]}, 5)
    listed = runtime._aggregate(adopted, "vecdsl", "items", [{"$listSearchIndexes": {"name": "v_index"}}])
    assert listed[0]["latestDefinitionVersion"] == {"version": 1}
    assert listed[0]["latestDefinition"] == {"fields": [{"path": "b"}]}
    assert runtime.await_index(adopted, "vecdsl", "items", "v_index", 5) == "READY"
    client.definition_lag = 3
    runtime.ensure_search_index(adopted, "vecdsl", "items", "v_index", "vectorSearch", {"fields": [{"path": "c"}]})
    listed = runtime._aggregate(adopted, "vecdsl", "items", [{"$listSearchIndexes": {"name": "v_index"}}])
    assert listed[0]["latestDefinitionVersion"] == {"version": 2}
    client.definition_lag = 10 ** 6
    with pytest.raises(TimeoutError):
        runtime.update_search_index(adopted, "vecdsl", "items", "v_index", {"fields": [{"path": "d"}]}, 0.6)


def plan(kind: vdbc.ResultKind, node: dict[str, Any]) -> Any:
    collection = types.SimpleNamespace(key_field="sku", vector_fields={"v": {}})
    return types.SimpleNamespace(kind=kind, ir=node, collections={"items": collection})


def test_hits_take_the_key_field_score_highlights_and_explanation() -> None:
    scored = {"$type": "KeywordSearch", "collection": "items", "$norm": {"score": {}}, "withVectors": True,
              "highlighted": ["items.title"], "explain": True}
    mongot = [{"path": "title", "texts": [{"value": "a", "type": "hit"}], "score": 1.0}]
    hits = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"sku": 7, "score": 0.5, "title": "a", "v": [1.0],
                                                        "highlights": mongot, "explanation": {"value": 0.5}}])
    assert hits[0].key == 7 and hits[0].score == 0.5 and hits[0].fields == {"title": "a"}
    assert hits[0].vectors == {"v": [1.0]} and hits[0].highlight == mongot and hits[0].explanation == {"value": 0.5}
    shaped_highlight = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"sku": 8, "score": 0.1, "highlight": mongot}])
    assert shaped_highlight[0].highlight == mongot and shaped_highlight[0].fields == {}
    unscored = {"$type": "Scroll", "collection": "items"}
    rows = _adapt(plan(vdbc.ResultKind.ROWS, unscored), [{"sku": 1, "score": 3, "highlights": "x"}])
    assert rows[0].key == 1 and rows[0].score is None and rows[0].fields == {"score": 3, "highlights": "x"}
    shaped = _adapt(plan(vdbc.ResultKind.ROWS, scored), {"hits": [{"sku": 2, "score": 1.0}], "total": 1})
    assert shaped["hits"][0].key == 2 and shaped["total"] == 1
    groups = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"group": "g", "hits": [{"sku": 3, "score": 1}]}])
    assert groups[0]["group"] == "g" and groups[0]["hits"][0].key == 3
    batch = types.SimpleNamespace(kind=vdbc.ResultKind.BATCH, collections=plan(vdbc.ResultKind.ROWS, {}).collections,
                                  ir={"$type": "BatchQuery", "queries": [{"$type": "Count"}, unscored]})
    adapted = _adapt(batch, [5, [{"sku": 4}]])
    assert adapted[0] == 5 and adapted[1][0].key == 4


@pytest.mark.skipif(not JAR, reason="needs the toolchain (VECDSL_CLI_JAR)")
def test_programs_through_the_core_on_the_fake(fake: list[FakeMongoClient]) -> None:
    """tck_order through the core: drop, count and create reach the fake as the generated commands. MongoDB answers a
    count of a missing collection with 0, unlike the other targets."""
    sys.path.insert(0, str(ROOT / "vdbc-tck"))
    from tcklib.execute import PROGRAMS

    with vdbc.connect(URL, env=lambda name: None) as connection:
        prepared = connection.prepare(PROGRAMS["tck_order"])
        executed = prepared.execute()
        assert executed["countMissing"].value() == 0
        client = fake[-1]
        verbs = [next(iter(document)) for _, document in client.commands]
        assert verbs[:3] == ["ping", "drop", "listCollections"] and "createSearchIndexes" in verbs
        assert "items" in client.databases["vecdsl"]
        assert connection.capabilities().versions().server == VERSION


@pytest.mark.skipif(not JAR, reason="needs the toolchain (VECDSL_CLI_JAR)")
def test_a_program_that_imports_the_shared_module_loads(fake: list[FakeMongoClient]) -> None:
    """mongodb_demo's generated module holds vecdsl_shapes.py next to the runtime: the core checks it against the
    installed module this driver ships instead of counting it as a second program."""
    text = (ROOT / "spec/conformance/mongodb_demo/program.vecDSL").read_text(encoding="utf-8")
    with vdbc.connect(URL, env=lambda name: None) as connection:
        prepared = connection.prepare(text)
        try:
            prepared.execute()
        except vdbc.Error as error:
            assert error.code != "VI000", str(error)  # the fake model ends the demo somewhere; loading worked


@pytest.mark.skipif(not (JAR and SERVER), reason="needs a MongoDB server with mongot (VECDSL_TEST_MONGODB_URL) and "
                                                 "the toolchain")
def test_the_demo_program_through_the_core_on_a_server() -> None:
    text = (ROOT / "spec/conformance/mongodb_demo/program.vecDSL").read_text(encoding="utf-8")
    cleanup = text.split("\nseed:")[0] + "\n\ndropProducts: drop products if-exists\n"
    with vdbc.connect(f"vecdsl:mongodb:{SERVER}") as connection:
        try:
            executed = connection.prepare(text).execute()
            assert [h.key for h in executed["similar"].rows()][:1] == [1]
            assert str(connection.capabilities().versions().server).startswith("9.0")
        finally:
            connection.prepare(cleanup).execute()


def test_hybrid_marks_and_prefetch_stages(monkeypatch: pytest.MonkeyPatch) -> None:
    """The runtime fusion keeps the first leg's highlights and lists each leg's score details (null for a leg without them);
    prefetch stages restrict the first stage of the search to their _id values, in stage order, each once."""
    vector = [{"id": 1, "score": 0.9, "title": "a"}, {"id": 2, "score": 0.5, "title": "b"}]
    keyword = [{"id": 2, "score": 3.0, "title": "b", "highlights": [{"path": "title"}], "explanation": {"value": 3.0}}]
    seen: list[Any] = []

    def aggregate(client: Any, database: str, collection: str, pipeline: Any, options: Any = None, session: Any = None) -> Any:
        seen.append(pipeline)
        first = pipeline[0]
        if "$search" in first:
            return [dict(document) for document in keyword]
        if first.get("$vectorSearch", {}).get("limit") == 9:
            return [{"_id": 4}, {"_id": 6}, {"_id": 4}]
        return [dict(document) for document in vector]

    monkeypatch.setattr(runtime, "_aggregate", aggregate)
    legs = [{"pipeline": [{"$vectorSearch": {"limit": 6}}], "weight": 1}, {"pipeline": [{"$search": {}}], "weight": 1}]
    fused = runtime.hybrid(None, "db", "c", legs, "rrf", 60, 3, 0, "id", explain=True)  # type: ignore[arg-type]
    assert [record["id"] for record in fused] == [2, 1]
    assert fused[0]["highlights"] == [{"path": "title"}] and fused[0]["explanation"] == [None, {"value": 3}]
    assert fused[1]["explanation"] == [None, None] and "highlights" not in fused[1]
    stages = [{"pipeline": [{"$vectorSearch": {"limit": 9}}, {"$project": {"_id": 1}}]}]
    runtime.aggregate(None, "db", "c", [{"$vectorSearch": {"limit": 2, "filter": {"genre": "x"}}}], key="id",  # type: ignore[arg-type]
                      stages=stages)
    assert seen[-1][0]["$vectorSearch"]["filter"] == {"$and": [{"genre": "x"}, {"_id": {"$in": [4, 6]}}]}


FL1_CASES = [
    ({"body": {"max_size": 4}}, "\u00e9\u00e9", None),
    ({"body": {"max_size": 4}}, "\u00e9\u00e9\u00e9", "body is larger than 4 bytes"),
    ({"body": {"max_size": 4}}, "abc\u00e9", "body is larger than 4 bytes"),
    ({"body": {"max_size": 4}}, "abcd", None),
]


@pytest.mark.parametrize(("limits", "value", "message"), FL1_CASES)
def test_the_field_limit_helper_at_a_multi_byte_boundary(limits: dict[str, Any], value: str,
                                                                      message: str | None) -> None:
    """max_size counts UTF-8 bytes ("\u00e9\u00e9" is 2 characters in 4 bytes, "\u00e9\u00e9\u00e9" 3 characters
    in 6 bytes); the messages are the Qdrant runtime's."""
    if message is None:
        runtime.check_limits(None, limits, {"body": value})
    else:
        with pytest.raises(ValueError, match=message):
            runtime.check_limits(None, limits, {"body": value})


def test_the_bounds_of_a_hybrid_search_apply_to_the_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """The bounds of a hybrid search drop hits of the selected page; no later record moves up (SEMANTICS.md, ScoreBounds)."""
    monkeypatch.setattr(runtime, "_aggregate", lambda *_arguments, **_options: [{"id": i, "score": 1.0 / i} for i in (1, 2, 3)])
    legs = [{"pipeline": [], "weight": 1}] * 2

    def keys(size: int, offset: int, **bounds: float) -> list[int]:
        return [hit["id"] for hit in runtime.hybrid(None, "db", "c", legs, "rrf", 60, size, offset, "id", bounds)]  # type: ignore[arg-type]

    assert keys(2, 0) == [1, 2]
    assert keys(2, 0, max=0.0325) == [2]  # the fused scores are 0.0328, 0.0323 and 0.0317
    assert keys(2, 1, max=0.0325) == [2, 3] and keys(1, 1, min=0.0325) == []


def test_an_auto_id_insert_returns_its_keys_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """The keys come back in the order of the records, and a record that brings one stops the insert before the first request."""
    sent: list[dict[str, Any]] = []
    client = types.SimpleNamespace(mongo={"shop": types.SimpleNamespace(command=lambda command, **_options: sent.append(command) or {"n": len(command["documents"])})})
    monkeypatch.setattr(runtime, "_visible", lambda *_arguments: None)
    monkeypatch.setattr(runtime, "_run", lambda _client, _database, command, *_rest, **_options: sent.append(command) or {"n": len(command["documents"]), "ok": 1},
                        raising=False)
    result = runtime.write(client, "shop", "notes", [{"title": f"t{number}"} for number in range(3)], "id", "insert", "insert_count", auto_id=True)
    keys = result.pop("generated_keys")
    assert result == {"insert_count": 3} and len(set(keys)) == 3
    documents = [document for command in sent for document in command["documents"]]
    assert [(document["_id"], document["title"]) for document in documents] == [(key, f"t{number}") for number, key in enumerate(keys)]
    with pytest.raises(ValueError, match="a record with the key id for an auto-id collection"):
        runtime.write(client, "shop", "notes", [{"id": "own"}], "id", "insert", "insert_count", auto_id=True)
    assert len(sent) == 1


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
