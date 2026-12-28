"""Tests of vecdsl-driver-lancedb: the SPI parts without the toolchain, then one program through the core (with
VECDSL_CLI_JAR set)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import lancedb
import pyarrow as pa
import pytest

import vecdsl_lancedb_runtime as runtime
from vecdsl import vdbc
from vecdsl_driver_lancedb import SUPPORTED, _adapt, driver

ROOT = Path(__file__).resolve().parents[4]
GENERATOR = ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/lancedb"
JAR = os.environ.get("VECDSL_CLI_JAR")


def test_descriptor_and_features() -> None:
    descriptor = driver.descriptor()
    assert descriptor.vendor == "lancedb" and descriptor.vdbc_version == "0.1"
    assert descriptor.sdk.supported == SUPPORTED == runtime.requirement()
    assert descriptor.sdk.installed == lancedb.__version__
    features = driver.features()
    assert features.transactions == "none" and features.streaming is False and features.native_score is False
    assert features.cancel is False and features.timeout == "core" and list(features.session_settings) == []
    assert driver.accepts("vecdsl:lancedb:/data") and not driver.accepts("vecdsl:lancedb:")


@pytest.mark.skipif(not GENERATOR.is_dir(), reason="needs the repository's generator folder")
def test_runtime_is_the_generators_with_the_pinned_range() -> None:
    template = (GENERATOR / "python" / "vecdsl_lancedb_runtime.py").read_text(encoding="utf-8")
    properties = dict(re.findall(r"^([\w.]+)\s*=\s*(.*?)\s*$", (GENERATOR / "lancedb.properties").read_text(
        encoding="utf-8"), re.M))
    expected = re.sub(r"\{\{([\w.]+)\}\}", lambda m: properties[m.group(1)], template)
    assert Path(runtime.__file__).read_text(encoding="utf-8") == expected


def test_open_wrap_close(tmp_path: Path) -> None:
    session = driver.open(f"vecdsl:lancedb:{tmp_path / 'owned'}", {}, os.environ.get)
    assert session.owned and driver.is_valid(session) and driver.server_version(session) is None
    driver.close(session)
    assert not driver.is_valid(session)
    with pytest.raises(vdbc.VdbcConnectionError) as raised:
        driver.wrap(object(), {})
    assert raised.value.code == "VN004"
    client = lancedb.connect(str(tmp_path / "wrapped"))
    session = driver.wrap(client, {})
    assert not session.owned and session.client is client and session.settings == []
    session.runtime_client.db("logical")
    driver.close(session)
    assert isinstance(client.list_tables().tables, list)
    with pytest.raises(vdbc.VdbcConnectionError) as unknown:
        driver.open(f"vecdsl:lancedb:{tmp_path}", {"apiKey": "x"}, os.environ.get)
    assert unknown.value.code == "VN000"


def test_translate_keeps_the_vendor_message(tmp_path: Path) -> None:
    client = lancedb.connect(str(tmp_path))
    try:
        client.open_table("nowhere")
    except Exception as error:  # noqa: BLE001
        failure = driver.translate(error)
        assert failure.code == "VE003" and failure.vendor_message == str(error)
    assert driver.translate(ValueError("Table 'x' already exists")).code == "VE002"
    assert driver.translate(RuntimeError("boom")).code == "VE000"


def plan(kind: vdbc.ResultKind, node: dict[str, Any]) -> Any:
    collection = types.SimpleNamespace(key_field="sku", vector_fields={"v": {}})
    return types.SimpleNamespace(kind=kind, ir=node, collections={"items": collection})


def test_hits_take_the_key_from_id() -> None:
    scored = {"$type": "VectorSearch", "collection": "items", "$norm": {"score": {}}}
    hits = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"id": 7, "score": 0.5, "title": "a"}])
    assert hits[0].key == 7 and hits[0].score == 0.5 and hits[0].fields == {"title": "a"}
    groups = _adapt(plan(vdbc.ResultKind.ROWS, scored), [{"group": "g", "hits": [{"id": 2, "score": 1}]}])
    assert groups[0]["hits"][0].key == 2


def test_sdk_outside_the_range_is_vn003() -> None:
    script = ("import importlib.metadata as m\nreal = m.version\n"
              "m.version = lambda p: '0.40.0' if p == 'lancedb' else real(p)\n"
              "from vecdsl import vdbc\n"
              "try:\n    vdbc.connect('vecdsl:lancedb:/tmp/vdbc-vn003')\nexcept vdbc.Error as e:\n    print(e.code, e)\n")
    completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
    assert completed.stdout.startswith("VN003 lancedb 0.40.0 is not supported"), completed.stderr


@pytest.mark.skipif(not JAR or not (ROOT / "spec/conformance").is_dir(), reason="set VECDSL_CLI_JAR")
def test_vespa_demo_through_the_core(tmp_path: Path) -> None:
    text = (ROOT / "spec/conformance/vespa_demo/program.vecDSL").read_text(encoding="utf-8")
    text = text.replace("targets [ vespa ]", "targets [ lancedb ]")
    with vdbc.connect(f"vecdsl:lancedb:{tmp_path}") as connection:
        result = connection.prepare(text).execute()
        assert [h.key for h in result["similar"].rows()] == [1, 2, 4]
        assert result["remaining"].value() == 3


SCHEMA = [{"name": "id", "type": "int64"}, {"name": "title", "type": "utf8"}, {"name": "price", "type": "float64"},
          {"name": "inStock", "type": "bool"}, {"name": "tags", "type": "list", "element": {"type": "utf8"}},
          {"name": "embedding", "type": "vector", "element": "float32", "dim": 2}]
ROWS = [{"id": 1, "title": "Vectors, in practice", "price": 30.5, "inStock": True, "tags": ["db", "ml"],
         "embedding": [0.5, 0.25]},
        {"id": 2, "title": "Say \"hi\"", "price": None, "inStock": False, "tags": [], "embedding": [1.0, 0.0]}]


def test_the_runtime_reads_every_import_format(tmp_path: Path) -> None:
    """BulkImport.format: json, csv, parquet and lance give the same records; numpy, iceberg and vortex
    are refused by the generator, an unknown format by the runtime."""
    import json

    import pyarrow as pa
    import pyarrow.parquet as pq

    lines = "\n".join(json.dumps(row) for row in ROWS) + "\n"
    (tmp_path / "rows.jsonl").write_text(lines, encoding="utf-8", newline="\n")
    csv = ("id,title,price,inStock,tags,embedding\r\n"
           '1,"Vectors, in practice",30.5,true,"[""db"", ""ml""]","[0.5, 0.25]"\r\n'
           '2,"Say ""hi""",,false,[],"[1.0, 0.0]"\r\n')
    (tmp_path / "rows.csv").write_text(csv, encoding="utf-8", newline="")
    table = pa.Table.from_pylist(ROWS, schema=runtime.arrow_schema(SCHEMA))
    pq.write_table(table, tmp_path / "rows.parquet")
    lancedb.connect(tmp_path / "lake").create_table("rows", table)
    client = runtime.connect(str(tmp_path / "db"))
    for location, format in (("rows.jsonl", "json"), ("rows.csv", "csv"), ("rows.parquet", "parquet"),
                             ("lake/rows.lance", "lance")):
        rows = runtime.read_records(client, "file://" + str(tmp_path / location), format, SCHEMA)
        assert [{k: row[k] for k in ("id", "title", "price", "inStock", "tags")} for row in rows] == [
            {k: row[k] for k in ("id", "title", "price", "inStock", "tags")} for row in ROWS], format
        assert [list(row["embedding"]) for row in rows] == [row["embedding"] for row in ROWS], format
    with pytest.raises(runtime.UnsupportedFeature, match="import format orc"):
        runtime.read_records(client, str(tmp_path / "rows.csv"), "orc", SCHEMA)


