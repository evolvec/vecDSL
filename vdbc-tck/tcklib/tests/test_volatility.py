"""D34: vdbc-tck/volatility.json, the one model of legitimate variation, against its schema, the committed
recordings, the IR of the samples, CI and the migration.

Run from the repository root: `python -m pytest -q vdbc-tck/tcklib/tests` (no toolchain, no driver, no server)."""

from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "tools"))

from tcklib import volatility  # noqa: E402
from tcklib.common import dump, load_json  # noqa: E402

RECORDINGS = sorted((KIT / "expected").glob("*/*/results.json"))
WORKFLOW = KIT.parent / ".github" / "workflows" / "ci.yml"


def model_doc() -> dict[str, Any]:
    doc: dict[str, Any] = copy.deepcopy(volatility.load(volatility.MODEL).doc)
    return doc


def test_the_model_is_valid_and_in_the_kit_file_form() -> None:
    assert volatility.validate(model_doc()) == []
    text = volatility.MODEL.read_text(encoding="utf-8")
    assert text == dump(json.loads(text)), "volatility.json is not in the kit's file form (tcklib.common.dump)"


def test_the_schema_and_the_validator_agree() -> None:
    """The validator refuses each broken variant; where jsonschema is installed, the schema agrees on all of them (no
    skip either way, so the count of tests is the same in every venv)."""
    schema = json.loads((KIT / "volatility.schema.json").read_text(encoding="utf-8"))
    try:
        import jsonschema
    except ImportError:
        jsonschema = None
    if jsonschema is not None:
        jsonschema.validate(model_doc(), schema)
    broken: list[dict[str, Any]] = []
    for change in ("unknown top key", "no why", "bad target", "bad compare", "bad predicate", "digits"):
        doc = model_doc()
        if change == "unknown top key":
            doc["exceptions"] = []
        elif change == "no why":
            del doc["random"][0]["why"]
        elif change == "bad target":
            doc["describe"][0]["targets"] = ["mysql"]
        elif change == "bad compare":
            doc["statements"][0]["compare"] = "anything"
        elif change == "bad predicate":
            doc["constraints"][0]["keys"]["state"] = {"matches": ".*"}
        else:
            doc["scores"]["fractionDigits"] = 0
        broken.append(doc)
    for doc in broken:
        assert volatility.validate(doc) != []
        if jsonschema is not None:
            with pytest.raises(jsonschema.ValidationError):
                jsonschema.validate(doc, schema)


def test_no_committed_recording_carries_an_exception_of_its_own() -> None:
    assert RECORDINGS
    carrying = {str(p.relative_to(KIT)): volatility.recording_problems(load_json(p)) for p in RECORDINGS}
    assert {k: v for k, v in carrying.items() if v} == {}


def test_every_statement_rule_names_a_recorded_statement_with_rows() -> None:
    assert volatility.load(volatility.MODEL).stale_statement_rules() == []


def test_a_recorded_size_and_a_random_rule_go_together() -> None:
    """A statement is recorded by its size exactly when a random rule of the model selects its IR node and target, so
    neither the recorder nor a hand edit can turn an exact comparison into a size comparison."""
    model = volatility.load(volatility.MODEL)
    checked = 0
    for path in RECORDINGS:
        document = load_json(path)
        methods = volatility.methods_of(document["sample"])
        assert methods is not None, path
        for statement in document["statements"]:
            node = methods[statement["index"]]
            selected = model.random_rule(document["target"], node) is not None
            if statement["kind"] in ("ROWS", "VALUE"):
                assert selected == ("size" in statement), (path, statement["index"], statement["label"])
                checked += selected
    assert checked == 31


def test_the_score_grid_is_the_model_s() -> None:
    model = volatility.load(volatility.MODEL)
    assert model.fraction_digits == 6
    assert model.canonical_score(0.6015625) == "0.601562"  # exact binary half: to even
    assert model.canonical_score(0.6015635) == "0.601564"
    assert model.canonical_score(1) == "1.000000"
    assert model.canonical_score(None) is None


