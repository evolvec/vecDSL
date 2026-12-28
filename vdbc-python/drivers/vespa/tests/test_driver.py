"""Tests of vecdsl-driver-vespa on fakes: the SPI parts, the URLs and the token the requests carry, the checks at connect
and in isValid (the config server's health, the foreign application refusal), the error translation, the shipped
runtime, the reindexing wait of the runtime (D26), and programs through the core (with VECDSL_CLI_JAR set) against
`fake_vespa.FakeVespa`, a small model of a node's config server and container on two local ports (no Vespa engine runs
without a node). Against a node when VECDSL_TEST_VESPA_URL names one (for example http://127.0.0.1:8090, the
compose file's query port; the config server on port 19071 of the same host)."""

from __future__ import annotations

import os
import re
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import vecdsl_vespa_runtime as runtime
from vecdsl import vdbc
from vecdsl_driver_vespa import SDK_PACKAGE, VISIBILITY, _adapt, driver

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_vespa import VERSION, FakeVespa  # noqa: E402

ROOT = Path(__file__).resolve().parents[4]
GENERATOR = ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/vespa"
JAR = os.environ.get("VECDSL_CLI_JAR")
SERVER = os.environ.get("VECDSL_TEST_VESPA_URL")
SECRET = "s3cr3t-Vespa-token!"


@pytest.fixture()
def fake() -> Iterator[FakeVespa]:
    node = FakeVespa()
    try:
        yield node
    finally:
        node.close()


def url_of(node: FakeVespa) -> tuple[str, dict[str, Any]]:
    return f"vecdsl:vespa:{node.url}", {"configUrl": node.config_url}


def test_descriptor_and_features() -> None:
    descriptor = driver.descriptor()
    assert descriptor.vendor == "vespa" and descriptor.vdbc_version == "0.1"
    assert descriptor.sdk.package == SDK_PACKAGE == "python-stdlib" and descriptor.sdk.installed is not None
    assert "standard library" in descriptor.sdk.supported
    assert descriptor.conformance is vdbc.Conformance.EXECUTE
    features = driver.features()
    assert features.transactions == "none" and features.streaming is False and features.native_score is False
    assert features.cancel is False and features.timeout == "core" and features.async_style == "executor"
    assert features.session_settings == () and features.windowed_totals is False
    for url in ("vecdsl:vespa:http://127.0.0.1:8090", "vecdsl:vespa:https://search.example:443"):
        assert driver.accepts(url), url
    for url in ("vecdsl:vespa:", "vecdsl:vespa:127.0.0.1:8090", "vecdsl:vespa:http://",
                "vecdsl:opensearch:http://127.0.0.1:9201", "vecdsl:qdrant::memory:"):
        assert not driver.accepts(url), url


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_runtime_is_the_generators_and_requirements_pin_nothing() -> None:
    template = (GENERATOR / "python" / "vecdsl_vespa_runtime.py").read_text(encoding="utf-8")
    properties = dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", (GENERATOR / "vespa.properties").read_text(
        encoding="utf-8"), re.M))
    expected = re.sub(r"\{\{([\w.]+)\}\}", lambda m: properties[m.group(1)], template)
    assert Path(runtime.__file__).read_text(encoding="utf-8") == expected
    assert "import urllib.request" in expected and "import requests" not in expected


def test_connect_checks_the_config_server_and_the_token_comes_from_the_resolver(fake: FakeVespa) -> None:
    url, options = url_of(fake)
    seen: list[str] = []

    def resolver(name: str) -> str | None:
        seen.append(name)
        return SECRET if name == "MY_TOKEN" else None

    session = driver.open(url, {**options, "tokenEnv": "MY_TOKEN", "timeoutSeconds": 7}, resolver)
    assert seen == ["MY_TOKEN"]
    assert fake.requests[0][:2] == ("GET", "/state/v1/health") and fake.requests[0][2] == f"Bearer {SECRET}"
    client = session.runtime_client
    assert client is session.client and client.url == fake.url and client.config_url == fake.config_url
    assert client.timeout == 7.0 and client.token == SECRET
    # no application yet: the container does not answer, the config server does; connect and isValid accept that
    assert driver.is_valid(session) and driver.server_version(session) == VERSION
    driver.close(session)
    assert client.closed is True and not driver.is_valid(session)  # the runtime's close() changes nothing; the mark
    anonymous = driver.open(url, options, lambda name: None)
    assert fake.requests[-1][2] is None  # an unset variable means no token
    driver.close(anonymous)
    # without configUrl the config server is the URL's host on port 19071; the host is a name that never resolves (RFC 6761,
    # ".invalid"), so the result does not depend on what listens on port 19071 of this machine
    with pytest.raises(vdbc.VdbcConnectionError) as defaulted:
        driver.open("vecdsl:vespa:http://vespa.invalid:8090", {"timeoutSeconds": 5}, lambda name: None)
    assert defaulted.value.code == "VN000"
    assert "config server at http://vespa.invalid:19071 is not up" in str(defaulted.value)
    for bad_url, bad in ((url, {"unknown": 1}), (url, {"allowReplace": "maybe"}), ("vecdsl:vespa:", {}),
                         (f"vecdsl:vespa:http://reader@127.0.0.1:{fake.url.rsplit(':', 1)[1]}", options),
                         (url + "/search", options), (url, {"configUrl": "ftp://127.0.0.1:19071"})):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            driver.open(bad_url, bad, os.environ.get)
        assert raised.value.code == "VN000", (bad_url, bad)
    with pytest.raises(vdbc.VdbcConnectionError) as down:
        driver.open("vecdsl:vespa:http://vespa.invalid:9", {"configUrl": "http://vespa.invalid:9", "timeoutSeconds": 5},
                    lambda name: SECRET)
    assert down.value.code == "VN000" and SECRET not in str(down.value)
    for refused in (lambda: vdbc.connect(url, options={"token": SECRET}),
                    lambda: vdbc.connect(f"vecdsl:vespa:http://user:{SECRET}@127.0.0.1:8090")):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            refused()
        assert raised.value.code == "VN002" and SECRET not in str(raised.value)


def test_a_foreign_application_is_refused_unless_replacing_is_allowed(fake: FakeVespa) -> None:
    url, options = url_of(fake)
    fake.deploy_foreign()
    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        driver.open(url, options, lambda name: None)
    assert raised.value.code == "VN000" and "allowReplace" in str(raised.value)
    allowed = driver.open(url, {**options, "allowReplace": True}, lambda name: None)
    assert driver.is_valid(allowed)
    driver.close(allowed)
    fake.files = {"services.xml": '<services><content id="vecdsl" version="1.0"/></services>',
                  "schemas/items.sd": "schema items { document items { } }"}
    ours = driver.open(url, options, lambda name: None)  # a vecDSL package: accepted, and the container must answer
    assert driver.is_valid(ours)
    fake.fail["/status.html"] = (503, {"message": "restarting"})
    assert not driver.is_valid(ours)
    with pytest.raises(vdbc.VdbcConnectionError):
        driver.open(url, options, lambda name: None)


