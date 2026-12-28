"""Compare what an adapter observed with what the kit expects. Every function returns a list of differences."""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

from tcklib import introspection  # D31: the views of describe and await index
from tcklib import volatility  # D34: the one model of legitimate variation

Diff = list[str]


def _step(observed: dict[str, Any], index: int = 0) -> dict[str, Any]:
    steps = observed.get("steps")
    if not isinstance(steps, list) or len(steps) <= index or not isinstance(steps[index], dict):
        raise LookupError(f"observed has no step {index}")
    value: dict[str, Any] = steps[index]
    return value


def _label(statement: Any) -> Any:
    if isinstance(statement, dict):
        return statement.get("label", statement.get("index"))
    return statement


def project_error(diagnostic: dict[str, Any]) -> dict[str, Any]:
    """SPEC 8.1, projection 1: severity, code taken from detail, message, line, column."""
    return {"severity": diagnostic.get("severity"), "code": diagnostic.get("detail"),
            "message": diagnostic.get("message"), "line": diagnostic.get("line"), "column": diagnostic.get("column")}


def _diagnostics(step: dict[str, Any]) -> list[dict[str, Any]]:
    raised = step.get("raised") or {}
    found = list(step.get("diagnostics") or []) + list(raised.get("diagnostics") or [])
    unique: list[dict[str, Any]] = []
    for diagnostic in found:
        if diagnostic not in unique:
            unique.append(diagnostic)
    return unique


def compare_g3_1(expect: dict[str, Any], observed: dict[str, Any]) -> Diff:
    step = _step(observed)
    raised = step.get("raised")
    kind = expect["kind"]
    if kind == "ok":
        return [] if step.get("ok") and not raised else [f"prepare raised {raised and raised.get('code')}; expected success"]
    if not raised:
        return ["prepare succeeded; expected it to raise"]
    errors = [d for d in _diagnostics(step) if d.get("severity") == "error"]
    if kind == "vc004":
        codes = sorted({str(d.get("code")) for d in errors})
        if raised.get("code") != "VC004" or codes != ["VC004"]:
            return [f"raised {raised.get('code')} with error codes {codes}; expected VC004 and nothing else"]
        return []
    projected = [project_error(d) for d in errors]
    if projected != expect["errors"]:
        return [f"error diagnostics {projected} differ from diagnostics.json {expect['errors']}"]
    return []


def _warning_key(w: dict[str, Any]) -> tuple[Any, ...]:
    return (w.get("line"), w.get("column"), w.get("code"), w.get("message"))


def compare_vc001(expect: dict[str, Any], observed: dict[str, Any]) -> Diff:
    step = _step(observed)
    found = sorted((_warning_key({"line": d.get("line"), "column": d.get("column"), "code": d.get("detail"),
                                  "message": d.get("message")})
                    for d in _diagnostics(step) if d.get("code") == "VC001"), key=repr)
    wanted = sorted((_warning_key(w) for w in expect["warnings"]), key=repr)
    if found == wanted:
        return []
    missing = [w for w in wanted if w not in found]
    extra = [w for w in found if w not in wanted]
    return [f"VC001 warnings differ: {len(missing)} missing {missing[:3]}, {len(extra)} extra {extra[:3]}"]


def _entries(statement: dict[str, Any]) -> list[tuple[str, str, bool]]:
    result = []
    for entry in statement.get("constructs", []):
        if isinstance(entry, dict):
            result.append((str(entry.get("construct")), str(entry.get("status")), bool(entry.get("pending"))))
        else:
            result.append((str(entry[0]), str(entry[1]), len(entry) > 2 and entry[2] == "pending"))
    return sorted(result)


def compare_constructs(expect: dict[str, Any], observed: dict[str, Any], view: str) -> Diff:
    step = _step(observed)
    statements = step.get(view)
    if isinstance(statements, dict):
        statements = statements.get("statements")
    if not isinstance(statements, list):
        return [f"observed step has no {view} statements"]
    wanted = expect["explain"]["statements"]
    if len(statements) != len(wanted):
        return [f"{len(statements)} statements observed, {len(wanted)} expected"]
    diffs = []
    for index, (got, want) in enumerate(zip(statements, wanted)):
        if got.get("label") != want["label"]:
            diffs.append(f"statement {index}: label {got.get('label')!r}, expected {want['label']!r}")
        if _entries(got) != _entries(want):
            missing = sorted(set(_entries(want)) - set(_entries(got)))
            extra = sorted(set(_entries(got)) - set(_entries(want)))
            diffs.append(f"statement {index} ({want['label']}): missing {missing[:3]}, extra {extra[:3]}")
    return diffs


