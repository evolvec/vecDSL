"""The cases of each check: built from expected/ and programs/, with the expectation the runner compares with."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tcklib import deadlines as deadline_cases
from tcklib import execute as execute_cases
from tcklib import kinds
from tcklib.common import KIT, ROOT, load_json, read_text, rel, vendors, with_targets

EXPECTED = KIT / "expected"
PROGRAMS = KIT / "programs"


@dataclass
class Case:
    """One case of a check. `inputs` and `observe` go to the adapter; `expect` stays with the runner."""

    check: str
    case: str
    inputs: dict[str, Any]
    observe: list[str] = field(default_factory=list)
    expect: dict[str, Any] = field(default_factory=dict)
    runner_skip: str | None = None
    kit_data: bool = True


def _program_json(name: str) -> dict[str, Any]:
    value: dict[str, Any] = load_json(EXPECTED / name / "program.json")
    return value


def _programs(kind: str | None = None) -> list[dict[str, Any]]:
    result = []
    for folder in sorted(p for p in EXPECTED.iterdir() if (p / "program.json").is_file()):
        program = _program_json(folder.name)
        if kind is None or program["kind"] == kind:
            result.append(program)
    return result


def _text(program: dict[str, Any], target: str) -> str:
    text = read_text(ROOT / program["program"])
    return with_targets(text, target)


def _inputs(program: dict[str, Any] | None, target: str | None, steps: list[dict[str, Any]],
            text: str | None = None, connection: str = "core") -> dict[str, Any]:
    source: dict[str, Any] | None
    if program is None:
        source = None
    elif text is not None:
        source = {"text": text, "name": program["name"]}
    else:
        source = {"path": program["program"], "name": program["name"]}
    return {"program": source, "target": target, "connection": connection, "steps": steps}


def _g3_1(targets: list[str]) -> list[Case]:
    cases = []
    known = set(vendors())
    for program in _programs():
        diagnostics = load_json(ROOT / program["diagnostics"])["diagnostics"]
        # a word that is not a vendor id is the validator's error wf.targets.unknown and excludes no target (SPEC 6.4)
        named = [t for t in program["targets"] if t in known]
        for target in targets:
            admitted = not named or target in named
            expect: dict[str, Any]
            if not admitted:
                expect = {"kind": "vc004"}
            elif diagnostics:
                expect = {"kind": "errors", "errors": diagnostics}
            else:
                expect = {"kind": "ok"}
            cases.append(Case("G3-1", f"{program['name']}@{target}",
                              _inputs(program, target, [{"op": "prepare"}]), ["diagnostics"], expect))
    return cases


def _per_sample_target(check: str, targets: list[str], observe: list[str], rewrite: bool,
                       expect_of: Any, steps: list[dict[str, Any]] | None = None) -> list[Case]:
    cases = []
    for program in _programs("sample"):
        for target in targets:
            text = _text(program, target) if rewrite else None
            case = Case(check, f"{program['name']}@{target}",
                        _inputs(program, target, steps or [{"op": "prepare"}], text), observe,
                        expect_of(program, target))
            cases.append(case)
    return cases


def _g3_2(targets: list[str]) -> list[Case]:
    def expect_of(program: dict[str, Any], target: str) -> dict[str, Any]:
        check = load_json(EXPECTED / program["name"] / target / "check.json")
        warnings = [w for w in check["warnings"] if w["code"] == "vecdsl.coverage.unsupported"]
        return {"kind": "vc001", "warnings": warnings}

    return _per_sample_target("G3-2", targets, ["diagnostics"], True, expect_of)


def _explain(program: dict[str, Any], target: str) -> dict[str, Any]:
    value: dict[str, Any] = load_json(EXPECTED / program["name"] / target / "explain.json")
    return value


def _index(target: str) -> dict[str, Any]:
    for entry in load_json(EXPECTED / "coverage" / "index.json"):
        if entry["vendor"] == target:
            value: dict[str, Any] = entry
            return value
    raise KeyError(target)


def _ir_body(program: dict[str, Any]) -> dict[str, Any]:
    value: dict[str, Any] = load_json(ROOT / program["ir"])["program"]
    return value


def _program_cases(check: str, targets: list[str]) -> list[Case]:
    folder = PROGRAMS / check
    expected = load_json(folder / "expected.json")
    cases = []
    for item in expected["cases"]:
        target = item.get("target", expected.get("target"))
        if target is not None and target not in targets:
            continue
        path = item.get("program", expected.get("program"))
        source = {"path": path, "name": Path(path).stem} if path else None
        inputs = {"program": source, "target": target, "connection": expected.get("connection", "core"),
                  "steps": item["steps"]}
        cases.append(Case(check, item["case"], inputs, ["diagnostics", "provenance"],
                          {"kind": "steps", "expect": item["expect"]}))
    return cases


def build(check: str, targets: list[str] | None = None) -> list[Case]:
    """The cases of `check`, for the given targets (default every target)."""
    chosen = targets or vendors()
    if check == "G3-1":
        return _g3_1(chosen)
    if check == "G3-2":
        return _g3_2(chosen)
    if check == "G3-3":
        return [Case("G3-3", p["name"], _inputs(p, None, [{"op": "prepare"}]), ["irHash"],
                     {"kind": "irHash", "irHash": p["irHash"]}) for p in _programs("sample")]
    if check in ("T-PROV-1", "T-CAP-2"):
        observe = ["provenance"] if check == "T-PROV-1" else ["report"]
        steps = [{"op": "prepare"}] if check == "T-PROV-1" else [{"op": "check"}]
        return _per_sample_target(check, chosen, observe, True,
                                  lambda p, t: {"kind": "constructs", "explain": _explain(p, t)}, steps)
    if check == "T-PROV-2":
        return _per_sample_target(check, chosen, ["provenance"], True,
                                  lambda p, t: {"kind": "sha256", "sha256": _index(t)["sourceSha256"]})
    if check == "T-CAP-1":
        return [Case(check, target, _inputs(None, target, [{"op": "capabilities"}]), ["rows"],
                     {"kind": "rows", "rows": load_json(EXPECTED / "coverage" / f"{target}.json")})
                for target in chosen]
    if check == "T-CAP-3":
        summary = {s["vendor"]: s for s in load_json(EXPECTED / "coverage" / "summary.json")}
        return [Case(check, target, _inputs(None, target, [{"op": "capabilities"}]), ["coverage"],
                     {"kind": "coverage", "index": _index(target), "summary": summary[target]})
                for target in chosen]
    if check == "T-PREP-2":
        return [Case(check, p["name"], _inputs(p, None, [{"op": "prepare"}]), ["parameters"],
                     {"kind": "parameters", "parameters": kinds.parameters(_ir_body(p))})
                for p in _programs("sample")]
    if check == "T-PREP-3":
        return [Case(check, p["name"], _inputs(p, None, [{"op": "prepare"}]), ["statements"],
                     {"kind": "statements", "statements": kinds.statements(_ir_body(p), _explain(p, vendors()[0]))})
                for p in _programs("sample")]
    if check == "T-RS-2":
        return [Case(check, p["name"], _inputs(p, None, [{"op": "prepare"}]), ["scoreInfo"],
                     {"kind": "scoreInfo", "scoreInfo": kinds.score_info(_ir_body(p))})
                for p in _programs("sample")]
    if check in ("T-INS-4", "T-INS-5"):
        return _ins_cases(check, chosen)
    if check in execute_cases.CHECKS:
        return execute_cases.build(check, chosen)
    if check in deadline_cases.CHECKS:
        return deadline_cases.build(check, chosen)
    if (PROGRAMS / check / "expected.json").is_file():
        return _program_cases(check, chosen)
    results = _results_cases(check, chosen)
    if results:
        return results
    return [Case(check, "default", {"program": None, "target": None, "connection": "core", "steps": []},
                 [], {"kind": "adapter"}, kit_data=False)]


def _results_cases(check: str, targets: list[str]) -> list[Case]:
    """T-RS-1 and T-EXEC-1 cases from the recorded `<sample>/<target>/results.json` files (none are recorded yet)."""
    if check not in ("T-RS-1", "T-EXEC-1"):
        return []
    cases = []
    for path in sorted(EXPECTED.glob("*/*/results.json")):
        sample, target = path.parent.parent.name, path.parent.name
        if target not in targets:
            continue
        program = _program_json(sample)
        results = load_json(path)
        cases.append(Case(check, f"{sample}@{target}", _inputs(program, target, results["steps"]), ["results"],
                          {"kind": "results", "path": rel(path), "results": results}))
    return cases


def _ins_cases(check: str, targets: list[str]) -> list[Case]:
    """T-INS-4 and T-INS-5 (SPEC 13, item 5). The recorder writes a file, which only the host can read, so
    the adapter performs and judges both (kind `adapter`); the kit gives the programs and the sentinels. T-INS-4 is
    one Core case; T-INS-5 has one case per target and runs on the runner's --url."""
    sentinels = dict(execute_cases.INS_SENTINELS)
    inputs: dict[str, Any]
    if check == "T-INS-4":
        inputs = {"program": {"text": execute_cases.PROGRAMS["tck_ins"], "name": "tck_ins"}, "target": None,
                  "connection": "core", "steps": [], "sentinels": sentinels}
        return [Case(check, "recorder", inputs, [], {"kind": "adapter"}, kit_data=False)]
    cases = []
    for target in targets:
        inputs = {"program": {"text": execute_cases.PROGRAMS[execute_cases.exec_program(target)],
                              "name": execute_cases.exec_program(target)},
                  "failing": {"text": execute_cases.PROGRAMS["tck_order"], "name": "tck_order"},
                  "target": target, "connection": "core", "steps": []}
        cases.append(Case(check, f"statements@{target}", inputs, [], {"kind": "adapter"}, kit_data=False))
    return cases