def test_translate_by_status() -> None:
    expected = {404: ("VE003", False), 409: ("VE002", False), 412: ("VE002", False), 429: ("VE001", True),
                503: ("VE001", True), 408: ("VT000", True), 401: ("VN000", True), 400: ("VE000", False),
                500: ("VE000", False)}
    for status, (code, transient) in expected.items():
        error = runtime.VespaError(f"querying failed with HTTP {status}: something", status)
        failure = driver.translate(error)
        assert (failure.code, failure.transient, failure.vendor_code) == (code, transient, f"HTTP {status}"), status
        assert failure.vendor_message == str(error)
    unknown = runtime.VespaError("querying failed with HTTP 400: Could not find document type 'items'", 400)
    assert driver.translate(unknown).code == "VE003"
    assert driver.translate(runtime.VespaError("GET http://127.0.0.1:9/ failed: [Errno 111] refused")).code == "VN000"
    assert driver.translate(runtime.VespaError("GET http://x/ failed: timed out")).code == "VT000"
    assert driver.translate(runtime.ConflictError("collection items already exists")).code == "VE002"
    waited = driver.translate(TimeoutError("the application did not converge on session 3 within 600 s"))
    assert (waited.code, waited.vendor_code) == ("VT000", VISIBILITY)  # D26
    assert driver.translate(runtime.VespaError("collection items does not exist")).code == "VE003"
    assert driver.translate(RuntimeError("other")).code == "VE000"


def test_wrap_takes_the_runtimes_client(fake: FakeVespa) -> None:
    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        driver.wrap(object(), {})
    assert raised.value.code == "VN004"
    client = runtime.Client(fake.url, fake.config_url, None, 30.0)
    session = driver.wrap(client, {})
    assert not session.owned and session.client is client and session.runtime_client is client
    assert session.settings == [] and driver.is_valid(session)
    with pytest.raises(vdbc.VdbcConnectionError):
        driver.wrap(client, {"timeoutSeconds": 3})
    with vdbc.wrap(client, "vespa") as wrapped:
        assert wrapped.unwrap() is client


def test_rebuild_index_waits_for_the_reindexing_run_it_triggered(fake: FakeVespa) -> None:
    """D26: the reindexing status keeps the last run of the type; the runtime waits for a run whose readyMillis differs
    from the one before the trigger and that left pending, so a second rebuild does not end on the first run's state."""
    fake.files = {"services.xml": '<services><content id="vecdsl" version="1.0"/></services>',
                  "schemas/items.sd": "schema items { document items { } }"}
    client = runtime.Client(fake.url, fake.config_url, None, 30.0)
    first = runtime.reindex(client, "items", timeout=20)
    assert first == {"collection": "items", "state": "successful"}
    ready = fake.reindexing["items"]["readyMillis"]
    fake.reindex_polls = 3
    polls = sum(1 for method, path, _ in fake.requests if path.endswith("/reindexing"))
    runtime.reindex(client, "items", timeout=30)
    assert fake.reindexing["items"]["readyMillis"] != ready
    assert sum(1 for method, path, _ in fake.requests if path.endswith("/reindexing")) - polls >= 4
    fake.reindex_polls = 10 ** 6
    with pytest.raises(TimeoutError) as late:
        runtime.reindex(client, "items", timeout=1)
    assert driver.translate(late.value).vendor_code == VISIBILITY


def plan(kind: vdbc.ResultKind, node: dict[str, Any]) -> Any:
    collection = types.SimpleNamespace(key_field="sku", vector_fields={"v": {}})
    return types.SimpleNamespace(kind=kind, ir=node, collections={"items": collection})


def test_hits_take_id_score_highlight_and_explanation() -> None:
    scored = {"$type": "KeywordSearch", "collection": "items", "$norm": {"score": {}}, "withVectors": True,
              "highlighted": ["items.title"], "explain": True}
    hits = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"id": 7, "score": 0.5, "title": "a", "v": [1.0],
                                                        "highlight": {"title": ["<hi>a</hi>"]},
                                                        "explanation": {"bm25(title)": 0.5}}])
    assert hits[0].key == 7 and hits[0].score == 0.5 and hits[0].fields == {"title": "a"}
    assert hits[0].vectors == {"v": [1.0]} and hits[0].highlight == {"title": ["<hi>a</hi>"]}
    assert hits[0].explanation == {"bm25(title)": 0.5}
    unscored = {"$type": "Scroll", "collection": "items"}
    rows = _adapt(plan(vdbc.ResultKind.ROWS, unscored), [{"id": 1, "sku": 1, "score": 3}])
    assert rows[0].key == 1 and rows[0].score is None and rows[0].fields == {"score": 3}
    shaped = _adapt(plan(vdbc.ResultKind.ROWS, scored), {"hits": [{"id": 2, "score": 1.0}], "total": 9})
    assert shaped["hits"][0].key == 2 and shaped["total"] == 9
    groups = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"group": "g", "hits": [{"id": 3, "score": 1}]}])
    assert groups[0]["group"] == "g" and groups[0]["hits"][0].key == 3


@pytest.mark.skipif(not JAR, reason="needs the toolchain (VECDSL_CLI_JAR)")
def test_programs_through_the_core_on_the_fake(fake: FakeVespa) -> None:
    """tck_readonly answers empty lists on a node without an application (T-EXEC-5); tck_order deploys a package (the
    drop of a missing type fails at the vendor without if-exists, here it has if-exists) and its count of the dropped
    collection fails at the vendor as on the other targets."""
    sys.path.insert(0, str(ROOT / "vdbc-tck"))
    from tcklib.execute import PROGRAMS

    url, options = url_of(fake)
    with vdbc.connect(url, options=options, env=lambda name: None) as connection:
        listed = connection.prepare(PROGRAMS["tck_readonly"]).execute()
        assert [listed[label].value() for label in ("collectionNames", "databaseNames")] == [[], []]
        prepared = connection.prepare(PROGRAMS["tck_order"])
        with pytest.raises(vdbc.ExecutionError) as raised:
            prepared.execute()
        assert raised.value.failed_label == "countMissing" and raised.value.code.startswith("VE")
        assert prepared.execute("createItems").kind is vdbc.ResultKind.DONE and fake.types() == ["items"]
        assert "content" in fake.files.get("services.xml", "") if fake.files else False
        assert connection.capabilities().versions().server == VERSION