def compare_sha256(expect: dict[str, Any], observed: dict[str, Any]) -> Diff:
    step = _step(observed)
    found = set()
    for statement in step.get("provenance") or []:
        for entry in statement.get("constructs", []):
            if isinstance(entry, dict):
                found.add(str((entry.get("coverage") or {}).get("sha256", entry.get("sha256"))))
        if "sha256" in statement:
            found.update(str(s) for s in statement["sha256"])
    if found == {expect["sha256"]}:
        return []
    return [f"provenance SHA-256 values {sorted(found)}; expected only {expect['sha256']}"]


_ROW_FIELDS = ("status", "pending", "reason")


def compare_rows(expect: dict[str, Any], observed: dict[str, Any]) -> Diff:
    step = _step(observed)
    rows = {r.get("construct"): r for r in step.get("rows") or []}
    diffs = []
    for row in expect["rows"]:
        got = rows.get(row["construct"])
        if got is None:
            diffs.append(f"row {row['construct']} missing")
            continue
        for name in _ROW_FIELDS:
            if got.get(name) != row.get(name):
                diffs.append(f"row {row['construct']}: {name} {got.get(name)!r}, expected {row.get(name)!r}")
    extra = sorted(set(rows) - {r["construct"] for r in expect["rows"]}, key=str)
    if extra:
        diffs.append(f"{len(extra)} rows not in the index: {extra[:3]}")
    return diffs


def compare_coverage(expect: dict[str, Any], observed: dict[str, Any]) -> Diff:
    got = _step(observed).get("coverage") or {}
    index, summary = expect["index"], expect["summary"]
    wanted = {"vendor": index["vendor"], "source": index["source"], "sha256": index["sourceSha256"],
              "rows": index["rows"]}
    diffs = [f"coverage {k} {got.get(k)!r}, expected {v!r}" for k, v in wanted.items() if got.get(k) != v]
    counts = got.get("counts") or {}
    for status in ("native", "concealed", "unsupported", "not-applicable", "pending"):
        if counts.get(status) != summary.get(status):
            diffs.append(f"coverage count {status} {counts.get(status)!r}, expected {summary.get(status)!r}")
    return diffs


def compare_equal(name: str, wanted: Any, observed: dict[str, Any]) -> Diff:
    got = _step(observed).get(name)
    return [] if got == wanted else [f"{name} {got!r} differs from expected {wanted!r}"]


def _matches(diagnostic: dict[str, Any], pattern: dict[str, Any]) -> bool:
    for key, value in pattern.items():
        got = diagnostic.get(key)
        if key == "statement":
            got = _label(got)
        if got != value:
            return False
    return True


def compare_steps(expect: list[dict[str, Any]], observed: dict[str, Any]) -> Diff:
    diffs: Diff = []
    for item in expect:
        index = int(item["step"])
        try:
            step = _step(observed, index)
        except LookupError as error:
            diffs.append(str(error))
            continue
        raised = step.get("raised")
        where = f"step {index} ({step.get('op')})"
        if item.get("ok") and raised:
            diffs.append(f"{where} raised {raised.get('code')}; expected success")
        if "raises" in item:
            if not raised:
                diffs.append(f"{where} succeeded; expected {item['raises']}")
            else:
                if raised.get("code") != item["raises"]:
                    diffs.append(f"{where} raised {raised.get('code')}; expected {item['raises']}")
                if item.get("statement") is not None and _label(raised.get("statement")) != item["statement"]:
                    diffs.append(f"{where} statement {_label(raised.get('statement'))!r}, expected {item['statement']!r}")
                if item.get("parameter") is not None and raised.get("parameter") not in (None, item["parameter"]):
                    diffs.append(f"{where} parameter {raised.get('parameter')!r}, expected {item['parameter']!r}")
                if item.get("onlyError"):
                    codes = sorted({str(d.get("code")) for d in _diagnostics(step) if d.get("severity") == "error"})
                    if codes not in ([item["raises"]], []):
                        diffs.append(f"{where} error codes {codes}; expected {item['raises']} only")
        diagnostics = _diagnostics(step)
        for pattern in item.get("diagnosticsInclude", []):
            if not any(_matches(d, pattern) for d in diagnostics):
                diffs.append(f"{where} has no diagnostic {pattern}")
        for pattern in item.get("diagnosticsExclude", []):
            if any(_matches(d, pattern) for d in diagnostics):
                diffs.append(f"{where} has a diagnostic {pattern}; expected none")
        for code, count in (item.get("count") or {}).items():
            found = sum(1 for d in diagnostics if d.get("code") == code)
            if found != count:
                diffs.append(f"{where} has {found} {code} diagnostics; expected {count}")
        if "bindings" in item and step.get("bindings") != item["bindings"]:
            diffs.append(f"{where} bindings {step.get('bindings')!r}; expected {item['bindings']!r}")
        for pattern in item.get("provenanceInclude", []):
            found_entry = False
            for statement in step.get("provenance") or []:
                if statement.get("label") != pattern["statement"]:
                    continue
                for construct, status, _pending in _entries(statement):
                    if construct == pattern["construct"] and status == pattern["status"]:
                        found_entry = True
            if not found_entry:
                diffs.append(f"{where} provenance has no entry {pattern}")
        for key, value in (item.get("capabilities") or {}).items():
            got = (step.get("capabilities") or {}).get(key)
            if got != value:
                diffs.append(f"{where} capabilities {key} {got!r}; expected {value!r}")
    return diffs


