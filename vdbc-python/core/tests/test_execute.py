"""Tests of level VDBC Execute in the core that need no vendor SDK: the IR range at `initialize`, loading a generated
module, the error factory, result normalization, the driver toolkit, and a fake driver through the toolchain."""

from __future__ import annotations

import hashlib
import os
import sys
import threading
import time
import types
from pathlib import Path
from typing import Any

import pytest

from vecdsl import _cache, _coverage, _driver, _load, _toolchain, vdbc

ROOT = Path(__file__).resolve().parents[3]
JAR = os.environ.get("VECDSL_CLI_JAR")


def initialize_answer(language: str, writes: list[str]) -> dict[str, Any]:
    return {"protocol": "1", "toolchain": "0.1.0", "language": language, "ir": {"writes": writes, "reads": writes},
            "targets": [{"id": v, "coverageSha256": _coverage.load(v).file_sha256} for v in _coverage.vendors()]}


@pytest.mark.parametrize("language, writes", [("1.0", ["1.0"]), ("1.1", ["1.1"]), ("1.1", ["1.0", "1.1"])])
def test_initialize_accepts_every_ir_1_x(language: str, writes: list[str]) -> None:
    saved = list(vdbc._TOOLCHAIN_IR)
    try:
        vdbc._validate_toolchain(initialize_answer(language, writes))
        assert vdbc._TOOLCHAIN_IR == [max(writes)]
    finally:
        vdbc._TOOLCHAIN_IR[:] = saved


@pytest.mark.parametrize("language, writes", [("2.0", ["2.0"]), ("1.1", ["2.0"]), ("1.0", ["0.9"])])
def test_initialize_refuses_ir_outside_the_range(language: str, writes: list[str]) -> None:
    with pytest.raises(_toolchain.ToolchainFailure):
        vdbc._validate_toolchain(initialize_answer(language, writes))


def test_ir_documents_1_1_are_in_range() -> None:
    assert vdbc._in_range("1.1") and vdbc._in_range("1.9.3") and not vdbc._in_range("2.0")


GENERATED = '''"""A generated program (shape of vecdsl gen)."""
import vecdsl_fake_runtime as rt


class Tiny:
    def __init__(self, client=None):
        self.client = client

    def connect_local(self):
        return None

    def similar(self, query_vector, top):
        return rt.search(self.client, query_vector, top)

    def total(self):
        return rt.count(self.client)


def run(client=None, **parameters):
    names = {"queryVector": "query_vector", "top": "top"}
    values = {names.get(name, name): value for name, value in parameters.items()}
    values.setdefault("query_vector", [1.0, 0.0])
    values.setdefault("top", 2)
    program = Tiny(client)
    return {
        "connect_local": program.connect_local(),
        "similar": program.similar(query_vector=values["query_vector"], top=values["top"]),
        "total": program.total(),
    }
'''
RUNTIME = '''def search(client, vector, top):
    return [{"id": i, "score": 1.0 - i / 10, "title": f"t{i}"} for i in range(top)]


def count(client):
    return client["rows"]
'''


def write_module(folder: Path, runtime: str = RUNTIME) -> tuple[_cache.Module, _cache.Key]:
    key = _cache.Key("b" * 64, "chroma", "python", "0.1.0")
    files = {"chroma/python/tiny.py": GENERATED, "chroma/python/vecdsl_fake_runtime.py": runtime}
    manifest = {"irHash": key.ir_hash, "target": key.target, "lang": key.lang, "toolchain": key.toolchain,
                "files": [{"path": p, "sha256": hashlib.sha256(c.encode()).hexdigest()} for p, c in files.items()]}
    return _cache.store(folder, key, [{"path": p, "content": c} for p, c in files.items()], manifest, []), key


def test_read_run_lists_the_calls_in_document_order() -> None:
    class_name, calls = _load.read_run(GENERATED)
    assert class_name == "Tiny"
    assert [c.method for c in calls] == ["connect_local", "similar", "total"]
    assert calls[1].arguments == {"query_vector": "queryVector", "top": "top"}


