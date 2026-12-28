"""D34: the TCK's one model of legitimate variation, read from vdbc-tck/volatility.json.

The results oracle (compare.py) compares an observation with its Python recording for equality, except where this
model says a part of a statement may legitimately differ between runs, hosts or engines:

  scores       the canonical score is compared as text rounded to `fractionDigits` (6) from its exact binary value,
               half to even; a tie among equal scores is D27 (compare.compare_ranked_rows), the same for every target
  random       a statement that chooses records at random (selected by its IR node and the target) is compared by its
               kind and size, and by distinct keys where the rule says so
  describe     the value of a describe or an await index, per target: keys removed on both sides (`ignore`, and
               `ignoreBeside` next to a given key), elements reduced to a few paths (`keepOnly`), lists of names
               compared as sets (`unordered`)
  constraints  what the observed value of an introspection statement must satisfy whatever the comparison with the
               recording leaves out (an awaited index is finished)
  statements   the few statements whose rows are compared as a multiset (D28) or whose last group of equal scores is
               cut by the limit (D27, `tieAtCut`), named by target, sample, index and label, with their evidence
  pins         engine settings that depend on the host and that CI and local runs must set, per target

A recording may not carry an exception of its own: the marks `random`, `scoreVolatile`, `volatileCut` and `tieAtCut`
and the text "<volatile>" are refused (recording_problems), so nothing outside this file relaxes the comparison. D31
(tcklib/introspection.py) is applied before `describe` on the targets it maps and is not part of this model.
"""

from __future__ import annotations

import json
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path
from typing import Any

KIT = Path(__file__).resolve().parent.parent
ROOT = KIT.parent
MODEL = KIT / "volatility.json"
EXPECTED = KIT / "expected"

FORMAT = "vdbc-tck-volatility/1"
MARKS = ("random", "scoreVolatile", "volatileCut", "tieAtCut")
"""Keys a recording carried before D34 to relax its own comparison; refused since."""
VOLATILE_TEXT = "<volatile>"
"""The text rule 8 wrote for a volatile key before D34; refused since (the key is left out instead)."""
STATEMENT_COMPARES = ("multiset", "multisetAtCut", "tieAtCut")
INTROSPECTION = ("Method Describe", "Method AwaitIndex")
TARGETS = ("milvus", "pinecone", "weaviate", "qdrant", "chroma", "pgvector", "redis", "mongodb", "oracledb",
           "elasticsearch", "opensearch", "vespa", "lancedb", "duckdb")


class VolatilityError(ValueError):
    """The model file is not valid (validate)."""


# ---------------------------------------------------------------------------------------------------- validation

_TOP = {"format", "decision", "about", "scores", "random", "describe", "constraints", "statements", "pins", "servers"}
_KEYS = {
    "scores": ({"fractionDigits", "rounding", "of", "why", "evidence"}, set()),
    "random": ({"id", "targets", "node", "compare", "distinctKeys", "why", "evidence"}, set()),
    "describe": ({"id", "targets", "constructs", "ignore", "why", "evidence"}, {"unordered", "ignoreBeside", "keepOnly"}),
    "constraints": ({"id", "targets", "constructs", "keys", "why", "evidence"}, set()),
    "statements": ({"id", "target", "sample", "index", "label", "compare", "why", "evidence"}, set()),
    "pins": ({"target", "setting", "value", "why", "requiredIn"}, {"proposedIn"}),
}


def _check_keys(where: str, item: Any, required: set[str], optional: set[str], problems: list[str]) -> bool:
    if not isinstance(item, dict):
        problems.append(f"{where}: not an object")
        return False
    missing = sorted(required - set(item))
    unknown = sorted(set(item) - required - optional)
    if missing:
        problems.append(f"{where}: missing {missing}")
    if unknown:
        problems.append(f"{where}: unknown keys {unknown}")
    for key in ("why", "evidence"):
        if key in required and not (isinstance(item.get(key), str) and item[key].strip()):
            problems.append(f"{where}: {key} must be a non-empty text")
    return not missing


def _check_targets(where: str, targets: Any, problems: list[str]) -> None:
    if not isinstance(targets, list) or not targets or any(t not in TARGETS for t in targets):
        problems.append(f"{where}: targets must be a non-empty list of vendor ids, got {targets!r}")


