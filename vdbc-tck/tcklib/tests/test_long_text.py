"""The long-text cases of T-SEM-1: which targets have them, and what they expect."""

from __future__ import annotations

from tcklib import execute


def test_the_text_has_the_length_and_both_marker_words() -> None:
    for length in (5000, 40000):
        text = execute.long_text(length)
        assert len(text) == length and text.startswith("opening ") and text.endswith(" zanzibar")


def test_only_oracle_has_long_text_cases() -> None:
    names = {case.case for target in ("oracledb", "duckdb", "pgvector") for case in execute.build("T-SEM-1", [target])}
    assert {name for name in names if "text" in name} == {"long-text@oracledb", "longer-text@oracledb"}
    case = next(case for case in execute.build("T-SEM-1", ["oracledb"]) if case.case == "long-text@oracledb")
    expect = case.expect["expect"]
    assert expect["keys"]["different"] == [2, 3] and len(expect["rows"]["same"][0]["fields"]["body"]) == 5000