def test_projection_is_idempotent_and_leaves_other_targets_alone() -> None:
    model = volatility.load(volatility.MODEL)
    value = {"collection": {"collection_id": 1, "aliases": ["b", "a"], "name": "books"}, "state": "InProgress"}
    once = model.project("milvus", "Method Describe", value)
    assert once == {"collection": {"aliases": ["a", "b"], "name": "books"}}
    assert model.project("milvus", "Method Describe", once) == once
    assert model.project("qdrant", "Method Describe", value) == value
    redis = {"indexing": 1, "percent_indexed": 0.5, "count": 0, "name": "books"}
    assert model.project("redis", "Method Describe", redis) == {"name": "books"}
    assert model.project("redis", "Method Describe", {"count": 6, "name": "books"}) == {"count": 6, "name": "books"}


def test_constraints_check_only_what_the_host_reports() -> None:
    model = volatility.load(volatility.MODEL)
    assert model.constraint_problems("milvus", "Method AwaitIndex", {"index_name": "x"}) == []
    assert model.constraint_problems("milvus", "Method AwaitIndex", {"state": "finished", "pending_index_rows": "0"}) == []
    assert model.constraint_problems("milvus", "Method AwaitIndex", {"state": "InProgress"}) != []
    assert model.constraint_problems("milvus", "Method Describe", {"state": "InProgress"}) == []


def test_every_pin_is_set_where_it_is_required() -> None:
    model = volatility.load(volatility.MODEL)
    for pin in model.doc["pins"]:
        for place in pin["requiredIn"]:
            path = KIT.parent / place
            if not path.is_file():
                pytest.skip(f"{place} is not in this checkout")
            found = re.findall(rf"{re.escape(pin['setting'])}\s*[:=]\s*\"?([^\"\s]+)", path.read_text(encoding="utf-8"))
            assert found and set(found) == {pin["value"]}, (pin["setting"], place, found)


def test_recordings_were_made_against_the_listed_servers_and_ci_runs_those_images() -> None:
    servers = volatility.load(volatility.MODEL).doc["servers"]
    for path in RECORDINGS:
        document = load_json(path)
        recorded = (document.get("recorded") or {}).get("server")
        if recorded is None:
            continue
        allowed = servers[document["target"]]["recorded"]
        assert recorded in (allowed if isinstance(allowed, list) else [allowed]), (path, recorded)
    if not WORKFLOW.is_file():
        pytest.skip(".github/workflows/ci.yml is not in this checkout")
    images = set(re.findall(r"image:\s*(\S+)", WORKFLOW.read_text(encoding="utf-8")))
    for target, entry in servers.items():
        if "image" in entry:
            assert entry["image"] in images, (target, entry["image"])


def test_the_migration_removes_marks_only_and_stops_when_the_model_does_not_cover_one() -> None:
    from migrate_volatility import migrate_document  # tools/migrate_volatility.py

    model = volatility.load(volatility.MODEL)
    rows = [{"key": 1, "score": "0.1", "fields": {}}]
    old = {"target": "mongodb", "sample": "mongodb_full", "statements": [
        {"index": 49, "label": "hotWords", "kind": "ROWS", "rows": rows, "scoreVolatile": True},
        {"index": 50, "label": "x", "construct": "Method Describe", "kind": "VALUE",
         "value": {"a": 1, "b": {"uuid": "<volatile>"}}}]}
    new, removed, uncovered = migrate_document(old, model, None)
    assert new["statements"][0] == {"index": 49, "label": "hotWords", "kind": "ROWS", "rows": rows}
    assert new["statements"][1]["value"] == {"a": 1, "b": {}}
    assert len(removed) == 2 and len(uncovered) == 1  # uuid is not a volatile key of MongoDB
    again, removed_again, _ = migrate_document(new, model, None)
    assert again == new and removed_again == []