@pytest.mark.skipif(not JAR or not (ROOT / "spec/conformance").is_dir(), reason="set VECDSL_CLI_JAR")
def test_a_csv_import_through_the_core(tmp_path: Path) -> None:
    items = "id,title,embedding\n1,a,\"[1, 0]\"\n2,b,\"[0, 1]\"\n3,c,\"[1, 1]\"\n"
    (tmp_path / "items.csv").write_text(items, encoding="utf-8", newline="\n")
    text = ("script s\ntargets [ lancedb ]\ncreate collection items { primary id field id type int field title type "
            "varchar vector-field embedding type float_vector dim 2 metric cosine }\n"
            f"importItems: bulk-import into items from \"file://{(tmp_path / 'items.csv').as_posix()}\" format csv\n"
            "total: count in items\n")
    with vdbc.connect(f"vecdsl:lancedb:{tmp_path / 'db'}") as connection:
        result = connection.prepare(text).execute()
        assert result["importItems"].count() == 3 and result["total"].value() == 3


@pytest.mark.skipif(not JAR or not (ROOT / "spec/conformance").is_dir(), reason="set VECDSL_CLI_JAR")
def test_a_field_limit_is_refused_before_any_vendor_call(tmp_path: Path) -> None:
    """A field limit is unsupported on LanceDB (VC001): execution refuses the program before any vendor call (D9).
    The TCK's program of T-LVL-2; lancedb_demo writes no field limit."""
    text = (ROOT / "vdbc-tck/programs/T-LVL-2/vc001.vecDSL").read_text(encoding="utf-8")
    with vdbc.connect(f"vecdsl:lancedb:{tmp_path}") as connection:
        statement = connection.prepare(text)
        with pytest.raises(vdbc.CapabilityError) as raised:
            statement.execute()
        assert raised.value.code == "VC001" and raised.value.diagnostics[0].statement_label == "createProducts"
    assert not any(tmp_path.iterdir())


