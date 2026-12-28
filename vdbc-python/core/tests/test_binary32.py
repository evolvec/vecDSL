"""A `float` parameter, and the values of the `float` fields of a `records`
parameter written into a collection the program defines, are bound as the nearest binary32 value; the expected values
are the shared vectors of generator/common/shapes/numbers.json (exact rational arithmetic), which the TypeScript and
Java cores test as well. Fails without it, whose binder kept the binary64 value."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from vecdsl import _ir, vdbc

ROOT = Path(__file__).resolve().parents[3]
NUMBERS = ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/common/shapes/numbers.json"
VECTORS = json.loads(NUMBERS.read_text(encoding="utf-8"))["binary32"]


def _parameter(kind: vdbc.ParamType) -> vdbc.ParameterInfo:
    return vdbc._new(vdbc.ParameterInfo)._init("p", kind, False, None)


def test_float_parameters_are_binary32_on_the_shared_vectors() -> None:
    float_parameter = _parameter(vdbc.ParamType.FLOAT)
    for value, expected in VECTORS:
        if expected is None:
            with pytest.raises(vdbc.BindingDataError) as raised:
                vdbc._binary32_value(float_parameter, value, [], "p")
            assert raised.value.code == "VB002"
        else:
            assert vdbc._binary32_value(float_parameter, value, [], "p") == expected, value


def test_an_exact_integer_stays_as_bound_and_other_types_are_untouched() -> None:
    float_parameter = _parameter(vdbc.ParamType.FLOAT)
    assert vdbc._binary32_value(float_parameter, 60, [], "p") == 60
    assert type(vdbc._binary32_value(float_parameter, 60, [], "p")) is int
    assert vdbc._binary32_value(float_parameter, 16777217, [], "p") == 16777216.0
    assert vdbc._binary32_value(_parameter(vdbc.ParamType.VECTOR), [0.1], [], "p") == [0.1]
    assert vdbc._binary32_value(_parameter(vdbc.ParamType.JSON), 0.1, [], "p") == 0.1


PROGRAM = {"methods": [
    {"$type": "Create", "definition": {"$type": "VectorCollection", "name": "k", "fields": [
        {"$type": "PayloadField", "name": "id", "type": "bigint"},
        {"$type": "PayloadField", "name": "f0", "type": "float"},
        {"$type": "PayloadField", "name": "d0", "type": "double"},
        {"$type": "PayloadField", "name": "a0", "type": "array", "elementType": "float"},
        {"$type": "VectorField", "name": "v0", "type": "float_vector", "dimension": 2}]}},
    {"$type": "Insert", "collection": "k",
     "source": {"$type": "ParamSource", "param": {"$type": "ParamRef", "param": "r0"}}},
    {"$type": "Upsert", "collection": "elsewhere",
     "source": {"$type": "ParamSource", "param": {"$type": "ParamRef", "param": "r1"}}},
]}


def test_records_round_only_the_binary32_fields_of_the_collection_they_are_written_into() -> None:
    fields = _ir.binary32_fields(PROGRAM)
    assert fields == {"r0": ["f0", "a0"], "r1": []} or fields == {"r0": ["f0", "a0"]}
    records = [{"id": 26, "f0": -35.781, "d0": -35.781, "a0": [0.1, None], "v0": [0.1, 0.2]}, {"id": 27, "f0": None}]
    bound = vdbc._binary32_value(_parameter(vdbc.ParamType.RECORDS), records, fields["r0"], "r0")
    assert bound == [{"id": 26, "f0": -35.78099822998047, "d0": -35.781, "a0": [0.10000000149011612, None],
                      "v0": [0.1, 0.2]}, {"id": 27, "f0": None}]
    assert records[0]["f0"] == -35.781  # the caller's records are not changed
