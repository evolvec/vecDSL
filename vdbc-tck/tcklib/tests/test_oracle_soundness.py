"""D34: the soundness findings of the results oracle, one test each. They use
compare_results only.

Run from the repository root: `python -m pytest -q vdbc-tck/tcklib/tests` (no toolchain, no driver, no server)."""

from __future__ import annotations

import copy
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tcklib.compare import compare_results  # noqa: E402


def row(key: Any, score: str | None, **fields: Any) -> dict[str, Any]:
    return {"key": key, "score": score, "fields": fields or {"title": f"t{key}"}}


def case(target: str, statements: list[dict[str, Any]], ir: list[dict[str, Any]]) -> dict[str, Any]:
    return {"kind": "results", "ir": ir, "results": {"target": target, "sample": "unit", "statements": statements}}


def observe(statements: list[dict[str, Any]]) -> dict[str, Any]:
    return {"results": {"statements": copy.deepcopy(statements)}}


SEARCH = {"index": 0, "label": "s", "construct": "Method VectorSearch", "kind": "ROWS", "keyField": "id",
          "rows": [row(1, "0.900000"), row(2, "0.500000")]}


def test_an_extra_observed_statement_is_a_difference() -> None:
    # the oracle iterated over the recording only, so a host that executed a statement the program does not
    # hold (or ran a statement twice under another index) passed
    expect = case("duckdb", [SEARCH], [{"$type": "VectorSearch"}])
    extra = {**copy.deepcopy(SEARCH), "index": 1, "label": "ghost"}
    assert compare_results(expect, observe([SEARCH])) == []
    differences = compare_results(expect, observe([SEARCH, extra]))
    assert differences and "not in the recording" in differences[0]


def test_the_items_of_a_batch_are_compared() -> None:
    # a BATCH statement's `results` (its items) were never compared: only its kind
    batch = {"index": 0, "label": "bundle", "construct": "Method BatchQuery", "kind": "BATCH",
             "results": [{"kind": "ROWS", "keyField": "id", "rows": [row(1, "0.900000")]}, {"kind": "COUNT", "count": 2,
                                                                                            "counts": {"n": 2}}]}
    expect = case("duckdb", [batch], [{"$type": "BatchQuery", "queries": [{"$type": "VectorSearch"}, {"$type": "Count"}]}])
    assert compare_results(expect, observe([batch])) == []
    wrong_key = copy.deepcopy(batch)
    wrong_key["results"][0]["rows"][0]["key"] = 7
    assert compare_results(expect, observe([wrong_key])) != []
    wrong_count = copy.deepcopy(batch)
    wrong_count["results"][1]["count"] = 3
    assert compare_results(expect, observe([wrong_count])) != []
    one_item = copy.deepcopy(batch)
    one_item["results"].pop()
    assert compare_results(expect, observe([one_item])) != []


def test_an_awaited_milvus_index_must_be_finished() -> None:
    # state and pending rows were volatile keys of every Milvus await index, so a host that returned before the
    # build finished, or reported a failed build, passed
    recorded = {"index": 0, "label": "vectorsReady", "construct": "Method AwaitIndex", "kind": "VALUE",
                "value": {"index_type": "HNSW", "field_name": "embedding", "index_name": "embeddingIndex"}}
    expect = case("milvus", [recorded], [{"$type": "AwaitIndex"}])
    good = {**recorded, "value": {**recorded["value"], "indexed_rows": 2, "pending_index_rows": 0, "state": "Finished"}}
    assert compare_results(expect, observe([good])) == []
    failed = copy.deepcopy(good)
    failed["value"]["state"] = "Failed"
    assert compare_results(expect, observe([failed])) != []
    pending = copy.deepcopy(good)
    pending["value"]["pending_index_rows"] = 5
    assert compare_results(expect, observe([pending])) != []


def test_an_awaited_redis_index_must_be_complete() -> None:
    recorded = {"index": 0, "label": "priceReady", "construct": "Method AwaitIndex", "kind": "VALUE",
                "value": {"index": "price", "state": "ready"}}
    expect = case("redis", [recorded], [{"$type": "AwaitIndex"}])
    good = {**recorded, "value": {"index": "price", "state": "ready", "percent_indexed": 1}}
    assert compare_results(expect, observe([good])) == []
    half = copy.deepcopy(good)
    half["value"]["percent_indexed"] = 0.5
    assert compare_results(expect, observe([half])) != []