def test_load_checks_the_installed_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    module, key = write_module(tmp_path / "cache")
    with pytest.raises(_load.LoadFailure) as missing:
        _load.load(module, key)
    assert missing.value.detail == "vecdsl.core.runtime" and "not installed" in str(missing.value)
    installed = tmp_path / "site"
    installed.mkdir()
    (installed / "vecdsl_fake_runtime.py").write_text(RUNTIME.replace("i / 10", "i / 20"), encoding="utf-8")
    monkeypatch.syspath_prepend(str(installed))
    with pytest.raises(_load.LoadFailure) as differs:
        _load.load(module, key)
    assert "differs from the one the toolchain generated" in str(differs.value)
    (installed / "vecdsl_fake_runtime.py").write_text(RUNTIME, encoding="utf-8")
    sys.modules.pop("vecdsl_fake_runtime", None)
    loaded = _load.load(module, key)
    compiled = _load.Compiled(loaded, loaded.calls[1])
    assert compiled(None, {"queryVector": [1.0, 0.0], "top": 3})[2]["title"] == "t2"
    assert compiled.function is loaded.program_class.similar
    (module.folder / "chroma/python/tiny.py").write_text(GENERATED + "# changed\n", encoding="utf-8")
    with pytest.raises(_load.LoadFailure) as changed:
        _load.load(module, key)
    assert changed.value.detail == "vecdsl.core.manifest"


def cached_module(folder: Path, runtime: str) -> tuple[_cache.Module, _cache.Key]:
    """A module as a later prepare finds it in the cache."""
    _, key = write_module(folder, runtime)
    found = _cache.lookup(folder, key)
    assert found is not None
    return found, key


def prepared_over(module: _cache.Module, key: _cache.Key) -> Any:
    methods = [{"$type": "Connection", "name": "connect_local"}, {"$type": "VectorSearch", "name": "similar"},
               {"$type": "Count", "name": "total"}]
    statements = [types.SimpleNamespace(info=types.SimpleNamespace(index=i, label=m["name"], construct=m["$type"],
                                                                   kind=vdbc.ResultKind.ROWS, parameters=(), provenance=()),
                                        method=m, score=None, columns=[], env=[]) for i, m in enumerate(methods)]
    return vdbc._Prepared(key.target, "", {"program": {"methods": methods}}, key.ir_hash, [], statements,  # type: ignore[arg-type]
                          [], module, vdbc.ConcealedPolicy.ALLOW, key.toolchain, "sha256:" + "c" * 64)


