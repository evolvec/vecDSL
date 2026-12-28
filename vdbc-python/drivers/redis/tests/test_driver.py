"""Tests of vecdsl-driver-redis: the SPI parts, the credentials the client sends (against `fake_resp.FakeRedis`, a few
RESP2 commands), the error translation by the reply's error prefix, the shipped runtime, and, when VECDSL_TEST_REDIS_URL
names a Redis Open Source 8 server with the Query Engine (for example redis://127.0.0.1:6379, with the password of the
default user in VECDSL_REDIS_PASSWORD) and VECDSL_CLI_JAR the toolchain, programs through the core on that server."""

from __future__ import annotations

import os
import re
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import vecdsl_redis_runtime as runtime
from vecdsl import vdbc
from vecdsl_driver_redis import SUPPORTED, _adapt, driver

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_resp import VERSION, FakeRedis, closed_port  # noqa: E402

ROOT = Path(__file__).resolve().parents[4]
GENERATOR = ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/redis"
JAR = os.environ.get("VECDSL_CLI_JAR")
SERVER = os.environ.get("VECDSL_TEST_REDIS_URL")
SECRET = "s3cr3t-Pass-value!"


@pytest.fixture()
def fake() -> Iterator[FakeRedis]:
    server = FakeRedis(password=SECRET)
    try:
        yield server
    finally:
        server.close()


def test_descriptor_and_features() -> None:
    descriptor = driver.descriptor()
    assert descriptor.vendor == "redis" and descriptor.vdbc_version == "0.1"
    assert descriptor.sdk.package == "redis" and descriptor.sdk.supported == SUPPORTED == runtime.requirement()
    assert descriptor.conformance is vdbc.Conformance.EXECUTE
    features = driver.features()
    assert features.transactions == "none" and features.streaming is False and features.native_score is False
    assert features.cancel is False and features.timeout == "core" and features.async_style == "executor"
    assert features.session_settings == () and features.windowed_totals is False
    for url in ("vecdsl:redis:redis://127.0.0.1:6379", "vecdsl:redis:rediss://cache.example:6380",
                "vecdsl:redis:redis://127.0.0.1:6379/0"):
        assert driver.accepts(url), url
    for url in ("vecdsl:redis:", "vecdsl:redis:127.0.0.1:6379", "vecdsl:redis:redis://", "vecdsl:redis:http://x:1",
                "vecdsl:qdrant::memory:"):
        assert not driver.accepts(url), url


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_runtime_is_the_generators_with_the_pinned_range() -> None:
    template = (GENERATOR / "python" / "vecdsl_redis_runtime.py").read_text(encoding="utf-8")
    properties = dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", (GENERATOR / "redis.properties").read_text(
        encoding="utf-8"), re.M))
    expected = re.sub(r"\{\{([\w.]+)\}\}", lambda m: properties[m.group(1)], template)
    assert Path(runtime.__file__).read_text(encoding="utf-8") == expected