def canonical_score(value: Any) -> str | None:
    """A score in the results form: rounded to the model's fraction digits (6) from its exact binary value, half to
    even (D34: vdbc-tck/volatility.json, `scores`)."""
    return volatility.load().canonical_score(value)


SERVER_STATE_CONSTRUCTS = frozenset(volatility.INTROSPECTION)
"""Statements whose value is the server's own description of a collection or index (D31; D34, `describe`)."""

VOLATILE = volatility.VOLATILE_TEXT
"""The placeholder of rule 8 before D34: no recording may hold it any more (volatility.recording_problems); kept as a
name for tools/rederive_d32.py (D32), which reads recordings written before D32."""

# D32: the value of an introspection statement is canonical keys plus a "vendor" member (SPEC 9.3)
_OBJECT_TEXT = re.compile(r"^[A-Za-z_$][\w$.]*(\{.*\}|@[0-9a-f]+)$", re.S)  # D32


def d32_value(value: Any) -> bool:  # D32
    """A D32 introspection value: an object with a "vendor" member next to its canonical keys."""
    return isinstance(value, dict) and "vendor" in value


def object_texts(value: Any, path: str = "") -> list[str]:  # D32
    """The paths of the strings in a value that are the text of an object (a Java toString), never a JSON value."""
    if isinstance(value, str):
        return [path or "(value)"] if _OBJECT_TEXT.match(value.strip()) else []
    if isinstance(value, dict):
        return [p for k, v in value.items() for p in object_texts(v, f"{path}.{k}" if path else str(k))]
    if isinstance(value, list):
        return [p for i, v in enumerate(value) for p in object_texts(v, f"{path}[{i}]")]
    return []


def d32_compare(target: str | None, want: Any, have: Any, construct: str = "Method Describe") -> str | None:  # D32
    """None when the observation's canonical keys equal the recording's under the volatility model's describe
    projection (D34); the "vendor" member is not compared (D32)."""
    if not d32_value(have):
        return f"is not a D32 value (canonical keys and a vendor member): {have!r}"[:400]
    wanted = stable_describe(target, {k: v for k, v in want.items() if k != "vendor"}, construct)
    got = stable_describe(target, {k: v for k, v in have.items() if k != "vendor"}, construct)
    return None if got == wanted else f"{got!r}, expected {wanted!r} (D32, the vendor member aside)"


def stable_describe(target: str | None, value: Any, construct: str = "Method Describe") -> Any:
    """The reproducible part of a describe's or an await index's value under the volatility model (D34, `describe`):
    the keys the target's rules ignore are left out at any depth (rule 8 of tools/record_results.py wrote them as
    "<volatile>" before D34), an index-statistics element keeps only `docs.count`, Milvus aliases are sorted. Other
    targets' values come back unchanged. Idempotent."""
    return volatility.load().project(target, construct, value)