def validate(doc: Any) -> list[str]:
    """The problems of a model document (empty when it is valid). volatility.schema.json documents the same rules."""
    problems: list[str] = []
    if not isinstance(doc, dict):
        return ["the model is not an object"]
    if set(doc) != _TOP:
        problems.append(f"top-level keys {sorted(doc)}; expected {sorted(_TOP)}")
    if doc.get("format") != FORMAT:
        problems.append(f"format {doc.get('format')!r}; expected {FORMAT!r}")
    scores = doc.get("scores")
    if _check_keys("scores", scores, *_KEYS["scores"], problems):
        assert isinstance(scores, dict)
        if not isinstance(scores["fractionDigits"], int) or not 1 <= scores["fractionDigits"] <= 12:
            problems.append("scores.fractionDigits must be an integer from 1 to 12")
        if scores["rounding"] != "ROUND_HALF_EVEN":
            problems.append("scores.rounding must be ROUND_HALF_EVEN")
    ids: set[str] = set()
    for section in ("random", "describe", "constraints", "statements"):
        items = doc.get(section)
        if not isinstance(items, list):
            problems.append(f"{section}: not a list")
            continue
        for number, item in enumerate(items):
            where = f"{section}[{number}]"
            if not _check_keys(where, item, *_KEYS[section], problems):
                continue
            if item["id"] in ids:
                problems.append(f"{where}: id {item['id']} repeats")
            ids.add(item["id"])
            if section == "statements":
                if item["target"] not in TARGETS:
                    problems.append(f"{where}: unknown target {item['target']!r}")
                if item["compare"] not in STATEMENT_COMPARES:
                    problems.append(f"{where}: compare {item['compare']!r} not one of {STATEMENT_COMPARES}")
                if not isinstance(item["index"], int) or item["index"] < 0:
                    problems.append(f"{where}: index must be a non-negative integer")
                continue
            _check_targets(where, item["targets"], problems)
            if section == "random":
                node = item["node"]
                if not isinstance(node, dict) or not isinstance(node.get("$type"), str) or set(node) - {"$type", "methodNot"}:
                    problems.append(f"{where}: node must be {{$type[, methodNot]}}")
                if item["compare"] != "size" or not isinstance(item["distinctKeys"], bool):
                    problems.append(f"{where}: compare must be size and distinctKeys a boolean")
                continue
            constructs = item["constructs"]
            if not isinstance(constructs, list) or not constructs or any(c not in INTROSPECTION for c in constructs):
                problems.append(f"{where}: constructs must name {INTROSPECTION}")
            if section == "constraints":
                keys = item["keys"]
                if not isinstance(keys, dict) or not keys:
                    problems.append(f"{where}: keys must be a non-empty object")
                    continue
                for key, predicate in keys.items():
                    if not (isinstance(predicate, dict) and len(predicate) == 1 and (
                            isinstance(predicate.get("equalsIgnoreCase"), str)
                            or isinstance(predicate.get("number"), (int, float)))):
                        problems.append(f"{where}.keys.{key}: a predicate is {{equalsIgnoreCase: text}} or {{number: n}}")
                continue
            if not isinstance(item["ignore"], list) or not all(isinstance(k, str) for k in item["ignore"]):
                problems.append(f"{where}: ignore must be a list of key names")
            for rule in item.get("keepOnly", []):
                if not (isinstance(rule, dict) and set(rule) == {"whenAll", "keep"} and rule["whenAll"] and rule["keep"]
                        and all(isinstance(p, list) and p for p in rule["keep"])):
                    problems.append(f"{where}: keepOnly entries are {{whenAll: [keys], keep: [[path]]}}")
    pins = doc.get("pins")
    if not isinstance(pins, list):
        problems.append("pins: not a list")
    else:
        for number, pin in enumerate(pins):
            if _check_keys(f"pins[{number}]", pin, *_KEYS["pins"], problems) and pin["target"] not in TARGETS:
                problems.append(f"pins[{number}]: unknown target {pin['target']!r}")
    servers = doc.get("servers")
    if not isinstance(servers, dict) or any(t not in TARGETS for t in servers):
        problems.append("servers: an object keyed by vendor id")
    return problems


# ---------------------------------------------------------------------------------------------------- the model