def test_credentials_come_from_the_resolver_and_are_never_echoed(fake: FakeRedis) -> None:
    url = f"vecdsl:redis:redis://127.0.0.1:{fake.port}"
    seen: list[str] = []

    def resolver(name: str) -> str | None:
        seen.append(name)
        return SECRET if name == "MY_PASSWORD" else None

    session = driver.open(url, {"passwordEnv": "MY_PASSWORD", "username": "reader"}, resolver)
    assert driver.is_valid(session) and driver.server_version(session) == VERSION
    assert seen == ["MY_PASSWORD"]  # the user is the option's, so VECDSL_REDIS_USER is not read
    assert fake.auths == [("reader", True)]
    driver.close(session)
    default_user = driver.open(url, {}, lambda name: SECRET if name == "VECDSL_REDIS_PASSWORD" else None)
    assert fake.auths[-1] == (None, True)  # the default user: AUTH <password>
    driver.close(default_user)
    with pytest.raises(vdbc.VdbcConnectionError) as anonymous:
        vdbc.connect(url, env=lambda name: None).capabilities().versions()
    # no credential: the server answers NOAUTH to the first command
    assert anonymous.value.code == "VN000" and SECRET not in str(anonymous.value)
    with pytest.raises(vdbc.VdbcConnectionError) as wrong:
        vdbc.connect(url, env=lambda name: "not-the-password")
    assert wrong.value.code == "VN000" and "not-the-password" not in str(wrong.value)
    for bad_url, options in ((url, {"unknown": 1}), (url, {"user": "x"}), ("vecdsl:redis:", {}),
                             (f"vecdsl:redis:redis://reader@127.0.0.1:{fake.port}", {}),
                             (f"vecdsl:redis:redis://127.0.0.1:{fake.port}/2", {}),
                             (f"vecdsl:redis:redis://127.0.0.1:{fake.port}/?db=0", {})):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            driver.open(bad_url, options, os.environ.get)
        assert raised.value.code == "VN000", bad_url
    for refused in (lambda: vdbc.connect(url, options={"password": SECRET}),
                    lambda: vdbc.connect(f"vecdsl:redis:redis://default:{SECRET}@127.0.0.1:{fake.port}")):
        with pytest.raises(vdbc.VdbcConnectionError) as raised:
            refused()
        assert raised.value.code == "VN002" and SECRET not in str(raised.value)


def test_one_connect_attempt_to_a_closed_port() -> None:
    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        vdbc.connect(f"vecdsl:redis:redis://127.0.0.1:{closed_port()}", options={"timeoutSeconds": 5},
                     env=lambda name: SECRET)
    # a refusal, or a timeout where the port is slow to refuse (about 2 s on Windows)
    assert raised.value.code in ("VN000", "VT000", "VT001") and SECRET not in str(raised.value)


def test_translate_by_error_prefix() -> None:
    from redis import exceptions

    cases: list[tuple[BaseException, str, bool, str]] = [
        (exceptions.ResponseError("Unknown index name", status_code="ERR"), "VE003", False, "ERR"),
        (exceptions.ResponseError("products: no such index"), "VE003", False, "ResponseError"),
        (exceptions.ResponseError("SEARCH_INDEX_NOT_FOUND Index not found: items"), "VE003", False,
         "SEARCH_INDEX_NOT_FOUND"),
        (exceptions.ResponseError("Index already exists", status_code="ERR"), "VE002", False, "ERR"),
        (exceptions.ResponseError("WRONGTYPE Operation against a key holding the wrong kind of value"), "VE000", False,
         "WRONGTYPE"),
        (exceptions.NoPermissionError("this user has no permissions to run the 'ft.search' command",
                                      status_code="NOPERM"), "VN000", True, "NOPERM"),
        (exceptions.AuthenticationError("invalid username-password pair", status_code="WRONGPASS"), "VN000", True,
         "WRONGPASS"),
        (exceptions.BusyLoadingError("Redis is loading the dataset in memory", status_code="LOADING"), "VE001", True,
         "LOADING"),
        (exceptions.ConnectionError("Error 111 connecting to 127.0.0.1:6379. Connection refused."), "VN000", True,
         "ConnectionError"),
        (exceptions.ConnectionError("Connection closed by server."), "VN001", True, "ConnectionError"),
        (exceptions.TimeoutError("Timeout reading from socket"), "VT000", True, "TimeoutError"),
        (runtime.ConflictError("another client changed a written key during the write (WATCH); nothing was written"),
         "VE002", False, "WATCH"),
        (TimeoutError("index products was still indexing after 60 seconds"), "VT000", True, "TimeoutError"),
        (KeyError("environment variable X is not set"), "VE003", False, "KeyError"),
        (ValueError("other"), "VE000", False, "ValueError"),
    ]
    for error, code, transient, vendor_code in cases:
        failure = driver.translate(error)
        assert (failure.code, failure.transient, failure.vendor_code) == (code, transient, vendor_code), error
        assert failure.vendor_message == str(error)
    wrapped = RuntimeError("statement failed")
    wrapped.__cause__ = exceptions.ResponseError("Unknown index name", status_code="ERR")
    assert driver.translate(wrapped).code == "VE003"