def score_runs(rows: list[dict[str, Any]]) -> list[tuple[int, int]]:
    """The maximal runs of consecutive rows with the same non-null canonical score, as (start, end) slices; a row
    without a score is a run of its own (D27)."""
    runs: list[tuple[int, int]] = []
    start = 0
    while start < len(rows):
        end = start + 1
        score = rows[start].get("score")
        if score is not None:
            while end < len(rows) and rows[end].get("score") == score:
                end += 1
        runs.append((start, end))
        start = end
    return runs


def _same_number(value: Any) -> Any:
    """A value with every integral float as an int (52.0 as 52), so that its JSON text is equal exactly when the values
    are equal under ==, as the ordered comparison sees them (D34, TypeScript writes 52 where Python writes
    52.0). Booleans stay booleans."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {k: _same_number(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_same_number(v) for v in value]
    return value


def _row_key(row: dict[str, Any]) -> str:
    """A row's key and fields as one hashable value, for comparing runs as multisets."""
    return json.dumps(_same_number({"key": row.get("key"), "fields": row.get("fields")}), sort_keys=True,
                      ensure_ascii=False)


def compare_ranked_rows(got: list[dict[str, Any]], want: list[dict[str, Any]], tie_at_cut: bool = False) -> str | None:
    """None when the observed rows equal the recorded ones under the rule of equal scores (SPEC 6.6, item 6; D27),
    else what differs. Rows (key, canonical score, fields) are compared run by run over the recorded rows' maximal runs
    of equal non-null score: a run of one row, and every row without a score, in exact order; a longer run as a
    multiset of (key, fields), every observed row of it with the run's score. With `tie_at_cut` (`"tieAtCut": true` in
    the recording: the statement's limit cuts a group of equal scores, so which members it keeps is target-defined)
    the last run compares by score and count only. Two lists that are equal are equal under the rule."""
    if got == want:
        return None
    if len(got) != len(want):
        return f"{len(got)} rows, expected {len(want)}: rows {got[:2]} differ from expected {want[:2]}"
    runs = score_runs(want)
    for number, (start, end) in enumerate(runs):
        have, wanted = got[start:end], want[start:end]
        score = wanted[0].get("score")
        if end - start == 1 and not (tie_at_cut and number == len(runs) - 1 and score is not None):
            if have != wanted:
                return f"row {start} {have[0]} differs from expected {wanted[0]}"
            continue
        scores = sorted({str(r.get("score")) for r in have})
        if scores != [str(score)]:
            return (f"rows {start} to {end - 1} have scores {scores}, expected the {end - start} rows of equal score "
                    f"{score}")
        if tie_at_cut and number == len(runs) - 1:
            continue
        if Counter(map(_row_key, have)) != Counter(map(_row_key, wanted)):
            return (f"rows {start} to {end - 1} (equal score {score}, compared as a set) are {have[:2]}, expected "
                    f"{wanted[:2]}")
    return None


def compare_volatile_rows(got: list[dict[str, Any]], want: list[dict[str, Any]], cut: bool = False) -> str | None:
    """None when the observed rows hold the recorded rows as a multiset of (key, fields), whatever their scores and
    order (SPEC 6.6, item 7; D28): the recording marks a statement `"scoreVolatile": true` when the target computes its
    scores from index state it changes in the background (segment merges of keyword statistics, per-segment parameters
    of quantized vectors), so the scores and the order that follows from them differ between executions with the same
    data. The number of rows and the records themselves are still compared.

    With `cut` (the recording's `"volatileCut": true`: the statement's limit cuts its candidates and the moving scores
    change which ones it keeps) the rows are compared by count, distinct keys, and the fields of every key the
    recording also holds; a key the recording does not hold is admitted."""
    if len(got) != len(want):
        return f"{len(got)} rows, expected {len(want)} (score-volatile: compared as a set of records)"
    if cut:
        keys = [r.get("key") for r in got]
        if len({json.dumps(_same_number(k)) for k in keys}) != len(keys):
            return f"rows {keys} repeat a key (score-volatile at the limit: distinct records expected)"
        recorded = {json.dumps(_same_number(r.get("key"))): r.get("fields") for r in want}
        wrong = [r.get("key") for r in got if json.dumps(_same_number(r.get("key"))) in recorded
                 and r.get("fields") != recorded[json.dumps(_same_number(r.get("key")))]]
        if wrong:
            return (f"rows {wrong} differ in their fields from the recorded records (score-volatile at the limit: "
                    "fields of the recorded keys compared)")
        return None
    if Counter(map(_row_key, got)) != Counter(map(_row_key, want)):
        return (f"rows {[r.get('key') for r in got]} differ from the expected records {[r.get('key') for r in want]} "
                "(score-volatile: compared as a set of key and fields, scores and order not compared)")
    return None