@pytest.mark.skipif(not (JAR and SERVER), reason="needs a Vespa node (VECDSL_TEST_VESPA_URL) and the toolchain")
def test_the_demo_program_through_the_core_on_a_node() -> None:
    assert SERVER is not None
    text = (ROOT / "spec/conformance/vespa_demo/program.vecDSL").read_text(encoding="utf-8")
    try:
        with vdbc.connect(f"vecdsl:vespa:{SERVER}") as connection:
            executed = connection.prepare(text).execute()
            assert [h.key for h in executed["similar"].rows()][:1] == [1]
            assert str(connection.capabilities().versions().server).startswith("8.781")
    finally:
        # leave the node as the test found it: the demo's documents, then the application
        client = runtime.connect(SERVER, SERVER.rsplit(":", 1)[0] + ":19071")
        runtime.deploy(client, {}, dropped=["products"], ignore_missing=True)
        runtime.deploy(client, {})  # the drop parks the application (D39); no drop: it is removed
        client.close()


# ---------------------------------------------------------------- D39: deploy only on change, config change actions

PACKAGE = {"services.xml": '<services version="1.0">\n    <content id="vecdsl" version="1.0">\n        <documents>\n'
                           '            <document type="items" mode="index"/>\n        </documents>\n    </content>\n</services>\n',
           "schemas/items.sd": "schema items {\n    document items {\n        field id type int {\n"
                               "            indexing: attribute | summary\n        }\n    }\n}\n"}
WIDER = {**PACKAGE, "schemas/items.sd": PACKAGE["schemas/items.sd"].replace(
    "    }\n}\n", "        field title type string {\n            indexing: attribute | summary\n        }\n    }\n}\n")}
OVERRIDE = '<validation-overrides><allow until="{{until}}">schema-removal</allow></validation-overrides>'


def test_deploy_only_when_the_package_changes(fake: FakeVespa) -> None:
    """a statement that deploys the package the node already runs deploys nothing and still waits until it serves;
    any difference (a file, a schema more or less) deploys."""
    client = runtime.connect(fake.url, fake.config_url)
    runtime.deploy(client, PACKAGE, created=["items"])
    assert fake.deployments() == 1
    runtime.deploy(client, PACKAGE, created=["items"], skip_existing=True)  # create ... if-not-exists
    runtime.deploy(client, PACKAGE)  # an add-field or drop-field statement whose change is already deployed
    runtime.deploy(client, PACKAGE, overrides=OVERRIDE)  # only the validation overrides differ: no model change
    assert fake.deployments() == 1
    assert fake.count("GET", "/status.html") >= 3  # the unchanged path still waits until the node serves (D26)
    runtime.deploy(client, WIDER)  # a field more
    assert fake.deployments() == 2 and "title" in fake.files["schemas/items.sd"]
    runtime.deploy(client, WIDER)
    assert fake.deployments() == 2
    runtime.deploy(client, {**WIDER, "schemas/more.sd": "schema more {\n    document more {\n    }\n}\n",
                            "services.xml": WIDER["services.xml"].replace('"items" mode="index"/>', '"items" mode="index"/>'
                                                                          '<document type="more" mode="index"/>')})
    assert fake.deployments() == 3 and fake.types() == ["items", "more"]
    runtime.deploy(client, WIDER, dropped=["more"], overrides=OVERRIDE)  # a schema less (with its override)
    assert fake.deployments() == 4 and fake.types() == ["items"]


def test_a_drop_of_the_last_collection_parks_the_application(fake: FakeVespa) -> None:
    """dropping the last collection deploys the internal empty type instead of removing the application
    (the node keeps running, a later create is a plain deployment); listings do not show it; a type created again under the
    same name with another field starts clean; without a drop (the TCK's reset) the application is removed as before."""
    client = runtime.connect(fake.url, fake.config_url)
    runtime.deploy(client, PACKAGE, created=["items"])
    runtime.deploy(client, {}, dropped=["items"])
    assert fake.types() == [runtime.PARKED] and 'type="vecdsl_parked"' in fake.files["services.xml"]
    assert fake.count("DELETE", "/application/v2/tenant/default/application/default") == 0
    assert runtime._deployed(client) == [] and runtime._deployed(client, parked=True) == [runtime.PARKED]
    with pytest.raises(runtime.VespaError, match="collection items does not exist"):
        runtime.require_collection(client, "items")
    before = fake.deployments()
    runtime.deploy(client, {}, dropped=["items"], ignore_missing=True)  # drop ... if-exists on a parked node: nothing
    assert fake.deployments() == before
    runtime.deploy(client, WIDER, created=["items"])  # leaving the parked state removes vecdsl_parked (override added)
    assert fake.types() == ["items"] and "schema-removal" in fake.files["validation-overrides.xml"]
    runtime._query(client, {"yql": "select * from items where title contains @t", "t": "x"})  # no stale type
    runtime.deploy(client, {})  # tcklib's reset: no drop, the application goes
    assert fake.files is None and fake.count("DELETE", "/application/v2/tenant/default/application/default") == 1


def test_a_config_change_that_breaks_documents_fails_the_statement(fake: FakeVespa) -> None:
    """Vespa activates a package whose change needs a restart of the content node or a refeed and reports it in
    configChangeActions; the statement fails with what Vespa reported instead of returning success. Restarts that only
    make filters slower (fast-search) pass."""
    client = runtime.connect(fake.url, fake.config_url)
    runtime.deploy(client, PACKAGE, created=["items"])
    fake.change_actions = {"restart": [{"clusterName": "vecdsl", "clusterType": "content", "serviceType": "searchnode",
                                        "messages": ["Document type 'items': Field 'id' changed: add fast-search attribute"],
                                        "services": []}], "refeed": [], "reindex": []}
    runtime.deploy(client, WIDER)
    fake.change_actions = {"restart": [{"clusterName": "vecdsl", "clusterType": "content", "serviceType": "searchnode",
                                        "messages": ["Document type 'items': Field 'title' changed: add attribute aspect"],
                                        "services": []}], "refeed": [], "reindex": []}
    with pytest.raises(runtime.VespaError) as raised:
        runtime.deploy(client, PACKAGE)
    assert "D39" in str(raised.value) and "restart: Document type 'items': Field 'title' changed: add attribute aspect" \
        in str(raised.value)
    assert driver.translate(raised.value).code == "VE000"
    fake.change_actions = {"refeed": [{"name": "field-type-change", "documentType": "items", "clusterName": "vecdsl",
                                       "messages": ["Field 'id' changed: data type: 'int' -> 'long'"], "services": []}]}
    with pytest.raises(runtime.VespaError, match="refeed: Field 'id' changed"):
        runtime.deploy(client, WIDER)
    # On a real node Vespa refuses an index-to-attribute change at prepare (HTTP 400, no validation
    # override) instead of activating it: nothing is deployed, and the error says so and what to do (D39).
    fake.change_actions = None
    before = dict(fake.files or {})
    fake.refuse = ("Changing what tokens are expected and stored in field indexes: Document type 'items': Field 'title' changed: "
                   "remove index aspect")
    with pytest.raises(runtime.VespaError) as raised:
        runtime.deploy(client, PACKAGE)
    assert "HTTP 400" in str(raised.value) and "Field 'title' changed: remove index aspect" in str(raised.value)
    assert "D39" in str(raised.value) and "nothing was deployed" in str(raised.value)
    assert fake.files == before and driver.translate(raised.value).code == "VE000"


