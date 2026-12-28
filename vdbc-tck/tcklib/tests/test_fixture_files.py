"""The files a recorded program finds beside its folder: the target's environment folder, and a file the sample imports that
only the environment of the sample's own vendor has."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import record_results  # noqa: E402


def files(sample: str, target: str) -> dict[str, str]:
    recording = record_results.Recording(sample, target, "python", "")
    return {path.name: path.parent.parent.name for path in record_results.fixture_files(recording)}


def test_a_file_only_the_sample_vendor_has_comes_from_its_folder() -> None:
    found = files("duckdb_coverage", "milvus")
    assert found["shelf.jsonl"] == "duckdb"
    assert {vendor for name, vendor in found.items() if name != "shelf.jsonl"} == {"milvus"}


def test_a_sample_that_names_no_other_file_gets_the_folder_of_the_target() -> None:
    assert set(files("milvus_demo", "milvus").values()) <= {"milvus"}