class Model:
    """The parsed volatility.json."""

    def __init__(self, doc: dict[str, Any]) -> None:
        problems = validate(doc)
        if problems:
            raise VolatilityError("vdbc-tck/volatility.json: " + "; ".join(problems))
        self.doc = doc
        self.fraction_digits: int = int(doc["scores"]["fractionDigits"])
        self._quantum = Decimal(1).scaleb(-self.fraction_digits)

    def canonical_score(self, value: Any) -> str | None:
        """A score in the results form: rounded to `fractionDigits` from its exact binary value, half to even."""
        if value is None:
            return None
        return str(Decimal(float(value)).quantize(self._quantum, rounding=ROUND_HALF_EVEN))

    def random_rule(self, target: str | None, node: dict[str, Any] | None) -> dict[str, Any] | None:
        """The rule that makes the statement of this IR node a random choice on this target, or None."""
        if not node:
            return None
        for rule in self.doc["random"]:
            if target not in rule["targets"]:
                continue
            want = rule["node"]
            if node.get("$type") != want["$type"]:
                continue
            if "methodNot" in want and node.get("method") == want["methodNot"]:
                continue
            result: dict[str, Any] = rule
            return result
        return None

    def statement_rule(self, target: str | None, sample: str | None, index: Any, label: Any) -> dict[str, Any] | None:
        for rule in self.doc["statements"]:
            if (rule["target"], rule["sample"], rule["index"], rule["label"]) == (target, sample, index, label):
                result: dict[str, Any] = rule
                return result
        return None

    # describe and await index

    def describe_rules(self, target: str | None, construct: str | None) -> list[dict[str, Any]]:
        return [r for r in self.doc["describe"] if target in r["targets"] and construct in r["constructs"]]

    def has_describe(self, target: str | None, construct: str | None) -> bool:
        return bool(self.describe_rules(target, construct))

    def project(self, target: str | None, construct: str | None, value: Any) -> Any:
        """The reproducible part of an introspection value: the keys the rules ignore removed at any depth, the
        elements a keepOnly rule matches reduced to its paths, unordered lists of names sorted. Idempotent, and a
        value of a target without a rule comes back unchanged."""
        rules = self.describe_rules(target, construct)
        if not rules:
            return value
        ignore: set[str] = set()
        beside: dict[str, set[str]] = {}
        unordered: set[str] = set()
        keep_only: list[dict[str, Any]] = []
        for rule in rules:
            ignore |= set(rule["ignore"])
            unordered |= set(rule.get("unordered", []))
            keep_only += rule.get("keepOnly", [])
            for key, names in (rule.get("ignoreBeside") or {}).items():
                beside.setdefault(key, set()).update(names)

        def kept(item: dict[str, Any], paths: list[list[str]]) -> dict[str, Any]:
            out: dict[str, Any] = {}
            for path in paths:
                source: Any = item
                for part in path:
                    source = source.get(part) if isinstance(source, dict) else None
                target_dict = out
                for part in path[:-1]:
                    target_dict = target_dict.setdefault(part, {})
                target_dict[path[-1]] = source
            return out

        def walk(item: Any) -> Any:
            if isinstance(item, dict):
                for rule in keep_only:
                    if all(k in item for k in rule["whenAll"]):
                        return kept(item, rule["keep"])
                drop = set(ignore)
                for key, names in beside.items():
                    if key in item:
                        drop |= names
                out: dict[str, Any] = {}
                for key, sub in item.items():
                    if key in drop:
                        continue
                    if key in unordered and isinstance(sub, list) and all(isinstance(v, str) for v in sub):
                        out[key] = sorted(sub)
                    else:
                        out[key] = walk(sub)
                return out
            if isinstance(item, list):
                return [walk(v) for v in item]
            return item

        return walk(value)

    def constraint_problems(self, target: str | None, construct: str | None, value: Any) -> list[str]:
        """What the observed value violates of the model's constraints (keys at any depth; a key the host does not
        report is not checked)."""
        problems: list[str] = []
        for rule in self.doc["constraints"]:
            if target not in rule["targets"] or construct not in rule["constructs"]:
                continue
            for key, predicate in rule["keys"].items():
                for found in _find(value, key):
                    if not _satisfies(found, predicate):
                        problems.append(f"{key} {found!r} violates {rule['id']} ({_describe(predicate)})")
        return problems

    def stale_statement_rules(self, expected: Path = EXPECTED) -> list[str]:
        """Statement rules that name no statement of a committed recording (index and label), or name one of another
        kind than ROWS."""
        stale = []
        for rule in self.doc["statements"]:
            path = expected / rule["sample"] / rule["target"] / "results.json"
            found = None
            if path.is_file():
                doc = json.loads(path.read_text(encoding="utf-8"))
                found = next((s for s in doc.get("statements") or []
                              if s.get("index") == rule["index"] and s.get("label") == rule["label"]), None)
            if found is None or found.get("kind") != "ROWS":
                stale.append(f"{rule['id']}: no ROWS statement {rule['index']} {rule['label']} in "
                             f"{rule['sample']}/{rule['target']}/results.json")
        return stale


def _find(value: Any, key: str) -> list[Any]:
    found: list[Any] = []
    if isinstance(value, dict):
        for k, v in value.items():
            if k == key:
                found.append(v)
            else:
                found += _find(v, key)
    elif isinstance(value, list):
        for v in value:
            found += _find(v, key)
    return found


def _satisfies(value: Any, predicate: dict[str, Any]) -> bool:
    if "equalsIgnoreCase" in predicate:
        return isinstance(value, str) and value.lower() == str(predicate["equalsIgnoreCase"]).lower()
    if "number" in predicate:
        if isinstance(value, bool):
            return False
        try:
            return Decimal(str(value)) == Decimal(str(predicate["number"]))
        except ArithmeticError:
            return False
    return False