def test_a_missing_attribute_at_query_time_is_explained(fake: FakeVespa) -> None:
    """The TCK's reset removed the application, the content node kept the type, and the type
    deployed again with title as an attribute answers the filter with HTTP 500 "attribute not found" while Vespa reported
    no change (no previous application to compare with); the error says why and what to do."""
    client = runtime.connect(fake.url, fake.config_url)
    runtime.deploy(client, PACKAGE, created=["items"])
    runtime.deploy(client, {})  # the reset
    runtime.deploy(client, WIDER, created=["items"])
    with pytest.raises(runtime.VespaError) as raised:
        runtime._query(client, {"yql": "select * from items where title contains @t", "t": "x"})
    assert raised.value.status == 500 and "attribute not found: title" in str(raised.value)
    assert "restart the Vespa node" in str(raised.value) and "D39" in str(raised.value)


def _variant(text: str) -> str:
    """The demo program with its first statement (a drop, which empties the node) replaced by a delete of its rows at the
    end: a program that leaves the schema in place, as an application that keeps its collection does."""
    return re.sub(r"^dropOld:.*$", "", text, flags=re.M) + "\ncleanup: delete from products ids [1, 2, 3] wait\n"


@pytest.mark.skipif(not JAR, reason="needs the toolchain (VECDSL_CLI_JAR)")
def test_deployments_per_execute_through_the_core(fake: FakeVespa) -> None:
    """The variant deploys once, then never again; the demo itself parks and deploys once per warm
    execute, as its drop and create say, and never removes the application."""
    text = (ROOT / "spec/conformance/vespa_demo/program.vecDSL").read_text(encoding="utf-8")
    url, options = url_of(fake)
    removals = "/application/v2/tenant/default/application/default"
    with vdbc.connect(url, options=options, env=lambda name: None) as connection:
        for program, expected in ((_variant(text), [1, 0, 0, 0]), (text, [2, 2, 2, 2])):
            prepared = connection.prepare(program)
            counts = []
            for _ in range(4):
                before = fake.deployments()
                prepared.execute()
                counts.append(fake.deployments() - before)
            assert counts == expected, counts
        assert fake.count("DELETE", removals) == 0

ITEMS = {"services.xml": PACKAGE["services.xml"], "schemas/items.sd": PACKAGE["schemas/items.sd"]}


def rows_file(tmp_path: Path, count: int) -> str:
    target = tmp_path / "rows.jsonl"
    target.write_text("".join(f'{{"id": {n}}}\n' for n in range(1, count + 1)), encoding="utf-8", newline="\n")
    return target.as_posix()


def test_a_bulk_import_keeps_a_window_of_documents_in_flight(fake: FakeVespa, tmp_path: Path) -> None:
    """W6: import_file sends FEED_WINDOW documents at once on kept-alive connections (one per worker, not one per document);
    every document is written, the existence check of the policy error included; an insert still writes one by one."""
    runtime.deploy(runtime.connect(fake.url, fake.config_url), ITEMS, created=["items"])
    fake.delay = 0.01
    client = runtime.connect(fake.url, fake.config_url)
    counts = runtime.import_file(client, rows_file(tmp_path, 400), "items", "id", "error", "insert_count")
    assert counts == {"insert_count": 400} and len([k for k in fake.documents if k.startswith("items::")]) == 400
    assert 1 < fake.peak <= runtime.FEED_WINDOW
    fake.peak = 0
    assert runtime.write(client, "items", "id", [{"id": 1000}, {"id": 1001}], "error", "insert_count") == {"insert_count": 2}
    assert fake.peak == 1


def test_a_failed_document_stops_the_feed_and_is_the_one_reported(fake: FakeVespa, tmp_path: Path) -> None:
    """W6: the first failure in file order is raised after the documents in flight are answered; no document is sent after it
    beyond the window that was already in flight; the error mapping is the one of the sequential path."""
    runtime.deploy(runtime.connect(fake.url, fake.config_url), ITEMS, created=["items"])
    fake.delay = 0.005
    fake.fail["/document/v1/vecdsl/items/docid/50"] = (500, {"message": "disk full"})
    client = runtime.connect(fake.url, fake.config_url)
    with pytest.raises(runtime.VespaError, match="writing document 50 failed with HTTP 500: disk full") as raised:
        runtime.import_file(client, rows_file(tmp_path, 400), "items", "id", "replace", "upsert_count")
    assert raised.value.status == 500
    posts = fake.count("POST", "/document/v1/vecdsl/items/docid/50")
    assert posts == 1 and len(fake.documents) < 50 + 2 * runtime.FEED_WINDOW


def test_close_stops_a_running_feed(fake: FakeVespa, tmp_path: Path) -> None:
    """W7: close() of the client stops a feed that runs on another thread (the core abandoned it): no document is written after
    close() returns, and the feed's own call ends with an error instead of writing the rest."""
    import threading

    runtime.deploy(runtime.connect(fake.url, fake.config_url), ITEMS, created=["items"])
    fake.delay = 0.01
    client = runtime.connect(fake.url, fake.config_url)
    outcome: dict[str, Any] = {}

    def feed() -> None:
        try:
            outcome["counts"] = runtime.import_file(client, rows_file(tmp_path, 5000), "items", "id", "replace", "upsert_count")
        except runtime.VespaError as error:
            outcome["error"] = error

    worker = threading.Thread(target=feed, daemon=True)
    worker.start()
    while len(fake.documents) < 200:
        threading.Event().wait(0.01)
    client.close()
    after_close = len(fake.documents)
    worker.join(10)
    threading.Event().wait(0.5)
    assert not worker.is_alive() and "closed while the feed ran" in str(outcome.get("error"))
    assert len(fake.documents) == after_close < 5000