RULE_COMPARES = {"multiset": "D28: compared as a multiset of key and fields",
                 "multisetAtCut": "D28: compared by count, distinct keys and the fields of the recorded keys",
                 "tieAtCut": "D27: the last group of equal scores compared by score and count"}


def _compare_rows(want: dict[str, Any], have: dict[str, Any], rule: dict[str, Any] | None,
                  model: volatility.Model) -> str | None:
    rows = [{"key": r.get("key"), "score": model.canonical_score(r.get("score")), "fields": r.get("fields")}
            for r in have.get("rows") or []]
    compare_as = rule["compare"] if rule else None
    if compare_as == "multiset":
        return compare_volatile_rows(rows, want["rows"], False)
    if compare_as == "multisetAtCut":
        return compare_volatile_rows(rows, want["rows"], True)
    return compare_ranked_rows(rows, want["rows"], compare_as == "tieAtCut")


def _children(node: dict[str, Any] | None) -> list[Any]:
    if not node:
        return []
    found = node.get("queries") if node.get("$type") == "BatchQuery" else node.get("methods")
    return found if isinstance(found, list) else []


def _compare_entry(model: volatility.Model, target: str | None, want: dict[str, Any], have: dict[str, Any], name: str,
                   node: dict[str, Any] | None, rule: dict[str, Any] | None) -> Diff:
    """One statement, or one item of a BATCH, under the volatility model (D34)."""
    diffs: Diff = []
    construct = want.get("construct")
    random = model.random_rule(target, node)
    for key in ("kind", "keyField", "count", "counts", "value", "applied", "reason"):
        if key == "value" and key in want and construct in SERVER_STATE_CONSTRUCTS:
            # D34, constraints: what an awaited index must be, whatever the comparison below leaves out
            diffs += [f"{name}: value {problem}" for problem in model.constraint_problems(target, construct, have.get(key))]
        if key == "value" and construct in SERVER_STATE_CONSTRUCTS:  # D32
            texts = object_texts(have.get(key))  # D32
            if texts:  # D32
                diffs.append(f"{name}: {key} holds the text of an object at {', '.join(texts[:4])} (D32)")  # D32
                continue  # D32
            if key in want and d32_value(want[key]):  # D32
                difference = d32_compare(target, want[key], have.get(key), construct)  # D32
                if difference is not None:  # D32
                    diffs.append(f"{name}: {key} {difference}")  # D32
                continue  # D32
        # D31: an introspection statement of a target with a mapping is compared by its kind (above)
        # and the keys the program names (tcklib/introspection.py); a value no mapping recognizes, as before
        if key == "value" and key in want and introspection.has_mapping(target, want.get("construct")):  # D31
            applied, difference = introspection.compare(target, want.get("construct"), want[key], have.get(key))  # D31
            if applied:  # D31
                if difference is not None:  # D31
                    diffs.append(f"{name}: {key} {difference}")  # D31
                continue  # D31
        if key == "value" and key in want and model.has_describe(target, construct):
            got_value = model.project(target, construct, have.get(key))
            wanted_value = model.project(target, construct, want[key])
            if got_value != wanted_value:
                diffs.append(f"{name}: {key} {got_value!r}, expected {wanted_value!r} (D34 describe projection)")
            continue
        if key == "keyField" and have.get(key) is None and want.get("rows") == [] and have.get("rows") == []:
            continue  # an empty result shows no key field (the adapters take it from the first hit)
        if key in want and have.get(key) != want[key]:
            diffs.append(f"{name}: {key} {have.get(key)!r}, expected {want[key]!r}")
    if "size" in want or random is not None:
        if random is None:
            diffs.append(f"{name}: the recording holds only a size, but no random rule of vdbc-tck/volatility.json "
                         f"selects this statement ({(node or {}).get('$type')}) on {target}")
        elif "size" not in want:
            diffs.append(f"{name}: {random['id']} compares this statement by size, but the recording holds "
                         f"{sorted(k for k in ('rows', 'value') if k in want)}; record it again")
        else:
            got = have.get("rows") if "rows" in have else have.get("value")
            size = len(got) if isinstance(got, list) else None
            if size != want["size"]:
                diffs.append(f"{name}: {size} rows or items, expected {want['size']} (a random choice, {random['id']})")
            elif random.get("distinctKeys") and isinstance(have.get("rows"), list):
                keys = [json.dumps(r.get("key"), sort_keys=True) for r in have["rows"] if isinstance(r, dict)]
                if len(set(keys)) != len(keys):
                    diffs.append(f"{name}: a random choice repeats a record {keys} ({random['id']}: distinct keys)")
    elif "rows" in want:
        difference = _compare_rows(want, have, rule, model)
        if difference is not None:
            diffs.append(f"{name}: {difference}" + (f" ({rule['id']}, {RULE_COMPARES[rule['compare']]})" if rule else ""))
    elif rule is not None:
        diffs.append(f"{name}: {rule['id']} of vdbc-tck/volatility.json names a statement without rows")
    if "results" in want:
        items, got_items = want["results"], have.get("results")
        if not isinstance(got_items, list) or len(got_items) != len(items):
            diffs.append(f"{name}: {len(got_items) if isinstance(got_items, list) else None} batch items, "
                         f"expected {len(items)}")
        else:
            children = _children(node)
            for number, (child_want, child_have) in enumerate(zip(items, got_items)):
                child_node = children[number] if number < len(children) and isinstance(children[number], dict) else None
                if not isinstance(child_have, dict):
                    diffs.append(f"{name}, item {number}: not a result")
                    continue
                diffs += _compare_entry(model, target, child_want, child_have, f"{name}, item {number}", child_node, None)
    if "provenance" in want and sorted(map(tuple, have.get("provenance") or [])) != sorted(
            map(tuple, want["provenance"])):
        diffs.append(f"{name}: provenance differs")
    return diffs


