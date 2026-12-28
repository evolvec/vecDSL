"""One execute case: `duckdb_demo` built with the builder runs on DuckDB through the duckdb driver with the same
results as the text program (every statement: kind, rows with keys, scores and fields, counts, values)."""

from __future__ import annotations

from typing import Any

import pytest

from conftest import EXAMPLES, SAMPLES, Toolchain, run_module

vdbc = pytest.importorskip("vecdsl.vdbc", reason="the execute case needs the VDBC core")
pytest.importorskip("vecdsl_driver_duckdb", reason="the execute case needs vecdsl-driver-duckdb")


def _result(result: Any) -> Any:
    kind = result.kind.value
    if kind == "ROWS":
        return kind, [(hit.key, round(float(hit.score), 9) if hit.score is not None else None, dict(hit.fields))
                      for hit in result.rows()]
    if kind == "COUNT":
        return kind, result.count()
    if kind == "VALUE":
        return kind, result.value()
    if kind == "BATCH":
        return kind, [_result(item) for item in result.items()]
    if kind == "SKIPPED":
        return kind, result.skipped_reason()
    return kind, result.applied()


def _run(prepare: Any) -> list[tuple[Any, ...]]:
    with vdbc.connect("vecdsl:duckdb::memory:") as connection:
        statement = prepare(connection)
        return [(r.index, r.label, r.construct, _result(r)) for r in statement.execute()]


def test_duckdb_demo_builder_executes_like_text(toolchain: Toolchain) -> None:
    text = (SAMPLES / "duckdb_demo.vecDSL").read_text(encoding="utf-8")
    document = run_module(EXAMPLES / "duckdb_demo.py").to_ir()
    from_text = _run(lambda c: c.prepare(text))
    from_builder = _run(lambda c: c.prepare_ir(document))
    assert len(from_text) == 14
    assert from_builder == from_text
    rows = {label: value for _, label, _, value in from_text}
    assert rows["remaining"] == ("VALUE", 3)
    assert [key for key, _, _ in rows["similar"][1]] == [1, 2, 4]