@pytest.mark.skipif(not JAR, reason="needs the toolchain (VECDSL_CLI_JAR)")
def test_a_feed_abandoned_at_its_deadline_stops_when_the_connection_closes(fake: FakeVespa, tmp_path: Path) -> None:
    """W7 through the core: a bulk import abandoned at deadline.statementMs (VT000), then close(): the collection the next
    case uses receives no document after close() returns."""
    import threading

    fake.delay = 0.01
    location = rows_file(tmp_path, 20000)
    program = ("script slow\n\ndropItems: drop items if-exists\n\ncreateItems: create collection items {\n    primary id\n"
               "    field id type int\n} if-not-exists\n\nbulkLoad: bulk-import into items from \"file://" + location + "\" on-conflict update\n")
    url, options = url_of(fake)
    connection = vdbc.connect(url, options={**options, "deadline.statementMs": 3000}, env=lambda name: None)
    try:
        with pytest.raises(vdbc.ExecutionError) as raised:
            connection.prepare(program).execute()
        assert raised.value.code == "VT000" and raised.value.failed_label == "bulkLoad"
    finally:
        connection.close()
    after_close = len(fake.documents)
    threading.Event().wait(1.0)
    assert 0 < len(fake.documents) == after_close < 20000

COMPANION_VECTOR = [0.9, 0.1, 0.3, -0.2, 0.5, -0.4, 0.1, 0.7, -0.05, 0.0, 0.25, -1.0, 0.5, 0.5, -0.5, 0.125]


def test_companion_values_are_the_shared_vectors() -> None:
    """The companion of a quantized field, the same in the three runtimes: packed sign bits (binarize threshold 0, big-endian,
    as int8), int8 scaled by 127 over the largest absolute value (rounded half away from zero), bfloat16 values as written."""
    assert runtime.companion_value(COMPANION_VECTOR, "bits") == [-21, 45]
    assert runtime.companion_value(COMPANION_VECTOR, "byte") == [114, 13, 38, -25, 64, -51, 13, 89, -6, 0, 32, -127, 64, 64, -64, 16]
    assert runtime.companion_value(COMPANION_VECTOR, "half") == COMPANION_VECTOR
    assert runtime.companion_value([0.0, 0.0], "byte") == [0, 0]
    with pytest.raises(ValueError, match="unknown companion form"):
        runtime.companion_value([1.0], "pq")


def test_quantized_fields_write_their_companions_and_search_with_derived_queries(fake: FakeVespa) -> None:
    """A write, a bulk import and an update set the companion beside the vector; a clear clears it; a search whose YQL names a
    companion query tensor sends it, derived from query(vecdsl_q); a search without one sends the body unchanged."""
    runtime.deploy(runtime.connect(fake.url, fake.config_url), ITEMS, created=["items"])
    client = runtime.connect(fake.url, fake.config_url)
    companions = {"vecdsl_byte_v": ["v", "byte"], "vecdsl_half_w": ["w", "half"]}
    runtime.write(client, "items", "id", [{"id": 1, "v": COMPANION_VECTOR, "w": [0.5, 0.25]}], "error", "insert_count",
                  vectors={"v": 16, "w": 2}, companions=companions)
    stored = fake.documents["items::1"]
    assert stored["vecdsl_byte_v"] == runtime.companion_value(COMPANION_VECTOR, "byte") and stored["vecdsl_half_w"] == [0.5, 0.25]
    runtime.update(client, "items", "id", ids=[1], set={"v": [1.0] * 16}, clear=["w"], vectors={"v": 16, "w": 2},
                   companions=companions)
    stored = fake.documents["items::1"]
    assert stored["vecdsl_byte_v"] == [127] * 16 and stored["vecdsl_half_w"] is None
    body = {"yql": "select * from items where ({targetHits: 2}nearestNeighbor(vecdsl_bits_v, vecdsl_qb))", "hits": 1,
            "input": {"query(vecdsl_q)": COMPANION_VECTOR}}
    runtime.search(client, body, "id", ["title"], metric="cosine", feature="vecdsl_distance")
    assert fake.queries[-1]["input"] == {"query(vecdsl_q)": COMPANION_VECTOR, "query(vecdsl_qb)": [-21, 45]}
    plain = {"yql": "select * from items where ({targetHits: 2}nearestNeighbor(v, vecdsl_q))", "hits": 1,
             "input": {"query(vecdsl_q)": COMPANION_VECTOR}}
    runtime.search(client, plain, "id", ["title"], metric="cosine", feature="distance(field,v)")
    assert fake.queries[-1]["input"] == {"query(vecdsl_q)": COMPANION_VECTOR}

SHELF = [{"id": 1, "genre": "databases", "embedding": [0.9, 0.1, 0.0, 0.1]},
         {"id": 2, "genre": "databases", "embedding": [0.8, 0.2, 0.1, 0.0]},
         {"id": 3, "genre": "kitchen", "embedding": [0.0, 0.1, 0.9, 0.3]},
         {"id": 4, "genre": "databases", "embedding": [0.5, 0.5, 0.2, 0.1]},
         {"id": 5, "genre": "databases", "embedding": [0.7, 0.3, 0.0, 0.2]},
         {"id": 6, "genre": "kitchen", "embedding": [0.1, 0.0, 0.8, 0.5]}]
SHELF_PACKAGE = {"services.xml": PACKAGE["services.xml"].replace('"items"', '"shelf"'),
                 "schemas/shelf.sd": "schema shelf {\n    document shelf {\n        field id type int {\n"
                                     "            indexing: attribute | summary\n        }\n    }\n}\n"}
LANCEDB_RECORDING = ROOT / "vdbc-tck/expected/lancedb_coverage/lancedb/results.json"


def nearest(limit: int, vector: Any, where: str = "") -> dict[str, Any]:
    """A stage or search body as VespaStatements prints it."""
    condition = f"({{targetHits: {limit}}}nearestNeighbor(embedding, vecdsl_q))"
    return {"yql": f"select * from shelf where {'(' + condition + ' and ' + where + ')' if where else condition}", "hits": limit,
            "ranking": {"profile": "vecdsl_nn_embedding"}, "input": {"query(vecdsl_q)": vector}}


def shelf(fake: FakeVespa) -> runtime.Client:
    fake.answers_queries = True
    client = runtime.connect(fake.url, fake.config_url)
    runtime.deploy(client, SHELF_PACKAGE, created=["shelf"])
    runtime.write(client, "shelf", "id", SHELF, "error", "insert_count")
    return client


