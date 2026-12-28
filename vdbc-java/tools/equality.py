#!/usr/bin/env python3
"""Python-Java prepare equality: every sample of spec/conformance prepared for every target by the Python
core (vecdsl, in this process, through `vecdsl serve`) and by the Java core (in-process toolchain, EqualityDump), and
their answers compared field by field: the rejection (code and diagnostics), the IR hash, every diagnostic (severity,
code, detail, source, message, statement, construct, IR path, range, coverage row), the statements (label, construct,
kind, parameters, findings, provenance with status, pending, range and index SHA-256), the parameters, and the
refusals (VC003). Two corpora: A, each sample with its targets line rewritten to the target (the T-PROV-1 form, 28 x
14 = 392 cases); B, each program of spec/conformance as written for every target (VC004 for the excluded ones, the
nine rejected programs; 37 x 14 = 518 cases).

Usage, from the repository root, with the Python core installed (pip install -e vdbc-python/core) and the Java core
built (bash vdbc-java/core/check.sh --no-tests):
  python vdbc-java/tools/equality.py [--out DIR] [--jar vecdsl-cli/target/vecdsl-cli.jar]

Writes DIR/equality-java.json, DIR/equality-python.json, DIR/equality.json (every difference) and prints the counts.
Exit status 0 when every difference is an expected one (host-specific: the generated module of the host), else 1.

Expected differences, each explained in the report:
  E1 VC003 refusals and their messages come from the generated module of the core's own host (PROTOCOL.md, section
     7: a host printer can refuse what another host's printer writes, for example the Milvus Java printer).
  E2 a VI000 generation or load finding names the host's module ("Python module" / "Java module").
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path.cwd()
TARGETS_LINE = re.compile(r"^targets\s*\[([^\]]*)\]\s*$")


def with_targets(text: str, target: str | None) -> str:
    """The TCK's rewrite of the targets line (vdbc-tck/tcklib/common.py, line numbers kept)."""
    lines = text.splitlines(keepends=True)
    clause = f"targets [ {target} ]" if target is not None else ""
    for i, line in enumerate(lines):
        body = line.rstrip("\r\n")
        if TARGETS_LINE.match(body.strip()):
            lines[i] = clause + line[len(body):]
            return "".join(lines)
    if target is None:
        return text
    for i, line in enumerate(lines):
        body = line.rstrip("\r\n")
        if body.startswith("script "):
            lines[i] = f"{body} {clause}" + line[len(body):]
            return "".join(lines)
    return text


def cases() -> list[dict[str, str]]:
    folder = ROOT / "spec" / "conformance"
    targets = sorted(p.stem for p in (ROOT / "vdbc-python/core/src/vecdsl/_index").glob("*.json"))
    found = []
    programs = sorted(p for p in folder.iterdir() if (p / "program.vecDSL").is_file())
    for program in programs:
        text = (program / "program.vecDSL").read_text(encoding="utf-8")
        for target in targets:
            if (program / "ir.json").is_file():
                found.append({"id": f"A:{program.name}@{target}", "target": target, "text": with_targets(text, target)})
            found.append({"id": f"B:{program.name}@{target}", "target": target, "text": text})
    return found


def rng(r: Any) -> Any:
    return None if r is None else [r.offset, r.length, r.line, r.column, r.end_line, r.end_column]


def cov(row: Any) -> Any:
    return None if row is None else [row.vendor, row.construct, row.status.value, row.pending.value, row.index_sha256]


def diag(d: Any) -> dict[str, Any]:
    return {"severity": d.severity.value, "code": d.code, "detail": d.detail, "source": d.source, "message": d.message,
            "statementIndex": d.statement_index, "statementLabel": d.statement_label, "construct": d.construct,
            "irPath": d.ir_path, "range": rng(d.range), "coverage": cov(d.coverage)}


def observe_python(prepared: Any) -> dict[str, Any]:
    statements = []
    for s in prepared.statements():
        provenance = [[e.construct, e.ir_path, e.status.value, e.pending.value, bool(e._generation_pending), rng(e.range),
                       e.coverage.index_sha256, e.reason, "java" if e.calls.get("java") else None]
                      for e in s.provenance]
        statements.append({"index": s.index, "label": s.label, "construct": s.construct, "kind": s.kind.value,
                           "parameters": list(s.parameters), "findings": [diag(d) for d in s.findings],
                           "provenance": provenance})
    parameters = [[p.name, p.type.value, p.has_default, json.dumps(p.default, separators=(",", ":"), ensure_ascii=False)]
                  for p in prepared.parameters()]
    return {"ok": True, "error": None, "irHash": prepared._ir_hash(), "diagnostics": [diag(d) for d in prepared.diagnostics()],
            "statements": statements, "parameters": parameters}


