"""Tests of the core that need no toolchain: coverage index, errors, URLs, binding checks, the cache, the command
resolution order and the IR views."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from vecdsl import _cache, _coverage, _ir, _toolchain, vdbc

VENDORS = ["chroma", "duckdb", "elasticsearch", "lancedb", "milvus", "mongodb", "opensearch", "oracledb", "pgvector",
           "pinecone", "qdrant", "redis", "vespa", "weaviate"]


def test_fourteen_index_files_are_shipped() -> None:
    assert _coverage.vendors() == VENDORS
    for vendor in VENDORS:
        index = _coverage.load(vendor)
        assert index.vendor == vendor
        assert len(index.rows) == 456
        assert index.file_sha256 == hashlib.sha256(_coverage.file_bytes(vendor)).hexdigest()


def test_capabilities_answer_from_the_index(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    caps = vdbc.capabilities("qdrant")
    summary = caps.coverage()
    assert summary.vendor == "qdrant"
    assert summary.rows == 456
    assert summary.pending + sum(summary.by_status.values()) == 456
    row = caps.status("Snapshot.scope")  # shipped: not pending
    assert row is not None and row.pending is vdbc.Pending.NONE and row.index_sha256 == summary.sha256
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "vdbc-tck" / "tools"))
    import pending_fixture  # the synthetic coverage index of VC002: Snapshot.scope pending
    monkeypatch.setenv(_coverage.OVERLAY_ENV, str(pending_fixture.write(tmp_path / "pending")))
    _coverage._CACHE.pop("qdrant", None)
    try:
        fixture = vdbc.capabilities("qdrant")
        pending = fixture.status("Snapshot.scope")
        assert pending is not None and pending.pending is vdbc.Pending.CONSTRUCT
        assert fixture.coverage().pending == 1 and pending.index_sha256 == fixture.coverage().sha256
    finally:
        monkeypatch.delenv(_coverage.OVERLAY_ENV)
        _coverage._CACHE.pop("qdrant", None)
    assert caps.status("No.such") is None
    assert all(r.construct.startswith("Method ") for r in caps.rows(prefix="Method "))
    installed = {d.vendor() for d in vdbc.drivers()}
    assert (caps.features() is None) == ("qdrant" not in installed)  # level Core unless the Qdrant driver is installed
    assert vdbc.capabilities("pinecone").features() is None  # driverless in these tests (conftest.py)


def test_unknown_vendor_is_vc005() -> None:
    with pytest.raises(vdbc.CapabilityError) as raised:
        vdbc.connect("vecdsl:novendor:localhost")
    assert raised.value.code == "VC005"
    assert raised.value.category == "capability"
    assert raised.value.transient is False


def test_url_and_option_secrets_are_vn002() -> None:
    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        vdbc.connect("vecdsl:qdrant:http://user:secret@localhost:6333")
    assert raised.value.code == "VN002"
    with pytest.raises(vdbc.VdbcConnectionError):
        vdbc.connect("vecdsl:qdrant:http://localhost:6333", options={"apiKey": "x"})
    # a vendor the tests keep driverless (conftest.py), so the connection is at level Core whatever is installed
    connection = vdbc.connect("vecdsl:pinecone:https://index.example", options={"apiKeyEnv": "VECDSL_PINECONE_API_KEY"})
    assert connection.target() == "pinecone"


def test_bad_url_is_vn000_and_transient() -> None:
    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        vdbc.connect("jdbc:duckdb:")
    assert raised.value.code == "VN000"
    assert raised.value.transient is True


def test_connection_lifecycle() -> None:
    connection = vdbc._core_connection("duckdb")
    assert connection.is_valid()
    connection.commit()
    with pytest.raises(vdbc.CapabilityError) as raised:
        connection.rollback()
    assert raised.value.code == "VC007"
    connection.close()
    connection.close()
    assert connection.closed and not connection.is_valid()
    with pytest.raises(vdbc.StateError) as closed:
        connection.prepare("script s\n")
    assert closed.value.code == "VS000"


def test_wrap_does_not_own_the_client() -> None:
    client = object()
    connection = vdbc.wrap(client, "pinecone")  # level Core: driverless in these tests (conftest.py)
    assert connection.unwrap() is client


def test_error_classes_follow_db_api() -> None:
    assert issubclass(vdbc.PrepareError, vdbc.ProgrammingError)
    assert issubclass(vdbc.BindingDataError, vdbc.DataError)
    assert issubclass(vdbc.CapabilityError, vdbc.NotSupportedError)
    assert issubclass(vdbc.VendorConflictError, vdbc.IntegrityError)
    assert issubclass(vdbc.VdbcTimeoutError, vdbc.OperationalError)
    assert issubclass(vdbc.DriverInternalError, vdbc.InternalError)
    assert not hasattr(vdbc, "ConnectionError") and not hasattr(vdbc, "TimeoutError")
    error = vdbc.VdbcTimeoutError("slow", _code="VT000")
    assert error.transient and error.category == "timeout" and error.diagnostics[0].detail == "VT000"


@pytest.mark.parametrize("kind,good,bad", [
    ("vector", [0.1, 2], "abc"),
    ("sparse_vector", vdbc.SparseVector([0, 3], [1.0, 0.5]), [1.0, 2.0]),
    ("multi_vector", [[0.1, 0.2]], [0.1, 0.2]),
    ("text", "x", 42),
    ("int", 3, 1.5),
    ("float", 60.5, "cheap"),
    ("bool", True, "yes"),
    ("string_list", ["a"], "a"),
    ("records", [{"id": 1}], {"id": 1}),
    ("json", {"a": [1, None]}, {1, 2}),
])
def test_binding_types(kind: str, good: object, bad: object) -> None:
    parameter_type = vdbc.ParamType(kind)
    assert vdbc._type_ok(parameter_type, good)
    assert not vdbc._type_ok(parameter_type, bad)


def test_int_is_not_bool() -> None:
    assert not vdbc._type_ok(vdbc.ParamType.INT, True)
    assert vdbc._type_ok(vdbc.ParamType.FLOAT, 3)


def test_cache_roundtrip(tmp_path: Path) -> None:
    key = _cache.Key("a" * 64, "duckdb", "python", "0.1.0")
    content = "def similar(rt):\n    return rt.unsupported(\"duckdb\", \"x\")\n"
    files = [{"path": "duckdb/python/p.py", "content": content}]
    manifest = {"irHash": key.ir_hash, "target": "duckdb", "lang": "python", "language": "1.0", "toolchain": "0.1.0",
                "files": [{"path": "duckdb/python/p.py", "sha256": hashlib.sha256(content.encode()).hexdigest()}]}
    stored = _cache.store(tmp_path, key, files, manifest, [{"index": 0}])
    assert stored.origin == "toolchain"
    hit = _cache.lookup(tmp_path, key)
    assert hit is not None and hit.refusals == [{"index": 0}]
    assert _cache.lookup(tmp_path, _cache.Key("a" * 64, "duckdb", "python", "0.2.0")) is None
    (hit.folder / "duckdb/python/p.py").write_text(content + "# changed\n", encoding="utf-8")
    assert _cache.lookup(tmp_path, key) is None
    refusals = _cache.scan_refusals(tmp_path / key.folder_name(), manifest, "duckdb", ["similar"])
    assert refusals and refusals[0]["statement"] == "similar" and refusals[0]["feature"] == "x"


def test_cache_key_includes_the_toolchain_build(tmp_path: Path) -> None:
    files = [{"path": "duckdb/python/p.py", "content": "x = 1\n"}]
    manifest = {"irHash": "a" * 64, "target": "duckdb", "lang": "python", "toolchain": "0.1.0",
                "files": [{"path": "duckdb/python/p.py", "sha256": hashlib.sha256(b"x = 1\n").hexdigest()}]}
    first = _cache.Key("a" * 64, "duckdb", "python", "0.1.0", "sha256:" + "1" * 64)
    second = _cache.Key("a" * 64, "duckdb", "python", "0.1.0", "sha256:" + "2" * 64)
    assert first.folder_name() != second.folder_name()
    # a toolchain that reports no build keeps the folder of the four-part key
    assert _cache.Key("a" * 64, "duckdb", "python", "0.1.0").folder_name() == hashlib.sha256(
        "\n".join(("a" * 64, "duckdb", "python", "0.1.0")).encode()).hexdigest()
    _cache.store(tmp_path, first, files, manifest, [])
    assert _cache.lookup(tmp_path, first) is not None
    assert _cache.lookup(tmp_path, second) is None  # same version, another build: a miss
    stored = _cache.store(tmp_path, second, files, manifest, [])
    assert stored.folder != _cache.lookup(tmp_path, first).folder  # type: ignore[union-attr]
    _cache.drop(stored)
    assert _cache.lookup(tmp_path, second) is None and _cache.lookup(tmp_path, first) is not None


def test_command_resolution_order(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    command, origin = _toolchain.resolve_command(_toolchain.Settings(command=("vecdsl", "serve")))
    assert command == ["vecdsl", "serve"] and origin == "option toolchain.command"
    monkeypatch.delenv("JAVA_HOME", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv(_toolchain.JAR_ENV, raising=False)
    with pytest.raises(_toolchain.ToolchainFailure) as raised:
        _toolchain.resolve_command(_toolchain.Settings())
    assert "vecdsl-toolchain" in str(raised.value) and "toolchain.jar" in str(raised.value)


def test_bundled_package_comes_before_java(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    package = tmp_path / "vecdsl_toolchain"
    package.mkdir()
    (package / "__init__.py").write_text("def serve_command():\n    return ['bundled-java', 'serve']\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        command, origin = _toolchain.resolve_command(_toolchain.Settings())
    finally:
        sys.modules.pop("vecdsl_toolchain", None)
    assert command == ["bundled-java", "serve"] and origin == "package vecdsl_toolchain"


def test_missing_toolchain_is_vi000() -> None:
    script = ("from vecdsl import vdbc\n"
              "try:\n"
              "    vdbc.prepare('script s\\n', 'duckdb', toolchain=vdbc.ToolchainOptions(command=['/no/such/vecdsl']))\n"
              "except vdbc.DriverInternalError as e:\n"
              "    print(e.code)\n")
    completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
    assert completed.stdout.strip() == "VI000"


def test_core_options_are_fixed_on_first_use() -> None:
    script = ("from vecdsl import vdbc\n"
              "vdbc._driver_for = lambda vendor: None\n"  # level Core whatever is installed
              "vdbc.connect('vecdsl:pinecone:', options={'cache.dir': '/tmp/a'})\n"
              "try:\n"
              "    vdbc.connect('vecdsl:pinecone:', options={'cache.dir': '/tmp/b'})\n"
              "except vdbc.DriverInternalError as e:\n"
              "    print(e.code)\n")
    completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
    assert completed.stdout.strip() == "VI000"


def test_import_guard_names_the_minimum() -> None:
    root = str(Path(vdbc.__file__).resolve().parent.parent)
    script = f"import sys; sys.version_info = (3, 10, 0, 'final', 0); sys.path.insert(0, {root!r}); import vecdsl"
    completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
    assert completed.returncode != 0 and "3.11" in completed.stderr


def test_ir_views() -> None:
    program = {"parameters": [], "methods": [
        {"$type": "Create", "name": "c", "definition": {"$type": "VectorCollection", "name": "items", "fields": [
            {"$type": "VectorField", "name": "v", "dimension": 4}]}},
        {"$type": "VectorSearch", "name": "s", "collection": "items", "vectorField": "items.v",
         "input": {"$type": "QueryInput", "kind": "vector", "value": {
             "$type": "ParamRef", "param": "q", "$norm": {"slot": {"kind": "param", "name": "q"}}}}},
        {"$type": "Create", "name": "k", "definition": {"$type": "Connection", "name": "remote",
                                                        "apiKey": {"$type": "StringLit", "value": "x"},
                                                        "token": {"$type": "EnvRef", "variable": "T"}}},
    ]}
    assert _ir.kind(program["methods"][0]) == "DONE"
    assert _ir.kind(program["methods"][2]) == "SKIPPED"
    assert _ir.slots(program["methods"][1]) == ["q"]
    assert _ir.query_vector_uses(program) == [(1, "q", "items.v", 4)]
    assert _ir.secret_literals(program) == [(2, "/methods/2/definition/apiKey", "apiKey", "remote")]
    assert _ir.offset_of("ab\ncd\n", 2, 2) == 4
    assert _ir.offset_of("\U0001f600\nx", 2, 1) == 3


def test_lsp_projection_is_zero_based() -> None:
    position = vdbc._Positions("script s\n  x\n")
    diagnostic = vdbc._new(vdbc.Diagnostic)._init(vdbc.Severity.WARNING, "VV000", "wf.x", "validator", "m",
                                                  range=position.range(2, 3, 1))
    lsp = diagnostic.to_lsp_diagnostic()
    assert lsp["range"]["start"] == {"line": 1, "character": 2}
    assert lsp["code"] == "wf.x" and lsp["source"] == "vecdsl" and lsp["severity"] == 2
    assert diagnostic.to_ir_diagnostic() == {"severity": "warning", "code": "wf.x", "message": "m", "line": 2,
                                             "column": 3}


def test_module_globals() -> None:
    assert (vdbc.apilevel, vdbc.threadsafety, vdbc.paramstyle) == ("vdbc-0.1", 1, "named")


def test_no_opentelemetry_dependency() -> None:
    from importlib import metadata
    assert not [r for r in (metadata.requires("vecdsl") or []) if "opentelemetry" in r and "extra" not in r]
    assert json.loads(subprocess.run(
        [sys.executable, "-c", "import json,sys,vecdsl;print(json.dumps([m for m in sys.modules if 'opentel' in m]))"],
        capture_output=True, text=True, env=dict(os.environ), timeout=120).stdout) == []