def test_a_recording_cannot_grant_itself_an_exception() -> None:
    # `scoreVolatile`, `volatileCut`, `tieAtCut` and `size` in the recording relaxed its own comparison, and
    # nothing checked that the evidence or the statement's construct justified it
    reversed_rows = {**copy.deepcopy(SEARCH), "rows": list(reversed(SEARCH["rows"]))}
    for mark in ("scoreVolatile", "tieAtCut"):
        expect = case("duckdb", [{**SEARCH, mark: True}], [{"$type": "VectorSearch"}])
        assert compare_results(expect, observe([reversed_rows])) != [], mark
    sized = {k: v for k, v in SEARCH.items() if k not in ("rows", "keyField")}
    sized["size"] = 2
    other_rows = {**copy.deepcopy(SEARCH), "rows": [row(8, "0.900000"), row(9, "0.500000")]}
    assert compare_results(case("duckdb", [sized], [{"$type": "VectorSearch"}]), observe([other_rows])) != []


def test_a_random_sample_compares_size_and_distinct_keys_only_where_the_model_says() -> None:
    sample = {"index": 0, "label": "anyTwo", "construct": "Method Sample", "kind": "ROWS", "size": 2}
    observed = {"index": 0, "label": "anyTwo", "construct": "Method Sample", "kind": "ROWS", "keyField": "id",
                "rows": [row(4, None), row(2, None)]}
    expect = case("qdrant", [sample], [{"$type": "Sample", "method": "random"}])
    assert compare_results(expect, observe([observed])) == []
    repeated = {**observed, "rows": [row(4, None), row(4, None)]}
    assert compare_results(expect, observe([repeated])) != []
    first = case("qdrant", [sample], [{"$type": "Sample", "method": "first"}])
    assert compare_results(first, observe([observed])) != []


def test_a_wrong_label_and_a_wrong_key_field_are_differences() -> None:
    expect = case("duckdb", [SEARCH], [{"$type": "VectorSearch"}])
    assert compare_results(expect, observe([{**SEARCH, "label": "other"}])) != []
    assert compare_results(expect, observe([{**SEARCH, "keyField": "title"}])) != []


def test_a_volatile_key_left_out_of_the_recording_is_still_not_compared() -> None:
    # completeness: since D34 a key the model ignores is absent from the recording, and the observation's value of it
    # (any) is not a difference; a key the model does not ignore still is
    recorded = {"index": 0, "label": "info", "construct": "Method Describe", "kind": "VALUE",
                "value": [{"settings": {"index": {"number_of_shards": "1"}}}, {"docs": {"count": 6}}]}
    expect = case("elasticsearch", [recorded], [{"$type": "Describe"}])
    seen = {**recorded, "value": [{"settings": {"index": {"number_of_shards": "1", "uuid": "x1", "creation_date": "17"}}},
                                  {"docs": {"count": 6, "deleted": 2}, "store": {"size_in_bytes": 9}, "shard_stats": {}}]}
    assert compare_results(expect, observe([seen])) == []
    shards = copy.deepcopy(seen)
    shards["value"][0]["settings"]["index"]["number_of_shards"] = "2"
    assert compare_results(expect, observe([shards])) != []
    count = copy.deepcopy(seen)
    count["value"][1]["docs"]["count"] = 5
    assert compare_results(expect, observe([count])) != []


def test_a_group_of_equal_scores_compares_numbers_by_value() -> None:
    # the multiset of a group of equal scores (D27) and of a D28 statement compared the JSON text of the
    # fields, so 52 (TypeScript) and 52.0 (Python) differed there while the ordered comparison took them as equal
    want = [row(1, "0.500000", price=52.0), row(2, "0.500000", price=28.0)]
    got = [row(2, "0.5", price=28), row(1, "0.5", price=52)]
    expect = case("duckdb", [{**SEARCH, "rows": want}], [{"$type": "VectorSearch"}])
    assert compare_results(expect, observe([{**SEARCH, "rows": got}])) == []
    assert compare_results(expect, observe([{**SEARCH, "rows": [row(2, "0.5", price=28), row(1, "0.5", price=53)]}])) != []
    assert compare_results(expect, observe([{**SEARCH, "rows": [row(2, "0.5", price=True), row(1, "0.5", price=52)]}])) != []