def run_python(all_cases: list[dict[str, str]], jar: str, cache: str) -> dict[str, Any]:
    from vecdsl import vdbc  # noqa: PLC0415 - the core is optional for --help
    from vecdsl._toolchain import BRIDGE  # noqa: PLC0415

    vdbc._apply_core_options(None, {"cache.dir": cache, "toolchain.jar": jar})
    results: dict[str, Any] = {}
    times: dict[str, Any] = {}
    total = time.monotonic()
    first = True
    for case in all_cases:
        begin = time.monotonic()
        connection = vdbc._core_connection(case["target"])
        try:
            results[case["id"]] = observe_python(connection.prepare(case["text"]))
        except vdbc.Error as error:
            results[case["id"]] = {"ok": False, "error": {"code": error.code, "message": str(error),
                                                          "diagnostics": [diag(d) for d in error.diagnostics]}}
        finally:
            connection.close()
        if first:
            times["firstPrepareMs"] = (time.monotonic() - begin) * 1000
            served = BRIDGE.served
            times["serveInitializeMs"] = None
            if served:
                times["firstRequestMs"] = (served[0].end_ns - served[0].begin_ns) / 1e6
            first = False
    times["allCasesMs"] = (time.monotonic() - total) * 1000
    times["cases"] = len(all_cases)
    hits, misses = [], []
    case = all_cases[0]
    for i in range(5):
        begin = time.monotonic()
        vdbc.prepare(case["text"], case["target"])
        hits.append((time.monotonic() - begin) * 1000)
        begin = time.monotonic()
        vdbc.prepare(re.sub(r"script (\w+)", lambda m: f"script {m.group(1)}Warm{i}", case["text"], count=1), case["target"])
        misses.append((time.monotonic() - begin) * 1000)
    times["warmHitMs"] = hits
    times["warmMissMs"] = misses
    BRIDGE.shutdown()
    return {"host": "python", "times": times, "results": results}


