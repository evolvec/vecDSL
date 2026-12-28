"""T-SEM-1 compares the keys of a statement as a set, since the order of a scroll is target-defined.
The observations below are the real LanceDB observations of tck_null_rule before and after the fix of the LanceDB filter
(cloud run, Python adapter)."""

from __future__ import annotations

from tcklib import execute
from tcklib.compare import compare_execute


def observed(keys: dict[str, list[int]]) -> dict[str, object]:
    statements = [{"label": label, "rows": [{"key": k, "fields": {}} for k in ks]} for label, ks in keys.items()]
    return {"steps": [{"op": "prepare"}, {"op": "execute"}], "results": {"statements": statements}}


AFTER = {"tagA": [1], "tagNotA": [4, 2, 3], "tagNotIn": [3, 2, 4], "levelAbove": [2], "notLevelAbove": [1, 4, 3],
         "notEither": [4, 3]}
BEFORE = {"tagA": [1], "tagNotA": [2], "tagNotIn": [2], "levelAbove": [2], "notLevelAbove": [1], "notEither": []}


def test_keys_match_as_a_set() -> None:
    expect = {"keys": execute.NULL_RULE_KEYS}
    assert [d for d in compare_execute(expect, observed(AFTER)) if "keys" in d] == []


def test_three_valued_logic_fails() -> None:
    expect = {"keys": execute.NULL_RULE_KEYS}
    diffs = [d for d in compare_execute(expect, observed(BEFORE)) if "keys" in d]
    assert len(diffs) == 4 and any("tagNotA" in d for d in diffs) and any("notEither" in d for d in diffs)


def test_row_counts_catch_a_truncated_search() -> None:
    """pgvector returned 40 rows for top 100 (hnsw.ef_search left at its default)."""
    expect = {"rowCounts": {"top100": 100}}
    full = {"steps": [], "results": {"statements": [{"label": "top100", "rows": [{"key": i} for i in range(100)]}]}}
    cut = {"steps": [], "results": {"statements": [{"label": "top100", "rows": [{"key": i} for i in range(40)]}]}}
    assert [d for d in compare_execute(expect, full) if "rows" in d] == []
    assert any("40 rows, expected 100" in d for d in compare_execute(expect, cut))


def test_generated_keys_name_their_records() -> None:
    """tck_auto_id: a key at the wrong position, one key for two records and a missing answer each fail."""
    expect = {"generatedKeys": {"inserts": {"first": ["alpha", "beta"]}, "readBy": "everything", "field": "title"}}

    def answer(*keys: str) -> dict[str, object]:
        rows = [{"key": "k1", "fields": {"title": "alpha"}}, {"key": "k2", "fields": {"title": "beta"}}]
        return {"steps": [], "results": {"statements": [{"label": "first", "generatedKeys": list(keys)}, {"label": "everything", "rows": rows}]}}

    assert compare_execute(expect, answer("k1", "k2")) == []
    for keys in (("k2", "k1"), ("k1", "k1"), ("k1",), ()):
        assert compare_execute(expect, answer(*keys)) != [], keys
