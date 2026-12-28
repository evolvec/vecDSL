"""The CSV reader of the runtimes that import a file: one text in every runtime of a host, and its rules in Python."""

from __future__ import annotations

import ast
import csv
import json
import re
from pathlib import Path
from typing import Any

import pytest

GENERATORS = Path(__file__).resolve().parents[3] / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator"
VENDORS = {"pgvector": "Pgvector", "redis": "Redis", "oracledb": "Oracledb", "vespa": "Vespa",
           "elasticsearch": "Elasticsearch", "opensearch": "OpenSearch", "mongodb": "Mongodb"}
KINDS = {"id": "integer", "title": "text", "price": "number", "stock": "boolean", "tags": "json", "embedding": "json"}


def _python(vendor: str) -> str:
    source = (GENERATORS / vendor / "python" / f"vecdsl_{vendor}_runtime.py").read_text(encoding="utf-8")
    parts = [node for node in ast.parse(source).body
             if isinstance(node, ast.FunctionDef) and node.name in ("_csv_records", "_csv_cell")]
    return "\n\n\n".join(ast.get_source_segment(source, node) or "" for node in parts)


def _block(text: str, starts: tuple[str, ...]) -> str:
    """The lines of each declaration whose first line matches a start, to the closing brace at its indentation."""
    lines, out = text.replace("\r\n", "\n").split("\n"), []
    for start in starts:
        first = next(i for i, line in enumerate(lines) if re.search(start, line))
        indent = lines[first][:len(lines[first]) - len(lines[first].lstrip())]
        last = next(i for i in range(first, len(lines)) if lines[i] == indent + "}")
        out += [line[len(indent):] for line in lines[first:last + 1]]
    return "\n".join(out)


def test_every_runtime_of_a_host_reads_csv_with_the_same_code() -> None:
    assert len({_python(vendor) for vendor in VENDORS}) == 1
    record = re.compile(r"\b(?:Record<string, unknown>|Doc|Fields)(?=\[\] \{|;)")  # each runtime's name of a record type
    typescript = {record.sub("T", _block((GENERATORS / vendor / "typescript" / f"vecdsl{name}Runtime.ts").read_text(encoding="utf-8"),
                         tuple(rf"function {f}\(" for f in ("csvRecords", "csvRows", "csvCell")))) for vendor, name in VENDORS.items()}
    assert len(typescript) == 1
    java = {_block((GENERATORS / vendor / "java" / f"{name}Runtime.java.template").read_text(encoding="utf-8"),
                   tuple(rf"static .* {f}\(" for f in ("csvRecords", "csvRows", "csvCell"))) for vendor, name in VENDORS.items()}
    assert len(java) == 1


def _read(tmp_path: Path, text: str) -> Any:
    scope: dict[str, Any] = {"csv": csv, "json": json, "re": re, "Any": Any}
    exec(_python("pgvector"), scope)  # noqa: S102 - the reader without the vendor's SDK
    path = tmp_path / "records.csv"
    path.write_bytes(text.encode("utf-8"))
    return scope["_csv_records"](str(path), KINDS)


def test_cells_are_typed_by_their_field_and_an_empty_cell_is_null(tmp_path: Path) -> None:
    text = '\ufeffid,title,price,stock,tags,embedding\r\n1,"a, ""b""\r\nc",2.5,true,"[""x""]","[0.1, 2]"\r\n2,,,,,\r\n'
    assert _read(tmp_path, text) == [
        {"id": 1, "title": 'a, "b"\r\nc', "price": 2.5, "stock": True, "tags": ["x"], "embedding": [0.1, 2]},
        {"id": 2, "title": None, "price": None, "stock": None, "tags": None, "embedding": None}]


def test_a_vector_longer_than_the_default_cell_limit_is_read(tmp_path: Path) -> None:
    vector = [0.123456789] * 16000
    assert _read(tmp_path, f'id,embedding\n1,"{json.dumps(vector)}"\n') == [{"id": 1, "embedding": vector}]


@pytest.mark.parametrize("text", ["id,shelf\n1,2\n", "id,title\n1\n", "id\n1.5\n", "stock\nyes\n", 'title\n"open\n', "price\nabc\n"],
                         ids=["unknown column", "short record", "fraction in an integer", "no boolean", "open quote", "no number"])
def test_a_malformed_file_is_an_error(tmp_path: Path, text: str) -> None:
    with pytest.raises((ValueError, csv.Error)):
        _read(tmp_path, text)
