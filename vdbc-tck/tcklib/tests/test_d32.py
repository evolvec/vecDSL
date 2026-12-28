"""D32: the TCK compares a D32 introspection value by its canonical keys, the vendor member
aside, and fails a value that holds the text of an object (the Java runtime's describe before D32)."""

from __future__ import annotations

from tcklib.compare import compare_results, d32_compare, object_texts

JAVA_BEFORE = {"collection": "DescribeCollectionResp{collectionName='books', collectionID=470817188888647602}",
               "stats": "GetCollectionStatsResp{numOfEntities=9, stats={row_count=9}}"}
"""The Java runtime's describe on Milvus 3.0.4, shortened."""

CANONICAL = {"index": "embeddingIndex", "field": "embedding", "type": "HNSW", "metric": "COSINE",
             "params": {"M": "16", "efConstruction": "200"}}
"""The canonical keys as recorded since D34: the progress keys (state, the row counts) are left out of the recording and
of the comparison by the volatility model (V-MILVUS-DESCRIBE); C-MILVUS-AWAITED checks the observed ones."""


def results(value: object, construct: str = "Method AwaitIndex") -> dict[str, object]:
    return {"statements": [{"index": 16, "label": "vectorsReady", "construct": construct, "kind": "VALUE", "value": value}]}


def case(want: object, have: object, construct: str = "Method AwaitIndex") -> list[str]:
    expect = {"target": "milvus", "results": results(want, construct)}
    return list(compare_results(expect, {"results": results(have, construct)}))


def test_object_text_is_found_at_any_depth_and_only_there() -> None:
    assert object_texts(JAVA_BEFORE) == ["collection", "stats"]
    assert object_texts({"name": "books", "params": {"M": "16"}, "aliases": ["{\"a\": 1}"], "note": "x {y}"}) == []
    assert object_texts("com.example.Thing@1b6d3586") == ["(value)"]


def test_a_string_of_an_object_fails_whatever_the_recording_says() -> None:
    failures = case({"collection": {"name": "books"}}, JAVA_BEFORE, "Method Describe")
    assert failures and "text of an object" in failures[0]


def test_the_vendor_member_is_not_compared() -> None:
    python = {**CANONICAL, "vendor": {"M": "16", "index_type": "HNSW"}}
    node = {**CANONICAL, "state": "finished", "indexed_rows": 2, "total_rows": 2, "pending_index_rows": 0,
            "vendor": {"params": [{"key": "index_type", "value": "HNSW"}], "indexID": "470805182979710035"}}
    assert case(python, node) == []
    assert d32_compare("milvus", python, node) is None
    # D34's constraint C-MILVUS-AWAITED holds for a D32 value too (the progress keys are found at any depth)
    building = {**CANONICAL, "state": "InProgress", "pending_index_rows": 5, "vendor": {}}
    assert any("C-MILVUS-AWAITED" in f for f in case(python, building))


def test_a_canonical_key_that_differs_fails() -> None:
    python = {**CANONICAL, "vendor": {}}
    other = {**CANONICAL, "metric": "L2", "vendor": {}}
    failures = case(python, other)
    assert failures and "D32" in failures[0]


def test_an_old_shape_against_a_d32_recording_fails() -> None:
    python = {**CANONICAL, "vendor": {}}
    failures = case(python, {"index_name": "embeddingIndex", "state": "finished"})
    assert failures and "is not a D32 value" in failures[0]
