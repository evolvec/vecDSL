"""Tests of the D32 tools: check_introspection_values.py (the TCK check that fails a string of an object) and
rederive_d32.py (the re-derivation of the Milvus recording, idempotent)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
sys.path.insert(0, str(TOOLS))
import check_introspection_values as civ  # noqa: E402

JAVA_BEFORE = ("DescribeCollectionResp{collectionName='books', collectionID=470817188888647602, "
               "collectionSchema=CollectionSchema{fieldSchemaList=[FieldSchema{name='id'}]}}")
D32_INDEX = {"index": "embeddingIndex", "field": "embedding", "type": "HNSW", "metric": "COSINE",
             "params": {"M": "16"}, "state": "finished", "vendor": {"indexName": "embeddingIndex", "indexType": "HNSW"}}


def run_file(tmp_path: Path, case: str, construct: str, value: object) -> list[str]:
    statement = {"index": 1, "label": "x", "construct": construct, "kind": "VALUE", "value": value}
    path = tmp_path / "run1.jsonl"
    line = json.dumps({"check": "T-EXEC-1", "case": case, "results": {"statements": [statement]}}) + "\n"
    path.write_text(line, encoding="utf-8", newline="\n")
    return civ.check(path)


def test_the_java_runtime_describe_before_d32_fails(tmp_path: Path) -> None:
    findings = run_file(tmp_path, "milvus_full@milvus", "Method Describe", {"collection": JAVA_BEFORE})
    assert any("the text of an object at collection" in f for f in findings)


def test_a_string_of_an_object_fails_on_every_target(tmp_path: Path) -> None:
    assert run_file(tmp_path, "x@qdrant", "Method AwaitIndex", "com.example.State@1b6d3586")
    assert not run_file(tmp_path, "x@qdrant", "Method AwaitIndex", "ready")
    assert not run_file(tmp_path, "x@qdrant", "Method ListObjects", ["books", "notes"])


def test_a_d32_target_needs_the_canonical_keys_and_vendor(tmp_path: Path) -> None:
    assert not run_file(tmp_path, "milvus_full@milvus", "Method AwaitIndex", D32_INDEX)
    old = {"index_name": "embeddingIndex", "state": "finished", "indexed_rows": 2, "pending_index_rows": 0}
    assert any("not a D32 value" in f for f in run_file(tmp_path, "milvus_full@milvus", "Method AwaitIndex", old))


def test_the_command_exits_1_on_a_finding(tmp_path: Path) -> None:
    run_file(tmp_path, "milvus_full@milvus", "Method Describe", {"collection": JAVA_BEFORE})
    done = subprocess.run([sys.executable, str(TOOLS / "check_introspection_values.py"), str(tmp_path / "run1.jsonl")],
                          capture_output=True, text=True)
    assert done.returncode == 1 and "1 file(s)" in done.stdout


def test_the_milvus_recording_is_already_rederived() -> None:
    pytest.importorskip("pymilvus")
    done = subprocess.run([sys.executable, str(TOOLS / "rederive_d32.py"), "--check"], capture_output=True, text=True,
                          cwd=ROOT)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "0 recording(s) would change" in done.stdout