def test_hnsw_is_scalar_quantized_and_refined_scores_are_exact(tmp_path: Path) -> None:
    """`family hnsw` is IVF_HNSW_SQ in the three hosts (@lancedb/lancedb 0.41.0
    has no unquantized HNSW index), and the refine step the generator writes for an indexed search (refine_factor 1)
    returns the scores of the exact path. Fails without it only through the generator, which wrote no
    refine_factor (LancedbGeneratorTest); here the runtime's two plans are compared on one index."""
    import random

    rng = random.Random(5)
    vectors = [[rng.gauss(0, 1) for _ in range(8)] for _ in range(600)]
    table = lancedb.connect(str(tmp_path)).create_table("t", data=pa.table({
        "id": list(range(600)),
        "v": pa.FixedSizeListArray.from_arrays(pa.array([x for v in vectors for x in v], pa.float32()), 8)}))
    runtime._create_index(table, {"kind": "ivf_hnsw_sq", "column": "v", "name": "vi", "metric": "cosine"})
    assert table.index_stats("vi").index_type == "IVF_HNSW_SQ"
    plan = {"column": "v", "metric": "cosine"}

    def distances(extra: dict[str, Any]) -> dict[int, float]:
        rows = runtime._vector_query(table, {**plan, **extra}, vectors[0], 10).to_list()
        return {row["id"]: row["_distance"] for row in rows}

    exact, refined, quantized = distances({"exact": True}), distances({"refine_factor": 1}), distances({})
    assert refined and all(refined[key] == exact[key] for key in refined if key in exact)
    assert any(quantized[key] != exact[key] for key in quantized if key in exact)  # what the refine step removes


def test_page_takes_the_window_before_the_bounds() -> None:
    """The page (offset, then limit) is taken from the ranked hits before the score bounds,
    as the shared result-shape module does. One case: seven dot scores, top
    1291 offset 4 bounds min -5.0 max 5.0; the expected page is the last three hits. Fails without it,
    which bounded first and returned only the last hit."""
    scores = [23.402698, 14.133965, 3.046306, 0.134663, 0.007558, 0.004636, 0.000172]
    table = {"key": "id"}
    hits = [({"id": f"k{i}"}, score) for i, score in enumerate(scores)]
    page = runtime._page(table, hits, ["id"], 1291, 4, -5.0, 5.0, None)
    assert [record["id"] for record in page] == ["k4", "k5", "k6"]
    assert [record["id"] for record in runtime._page(table, hits, ["id"], 2, 0, -5.0, 5.0, None)] == []


