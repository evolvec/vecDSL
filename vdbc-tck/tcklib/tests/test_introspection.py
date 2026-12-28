"""D31: the views of introspection statements (tcklib/introspection.py) and their place in compare_results."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tcklib import introspection  # noqa: E402
from tcklib.compare import compare_results  # noqa: E402

# the index embeddingIndex of milvus_full as each host returned it from Milvus 3.0.4 and as
# the Java SDK's IndexDesc writes it; the Python one as recorded since D34, without the keys the volatility
# model ignores (before D34 they were recorded as "<volatile>")
PYTHON_INDEX = {"M": "16", "efConstruction": "200", "metric_type": "COSINE", "index_type": "HNSW", "field_name": "embedding",
                "index_name": "embeddingIndex"}
NODE_INDEX = {"params": [{"key": "params", "value": '{"M":16,"efConstruction":200}'}, {"key": "index_type", "value": "HNSW"},
                         {"key": "metric_type", "value": "COSINE"}],
              "index_name": "embeddingIndex", "indexID": "470805182979710035", "field_name": "embedding", "indexed_rows": "9",
              "total_rows": "9", "state": "Finished", "index_state_fail_reason": "", "pending_index_rows": "0",
              "min_index_version": 2147483647, "max_index_version": -2147483648}
JAVA_INDEX = ("DescribeIndexResp{indexDescriptions=[IndexDesc{fieldName='embedding', indexName='embeddingIndex', id=2, "
              "indexType=HNSW, metricType=COSINE, extraParams={M=16, efConstruction=200}, indexedRows=9, totalRows=9, "
              "pendingIndexRows=0, indexState=Finished, indexFailedReason='', properties={}}]}")
JAVA_AWAIT = {"index_name": "embeddingIndex", "state": "finished", "indexed_rows": 9, "pending_index_rows": 0}

PYTHON_DESCRIBE = {
    "collection": {"collection_name": "books", "description": "Books about databases",
                   "fields": [{"field_id": 100, "name": "id", "type": 5, "params": {}, "is_primary": True},
                              {"field_id": 101, "name": "title", "type": 21, "params": {"max_length": 256}},
                              {"field_id": 106, "name": "embedding", "type": 101, "params": {"dim": 4}}],
                   "functions": [], "aliases": ["shelf", "stacks"],
                   "properties": {"collection.ttl.seconds": "86400", "max_field_id": "110"}},
    "stats": {"row_count": 9}, "indexes": {"embeddingIndex": PYTHON_INDEX}}
NODE_DESCRIBE = {
    "collection": {"collection_name": "books", "aliases": ["stacks", "shelf"], "collectionID": "4708",
                   "properties": [{"key": "collection.ttl.seconds", "value": "86400"}],
                   "schema": {"description": "Books about databases", "functions": [], "fields": [
                       {"name": "id", "data_type": "Int64", "is_primary_key": True, "nullable": False, "type_params": [],
                        "element_type": "None"},
                       {"name": "title", "data_type": "VarChar", "is_primary_key": False, "nullable": False,
                        "type_params": [{"key": "max_length", "value": "256"}], "element_type": "None"},
                       {"name": "embedding", "data_type": "FloatVector", "is_primary_key": False, "nullable": False,
                        "type_params": [{"key": "dim", "value": "4"}], "element_type": "None"}]}},
    "stats": {"stats": [{"key": "row_count", "value": "9"}], "data": {"row_count": "9"}}, "indexes": [NODE_INDEX]}
JAVA_DESCRIBE = {
    "collection": ("DescribeCollectionResp{collectionName='books', collectionID=4708, description='Books about databases', "
                   "collectionSchema=CollectionSchema{fieldSchemaList=[FieldSchema{name='id', dataType=Int64, "
                   "maxLength=65535, dimension=null, isPrimaryKey=true, isNullable=false, elementType=null}, "
                   "FieldSchema{name='title', dataType=VarChar, maxLength=256, dimension=null, isPrimaryKey=false, "
                   "isNullable=false, elementType=null}, FieldSchema{name='embedding', dataType=FloatVector, maxLength=65535, "
                   "dimension=4, isPrimaryKey=false, isNullable=false, elementType=null}], functionList=[]}, "
                   "properties={collection.ttl.seconds=86400}, aliases=[stacks, shelf]}"),
    "stats": "GetCollectionStatsResp{numOfEntities=9, stats={}}", "indexes": {"embeddingIndex": JAVA_INDEX}}


def test_the_three_shapes_of_an_index_have_one_view() -> None:
    views = [introspection.view("milvus", "Method AwaitIndex", v) for v in (PYTHON_INDEX, NODE_INDEX, JAVA_INDEX)]
    assert views[0] == {"index": "embeddingIndex", "field": "embedding", "type": "HNSW", "metric": "COSINE",
                        "params": {"M": "16", "efConstruction": "200"}}
    assert views[1] == views[0] and views[2] == views[0]


def test_the_three_shapes_of_a_describe_agree_and_a_changed_key_differs() -> None:
    for shape in (NODE_DESCRIBE, JAVA_DESCRIBE):
        applied, difference = introspection.compare("milvus", "Method Describe", PYTHON_DESCRIBE, shape)
        assert applied and difference is None, difference
    changed = {**NODE_DESCRIBE, "indexes": [{**NODE_INDEX, "params": [{"key": "index_type", "value": "IVF_FLAT"},
                                                                       {"key": "metric_type", "value": "COSINE"}]}]}
    applied, difference = introspection.compare("milvus", "Method Describe", PYTHON_DESCRIBE, changed)
    assert applied and difference is not None and "type 'IVF_FLAT', expected 'HNSW'" in difference


def test_a_host_that_does_not_report_a_key_is_not_a_difference_but_a_wrong_name_is() -> None:
    assert introspection.compare("milvus", "Method AwaitIndex", PYTHON_INDEX, JAVA_AWAIT) == (True, None)
    applied, difference = introspection.compare("milvus", "Method AwaitIndex", PYTHON_INDEX,
                                                {**JAVA_AWAIT, "index_name": "other"})
    assert applied and difference is not None and "index 'other'" in difference


def test_no_mapping_or_an_unknown_value_leaves_the_old_comparison() -> None:
    assert introspection.compare("elasticsearch", "Method Describe", {"a": 1}, {"a": 2}) == (False, None)
    assert introspection.compare("milvus", "Method Count", 1, 2) == (False, None)
    assert introspection.compare("milvus", "Method Describe", PYTHON_DESCRIBE, "not a describe") == (False, None)


def test_compare_results_applies_d31_to_milvus_only() -> None:
    statement = {"index": 1, "label": "info", "construct": "Method Describe", "kind": "VALUE"}
    expect = {"kind": "results", "results": {"target": "milvus", "statements": [{**statement, "value": PYTHON_DESCRIBE}]}}
    observed = {"results": {"statements": [{**statement, "value": NODE_DESCRIBE}]}}
    assert compare_results(expect, observed) == []
    other = {"kind": "results", "results": {"target": "qdrant", "statements": [{**statement, "value": PYTHON_DESCRIBE}]}}
    assert compare_results(other, observed) != []
    wrong_kind = {"results": {"statements": [{**statement, "kind": "ROWS", "value": NODE_DESCRIBE}]}}
    assert any("kind" in d for d in compare_results(expect, wrong_kind))


def test_the_java_text_reader() -> None:
    parsed = introspection.java_text("A{x='a, b', y=[1, 2], z={k=v}, n=null, b=B{c=3}}")
    assert parsed == {"__class__": "A", "x": "a, b", "y": ["1", "2"], "z": {"k": "v"}, "n": None,
                      "b": {"__class__": "B", "c": "3"}}
    assert introspection.java_text("plain text") == "plain text"
