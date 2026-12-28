"""The recorder ends with a failure when a sample was not recorded, and names its counts in the last line."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import record_results  # noqa: E402


def run(monkeypatch: pytest.MonkeyPatch, record: Callable[..., Path]) -> int:
    monkeypatch.setattr(record_results, "runnable_samples", lambda _target: ["one", "two", "three"])
    monkeypatch.setattr(record_results, "record", record)
    monkeypatch.setattr(record_results, "record_repeated", record)
    return record_results.main(["--target", "duckdb", "--url", "vecdsl:duckdb::memory:"])


def fail(error: BaseException) -> Callable[..., Path]:
    def record(recording: record_results.Recording, *_: object) -> Path:
        if recording.sample == "two":
            raise error
        return Path(recording.sample)
    return record


@pytest.mark.parametrize("error", [UnicodeDecodeError("utf-8", b"\x8d", 0, 1, "invalid"), record_results.Differs("DIFFERS BETWEEN RUNS two@duckdb: q"),
                                   SystemExit("the generated program failed")])
def test_one_sample_that_fails_is_a_failure_and_the_others_are_recorded(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                                                        error: BaseException) -> None:
    assert run(monkeypatch, fail(error)) == 1
    assert capsys.readouterr().out.splitlines()[-1] == "duckdb: 2 of 3 samples recorded, 0 not runnable, 1 failed: two"


def test_every_sample_recorded_is_a_success(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(monkeypatch, lambda recording, *_: Path(recording.sample)) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "duckdb: 3 of 3 samples recorded, 0 not runnable, 0 failed"
