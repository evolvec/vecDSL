"""In-process checks: the core functions the bridge relies on, the read-only classification, the output schemas and
the shipped resources."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from vecdsl import vdbc

from _client import ROOT
from vecdsl_mcp import _bridge, engine, models


def test_bridge_uses_existing_core_functions() -> None:
    assert callable(vdbc._toolchain_initialize) and callable(vdbc._toolchain_request)
    assert _bridge.initialize()["protocol"] == "1"


def test_writes_classification() -> None:
    def info(index: int, kind: vdbc.ResultKind) -> vdbc.StatementInfo:
        return vdbc._new(vdbc.StatementInfo)._init(index, f"s{index}", "Method X", kind, [], [], [])
    kinds = list(vdbc.ResultKind)
    infos = [info(i, k) for i, k in enumerate(kinds)]
    assert engine.writes(infos) == [f"s{i}" for i, k in enumerate(kinds) if k.value in ("COUNT", "DONE", "BATCH")]


def test_error_payload_codes() -> None:
    failure = engine.ToolFailure("VN000", "no connection")
    payload = failure.payload().model_dump(mode="json")
    assert payload["error"] == {"code": "VN000", "category": "connection", "transient": True,
                                "message": "no connection", "diagnostics": [], "data": {}}
    error = vdbc.CapabilityError("refused", _code="VC003")
    assert engine.failure_of(error).payload().error.transient is False


def test_output_schemas_are_objects() -> None:
    for model in (models.ValidateResult, models.ExplainResult, models.CapabilitiesResult, models.GenerateResult,
                  models.ExecuteResult, models.ToolErrorResult):
        schema = model.model_json_schema()
        assert schema["type"] == "object" and schema["additionalProperties"] is False


def test_targets_are_the_fourteen() -> None:
    assert engine.targets() == sorted(["milvus", "pinecone", "weaviate", "qdrant", "chroma", "pgvector", "redis",
                                       "mongodb", "oracledb", "elasticsearch", "opensearch", "vespa", "lancedb",
                                       "duckdb"])


def test_resources_in_sync_with_the_repository() -> None:
    tool = Path(__file__).resolve().parents[1] / "tools" / "sync_resources.py"
    if not (ROOT / "spec" / "SEMANTICS.md").is_file():  # an installed copy outside the repository
        return
    done = subprocess.run([sys.executable, str(tool)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout
    assert done.stdout.strip().endswith("32 resource files compared, 0 differences")
