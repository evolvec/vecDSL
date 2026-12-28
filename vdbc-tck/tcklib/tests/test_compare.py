"""Unit tests of the rule of equal scores (SPEC 6.6, item 6; VDBC D27) and of score-volatile statements (SPEC 6.6,
item 7; VDBC D28) in tcklib/compare.py. Since D34 the marks are statement rules of vdbc-tck/volatility.json, not
keys of the recording: the helpers below put a rule for the test's statement into the model (volatility.use).

Run from the repository root: `python -m pytest -q vdbc-tck/tcklib/tests` (no toolchain, no driver, no server)."""

from __future__ import annotations

import copy
import random
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tcklib import volatility  # noqa: E402
from tcklib.common import load_json  # noqa: E402
from tcklib.compare import compare_ranked_rows, compare_results, compare_volatile_rows, score_runs  # noqa: E402

EXPECTED = Path(__file__).resolve().parents[2] / "expected"


@pytest.fixture(autouse=True)
def committed_model() -> Any:
    volatility.use(None)
    yield
    volatility.use(None)


def with_rule(compare: str | None) -> None:
    """The committed model, with a statement rule of `compare` for the test statement (duckdb, unit, 0, s)."""
    doc = copy.deepcopy(volatility.load(volatility.MODEL).doc)
    if compare:
        doc["statements"].append({"id": "V-UNIT", "target": "duckdb", "sample": "unit", "index": 0, "label": "s",
                                  "compare": compare, "why": "unit test", "evidence": "unit test"})
    volatility.use(volatility.Model(doc))


def row(key: Any, score: str | None, title: str = "t") -> dict[str, Any]:
    return {"key": key, "score": score, "fields": {"title": f"{title}{key}"}}


def results(rows: list[dict[str, Any]], tie_at_cut: bool = False) -> dict[str, Any]:
    statement: dict[str, Any] = {"index": 0, "label": "s", "kind": "ROWS", "rows": rows}
    with_rule("tieAtCut" if tie_at_cut else None)
    return {"kind": "results", "ir": [{"$type": "VectorSearch"}],
            "results": {"target": "duckdb", "sample": "unit", "statements": [statement]}}