def compare_results(expect: dict[str, Any], observed: dict[str, Any]) -> Diff:
    """T-RS-1 and T-EXEC-1: every statement of the recording against the observation, under the volatility model
    (D34, vdbc-tck/volatility.json). A recording that carries an exception of its own is refused; a statement the
    observation holds and the recording does not is a difference."""
    model = volatility.load()
    got = observed.get("results") or {}
    document = expect["results"]
    wanted = document["statements"]
    # The target of the recording: a results case carries the results file under "results" (tcklib/cases.py), so the
    # target is read there; without it the describe projection would not know the target.
    target = expect.get("target") or document.get("target")
    sample = volatility.sample_of(expect)
    refused = volatility.recording_problems(document)
    if refused:
        return [f"the recording carries an exception of its own, which D34 refuses (vdbc-tck/volatility.json is the "
                f"only place for them; tools/migrate_volatility.py moves them): {problem}" for problem in refused[:5]]
    observed_statements = [s for s in got.get("statements") or [] if isinstance(s, dict)]
    statements = {s.get("index"): s for s in observed_statements}
    diffs: Diff = []
    if len(statements) != len(observed_statements):
        diffs.append("the observation holds a statement index twice")
    recorded = {w.get("index") for w in wanted}
    for extra in observed_statements:
        if extra.get("index") not in recorded:
            diffs.append(f"statement {extra.get('index')} ({extra.get('label')}) is not in the recording")
    for want in wanted:
        have = statements.get(want["index"])
        name = f"statement {want['index']} ({want.get('label')})"
        if have is None:
            diffs.append(f"{name} has no result")
            continue
        if "label" in have and have.get("label") != want.get("label"):
            diffs.append(f"{name}: label {have.get('label')!r}, expected {want.get('label')!r}")
        rule = model.statement_rule(target, sample, want["index"], want.get("label"))
        diffs += _compare_entry(model, target, want, have, name, volatility.ir_node(expect, want["index"]), rule)
    return diffs


def _generated_keys(expect: dict[str, Any], statements: dict[Any, dict[str, Any]]) -> Diff:
    """The keys the inserts returned: all different, together the keys of the records that `readBy` found, and each at the
    position of the record whose `field` holds the expected value."""
    diffs: Diff = []
    stored = {json.dumps(row.get("key")): (row.get("fields") or {}).get(expect["field"])
              for row in (statements.get(expect["readBy"]) or {}).get("rows") or []}
    seen: list[str] = []
    for label, values in expect["inserts"].items():
        keys = [json.dumps(key) for key in (statements.get(label) or {}).get("generatedKeys") or []]
        seen += keys
        if [stored.get(key) for key in keys] != values:
            diffs.append(f"statement {label}: the generated keys {keys} name records with {[stored.get(key) for key in keys]}, expected {values}")
    if len(set(seen)) != len(seen) or set(seen) != set(stored):
        diffs.append(f"the generated keys {sorted(seen)} are not the keys of the records {sorted(stored)}")
    return diffs