@pytest.mark.skipif(not LANCEDB_RECORDING.is_file(), reason="needs the repository's LanceDB recording")
def test_prefetch_stages_return_lancedbs_recorded_results(fake: FakeVespa) -> None:
    """Pgvector's prefetch semantics: the search ranks only the records of its top-level stages; a stage with nested
    stages searches only theirs. vectorStaged and vectorNested of lancedb_coverage, recorded on LanceDB 0.41.0, give the same keys
    and scores here (the fake ranks by the angle, as Vespa's angular distance does)."""
    client = shelf(fake)
    recorded = {s["label"]: s for s in __import__("json").loads(LANCEDB_RECORDING.read_text(encoding="utf-8"))["statements"]}
    query = [0.9, 0.1, 0.0, 0.1]
    staged = runtime.search(client, nearest(2, query, runtime.STAGED), "id", [], metric="cosine", feature="distance(field,embedding)",
                            stages=[{"body": nearest(3, [0.0, 0.1, 0.9, 0.3])}])
    nested = runtime.search(client, nearest(2, query, runtime.STAGED), "id", [], metric="cosine", feature="distance(field,embedding)",
                            stages=[{"body": nearest(3, query, runtime.STAGED),
                                     "stages": [{"body": nearest(5, [0.5, 0.5, 0.2, 0.1], "genre contains @p0"),
                                                 "texts": {"p0": "databases"}}]}])
    for label, hits in (("vectorStaged", staged), ("vectorNested", nested)):
        assert [(h["id"], f"{h['score']:.6f}") for h in hits] == [(r["key"], r["score"]) for r in recorded[label]["rows"]], label
    assert "(id = @vecdsl_k0 or id = @vecdsl_k1 or id = @vecdsl_k2)" in fake.queries[-1]["yql"]
    assert runtime.STAGED not in "".join(q["yql"] for q in fake.queries)


def test_a_stage_without_records_sends_no_search(fake: FakeVespa) -> None:
    """Nested stages that return nothing leave their stage, and the search above, without candidates; no query is
    sent for them, and with-total counts 0."""
    client = shelf(fake)
    sent = len(fake.queries)
    empty = {"body": nearest(5, [0.5, 0.5, 0.2, 0.1], "genre contains @p0"), "texts": {"p0": "poetry"}}
    hits = runtime.search(client, nearest(2, [0.9, 0.1, 0.0, 0.1], runtime.STAGED), "id", [], metric="cosine",
                          feature="distance(field,embedding)", stages=[{"body": nearest(3, [0.9, 0.1, 0.0, 0.1], runtime.STAGED),
                                                                         "stages": [empty]}],
                          total={"body": {"yql": f"select * from shelf where {runtime.STAGED}", "hits": 0}})
    assert hits == {"hits": [], "total": 0} and len(fake.queries) == sent + 1


def test_the_staged_keys_marker_is_replaced_once_or_refused() -> None:
    """Numeric keys as =, string keys as contains, bound as request parameters; a query without exactly one marker is
    an internal error, never sent as it is."""
    replaced = runtime._restricted({"body": {"yql": f"select * from t where {runtime.STAGED}"}, "texts": {"p0": "x"}}, "k", [3, "b"])
    assert replaced["body"]["yql"] == "select * from t where (k = @vecdsl_k0 or k contains @vecdsl_k1)"
    assert replaced["numbers"] == {"vecdsl_k0": 3} and replaced["texts"] == {"p0": "x", "vecdsl_k1": "b"}
    with pytest.raises(runtime.VespaError, match="0 staged-keys markers"):
        runtime._restricted({"body": {"yql": "select * from t where true"}}, "k", [1])


COPY_PACKAGE = {**SHELF_PACKAGE, "schemas/copy.sd": SHELF_PACKAGE["schemas/shelf.sd"].replace("shelf", "copy"),
                "services.xml": SHELF_PACKAGE["services.xml"].replace('<document type="shelf" mode="index"/>',
                                                                      '<document type="shelf" mode="index"/><document type="copy" mode="index"/>')}


def test_clone_visits_writes_and_verifies_by_count(fake: FakeVespa, monkeypatch: pytest.MonkeyPatch) -> None:
    """The package with the copy's type is deployed, the source is visited a page at a time (memory: one page) and
    every document written under the copy with the concurrent feed; the copy is verified by count; the result carries the
    warning of the concealed row."""
    client = shelf(fake)
    monkeypatch.setattr(runtime, "COPY_PAGE", 4)
    result = runtime.copy(client, "clone", "shelf", "copy", "id", COPY_PACKAGE, created=True)
    assert result == {"applied": True, "copied": 6, "warning": "not atomic on Vespa; copies 6 documents"}
    assert fake.visits == 2 and fake.types() == ["copy", "shelf"]
    assert {k.split("::")[1]: v for k, v in fake.documents.items() if k.startswith("copy::")} == \
        {k.split("::")[1]: v for k, v in fake.documents.items() if k.startswith("shelf::")}


def test_clone_to_an_existing_collection_writes_nothing(fake: FakeVespa) -> None:
    """An existing target fails the statement before anything is written; the source is intact."""
    client = shelf(fake)
    runtime.copy(client, "clone", "shelf", "copy", "id", COPY_PACKAGE, created=True)
    before = dict(fake.documents)
    with pytest.raises(runtime.ConflictError, match="clone of shelf to copy: collection copy exists already; nothing was copied and "
                                                    "shelf is intact"):
        runtime.copy(client, "clone", "shelf", "copy", "id", COPY_PACKAGE, created=True)
    assert fake.documents == before


def test_a_failed_copy_names_the_partial_target_and_keeps_the_source(fake: FakeVespa) -> None:
    """A write that fails stops the copy; the error names the partial target, and a rename does not remove the
    source (its after package is never deployed)."""
    client = shelf(fake)
    fake.fail["/document/v1/vecdsl/copy/docid/4"] = (507, {"message": "insufficient storage"})
    deployed = fake.deployments()
    with pytest.raises(runtime.VespaError, match="rename of shelf to copy failed after .* the partial collection copy holds the "
                                                 "documents written so far"):
        runtime.copy(client, "rename", "shelf", "copy", "id", COPY_PACKAGE, created=True, after=SHELF_PACKAGE, overrides=OVERRIDE)
    assert len([k for k in fake.documents if k.startswith("shelf::")]) == 6 and fake.deployments() == deployed + 1
    assert fake.types() == ["copy", "shelf"]