def serve_start(jar: str) -> float:
    """The time from starting `vecdsl serve` to its initialize answer (the Python core's toolchain start)."""
    begin = time.monotonic()
    process = subprocess.Popen(["java", "-jar", jar, "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL)
    assert process.stdin is not None and process.stdout is not None
    process.stdin.write(b'{"jsonrpc":"2.0","id":1,"method":"initialize"}\n')
    process.stdin.flush()
    process.stdout.readline()
    elapsed = (time.monotonic() - begin) * 1000
    process.stdin.close()
    process.wait(timeout=60)
    return elapsed


def host_neutral(d: dict[str, Any]) -> bool:
    """A diagnostic whose content is the same in every host (E1, E2: VC003 and VI000 are the host module's)."""
    return d.get("code") not in ("VC003", "VI000")


def compare(java: dict[str, Any], python: dict[str, Any]) -> dict[str, Any]:
    fields = ("rejection", "irHash", "diagnostics", "statements", "provenance", "parameters", "refusals")
    equal = {f: 0 for f in fields}
    differ: dict[str, list[dict[str, Any]]] = {f: [] for f in fields}
    expected: dict[str, list[dict[str, Any]]] = {"E1": [], "E2": []}
    for case_id, p in python["results"].items():
        j = java["results"].get(case_id)
        if j is None:
            differ["rejection"].append({"case": case_id, "java": "missing"})
            continue

        def record(field: str, same: bool, detail: Any) -> None:
            if same:
                equal[field] += 1
            else:
                differ[field].append({"case": case_id, **detail})

        record("rejection", p["ok"] == j["ok"] and (p["ok"] or p["error"] == j["error"]),
               {"python": p.get("error"), "java": j.get("error")})
        if not (p["ok"] and j["ok"]):
            continue
        record("irHash", p["irHash"] == j["irHash"], {"python": p["irHash"], "java": j["irHash"]})
        pd = [d for d in p["diagnostics"] if host_neutral(d)]
        jd = [d for d in j["diagnostics"] if host_neutral(d)]
        record("diagnostics", pd == jd, {"python": pd, "java": jd})
        ps = [{k: v for k, v in s.items() if k != "provenance"} | {"findings": [f for f in s["findings"] if host_neutral(f)]}
              for s in p["statements"]]
        js = [{k: v for k, v in s.items() if k != "provenance"} | {"findings": [f for f in s["findings"] if host_neutral(f)]}
              for s in j["statements"]]
        record("statements", ps == js, {"python": ps, "java": js})
        record("provenance", [s["provenance"] for s in p["statements"]] == [s["provenance"] for s in j["statements"]],
               {})
        record("parameters", p["parameters"] == j["parameters"], {"python": p["parameters"], "java": j["parameters"]})
        pr = [(d["statementIndex"], d["detail"], d["message"]) for d in p["diagnostics"] if d["code"] == "VC003"]
        jr = [(d["statementIndex"], d["detail"], d["message"]) for d in j["diagnostics"] if d["code"] == "VC003"]
        if pr == jr:
            equal["refusals"] += 1
        else:
            expected["E1"].append({"case": case_id,
                                   "javaOnly": [list(x) for x in jr if x not in pr],
                                   "pythonOnly": [list(x) for x in pr if x not in jr]})
        pv = [d["detail"] for d in p["diagnostics"] if d["code"] == "VI000"]
        jv = [d["detail"] for d in j["diagnostics"] if d["code"] == "VI000"]
        if pv or jv:
            expected["E2"].append({"case": case_id, "python": pv, "java": jv})
    return {"equal": equal, "differ": differ, "expected": expected}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="vdbc-java/target/equality")
    parser.add_argument("--jar", default=os.environ.get("VECDSL_CLI_JAR", "vecdsl-cli/target/vecdsl-cli.jar"))
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    jar = str(Path(args.jar).resolve())
    all_cases = cases()
    (out / "cases.json").write_text(json.dumps({"cases": all_cases}, ensure_ascii=False), encoding="utf-8")
    sep = ";" if os.name == "nt" else ":"
    tools = ROOT / "vdbc-java/tools/target/classes"
    tools.mkdir(parents=True, exist_ok=True)
    core = ROOT / "vdbc-java/core/target/vecdsl-driver-0.1.0.jar"
    compiled = subprocess.run(["javac", "--release", "21", "-Xlint:all", "-Werror", "-encoding", "UTF-8", "-cp",
                               str(core), "-d", str(tools),
                               str(ROOT / "vdbc-java/tools/src/org/ftn/vecdsl/vdbc/tools/EqualityDump.java")],
                              capture_output=True, text=True)
    if compiled.returncode != 0:
        print(compiled.stderr)
        return 2
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    print(f"{started} {len(all_cases)} cases; Java core (in-process toolchain) ...", flush=True)
    java_cache = tempfile.mkdtemp(prefix="vdbc-eq-java-")
    python_cache = tempfile.mkdtemp(prefix="vdbc-eq-python-")
    try:
        begin = time.monotonic()
        run = subprocess.run(["java", "-cp", sep.join([str(core), jar, str(tools)]),
                              "org.ftn.vecdsl.vdbc.tools.EqualityDump", str(out / "cases.json"),
                              str(out / "equality-java.json"), java_cache], capture_output=True, text=True)
        java_wall = (time.monotonic() - begin) * 1000
        if run.returncode != 0:
            print(run.stderr[-2000:])
            return 2
        print(f"{time.strftime('%H:%M:%S')} Python core (vecdsl serve) ...", flush=True)
        python = run_python(all_cases, jar, python_cache)
        (out / "equality-python.json").write_text(json.dumps(python, ensure_ascii=False), encoding="utf-8")
    finally:
        shutil.rmtree(java_cache, ignore_errors=True)
        shutil.rmtree(python_cache, ignore_errors=True)
    java = json.loads((out / "equality-java.json").read_text(encoding="utf-8"))
    java["times"]["processWallMs"] = java_wall
    python["times"]["serveStartMs"] = statistics.median(serve_start(jar) for _ in range(3))
    result = compare(java, python)
    result["times"] = {"java": java["times"], "python": python["times"]}
    result["cases"] = len(all_cases)
    (out / "equality.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    unexpected = sum(len(v) for v in result["differ"].values())
    print(f"{len(all_cases)} cases (A {sum(1 for c in all_cases if c['id'].startswith('A:'))}, "
          f"B {sum(1 for c in all_cases if c['id'].startswith('B:'))})")
    for field, count in result["equal"].items():
        print(f"  {field}: {count} equal, {len(result['differ'][field])} differ")
    features: dict[str, int] = {}
    for item in result["expected"]["E1"]:
        for side in ("javaOnly", "pythonOnly"):
            for _index, feature, _message in item[side]:
                key = f"{side}: {feature}"
                features[key] = features.get(key, 0) + 1
    result["expected"]["E1features"] = features
    (out / "equality.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    for key, count in sorted(features.items()):
        print(f"  E1 {key}: {count} statements")
    print(f"  expected differences: E1 (VC003 of the host's module) {len(result['expected']['E1'])} cases, "
          f"E2 (VI000 naming the host's module) {len(result['expected']['E2'])} cases")
    jt, pt = java["times"], python["times"]
    print(f"  start: Java first prepare {jt['firstPrepareMs']:.0f} ms (injector and initialize "
          f"{jt['injectorAndInitializeMs']:.0f} ms, JVM uptime {jt['jvmUptimeAtFirstPrepareEndMs']:.0f} ms); "
          f"warm hit median {statistics.median(jt['warmHitMs']):.1f} ms, warm miss median "
          f"{statistics.median(jt['warmMissMs']):.1f} ms")
    print(f"  start: Python first prepare {pt['firstPrepareMs']:.0f} ms (vecdsl serve start to initialize "
          f"{pt['serveStartMs']:.0f} ms); warm hit median {statistics.median(pt['warmHitMs']):.1f} ms, warm miss "
          f"median {statistics.median(pt['warmMissMs']):.1f} ms")
    print(f"  all cases: Java {jt['allCasesMs'] / 1000:.1f} s, Python {pt['allCasesMs'] / 1000:.1f} s")
    print(f"report: {out / 'equality.json'}")
    print(f"equality: {len(all_cases)} cases, {unexpected} unexpected differences, "
          f"{len(result['expected']['E1']) + len(result['expected']['E2'])} expected "
          f"(E1 {len(result['expected']['E1'])}, E2 {len(result['expected']['E2'])})")
    return 0 if unexpected == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