def compare_execute(expect: dict[str, Any], observed: dict[str, Any]) -> Diff:
    """The Execute cases of tcklib/execute.py: step outcomes, rows and values of named statements, result kinds, and
    the failure of a multi-statement execution (ExecutionError, failed index and label, completed statements)."""
    diffs = compare_steps(expect.get("steps") or [], observed)
    statements = {s.get("label"): s for s in (observed.get("results") or {}).get("statements") or []}
    for label, rows in (expect.get("rows") or {}).items():
        have = statements.get(label)
        if have is None:
            diffs.append(f"statement {label} has no result")
            continue
        got = [{"key": r.get("key"), "fields": r.get("fields")} for r in have.get("rows") or []]
        if got != rows:
            diffs.append(f"statement {label}: rows {got[:2]} differ from expected {rows[:2]}")
    for label, count in (expect.get("rowCounts") or {}).items():
        have = statements.get(label)
        n_rows = None if have is None else len(have.get("rows") or [])
        if n_rows != count:
            diffs.append(f"statement {label}: {n_rows} rows, expected {count}")
    for label, keys in (expect.get("keys") or {}).items():
        have = statements.get(label)
        if have is None:
            diffs.append(f"statement {label} has no result")
            continue
        got = sorted((r.get("key") for r in have.get("rows") or []), key=lambda k: json.dumps(k, sort_keys=True))
        want = sorted(keys, key=lambda k: json.dumps(k, sort_keys=True))
        if got != want:
            diffs.append(f"statement {label}: keys {got}, expected {want} (as a set)")
    if expect.get("generatedKeys"):
        diffs += _generated_keys(expect["generatedKeys"], statements)
    for label, value in (expect.get("values") or {}).items():
        have = statements.get(label)
        if have is None or have.get("value") != value:
            diffs.append(f"statement {label}: value {None if have is None else have.get('value')!r}, expected {value!r}")
    for label, kind in (expect.get("kinds") or {}).items():
        have = statements.get(label)
        if have is None or have.get("kind") != kind:
            diffs.append(f"statement {label}: kind {None if have is None else have.get('kind')!r}, expected {kind!r}")
    failure = expect.get("failure")
    if failure:
        try:
            step = _step(observed, int(failure["step"]))
        except LookupError as error:
            return diffs + [str(error)]
        raised = step.get("raised") or {}
        if not raised:
            diffs.append(f"step {failure['step']} succeeded; expected {failure.get('class')}")
        else:
            if failure.get("class") and raised.get("class") != failure["class"]:
                diffs.append(f"raised {raised.get('class')}, expected {failure['class']}")
            if failure.get("codePrefix") and not str(raised.get("code")).startswith(failure["codePrefix"]):
                diffs.append(f"raised code {raised.get('code')}, expected {failure['codePrefix']}...")
            for key in ("failedIndex", "failedLabel", "completed"):
                if key in failure and raised.get(key) != failure[key]:
                    diffs.append(f"{key} {raised.get(key)!r}, expected {failure[key]!r}")
    return diffs


def compare(expect: dict[str, Any], observed: dict[str, Any]) -> Diff:
    kind = expect.get("kind")
    try:
        if kind in ("ok", "errors", "vc004"):
            return compare_g3_1(expect, observed)
        if kind == "vc001":
            return compare_vc001(expect, observed)
        if kind == "irHash":
            return compare_equal("irHash", expect["irHash"], observed)
        if kind == "constructs":
            view = "provenance" if "provenance" in _step(observed) else "report"
            return compare_constructs(expect, observed, view)
        if kind == "sha256":
            return compare_sha256(expect, observed)
        if kind == "rows":
            return compare_rows(expect, observed)
        if kind == "coverage":
            return compare_coverage(expect, observed)
        if kind in ("parameters", "statements", "scoreInfo"):
            return compare_equal(kind, expect[kind], observed)
        if kind == "steps":
            return compare_steps(expect["expect"], observed)
        if kind == "results":
            return compare_results(expect, observed)
        if kind == "execute":
            return compare_execute(expect["expect"], observed)
    except (LookupError, TypeError, ValueError, AttributeError) as error:
        return [f"observed values not in the expected shape: {error}"]
    return []