def test_wrap_opens_its_own_connection_and_leaves_the_client_open(fake: FakeRedis) -> None:
    import redis

    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        driver.wrap(object(), {})
    assert raised.value.code == "VN004"
    client = redis.Redis(host="127.0.0.1", port=fake.port, password=SECRET, protocol=2)
    assert client.ping() is True
    session = driver.wrap(client, {})
    assert not session.owned and session.client is client and session.settings == []
    assert session.runtime_client.connection not in client.connection_pool._available_connections
    assert driver.is_valid(session)
    driver.close(session)
    assert session.runtime_client.connection._sock is None  # the driver's own connection is closed
    assert client.ping() is True  # the application's client and its pool are untouched
    with pytest.raises(vdbc.VdbcConnectionError):
        driver.wrap(client, {"timeoutSeconds": 3})
    elsewhere = redis.Redis(host="127.0.0.1", port=fake.port, password=SECRET, db=3)
    with pytest.raises(vdbc.VdbcConnectionError) as database:
        driver.wrap(elsewhere, {})
    assert database.value.code == "VN000" and "database 0" in str(database.value)
    client.close()
    elsewhere.close()


def plan(kind: vdbc.ResultKind, node: dict[str, Any]) -> Any:
    collection = types.SimpleNamespace(key_field="sku", vector_fields={"v": {}})
    return types.SimpleNamespace(kind=kind, ir=node, collections={"items": collection})


def test_tag_parameters_double_backslashes_and_text_parameters_keep_them() -> None:
    # server finding 4: the Query Engine reads a backslash in a TAG parameter value as an escape
    args = runtime._expand({"command": ["FT.SEARCH", "items", "(@vecdsl_exact_note:{$p0} -@genre:{$p1 | $p2}) @title:($p3)",
                                        "DIALECT", "2"],
                            "params": {"p0": "back \\ slash", "p1": "a\\b", "p2": "plain", "p3": "c\\d"}})
    start = args.index("PARAMS") + 2
    params = dict(zip(args[start::2], args[start + 1::2]))
    assert params == {"p0": "back \\\\ slash", "p1": "a\\\\b", "p2": "plain", "p3": "c\\d"}


def test_hits_take_the_key_and_score() -> None:
    scored = {"$type": "VectorSearch", "collection": "items", "$norm": {"score": {}}, "withVectors": True}
    hits = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"id": 7, "score": 0.5, "title": "a", "v": [1.0]}])
    assert hits[0].key == 7 and hits[0].score == 0.5 and hits[0].fields == {"title": "a"}
    assert hits[0].vectors == {"v": [1.0]}
    named = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"id": 8, "sku": 8, "score": 1, "title": "b"}])
    assert named[0].key == 8 and named[0].fields == {"title": "b"}
    unscored = {"$type": "Scroll", "collection": "items"}
    rows = _adapt(plan(vdbc.ResultKind.ROWS, unscored), [{"id": 1, "score": 3}])
    assert rows[0].key == 1 and rows[0].score is None and rows[0].fields == {"score": 3}
    shaped = _adapt(plan(vdbc.ResultKind.ROWS, scored), {"hits": [{"id": 2, "score": 1.0}], "total": 1})
    assert shaped["hits"][0].key == 2 and shaped["total"] == 1
    groups = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"group": "g", "hits": [{"id": 3, "score": 1}]}])
    assert groups[0]["group"] == "g" and groups[0]["hits"][0].key == 3


def cleanup_program(text: str) -> str:
    """The demo up to its seed, then a drop: the demo leaves its collection behind, and a drop needs the collection
    declared in the same program. Run after the demo, so that a recording or a TCK run starts on an empty server."""
    return text.split("\nseed:")[0] + "\n\ndropProducts: drop products if-exists\n"


@pytest.mark.skipif(not (JAR and SERVER), reason="needs a Redis server with the Query Engine (VECDSL_TEST_REDIS_URL) "
                                                 "and the toolchain")