def test_a_cached_module_with_another_runtime_is_generated_once_more(tmp_path: Path,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    """SPEC 3.1, item 3: a module from the cache that fails the runtime identity check is dropped and generated once
    more (here: the toolchain is a fake that writes the current runtime), instead of a VI000 finding."""
    stale, key = cached_module(tmp_path / "cache", RUNTIME.replace("i / 10", "i / 20"))
    installed = tmp_path / "site"
    installed.mkdir()
    (installed / "vecdsl_fake_runtime.py").write_text(RUNTIME, encoding="utf-8")
    monkeypatch.syspath_prepend(str(installed))
    sys.modules.pop("vecdsl_fake_runtime", None)
    asked: list[dict[str, Any]] = []

    def generator(target: str, toolchain: str, build: str, ir_hash: str, params: dict[str, Any],
                  labels: list[str | None], use_cache: bool = True) -> tuple[_cache.Module, str, None]:
        asked.append({"use_cache": use_cache, "build": build, "labels": labels, "params": sorted(params)})
        fresh, _ = write_module(tmp_path / "fresh")
        return fresh, "cache.miss", None

    monkeypatch.setattr(vdbc, "_module", generator)
    prepared = prepared_over(stale, key)
    assert stale.origin == "cache"
    vdbc._attach_plans(prepared)
    assert asked == [{"use_cache": False, "build": "sha256:" + "c" * 64,
                      "labels": ["connect_local", "similar", "total"], "params": ["ir", "target"]}]
    assert not stale.folder.exists()  # the stale module was dropped from the cache
    assert prepared.plans is not None and len(prepared.plans) == 3
    assert not [d for d in prepared.diagnostics if d.code == "VI000"]


def test_a_second_runtime_difference_is_still_vi000(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stale, key = cached_module(tmp_path / "cache", RUNTIME.replace("i / 10", "i / 20"))
    installed = tmp_path / "site"
    installed.mkdir()
    (installed / "vecdsl_fake_runtime.py").write_text(RUNTIME, encoding="utf-8")
    monkeypatch.syspath_prepend(str(installed))
    calls: list[bool] = []

    def generator(*args: Any, use_cache: bool = True) -> tuple[_cache.Module, str, None]:
        calls.append(use_cache)
        again, _ = write_module(tmp_path / "again", RUNTIME.replace("i / 10", "i / 30"))
        return again, "cache.miss", None

    monkeypatch.setattr(vdbc, "_module", generator)
    prepared = prepared_over(stale, key)
    vdbc._attach_plans(prepared)
    assert calls == [False]  # generated once, not in a loop
    assert prepared.plans is None
    finding = [d for d in prepared.diagnostics if d.code == "VI000"]
    assert len(finding) == 1 and finding[0].detail == "vecdsl.core.runtime"


def test_a_module_not_from_the_cache_is_not_generated_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    generated, key = write_module(tmp_path / "cache", RUNTIME.replace("i / 10", "i / 20"))
    installed = tmp_path / "site"
    installed.mkdir()
    (installed / "vecdsl_fake_runtime.py").write_text(RUNTIME, encoding="utf-8")
    monkeypatch.syspath_prepend(str(installed))
    monkeypatch.setattr(vdbc, "_module", lambda *a, **k: pytest.fail("generated again"))
    fresh = _cache.Module(generated.folder, generated.manifest, generated.refusals, "toolchain")
    prepared = prepared_over(fresh, key)
    vdbc._attach_plans(prepared)
    assert prepared.plans is None and generated.folder.exists()
    assert [d.detail for d in prepared.diagnostics if d.code == "VI000"] == ["vecdsl.core.runtime"]


@pytest.mark.parametrize("code, cls, transient", [
    ("VE000", vdbc.VendorError, False), ("VE001", vdbc.VendorError, True), ("VE002", vdbc.VendorConflictError, False),
    ("VE003", vdbc.VendorError, False), ("VN003", vdbc.VdbcConnectionError, False),
    ("VN004", vdbc.VdbcConnectionError, False), ("VT000", vdbc.VdbcTimeoutError, True),
    ("VC003", vdbc.CapabilityError, False), ("VS000", vdbc.StateError, False), ("VI000", vdbc.DriverInternalError, False),
])
def test_error_factory_follows_spec_8(code: str, cls: type[vdbc.Error], transient: bool) -> None:
    error = _driver.error(code, "message", ValueError("vendor"))
    assert type(error) is cls and error.code == code and error.transient is transient
    assert isinstance(error.__cause__, ValueError) and error.diagnostics[0].source == "driver"


def test_watch_interrupts_at_the_deadline_and_on_cancel() -> None:
    interrupted = threading.Event()
    with _driver.Watch(50, lambda: False, interrupted.set) as watch:
        assert interrupted.wait(2)
    assert watch.reason == "timeout"
    cancel = threading.Event()
    stopped = threading.Event()
    with _driver.Watch(None, cancel.is_set, stopped.set) as watch:
        time.sleep(0.05)
        assert not stopped.is_set()
        cancel.set()
        assert stopped.wait(2)
    assert watch.reason == "cancel"


def test_env_goes_through_the_connection_resolver(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = types.ModuleType("vecdsl_env_runtime")

    def env(name: str) -> str:
        value = os.environ.get(name)
        if value is None:
            raise KeyError(name)
        return value

    runtime.env = env  # type: ignore[attr-defined]
    _driver.use_env(runtime)
    monkeypatch.setenv("VDBC_TEST_V", "process")
    assert runtime.env("VDBC_TEST_V") == "process"
    with _driver.env_scope(lambda name: "resolver"):
        assert runtime.env("VDBC_TEST_V") == "resolver"
    with _driver.env_scope(lambda name: None), pytest.raises(KeyError):
        runtime.env("VDBC_TEST_V")


class FakeInfo:
    def __init__(self, kind: vdbc.ResultKind, method: dict[str, Any]) -> None:
        self.info = vdbc._new(vdbc.StatementInfo)._init(0, "s", f"Method {method['$type']}", kind, (), (), ())
        self.method = method
        self.score = None
        self.columns: list[vdbc.ColumnInfo] = []
        self.env: list[str] = []


def plan_for(statement: FakeInfo) -> Any:
    plan = types.SimpleNamespace(index=0, label="s", construct=statement.info.construct, kind=statement.info.kind,
                                 ir=statement.method, collections={}, parameters=(), provenance=())
    plan._collection = lambda: types.SimpleNamespace(key_field="sku")
    return plan


def test_normalization_of_every_kind() -> None:
    rows = FakeInfo(vdbc.ResultKind.ROWS, {"$type": "Scroll"})
    hits = [_driver.Candidate(1, None, {"a": 1}), _driver.Candidate(2, None, {"a": 2}), _driver.Candidate(3, None, {})]
    result = vdbc._result(plan_for(rows), rows, hits, 1.0, 2, False)  # type: ignore[arg-type]
    assert [h.key for h in result.rows()] == [1, 2] and result.rows().fetch_all() == []
    grouped = vdbc._result(plan_for(rows), rows, {"hits": [], "groups": [{"group": "g", "hits": hits[:1]}], "total": 7},
                           1.0, None, False)  # type: ignore[arg-type]
    assert grouped.rows().groups()[0].value == "g" and grouped.rows().total() == 7  # type: ignore[index]
    assert grouped.rows().fetch_all()[0].key_field == "sku"
    count = FakeInfo(vdbc.ResultKind.COUNT, {"$type": "Insert"})
    assert vdbc._result(plan_for(count), count, {"insert_count": 4, "skipped": 1}, 1.0, None, False).count() == 4  # type: ignore[arg-type]
    assert vdbc._result(plan_for(count), count, {"insert_count": 4}, 1.0, None, False).generated_keys() == ()  # type: ignore[arg-type]
    keyed = vdbc._result(plan_for(count), count, {"insert_count": 2, "generated_keys": [7, "k"]}, 1.0, None, False)  # type: ignore[arg-type]
    assert dict(keyed.counts()) == {"insert_count": 2} and list(keyed.generated_keys()) == [7, "k"]
    done = FakeInfo(vdbc.ResultKind.DONE, {"$type": "Snapshot"})
    snapshot = vdbc._result(plan_for(done), done, {"snapshot": "s1", "version": 3}, 1.0, None, False)  # type: ignore[arg-type]
    assert snapshot.applied() is None and snapshot.details() == {"snapshot": "s1", "version": 3}
    batch = FakeInfo(vdbc.ResultKind.BATCH, {"$type": "Transaction", "methods": [{"$type": "Insert"},
                                                                                {"$type": "Update"}]})
    items = vdbc._result(plan_for(batch), batch, [{"insert_count": 1}, {"update_count": 2}], 1.0, None, False).items()  # type: ignore[arg-type]
    assert [i.kind for i in items] == [vdbc.ResultKind.COUNT, vdbc.ResultKind.COUNT] and items[1].count() == 2