def _describe(predicate: dict[str, Any]) -> str:
    name, wanted = next(iter(predicate.items()))
    return f"{name} {wanted!r}"


def recording_problems(document: dict[str, Any]) -> list[str]:
    """The exceptions a recording carries of its own (D34 refuses them): a mark of MARKS on a statement or a BATCH
    item, or the text "<volatile>" anywhere in a value."""
    problems: list[str] = []

    def entry(statement: dict[str, Any], where: str) -> None:
        for mark in MARKS:
            if mark in statement:
                problems.append(f"{where} carries {mark!r}")
        if _has_text(statement.get("value"), VOLATILE_TEXT):
            problems.append(f"{where} carries {VOLATILE_TEXT!r} in its value")
        for number, child in enumerate(statement.get("results") or []):
            if isinstance(child, dict):
                entry(child, f"{where}, item {number}")

    for statement in document.get("statements") or []:
        if isinstance(statement, dict):
            entry(statement, f"statement {statement.get('index')} ({statement.get('label')})")
    return problems


def _has_text(value: Any, text: str) -> bool:
    if isinstance(value, str):
        return value == text
    if isinstance(value, dict):
        return any(_has_text(v, text) for v in value.values())
    if isinstance(value, list):
        return any(_has_text(v, text) for v in value)
    return False


# ---------------------------------------------------------------------------------------------------- loading

_CACHE: dict[Path, Model] = {}
_IR_CACHE: dict[str, list[dict[str, Any]] | None] = {}
_OVERRIDE: list[Model] = []


def use(model: Model | None) -> None:
    """Make `load()` return `model` (None: the file again). For the unit tests of the oracle only."""
    _OVERRIDE.clear()
    if model is not None:
        _OVERRIDE.append(model)


def load(path: Path | None = None) -> Model:
    """The model of `path` (default vdbc-tck/volatility.json), read once per process."""
    if path is None and _OVERRIDE:
        return _OVERRIDE[0]
    where = (path or MODEL).resolve()
    if where not in _CACHE:
        try:
            doc = json.loads(where.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise VolatilityError(f"{where}: {error}") from error
        _CACHE[where] = Model(doc)
    return _CACHE[where]


def methods_of(sample: str | None) -> list[dict[str, Any]] | None:
    """The IR methods of a kit sample (expected/<sample>/program.json names its ir.json), or None when unknown."""
    if not sample:
        return None
    if sample not in _IR_CACHE:
        methods: list[dict[str, Any]] | None = None
        program = EXPECTED / sample / "program.json"
        try:
            ir_path = ROOT / json.loads(program.read_text(encoding="utf-8"))["ir"]
            found = json.loads(ir_path.read_text(encoding="utf-8"))["program"]["methods"]
            methods = found if isinstance(found, list) else None
        except (OSError, ValueError, KeyError, TypeError):
            methods = None
        _IR_CACHE[sample] = methods
    return _IR_CACHE[sample]


def ir_node(expect: dict[str, Any], index: Any) -> dict[str, Any] | None:
    """The IR node of statement `index` of a results case: from `expect["ir"]` (a list of methods, for tests) or from
    the sample's ir.json."""
    methods = expect.get("ir")
    if methods is None:
        methods = methods_of(sample_of(expect))
    if not isinstance(methods, list) or not isinstance(index, int) or not 0 <= index < len(methods):
        return None
    node = methods[index]
    return node if isinstance(node, dict) else None


def sample_of(expect: dict[str, Any]) -> str | None:
    results = expect.get("results") or {}
    sample = results.get("sample") if isinstance(results, dict) else None
    if isinstance(sample, str):
        return sample
    path = expect.get("path")
    if isinstance(path, str) and path.count("/") >= 3:
        parts = path.split("/")
        return parts[-3]
    return None


def add_statement_rule(rule: dict[str, Any], path: Path | None = None) -> bool:
    """Add a statement rule (the recorder's tieAtCut, with its evidence) to the model file unless one with the same
    target, sample, index and label exists; return whether it was added. The file keeps its other text."""
    where = path or MODEL
    doc = json.loads(where.read_text(encoding="utf-8"))
    key = (rule["target"], rule["sample"], rule["index"], rule["label"])
    if any((r["target"], r["sample"], r["index"], r["label"]) == key for r in doc["statements"]):
        return False
    doc["statements"].append(rule)
    problems = validate(doc)
    if problems:
        raise VolatilityError("; ".join(problems))
    from tcklib.common import write_json  # the kit's file form, as the recordings

    write_json(where, doc)
    _CACHE.pop(where.resolve(), None)
    return True