def test_a_failing_statement_through_the_core_keeps_the_vendor_error() -> None:
    sys.path.insert(0, str(ROOT / "vdbc-tck"))
    from tcklib.execute import PROGRAMS

    with vdbc.connect(f"vecdsl:redis:{SERVER}") as connection:
        prepared = connection.prepare(PROGRAMS["tck_order"])
        try:
            with pytest.raises(vdbc.ExecutionError) as raised:
                prepared.execute()
            error = raised.value
            assert error.code == "VE003" and error.failed_label == "countMissing"
            assert [r.label for r in error.completed] == ["dropItems"]
            cause = error.__cause__
            assert isinstance(cause, vdbc.Error)
            vendor = cause.diagnostics[0].vendor
            assert vendor is not None and vendor.message == str(cause.__cause__)
            password = os.environ.get("VECDSL_REDIS_PASSWORD")
            assert not password or password not in str(error)
            assert prepared.execute("createItems").kind is vdbc.ResultKind.DONE
            assert prepared.execute("countMissing").value() == 0
        finally:
            prepared.execute("dropItems")


@pytest.mark.skipif(not (JAR and SERVER), reason="needs a Redis server with the Query Engine (VECDSL_TEST_REDIS_URL) "
                                                 "and the toolchain")
def test_the_demo_program_through_the_core_on_a_server() -> None:
    text = (ROOT / "spec/conformance/redis_demo/program.vecDSL").read_text(encoding="utf-8")
    with vdbc.connect(f"vecdsl:redis:{SERVER}") as connection:
        try:
            executed = connection.prepare(text).execute()
            assert [h.key for h in executed["similar"].rows()] == [1, 2, 4]
            assert [h.key for h in executed["byId"].rows()] == [1, 2]
            assert str(connection.capabilities().versions().server).startswith("8.10")
        finally:
            connection.prepare(cleanup_program(text)).execute()


@pytest.mark.skipif(not SERVER, reason="needs a Redis server (VECDSL_TEST_REDIS_URL)")
def test_wrap_on_a_server_runs_the_runtime_on_its_own_connection() -> None:
    import redis

    endpoint = SERVER.split("//", 1)[1].split("/", 1)[0]
    host, port = endpoint.rsplit(":", 1)
    client = redis.Redis(host=host, port=int(port), password=os.environ.get("VECDSL_REDIS_PASSWORD"),
                         decode_responses=True, protocol=3)
    session = driver.wrap(client, {})
    try:
        assert isinstance(runtime.command(session.runtime_client, ["FT._LIST"]), list)  # RESP2 on its own connection
        assert client.ping() is True
    finally:
        driver.close(session)
        client.close()


@pytest.mark.parametrize(("mode", "text"), [
    ("and", "$t_0 $t_1"), ("or", "$t_0 | $t_1"), ("prefix", "$t_0* $t_1*"), ("any-prefix", "$t_0* | $t_1*"),
    ("fuzzy2", "%%$t_0%% %%$t_1%%"), ("any-fuzzy2", "%%$t_0%% | %%$t_1%%"), ("prefixlast", "$t_0 $t_1*")])
def test_a_query_text_joins_its_terms_by_the_operator(mode: str, text: str) -> None:
    args = runtime._expand({"command": ["FT.SEARCH", "items", "@title:({{" + mode + ":t}})", "DIALECT", "2"], "texts": {"t": "red fox"}})
    assert args[2] == f"@title:({text})"


def test_the_bounds_of_a_hybrid_search_apply_to_the_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """The bounds of a hybrid search drop hits of the selected page; no later record moves up (SEMANTICS.md, ScoreBounds)."""
    monkeypatch.setattr(runtime, "_scored", lambda *_arguments: ([(f"items:{i}", 1.0 / i) for i in (1, 2, 3)], 3))
    monkeypatch.setattr(runtime, "_documents", lambda _client, names: [{"id": int(name.split(":")[1])} for name in names])

    def keys(limit: int, offset: int, low: float | None = None, high: float | None = None) -> list[int]:
        return [hit["id"] for hit in runtime.hybrid(None, [{}, {}], "rrf", "id", [], limit, offset, low=low, high=high)]  # type: ignore[arg-type]

    assert keys(2, 0) == [1, 2]
    assert keys(2, 0, high=0.0325) == [2]  # the fused scores are 0.0328, 0.0323 and 0.0317
    assert keys(2, 1, high=0.0325) == [2, 3] and keys(1, 1, low=0.0325) == []