def observed(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {"results": {"statements": [{"index": 0, "label": "s", "kind": "ROWS", "rows": rows}]}}


# --------------------------------------------------------------------------------------------- runs


def test_runs_group_equal_scores_and_keep_rows_without_a_score_apart() -> None:
    rows = [row(1, "0.9"), row(2, "0.5"), row(3, "0.5"), row(4, None), row(5, None), row(6, "0.1")]
    assert score_runs(rows) == [(0, 1), (1, 3), (3, 4), (4, 5), (5, 6)]


def test_runs_of_an_empty_result() -> None:
    assert score_runs([]) == []


# --------------------------------------------------------------------------------------------- positive


def test_equal_lists_are_equal() -> None:
    rows = [row(1, "0.9"), row(2, "0.5"), row(3, "0.5")]
    assert compare_ranked_rows(copy.deepcopy(rows), rows) is None


def test_rows_of_equal_score_in_another_order_are_equal() -> None:
    want = [row(1, "0.9"), row(5, "0.400000"), row(7, "0.400000"), row(2, "0.1")]
    got = [row(1, "0.9"), row(7, "0.400000"), row(5, "0.400000"), row(2, "0.1")]
    assert compare_ranked_rows(got, want) is None


def test_a_run_of_three_in_any_order() -> None:
    want = [row(1, "0.5"), row(2, "0.5"), row(3, "0.5")]
    for got in ([want[2], want[0], want[1]], [want[1], want[2], want[0]]):
        assert compare_ranked_rows(copy.deepcopy(got), want) is None


def test_a_cut_group_compares_by_score_and_count_with_the_marker() -> None:
    want = [row(1, "0.9"), row(5, "0.4"), row(7, "0.4")]
    got = [row(1, "0.9"), row(5, "0.4"), row(9, "0.4")]
    assert compare_ranked_rows(got, want, tie_at_cut=True) is None


def test_a_cut_group_of_one_compares_by_score_with_the_marker() -> None:
    want = [row(1, "0.9"), row(5, "0.4")]
    got = [row(1, "0.9"), row(7, "0.4")]
    assert compare_ranked_rows(got, want, tie_at_cut=True) is None


def test_compare_results_applies_the_rule_and_reads_the_marker() -> None:
    want = [row(1, "0.900000"), row(5, "0.400000"), row(7, "0.400000")]
    swapped = [row(1, "0.900000"), row(7, "0.400000"), row(5, "0.400000")]
    assert compare_results(results(want), observed(swapped)) == []
    other = [row(1, "0.900000"), row(5, "0.400000"), row(8, "0.400000")]
    assert compare_results(results(want, tie_at_cut=True), observed(other)) == []
    assert compare_results(results(want), observed(other)) != []


# --------------------------------------------------------------------------------------------- negative


def test_another_member_of_a_tie_fails_without_the_marker() -> None:
    want = [row(1, "0.9"), row(5, "0.4"), row(7, "0.4")]
    got = [row(1, "0.9"), row(5, "0.4"), row(9, "0.4")]
    difference = compare_ranked_rows(got, want)
    assert difference is not None and "compared as a set" in difference


def test_rows_of_different_scores_keep_their_order() -> None:
    want = [row(1, "0.9"), row(2, "0.5")]
    got = [row(2, "0.5"), row(1, "0.9")]
    assert compare_ranked_rows(got, want) is not None


def test_rows_without_a_score_keep_their_order() -> None:
    want = [row(1, None), row(2, None)]
    got = [row(2, None), row(1, None)]
    assert compare_ranked_rows(got, want) is not None


def test_a_changed_score_inside_a_run_fails() -> None:
    want = [row(5, "0.4"), row(7, "0.4")]
    got = [row(7, "0.4"), row(5, "0.400001")]
    difference = compare_ranked_rows(got, want)
    assert difference is not None and "scores" in difference


def test_changed_fields_inside_a_run_fail() -> None:
    want = [row(5, "0.4"), row(7, "0.4")]
    got = [row(7, "0.4", title="x"), row(5, "0.4")]
    assert compare_ranked_rows(got, want) is not None


def test_a_run_compares_as_a_multiset_not_a_set() -> None:
    want = [row(5, "0.4"), row(7, "0.4")]
    got = [row(5, "0.4"), row(5, "0.4")]
    assert compare_ranked_rows(got, want) is not None


def test_another_row_count_fails_with_or_without_the_marker() -> None:
    want = [row(1, "0.9"), row(5, "0.4"), row(7, "0.4")]
    got = [row(1, "0.9"), row(5, "0.4")]
    assert compare_ranked_rows(got, want) is not None
    assert compare_ranked_rows(got, want, tie_at_cut=True) is not None


def test_the_marker_relaxes_only_the_last_run() -> None:
    want = [row(1, "0.9"), row(2, "0.9"), row(5, "0.4"), row(7, "0.4")]
    got = [row(1, "0.9"), row(3, "0.9"), row(5, "0.4"), row(7, "0.4")]
    assert compare_ranked_rows(got, want, tie_at_cut=True) is not None


def test_the_marker_keeps_the_score_of_the_cut_group() -> None:
    want = [row(1, "0.9"), row(5, "0.4"), row(7, "0.4")]
    got = [row(1, "0.9"), row(5, "0.4"), row(9, "0.3")]
    assert compare_ranked_rows(got, want, tie_at_cut=True) is not None


def test_the_marker_does_not_relax_a_last_row_without_a_score() -> None:
    want = [row(1, None), row(2, None)]
    got = [row(1, None), row(3, None)]
    assert compare_ranked_rows(got, want, tie_at_cut=True) is not None


# --------------------------------------------------------------------------------------------- safety


def _random_rows(rng: random.Random) -> list[dict[str, Any]]:
    scores = [None, "0.100000", "0.250000", "0.500000", "0.900000"]
    return [row(rng.randrange(20), rng.choice(scores)) for _ in range(rng.randrange(0, 8))]


def test_safety_equal_lists_never_differ() -> None:
    """The safety property of the tie rule: two results equal as lists are equal under the rule, so no comparison that
    passed before the rule fails after it (with or without the marker)."""
    rng = random.Random(27)
    for _ in range(2000):
        rows = _random_rows(rng)
        assert compare_ranked_rows(copy.deepcopy(rows), rows) is None
        assert compare_ranked_rows(copy.deepcopy(rows), rows, tie_at_cut=True) is None


def test_safety_on_every_recorded_results_file() -> None:
    """Every recorded results.json compared with itself passes, and so does every permutation inside its runs of
    equal score (the same reordering a target may return)."""
    files = sorted(EXPECTED.glob("*/*/results.json"))
    assert files, "no recorded results.json"
    rng = random.Random(26)
    statements = 0
    for path in files:
        recording = load_json(path)
        ranked = [s for s in recording["statements"] if s.get("rows")]
        if not ranked:
            continue
        expect = {"kind": "results", "results": {**recording, "statements": ranked}}
        mine = {"results": {"statements": copy.deepcopy(ranked)}}
        assert compare_results(expect, mine) == [], path
        for statement in mine["results"]["statements"]:
            rows = statement["rows"]
            statements += 1
            for start, end in score_runs(rows):
                rows[start:end] = rng.sample(rows[start:end], end - start)
        assert compare_results(expect, mine) == [], path
    assert statements > 0


@pytest.mark.parametrize("tie_at_cut", [False, True])
def test_no_rows_against_no_rows(tie_at_cut: bool) -> None:
    assert compare_ranked_rows([], [], tie_at_cut) is None


# --------------------------------------------------------------------------------------------- score-volatile (D28)


def volatile(rows: list[dict[str, Any]], cut: bool = False) -> dict[str, Any]:
    document = results(rows)
    with_rule("multisetAtCut" if cut else "multiset")
    return document


def test_a_volatile_statement_ignores_scores_and_order() -> None:
    # mongodb_full's hybridRrf on MongoDB 9.0.4: a keyword leg's statistics moved, keys 5 and 2 swapped
    want = [row(1, "0.032787"), row(5, "0.031746"), row(2, "0.016129")]
    got = [row(1, "0.032787"), row(2, "0.016129"), row(5, "0.015873")]
    assert compare_volatile_rows(got, want) is None
    assert compare_results(volatile(want), observed(got)) == []
    assert compare_results(results(want), observed(got)) != []


def test_a_volatile_statement_still_compares_records_and_count() -> None:
    want = [row(1, "0.397940"), row(2, "0.330366")]
    assert compare_volatile_rows([row(1, "0.315067"), row(3, "0.330366")], want) is not None
    assert compare_volatile_rows([row(1, "0.315067"), row(2, "0.3", title="other")], want) is not None
    assert compare_volatile_rows([row(1, "0.315067")], want) is not None
    assert compare_volatile_rows([row(1, "0.1"), row(1, "0.1")], [row(1, "0.1"), row(2, "0.1")]) is not None


def test_a_volatile_cut_admits_another_selection_at_the_limit() -> None:
    # mongodb_full's hybridRrf on MongoDB 9.0.4: top 3 of a fusion, rows [1, 2, 4] for [1, 5, 2]
    want = [row(1, "0.032787"), row(5, "0.031746"), row(2, "0.016129")]
    got = [row(1, "0.032787"), row(2, "0.016393"), row(4, "0.016129")]
    assert compare_volatile_rows(got, want) is not None
    assert compare_volatile_rows(got, want, cut=True) is None
    assert compare_results(volatile(want, cut=True), observed(got)) == []
    assert compare_results(volatile(want), observed(got)) != []


def test_a_volatile_cut_still_compares_count_keys_and_fields() -> None:
    want = [row(1, "0.03"), row(5, "0.02"), row(2, "0.01")]
    assert compare_volatile_rows([row(1, "0.03"), row(4, "0.02")], want, cut=True) is not None
    assert compare_volatile_rows([row(1, "0.03"), row(4, "0.02"), row(4, "0.01")], want, cut=True) is not None
    assert compare_volatile_rows([row(1, "0.03"), row(5, "0.02", title="other"), row(4, "0.01")], want,
                                 cut=True) is not None


def test_safety_equal_lists_are_equal_when_volatile() -> None:
    rows = [row(k, f"0.{9 - k}00000") for k in range(5)]
    assert compare_volatile_rows(copy.deepcopy(rows), rows) is None


def test_a_recording_that_carries_a_mark_is_refused() -> None:
    # D34: a recording may not relax its own comparison
    want = [row(1, "0.032787"), row(5, "0.031746"), row(2, "0.016129")]
    got = [row(1, "0.032787"), row(2, "0.016129"), row(5, "0.015873")]
    for mark in ("scoreVolatile", "volatileCut", "tieAtCut", "random"):
        document = results(want)
        document["results"]["statements"][0][mark] = True
        differences = compare_results(document, observed(got))
        assert differences and "exception of its own" in differences[0], mark
