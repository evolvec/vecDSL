"""Tests of the opt-in JSON Lines recorder (SPEC 13, item 5; T-INS-4 and T-INS-5 in the
TCK). The parts that need the toolchain skip without VECDSL_CLI_JAR, as the other core tests do."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import vecdsl
from vecdsl import vdbc

JAR = os.environ.get("VECDSL_CLI_JAR")
SENTINEL = "zq-sentinel-41f7"


def core_connection() -> vdbc.Connection:
    """A connection at level Core without fixing the process's core options (the toolchain tests fix them)."""
    return vdbc._open("duckdb", None, None, None)


def lines(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_recorder_is_public_and_writes_v_session_seq(tmp_path: Path) -> None:
    assert vecdsl.JsonLinesRecorder is vdbc.JsonLinesRecorder
    path = tmp_path / "events.jsonl"
    recorder = vdbc.JsonLinesRecorder(path)
    assert recorder.include_program_text is False and recorder.path == str(path)
    connection = core_connection()
    connection.add_listener(recorder)
    connection.close()
    found = lines(path)
    assert [e["name"] for e in found] == ["connection.close"]
    assert found[0]["v"] == vdbc.RECORDER_FORMAT == 1
    assert found[0]["seq"] == 1 and isinstance(found[0]["session"], str) and len(str(found[0]["session"])) == 16
    assert isinstance(found[0]["timestamp_ns"], int) and found[0]["target"] == "duckdb"


def test_sequence_numbers_count_up_per_recorder(tmp_path: Path) -> None:
    recorder = vdbc.JsonLinesRecorder(tmp_path / "events.jsonl")
    for _ in range(3):
        connection = core_connection()
        connection.add_listener(recorder)
        connection.close()
    found = lines(tmp_path / "events.jsonl")
    assert [e["seq"] for e in found] == [1, 2, 3]
    assert len({e["session"] for e in found}) == 1


def test_environment_variable_registers_the_recorder(tmp_path: Path) -> None:
    path = tmp_path / "env.jsonl"
    script = ("from vecdsl import vdbc\n"
              "c = vdbc._open('duckdb', None, None, None)\n"
              "c.close()\n")
    env = {**os.environ, "VECDSL_EVENTS": str(path)}
    subprocess.run([sys.executable, "-c", script], check=True, env=env, timeout=120)
    found = lines(path)
    assert [e["name"] for e in found] == ["connection.open", "connection.close"]
    assert all(e["v"] == 1 and "session" in e and "seq" in e for e in found)
    # the core connection has no driver: no driver fields, and never the URL
    assert "driver" not in found[0] and "url" not in json.dumps(found)


def test_error_event_keeps_the_vendor_type_and_code_never_the_message(tmp_path: Path) -> None:
    recorder = vdbc.JsonLinesRecorder(tmp_path / "events.jsonl")
    vendor = vdbc._new(vdbc.VendorDetail)._init("index_not_found", f"no such index {SENTINEL}", "acme.NotFound")
    error = vdbc._error("VE000", f"no such index {SENTINEL}", source="vendor", vendor=vendor, transient=False)
    vdbc._emit([recorder], "error", "duckdb", **vdbc._error_fields(error))
    text = (tmp_path / "events.jsonl").read_text(encoding="utf-8")
    assert SENTINEL not in text
    event = json.loads(text)
    assert event["codes"] == ["VE000"] and event["transient"] is False
    assert event["vendor_error_type"] == "acme.NotFound" and event["vendor_error_code"] == "index_not_found"


def test_a_failing_recorder_never_changes_the_outcome(tmp_path: Path) -> None:
    recorder = vdbc.JsonLinesRecorder(tmp_path / "no-such-folder" / "events.jsonl")
    connection = core_connection()
    connection.add_listener(recorder)
    connection.close()
    assert connection.closed


PREPARE = """
import sys
from vecdsl import vdbc
path, consent, cache, sentinel = sys.argv[1], sys.argv[2] == "1", sys.argv[3], sys.argv[4]
recorder = vdbc.JsonLinesRecorder(path, include_program_text=consent)
vdbc._driver_for = lambda vendor: None  # level Core whatever is installed (conftest.py does this in the test process)
connection = vdbc.connect("vecdsl:vespa:", options={"cache.dir": cache})
connection.add_listener(recorder)
text = ("script s\\n"
        "createItems: create collection items { primary id field id type int field title type varchar "
        "vector-field v type float_vector dim 2 metric cosine } if-not-exists\\n"
        "findIt: scroll in items limit 2 output [title] where title eq \\"" + sentinel + "\\"\\n")
connection.prepare(text)
connection.close()
"""


@pytest.mark.skipif(not JAR, reason="needs the toolchain (VECDSL_CLI_JAR)")
@pytest.mark.parametrize("consent", [False, True])
def test_prepare_events_and_program_text_only_with_the_flag(tmp_path: Path, consent: bool) -> None:
    path = tmp_path / "events.jsonl"
    subprocess.run([sys.executable, "-c", PREPARE, str(path), "1" if consent else "0", str(tmp_path / "cache"),
                    SENTINEL], check=True, timeout=300, env={k: v for k, v in os.environ.items() if k != "VECDSL_EVENTS"})
    found = [e for e in lines(path) if e["name"] in ("prepare.start", "prepare.end")]
    assert [e["name"] for e in found] == ["prepare.start", "prepare.end"]
    assert found[1]["cache"] in ("hit", "miss", "aot")
    recorded = path.read_text(encoding="utf-8")
    assert (SENTINEL in recorded) is consent
    assert all((e.get("program_text") is not None) is consent for e in found)
    assert all(e["v"] == 1 and e["target"] == "vespa" for e in lines(path))