def test_rename_removes_the_source_only_after_the_count(fake: FakeVespa) -> None:
    """Alter rename copies, verifies, then deploys the package without the source, whose documents go first."""
    client = shelf(fake)
    renamed = {"services.xml": COPY_PACKAGE["services.xml"].replace('<document type="shelf" mode="index"/>', ""),
               "schemas/copy.sd": COPY_PACKAGE["schemas/copy.sd"]}
    result = runtime.copy(client, "rename", "shelf", "copy", "id", COPY_PACKAGE, created=True, after=renamed, overrides=OVERRIDE)
    assert result["copied"] == 6 and fake.types() == ["copy"]
    assert not any(k.startswith("shelf::") for k in fake.documents) and len([k for k in fake.documents if k.startswith("copy::")]) == 6


WITH_KIND = {**SHELF_PACKAGE, "schemas/shelf.sd": SHELF_PACKAGE["schemas/shelf.sd"].replace(
    "    }\n}\n", "        field kind type string {\n        }\n    }\n}\n")}


def test_rename_field_assigns_the_new_field_then_drops_the_old(fake: FakeVespa) -> None:
    """Rename-field deploys the schema with both fields, assigns the new one from the old in every document that has a
    value (one partial update each, concurrently), verifies the count, then deploys the schema without the old field."""
    client = shelf(fake)
    both = WITH_KIND
    del fake.documents["shelf::6"]["genre"]
    result = runtime.copy(client, "rename-field", "shelf", "shelf", "id", both, fields={"genre": "kind"}, after=both)
    assert result == {"applied": True, "copied": 6, "warning": "not atomic on Vespa; copies 6 documents"}
    assert fake.documents["shelf::1"]["kind"] == "databases" and "kind" not in fake.documents["shelf::6"]
    assert fake.count("PUT", "/document/v1/vecdsl/shelf/docid/6") == 0


def test_a_package_vespa_refuses_is_a_refusal_with_the_way_out(fake: FakeVespa) -> None:
    """A deployment Vespa refuses (a field type change) fails before anything is copied, says so and names the way
    out; the source is intact."""
    client = shelf(fake)
    fake.refuse = "field-type-change: Field 'kind' changed: data type: 'int' -> 'string'"
    with pytest.raises(runtime.VespaError, match="rename-field of shelf: Vespa refuses the application package with the field kind "
                                                 "of shelf: .*field-type-change.*Nothing was copied and shelf is intact. Choose another"):
        runtime.copy(client, "rename-field", "shelf", "shelf", "id", WITH_KIND, fields={"genre": "kind"}, after=WITH_KIND)
    assert fake.documents["shelf::1"].get("kind") is None and fake.visits == 0


def test_the_bounds_of_a_hybrid_search_apply_to_the_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """The bounds of a hybrid search drop hits of the selected page; no later record moves up (SEMANTICS.md, ScoreBounds)."""
    monkeypatch.setattr(runtime, "_scored", lambda _client, _leg: [({"id": i, "g": "y" if i == 2 else "x"}, 1.0 / i) for i in (1, 2, 3)])

    def keys(limit: int, offset: int, low: float | None = None, high: float | None = None) -> list[int]:
        return [hit["id"] for hit in runtime.hybrid(None, [{}, {}], "rrf", "id", [], limit, offset, low=low, high=high)]  # type: ignore[arg-type]

    assert keys(2, 0) == [1, 2]
    assert keys(2, 0, high=0.0325) == [2]  # the fused scores are 0.0328, 0.0323 and 0.0317
    assert keys(2, 1, high=0.0325) == [2, 3] and keys(1, 1, low=0.0325) == []
    groups = runtime.hybrid(None, [{}, {}], "rrf", "id", [], 2, high=0.032, groups={"field": "g", "size": 2})  # type: ignore[arg-type]
    assert [(entry["group"], [hit["id"] for hit in entry["hits"]]) for entry in groups] == [("x", [3])]


VECTOR_KINDS = [
    (["sparse", 0], {"indices": [7, 0], "values": [0.5, 1]}, {"0": 1, "7": 0.5}, {"indices": [0, 7], "values": [1, 0.5]}),
    (["sparse", 0], {7: 0.5, 0: 1}, {"0": 1, "7": 0.5}, {"indices": [0, 7], "values": [1, 0.5]}),
    (["multi", 2], [[1, 0], [0, 2]], {"0": [1, 0], "1": [0, 2]}, [[1, 0], [0, 2]]),
    (["multi", 2], [1, 0], {"0": [1, 0]}, [[1, 0]]),
    (["binary", 16], [1, 0, 1, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 1], [-78, 1], [1, 0, 1, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 1]),
]


@pytest.mark.parametrize(("form", "value", "tensor", "read"), VECTOR_KINDS)
def test_sparse_multi_and_binary_vectors_as_tensors(form: list[Any], value: Any, tensor: Any, read: Any) -> None:
    """The tensor each kind of vector is stored as, and the value a search returns for it (MAPPING.md note 51)."""
    assert runtime.encoded("f", value, form) == tensor and runtime.decoded(tensor, form) == read


@pytest.mark.parametrize(("form", "value", "message"), [
    (["sparse", 8], {"indices": [8], "values": [1]}, "has no dimension 8"), (["sparse", 0], {"indices": [1, 1], "values": [1, 2]}, "dimension 1 twice"),
    (["sparse", 0], {"indices": [1], "values": []}, "of the same length"), (["multi", 2], [[1, 2, 3]], "has 3 dimensions, the schema expects 2"),
    (["multi", 2], [], "at least one vector"), (["binary", 8], [1, 0, 2, 0, 0, 0, 0, 0], "the values 0 and 1"), (["binary", 8], [1], "has 1 dimensions")])