def test_an_auto_id_insert_returns_its_keys_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """The keys come back in the order of the records, and a record that brings one stops the insert before the first request."""
    written: list[dict[str, Any]] = []

    def write_into(_plan: Any, _prefix: str, _key: str, records: list[dict[str, Any]], *_rest: Any) -> int:
        written.extend(records)
        return len(records)

    monkeypatch.setattr(runtime, "_Plan", lambda _client: types.SimpleNamespace(commit=lambda _wait: None))
    monkeypatch.setattr(runtime, "_write_into", write_into)
    client: Any = None
    result = runtime.write(client, "notes:", "id", [{"title": f"t{number}"} for number in range(3)], "error", "insert_count", batch_size=2, auto_id=True)
    keys = result["generated_keys"]
    assert result["insert_count"] == 3 and len(set(keys)) == 3
    assert written == [{"id": key, "title": f"t{number}"} for number, key in enumerate(keys)]
    with pytest.raises(ValueError, match="a record with the key id for an auto-id collection"):
        runtime.write(client, "notes:", "id", [{"id": "own"}], "error", "insert_count", auto_id=True)
    assert len(written) == 3


def test_wait_awaits_the_append_only_file_once_after_the_last_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    """Also when a later batch is refused: the batches written before it are awaited, and the caller gets the refusal."""
    sent: list[str] = []
    stored: set[str] = set()

    class Client:
        def call(self, *args: Any) -> Any:
            sent.append(args[0])
            if args[0] == "JSON.MGET":
                return ['[{"id":1}]' if key in stored else None for key in args[1:-1]]
            return {"WAITAOF": [1, 0], "PTTL": -1}.get(args[0], "OK")

    def seen() -> list[str]:
        return [name for name in sent if name in ("EXEC", "WAITAOF", "PTTL")]

    options: dict[str, Any] = {"policy": "error", "counter": "insert_count", "wait": True, "batch_size": 2}
    records = [{"id": number} for number in range(1, 6)]
    assert runtime.write(Client(), "n:", "id", records, **options) == {"insert_count": 5}
    assert seen() == ["EXEC", "EXEC", "EXEC", "WAITAOF"]
    sent.clear()
    stored.add("n:4")
    with pytest.raises(ValueError, match="duplicate key n:4"):
        runtime.write(Client(), "n:", "id", records, **options)
    assert seen() == ["EXEC", "PTTL", "WAITAOF"]


def test_a_whole_number_that_redis_would_round_is_refused() -> None:
    assert runtime.plain(9007199254740991) == "9007199254740991" and runtime.plain(1e300).startswith("1" + "0" * 20)
    assert runtime.plain(2 ** 60) == "1152921504606846976" and runtime.plain(10 ** 18) == "1" + "0" * 18
    for value in (9007199254740993, -9007199254740993):
        with pytest.raises(ValueError, match=f"the whole number {value}: .* varchar field"):
            runtime.plain(value)


def test_create_collection_returns_after_the_scan_of_the_existing_keys() -> None:
    """A scan that still runs indexes the documents written meanwhile twice, which changes the statistics of keyword scores."""
    sent: list[str] = []

    class Client:
        def call(self, *args: Any) -> Any:
            sent.append(args[0])
            return ["indexing", "1" if sent.count("FT.INFO") < 3 else "0", "percent_indexed", "1"] if args[0] == "FT.INFO" else "OK"

    client: Any = Client()
    assert runtime.command(client, ["FT.CREATE", "items", "ON", "JSON"]) == "OK"
    assert sent == ["FT.CREATE", "FT.INFO", "FT.INFO", "FT.INFO"]
    runtime.command(client, ["FT.ALIASADD", "a", "items"])
    assert sent[-1] == "FT.ALIASADD"