def test_await_index_returns_for_rows_written_after_the_index(tmp_path: Path) -> None:
    """An index declared with its table exists before the first row, and the open-source library adds later rows to it
    only through optimize. LanceDB's wait_for_index waits for exactly those rows, so it ran into its limit."""
    table = lancedb.connect(str(tmp_path)).create_table("items", schema=pa.schema([
        pa.field("id", pa.int32()), pa.field("v", pa.list_(pa.float32(), 2))]))
    runtime._create_index(table, {"kind": "ivf_hnsw_sq", "column": "v", "name": "vectorIndex", "metric": "cosine"})
    table.add([{"id": 1, "v": [1.0, 0.0]}, {"id": 2, "v": [0.0, 1.0]}])
    client = runtime.connect(str(tmp_path))
    before = table.version
    assert runtime.await_index(client, {"name": "items"}, "vectorIndex", timeout=5) == {
        "index": "vectorIndex", "indexed_rows": 0, "unindexed_rows": 2}
    assert client.table({"name": "items"}).version == before
    with pytest.raises(ValueError, match="index missing does not exist"):
        runtime.await_index(client, {"name": "items"}, "missing")


FUZZY = """script fuzzyText
targets [ lancedb ]
create collection items {
    primary id
    field id type int
    field title type varchar full-text
    vector-field v type float_vector dim 2 metric cosine
}
early: insert into items values [ { id: 1, title: "wireless headphones", v: [1.0, 0.0] } ]
compact items
near: search in items top 5 query text "wirless" text-query fuzzy fields [title] fuzziness "2" output [id]
late: insert into items values [ { id: 2, title: "wireless speaker", v: [0.0, 1.0] } ]
"""


@pytest.mark.skipif(not JAR, reason="set VECDSL_CLI_JAR")
def test_a_fuzzy_search_is_refused_while_the_index_lacks_rows(tmp_path: Path) -> None:
    """Fuzziness covers indexed rows only, so a search over newer rows would miss them silently (MAPPING.md note 12)."""
    with vdbc.connect(f"vecdsl:lancedb:{tmp_path / 'db'}") as connection:
        prepared = connection.prepare(FUZZY)
        prepared.execute()
        with pytest.raises(vdbc.Error, match="'compact items' adds them"):
            prepared.execute("near")


def test_the_result_shape_clauses_keep_whole_numbers_beyond_2_to_the_53() -> None:
    """Two neighbours that one 64-bit floating point number stands for stay two groups, two keys and two terms; a sum is refused."""
    base = 471396613845947751
    hits = [{"id": base + i, "score": 1.0 - i / 10, "n": base + i // 2} for i in range(4)]
    spec: dict[str, Any] = {"offset": None, "limit": 10, "score": "similarity", "keyField": "id", "output": ["n"]}

    def shaped(**clause: Any) -> Any:
        return runtime.shape(None, candidates=[{"key": hit["id"], "score": hit["score"], "fields": {"n": hit["n"]}, "vectors": {}} for hit in hits], spec={**spec, **clause})

    groups = shaped(group={"field": ["n"], "size": 2})
    assert [group["group"] for group in groups] == [base, base + 1]
    assert [hit["id"] for group in groups for hit in group["hits"]] == [base, base + 1, base + 2, base + 3]
    terms = shaped(aggregations=[{"name": "t", "kind": "terms", "field": ["n"]}, {"name": "m", "kind": "max", "field": ["n"]}])["aggregations"]
    assert terms == {"t": [{"key": base, "count": 2}, {"key": base + 1, "count": 2}], "m": base + 1}
    assert [hit["id"] for hit in shaped(cursor=str(base + 1))] == [base + 2, base + 3]
    with pytest.raises(NotImplementedError, match="sum over the field n, which holds whole numbers beyond 9007199254740991"):
        shaped(aggregations=[{"name": "s", "kind": "sum", "field": ["n"]}])


def test_a_csv_cell_longer_than_the_default_limit_of_the_csv_module_is_read(tmp_path: Path) -> None:
    file = tmp_path / "long.csv"
    file.write_text("id,note\n1," + "x" * 200_000 + "\n", encoding="utf-8")
    assert len(runtime.read_records(runtime.connect(str(tmp_path / "db")), str(file), "csv")[0]["note"]) == 200_000