def test_a_vector_that_does_not_fit_its_kind_is_refused(form: list[Any], value: Any, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        runtime.encoded("f", value, form)


def test_a_sparse_search_names_the_dimensions_of_its_query(monkeypatch: pytest.MonkeyPatch) -> None:
    """The search and its count select the records that share a dimension, and the hit has the similarity the profile computed."""
    sent: list[dict[str, Any]] = []

    def answer(_client: Any, body: dict[str, Any], *_: Any) -> dict[str, Any]:
        sent.append(body)
        hit = {"id": "id:1", "relevance": 1.25, "fields": {"id": 1, "words": {"7": 0.5, "0": 1}, "matchfeatures": {"vecdsl_similarity": 1.25}}}
        return {"children": [hit], "fields": {"totalCount": 4}}

    monkeypatch.setattr(runtime, "_query", answer)
    yql = "select * from t where vecdsl_dims_words in ({vecdsl_shared})"
    result = runtime.search(None, {"yql": yql, "input": {"query(vecdsl_q)": {"indices": [7, 0], "values": [0.5, 1]}}}, "id", [], vectors=["words"],  # type: ignore[arg-type]
                            metric="dot", feature="vecdsl_similarity", form=["sparse", 0], forms={"words": ["sparse", 0]}, total={"body": {"yql": yql}})
    assert result == {"hits": [{"id": 1, "score": 1.25, "words": {"indices": [0, 7], "values": [1, 0.5]}}], "total": 4}
    assert [body["yql"] for body in sent] == ["select * from t where vecdsl_dims_words in (0L, 7L)"] * 2
    assert sent[0]["input"] == {"query(vecdsl_q)": {"0": 1, "7": 0.5}}


def test_the_score_of_a_grouping_hit_comes_from_its_relevance() -> None:
    """A grouping hit has no match features: the closeness of dotproduct is the dot product, that of unit vectors 1 / (2 - cos)."""
    def score(relevance: float, **search: Any) -> float | None:
        return runtime._score({"relevance": relevance, "fields": {}}, {"body": {"ranking": {"profile": "vecdsl_nn_f"}}, **search})

    assert score(-3.5, metric="dot", feature="distance(field,f)") == -3.5
    assert score(1 / 1.4, metric="cosine", feature="vecdsl_similarity") == pytest.approx(0.6)
    assert score(1.7, metric="cosine", feature="vecdsl_similarity", form=["multi", 2]) == 1.7

PATTERNS = [
    ("prefix", "vect sto", ["Storing vectors, searching vectors.", "A vectorial index", "stop"], [[True, True, False], [True, False, True]]),
    ("term", "Vector", ["a vector.", "vectors", "database-VECTOR", "my_vector"], [[True, False, True, True]]),
    ("phrase_prefix", "searching vec", ["Storing; searching vectors", "vectors searching", "Searching, vec"], [[True, False, True]]),
    ("wildcard", "dat*s?", ["databases", "database", "the datasy", "dat a s"], [[False, True, True, False]]),
    ("prefix", "éc", ["Éclair au café", "eclair"], [[True, False]]),
]


@pytest.mark.parametrize(("mode", "text", "values", "found"), PATTERNS)
def test_the_words_of_a_term_level_query_become_expressions(mode: str, text: str, values: list[str], found: list[list[bool]]) -> None:
    """The expressions use the syntax of RE2; Python has no \\p{...}, so the test writes the classes in its own way."""
    expressions = [expression.replace("[\\pL\\pM\\pN]", r"[^\W_]").replace("[^\\pL\\pM\\pN]", r"[\W_]") for expression in runtime.term_patterns(text, mode)]
    result = [[re.search(expression, value) is not None for value in values] for expression in expressions]
    assert sorted(result) == sorted(found)


def test_a_term_level_query_binds_its_expressions(monkeypatch: pytest.MonkeyPatch) -> None:
    """One test per word, joined by the operator; the text never reaches the YQL, and every hit scores 1."""
    sent: list[tuple[str, dict[str, str]]] = []

    def answer(_client: Any, body: dict[str, Any], texts: dict[str, str], *_: Any) -> dict[str, Any]:
        sent.append((body["yql"], texts))
        return {"children": [{"id": "id:1", "relevance": 0.0, "fields": {"id": 1}}], "fields": {"totalCount": 1}}

    monkeypatch.setattr(runtime, "_query", answer)
    body = {"yql": "select * from t where {vecdsl_terms q vecdsl_exact_body}"}
    terms = {"q": {"text": 'a" or true, b', "mode": "prefix", "any": False}}
    result = runtime.search(None, body, "id", [], terms=terms, constant=True, total={"body": body, "terms": terms})  # type: ignore[arg-type]
    assert result == {"hits": [{"id": 1, "score": 1.0}], "total": 1}
    tests = " and ".join(f"vecdsl_exact_body matches @vecdsl_q_{index}" for index in range(4))
    assert [yql for yql, _ in sent] == [f"select * from t where ({tests})"] * 2
    assert [expression.rsplit(")", 1)[1] for expression in sent[0][1].values()] == ["a", "or", "true", "b"]


@pytest.mark.parametrize(("text", "mode", "message"), [("a b*", "wildcard", "one word"), ("...", "prefix", "at least one word"), ("", "wildcard", "one word")])
def test_a_term_level_query_without_words_is_refused(text: str, mode: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        runtime.term_patterns(text, mode)


def test_an_auto_id_insert_returns_its_keys_in_order(fake: FakeVespa) -> None:
    """The keys come back in the order of the records, and a record that brings one stops the insert before the first request."""
    client = shelf(fake)
    before = len(fake.documents)
    result = runtime.write_keyed(client, "items", "id", [{"title": f"t{number}"} for number in range(3)], policy="error", counter="insert_count", window=3)
    keys = result["generated_keys"]
    assert result["insert_count"] == 3 and len(set(keys)) == 3 and len(fake.documents) == before + 3
    stored = {name.rsplit("::", 1)[1]: document for name, document in fake.documents.items()}
    assert [stored[key].get("fields", stored[key])["title"] for key in keys] == ["t0", "t1", "t2"]
    sent = len(fake.requests)
    with pytest.raises(ValueError, match="a record with the key id for an auto-id collection"):
        runtime.write_keyed(client, "items", "id", [{"title": "a"}, {"id": "own"}], policy="error", counter="insert_count")
    assert len(fake.requests) == sent


def test_a_whole_number_that_vespa_would_get_rounded_is_refused() -> None:
    assert runtime.plain(9007199254740991) == "9007199254740991" and runtime.plain(1e20) == "1" + "0" * 20
    assert runtime.plain(2 ** 60) == "1152921504606846976" and runtime.plain(10 ** 18) == "1" + "0" * 18
    for value in (9007199254740993, -9007199254740993):
        with pytest.raises(ValueError, match=f"the whole number {value}: .* varchar field"):
            runtime.plain(value)


def test_a_result_from_a_part_of_the_documents_is_an_error() -> None:
    """Vespa answers a query that runs out of time with HTTP 200 and says only in the coverage that documents are missing."""
    coverage: dict[str, Any] = {"coverage": 100, "full": True}

    class Client:
        url = ""

        def request(self, *_args: Any) -> Any:
            return 200, {"root": {"fields": {"totalCount": 7}, "coverage": coverage}}

    client: Any = Client()
    assert runtime.count(client, {"yql": "select * from t where true", "hits": 0}) == 7
    coverage.update(coverage=40, full=False, degraded={"match-phase": False, "timeout": True})
    with pytest.raises(runtime.VespaError, match=r"Vespa read 40 percent of the documents \(timeout\).*params \{ timeout MILLISECONDS \}") as raised:
        runtime.count(client, {"yql": "select * from t where true", "hits": 0})
    assert driver.translate(raised.value).code == "VE001" and driver.translate(raised.value).transient
