#!/usr/bin/env python3
"""The Python host adapter of the VDBC TCK: it performs each case against the `vecdsl` core and reports what it observed
(ADAPTER.md). The runner compares the observations with the kit's expected values.

Usage (from the repository root, with the core installed: pip install -e vdbc-python/core[dev]):
  python vdbc-tck/run_tck.py --host python --adapter "python vdbc-tck/tools/python_adapter.py" --level core

The toolchain is found as the core finds it (vdbc-python/core/README.md): set VECDSL_CLI_JAR to the vecdsl-cli jar, or
pass --host-option jar=<path>. Other host options: cacheDir=<folder> (the module cache, default a fresh temporary
folder per run), evidence=<folder> (where the adapter writes the stubtest output and the toolchain lifecycle log,
default vdbc-tck/work).

Checks without kit data (T-TC-1 to T-TC-3, T-PREP-6, T-ERR-2, T-ERR-3, T-HOST-1, T-API-2, T-INS-1 to T-INS-3,
T-SEC-4) are verified here and answered pass or fail with the adapter's reason. Child Python processes are used where a
check needs a fresh host process (one toolchain process per host process).

Level execute: `--url` names the instance (duckdb, lancedb, qdrant, pgvector, milvus, elasticsearch, chroma, weaviate,
opensearch, redis, mongodb, vespa, oracledb, pinecone).
A server URL (Qdrant, Milvus, Elasticsearch, Chroma and Weaviate over HTTP, PostgreSQL) is shared by the cases of the
run, so the adapter takes an inventory of the server before each Execute case and drops what the case created after it
(tcklib/servers.py; ADAPTER.md, "Server targets"). Server credentials come from VECDSL_QDRANT_API_KEY,
VECDSL_PGVECTOR_PASSWORD, VECDSL_MILVUS_TOKEN, VECDSL_ELASTICSEARCH_PASSWORD (or VECDSL_ELASTICSEARCH_API_KEY),
VECDSL_CHROMA_TOKEN, VECDSL_WEAVIATE_API_KEY, VECDSL_OPENSEARCH_PASSWORD, VECDSL_REDIS_PASSWORD, VECDSL_MONGODB_USER and
VECDSL_MONGODB_PASSWORD, VECDSL_VESPA_TOKEN, VECDSL_ORACLEDB_USER and VECDSL_ORACLEDB_PASSWORD, VECDSL_PINECONE_API_KEY; Weaviate's gRPC port from VECDSL_WEAVIATE_GRPC_PORT (default 50051); Vespa's
config server from VECDSL_VESPA_CONFIG_URL (default the URL's host with port 19071).
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Any

PROTOCOL = 1
ADAPTER = "vecdsl-python"
ROOT = Path.cwd()
if os.environ.get("VECDSL_CLI_JAR"):  # the self checks run children in other folders: make a relative jar absolute
    os.environ["VECDSL_CLI_JAR"] = str((ROOT / os.environ["VECDSL_CLI_JAR"]).resolve())

try:
    from vecdsl import vdbc
except ImportError as error:  # reported on every case, so the run still completes
    vdbc = None  # type: ignore[assignment]
    IMPORT_ERROR: str | None = f"the vecdsl package cannot be imported: {error}"
else:
    IMPORT_ERROR = None

SELF_CHECKS = ("T-TC-1", "T-TC-2", "T-TC-3", "T-PREP-6", "T-GEN-2", "T-ERR-2", "T-ERR-3", "T-HOST-1", "T-API-2", "T-INS-1",
               "T-INS-2", "T-INS-3", "T-INS-4", "T-SEC-4")
STEP_CHECKS = ("G3-1", "G3-2", "G3-3", "T-LVL-2", "T-VER-1", "T-REG-1", "T-PREP-1", "T-PREP-2", "T-PREP-3", "T-PREP-4",
               "T-PREP-5", "T-SEC-1", "T-BIND-1", "T-BIND-2", "T-BIND-3", "T-BIND-4", "T-BIND-5", "T-RS-2", "T-PROV-1",
               "T-PROV-2", "T-CAP-1", "T-CAP-2", "T-CAP-3")
NOT_YET = {
    "T-GEN-1": "not implemented by the Python adapter yet: the comparison of the cached module with `vecdsl gen` "
               "output per sample and target runs in the TypeScript and Java adapters",
}
SPEC_CODES = {
    "VP000": False, "VV000": False, "VV001": False, "VV002": False, "VC001": False, "VC002": False, "VC003": False,
    "VC004": False, "VC005": False, "VC006": False, "VC007": False, "VB001": False, "VB002": False, "VB003": False,
    "VB004": False, "VB005": False, "VE000": False, "VE001": True, "VE002": False, "VE003": False, "VN000": True,
    "VN001": True, "VN002": False, "VN003": False, "VN004": False, "VT000": True, "VT001": True, "VT002": True,
    "VS000": False, "VS001": False, "VI000": False,
}
TARGETS_LINE = re.compile(r"^targets\s*\[([^\]]*)\]\s*$")
JAR: str | None = None
RAISED: list[tuple[str, str, bool, str]] = []
"""Every VDBC error any case raised: (code, class name, transient, category)."""


def log(message: str) -> None:
    sys.stderr.write(message + "\n")
    sys.stderr.flush()


# ----------------------------------------------------------------------------------------------- views


def targets_of(text: str) -> list[str]:
    for line in text.splitlines():
        match = TARGETS_LINE.match(line.strip())
        if match:
            return [t.strip() for t in match.group(1).split(",") if t.strip()]
    return []


def with_targets(text: str, target: str | None) -> str:
    """The text with its targets line replaced by `targets [ t ]` (removed for None), line numbers kept."""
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


def label_of(index: int, label: str | None) -> str:
    return label if label is not None else f"#{index + 1}"


def diagnostic_view(d: Any) -> dict[str, Any]:
    return {"severity": d.severity.value, "code": d.code, "detail": d.detail, "source": d.source,
            "message": d.message,
            "statement": None if d.statement_index is None else {"index": d.statement_index,
                                                                 "label": d.statement_label},
            "construct": d.construct, "line": d.range.line if d.range else None,
            "column": d.range.column if d.range else None}


def raised_view(error: BaseException) -> dict[str, Any]:
    if vdbc is not None and isinstance(error, vdbc.Error):
        recorded = error.__cause__ if isinstance(error, vdbc.ExecutionError) and isinstance(
            error.__cause__, vdbc.Error) else error
        RAISED.append((recorded.code, type(recorded).__name__, recorded.transient, recorded.category))
        first = error.diagnostics[0] if error.diagnostics else None
        statement = None
        if first is not None and first.statement_index is not None:
            statement = {"index": first.statement_index, "label": first.statement_label}
        view = {"code": error.code, "category": error.category, "message": str(error), "transient": error.transient,
                "statement": statement, "parameter": getattr(error, "parameter", None),
                "diagnostics": [diagnostic_view(d) for d in error.diagnostics], "class": type(error).__name__}
        if isinstance(error, vdbc.ExecutionError):
            view["failedIndex"] = error.failed_index
            view["failedLabel"] = error.failed_label
            view["completed"] = [label_of(r.index, r.label) for r in error.completed]
        cause = error.__cause__
        if cause is not None:
            view["cause"] = {"type": f"{type(cause).__module__}.{type(cause).__qualname__}", "message": str(cause)}
        if first is not None and first.vendor is not None:
            view["vendor"] = {"code": first.vendor.code, "message": first.vendor.message,
                              "exceptionType": first.vendor.exception_type}
        return view
    return {"code": None, "category": None, "message": f"{type(error).__name__}: {error}", "transient": None,
            "statement": None, "parameter": None, "diagnostics": [],
            "traceback": traceback.format_exception(type(error), error, error.__traceback__)[-3:]}


def constructs_view(entries: list[tuple[str, str, bool]]) -> list[list[str]]:
    return [[c, s, "pending"] if p else [c, s] for c, s, p in entries]


def provenance_view(statement: Any) -> dict[str, Any]:
    entries = [(e.construct, e.status.value, bool(e._generation_pending)) for e in statement.provenance]
    return {"label": label_of(statement.index, statement.label), "statement": statement.construct,
            "constructs": constructs_view(entries),
            "sha256": sorted({e.coverage.index_sha256 for e in statement.provenance})}


def report_view(report: Any) -> dict[str, Any]:
    statements = []
    for s in report.statements:
        entries: list[tuple[str, str, bool]] = []
        for bucket, pending in ((s.native, False), (s.concealed, False), (s.unsupported, False), (s.pending, True),
                                (s.not_applicable, False)):
            # a row in the concealed list is concealed for this statement even when the row itself is native: a written
            # search parameter the target does not apply conceals it for the statement
            entries += [(row.construct, "concealed" if bucket is s.concealed else row.status.value, pending)
                        for row in bucket]
        statements.append({"label": label_of(s.index, s.label), "statement": s.construct,
                           "constructs": constructs_view(entries), "runnable": s.runnable})
    return {"runnable": report.runnable, "statements": statements}


def score_view(prepared: Any) -> list[dict[str, Any]]:
    found = []
    for statement in prepared.statements():
        info = prepared._score_info(statement.index)
        if info is None:
            continue
        bounds = list(info.range) if info.range is not None else None
        found.append({"index": statement.index, "label": statement.label,
                      "score": {"form": info.form, "higherIsBetter": info.higher_is_better, "range": bounds},
                      "metric": info.metric})
    return found


def prepared_views(prepared: Any, observe: list[str]) -> dict[str, Any]:
    views: dict[str, Any] = {"diagnostics": [diagnostic_view(d) for d in prepared.diagnostics()]}
    if "irHash" in observe:
        views["irHash"] = prepared._ir_hash()
    if "provenance" in observe:
        views["provenance"] = [provenance_view(s) for s in prepared.statements()]
    if "parameters" in observe:
        views["parameters"] = [{"name": p.name, "type": p.type.value, "hasDefault": p.has_default,
                                "default": p.default} for p in prepared.parameters()]
    if "statements" in observe:
        views["statements"] = [{"index": s.index, "label": label_of(s.index, s.label), "construct": s.construct,
                                "kind": s.kind.value, "parameters": list(s.parameters)}
                               for s in prepared.statements()]
    if "scoreInfo" in observe:
        views["scoreInfo"] = score_view(prepared)
    return views


def capabilities_view(caps: Any, observe: list[str]) -> dict[str, Any]:
    views: dict[str, Any] = {"capabilities": {"vendor": caps.target(), "features": None
                                              if caps.features() is None else "declared"}}
    summary = caps.coverage()
    if "rows" in observe:
        views["rows"] = [{"construct": r.construct, "status": r.status.value, "pending": r.pending.value,
                          "reason": r.reason} for r in caps.rows()]
    if "coverage" in observe:
        counts = {status.value: count for status, count in summary.by_status.items()}
        counts["pending"] = summary.pending
        views["coverage"] = {"vendor": summary.vendor, "source": summary.source, "sha256": summary.sha256,
                             "rows": summary.rows, "counts": counts}
    return views


def to_host(value: Any, kind: str | None) -> Any:
    """A JSON value of a case converted to the host type of the parameter (ADAPTER.md, "Values")."""
    if isinstance(value, dict) and value == {"$host": "non-json"}:
        return {1, 2, 3}
    if kind == "sparse_vector" and isinstance(value, dict) and set(value) == {"indices", "values"}:
        return vdbc.SparseVector(value["indices"], value["values"])
    return value


def to_json(value: Any) -> Any:
    if vdbc is not None and isinstance(value, vdbc.SparseVector):
        return {"indices": list(value.indices), "values": list(value.values)}
    return value


# ----------------------------------------------------------------------------------------------- the step runner


class Session:
    """The connection, the prepared program and the case's fresh folder (`{tmp}`, ADAPTER.md, "Results cases")."""

    def __init__(self, inputs: dict[str, Any]) -> None:
        self.inputs = inputs
        self.connection: Any = None
        self.prepared: Any = None
        self.text: str | None = None
        self._tmp: str | None = None
        self._cwd: str | None = None

    def tmp(self) -> str:
        if self._tmp is None:
            self._tmp = tempfile.mkdtemp(prefix="vdbc-tck-case-")
        return self._tmp

    def expand(self, url: str) -> str:
        """`{tmp}`: the case's fresh folder; `{connection}`: the case's connection URL (ADAPTER.md)."""
        if "{connection}" in url:
            url = url.replace("{connection}", str(self.inputs.get("connection") or ""))
        return url.replace("{tmp}", self.tmp().replace("\\", "/")) if "{tmp}" in url else url

    def program_text(self) -> str | None:
        program = self.inputs.get("program")
        if not program:
            return None
        if "text" in program:
            return str(program["text"])
        return (ROOT / program["path"]).read_text(encoding="utf-8")

    def target(self) -> str:
        target = self.inputs.get("target")
        if target:
            return str(target)
        text = self.program_text() or ""
        listed = targets_of(text)
        return listed[0] if listed else "duckdb"

    def connect(self) -> Any:
        if self.connection is None:
            url = self.inputs.get("connection") or "core"
            if url == "core":
                self.connection = vdbc._core_connection(self.target())
            else:
                expanded = self.expand(url)
                self.connection = vdbc.connect(expanded, options=server_options(expanded) or None)
        return self.connection

    def fixture(self, files: list[str], cwd: str) -> None:
        """A fresh folder with the files, and its sub-folder `cwd` as the working directory for the next steps."""
        folder = Path(self.tmp()) / "fixture"
        (folder / cwd).mkdir(parents=True, exist_ok=True)
        for file in files:
            shutil.copy(ROOT / file, folder / Path(file).name)
        self._cwd = os.getcwd()
        os.chdir(folder / cwd)

    def close(self) -> None:
        if self.connection is not None:
            try:
                self.connection.close()
            except Exception as error:  # noqa: BLE001 - a failing close is logged, the case's observations stand
                log(f"close failed: {type(error).__name__}: {error}")
        if self._cwd is not None:
            os.chdir(self._cwd)
        if self._tmp is not None:
            shutil.rmtree(self._tmp, ignore_errors=True)


def hit_view(hit: Any) -> dict[str, Any]:
    return {"key": hit.key, "score": hit.score, "fields": to_json_value(hit.fields)}


def to_json_value(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


def result_view(result: Any) -> dict[str, Any]:
    """A StatementResult in the entry form of expected/README.md, "results.json" (scores unrounded: the runner rounds)."""
    view: dict[str, Any] = {"index": result.index, "label": result.label, "construct": result.construct,
                            "kind": result.kind.value}
    kind = result.kind.value
    if kind == "ROWS":
        hits = list(result.rows()._hits)
        view["rows"] = [hit_view(h) for h in hits]
        view["keyField"] = hits[0].key_field if hits else None
    elif kind == "COUNT":
        view["count"] = result.count()
        view["counts"] = dict(result.counts())
        if result.generated_keys():
            view["generatedKeys"] = list(result.generated_keys())
    elif kind == "VALUE":
        view["value"] = to_json_value(result.value())
    elif kind == "DONE":
        view["applied"] = result.applied()
    elif kind == "BATCH":
        view["results"] = [result_view(item) for item in result.items()]
    else:
        view["reason"] = result.skipped_reason()
    entries = [(e.construct, e.status.value, bool(e._generation_pending)) for e in result.provenance]
    view["provenance"] = constructs_view(entries)
    return view


def results_view(executed: Any) -> dict[str, Any]:
    if vdbc is not None and isinstance(executed, vdbc.ExecutionResult):
        return {"statements": [result_view(r) for r in executed.results()],
                "errors": [{"index": e.index, "label": e.label, "code": e.error.code}
                           for e in executed.entries() if e.failed()]}
    return {"statements": [result_view(executed)], "errors": []}


def perform(case: dict[str, Any]) -> dict[str, Any]:
    inputs = case["inputs"]
    observe = list(case.get("observe") or [])
    session = Session(inputs)
    steps: list[dict[str, Any]] = []
    observed: dict[str, Any] = {"steps": steps}
    try:
        for step in inputs.get("steps") or []:
            op = step.get("op")
            entry: dict[str, Any] = {"op": op, "ok": False, "raised": None}
            steps.append(entry)
            try:
                if op == "fixture":
                    session.fixture(list(step.get("files") or []), str(step.get("cwd") or "."))
                elif op == "connect":
                    if session.connection is not None:
                        session.connection.close()
                    target_url = session.expand(step["url"])
                    session.connection = vdbc.connect(target_url, options={**server_options(target_url),
                                                                           **(step.get("options") or {})} or None)
                elif op in ("prepare", "prepareIr"):
                    options = step.get("options") or {}
                    concealed = vdbc.ConcealedPolicy(options.get("concealed", "allow"))
                    native = bool(options.get("nativeScore", False))
                    connection = session.connect()
                    if op == "prepare":
                        text = session.program_text()
                        if "targets" in step:
                            text = with_targets(text or "", step["targets"])
                        session.prepared = connection.prepare(text, concealed=concealed, native_score=native)
                    else:
                        document = json.loads((ROOT / step["ir"]).read_text(encoding="utf-8"))
                        session.prepared = connection.prepare_ir(document, concealed=concealed, native_score=native)
                    entry.update(prepared_views(session.prepared, observe))
                elif op == "bind":
                    kinds = {p.name: p.type.value for p in session.prepared.parameters()}
                    session.prepared.bind(step["name"], to_host(step["value"], kinds.get(step["name"])))
                elif op == "bindings":
                    values = session.prepared._effective_bindings(step["statement"])
                    entry["bindings"] = {k: to_json(v) for k, v in values.items()}
                elif op == "execute":
                    options = step.get("options") or {}
                    on_error = vdbc.OnError(options.get("onError", "stop"))
                    if options.get("timeoutMs") is not None:
                        session.prepared.set_timeout(int(options["timeoutMs"]))
                    executed = session.prepared.execute(step.get("statement"), on_error=on_error)
                    if "results" in observe or "execution" in observe:
                        view = results_view(executed)
                        observed["results"] = view
                        entry["results"] = view
                elif op == "rollback":
                    session.connect().rollback()
                elif op == "commit":
                    session.connect().commit()
                elif op == "check":
                    report = vdbc.capabilities(session.target()).check(session.program_text() or "")
                    entry["report"] = report_view(report)
                elif op == "capabilities":
                    entry.update(capabilities_view(vdbc.capabilities(session.target()), observe))
                else:
                    raise ValueError(f"unknown step {op!r}")
                entry["ok"] = True
            except Exception as error:  # noqa: BLE001 - every raised error is an observation
                entry["raised"] = raised_view(error)
                if op in ("prepare", "prepareIr"):
                    entry["diagnostics"] = []
                if op == "execute" and vdbc is not None and isinstance(error, vdbc.ExecutionError):
                    completed = [result_view(r) for r in error.completed]
                    observed["results"] = {"statements": completed, "errors": [
                        {"index": error.failed_index, "label": error.failed_label, "code": error.code}]}
                break
    finally:
        session.close()
    return observed


# ----------------------------------------------------------------------------------------------- self checks


def child(script: str, env: dict[str, str] | None = None, timeout: int = 600) -> dict[str, Any]:
    """Run a script in a fresh Python process (a host process of its own) and read the JSON it prints last."""
    environment = dict(os.environ)
    if JAR:
        environment["VECDSL_CLI_JAR"] = JAR
    environment.update(env or {})
    completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, encoding="utf-8",
                               timeout=timeout, env=environment, cwd=ROOT)
    lines = [line for line in completed.stdout.splitlines() if line.strip()]
    if completed.returncode != 0 or not lines:
        raise RuntimeError(f"child process failed (status {completed.returncode}): {completed.stderr[-1500:]}")
    value: dict[str, Any] = json.loads(lines[-1])
    return value


CHILD_PRELUDE = r"""
import json, os, sys, threading, time
from vecdsl import vdbc
from vecdsl._toolchain import BRIDGE
EVENTS = []
class Recorder(vdbc.Listener):
    def on_event(self, event):
        EVENTS.append((event.name, event.timestamp_ns, event.target, list(event.codes), event.size))
vdbc.add_listener(Recorder())
LOG = []
def note(text):
    LOG.append(f"{time.strftime('%H:%M:%S')} {text}")
def program(name):
    with open(os.path.join("spec", "conformance", name, "program.vecDSL"), encoding="utf-8") as handle:
        return handle.read()
"""

TC1 = CHILD_PRELUDE + r"""
first = vdbc._core_connection("duckdb")
first.prepare(program("duckdb_demo"))
pid1 = BRIDGE.pid
note(f"prepare on connection 1 (duckdb): toolchain process {pid1} started, starts={BRIDGE.starts}")
second = vdbc._core_connection("qdrant")
second.prepare(program("qdrant_demo"))
note(f"prepare on connection 2 (qdrant): toolchain process {BRIDGE.pid}, starts={BRIDGE.starts}")
vdbc.prepare(program("lancedb_demo"), "lancedb")
note(f"detached prepare (lancedb): toolchain process {BRIDGE.pid}, starts={BRIDGE.starts}")
third = vdbc._core_connection("milvus")
third.prepare(program("milvus_demo"))
pid4 = BRIDGE.pid
note(f"prepare on connection 3 (milvus): toolchain process {pid4}, starts={BRIDGE.starts}")
started = [e for e in EVENTS if e[0] == "toolchain.start"]
print(json.dumps({"starts": BRIDGE.starts, "pids": sorted({s.pid for s in BRIDGE.served}), "pid1": pid1, "pid4": pid4,
                  "startEvents": len(started), "log": LOG}))
"""

TC2 = CHILD_PRELUDE + r"""
from vecdsl._toolchain import Served
LIFE = []
BRIDGE.on_event(lambda name, data: LIFE.append((name, data.get("pid"))))
def gone(pid, timeout=60.0):
    # A kill step is complete only when the process has exited and its standard output has reached end of file: on
    # Windows TerminateProcess returns before the pipes close, and a request sent in between would see the end of file
    # and make the bridge restart in the middle of the next step.
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        process = BRIDGE._process
        if process is None or process.popen.pid != pid:
            return True
        if process.popen.poll() is not None and process.lines.qsize() > 0 and process.lines.queue[-1] is None:
            return True
        time.sleep(0.05)
    return False
connection = vdbc._core_connection("duckdb")
connection.prepare(program("duckdb_demo"))
pid1 = BRIDGE.pid
note(f"toolchain process {pid1} started by the first prepare (starts={BRIDGE.starts})")
BRIDGE._process.popen.kill()
BRIDGE._process.popen.wait()
note(f"toolchain process {pid1} killed while idle; exited and its output closed: {gone(pid1)}")
connection.prepare(program("duckdb_full"))
pid2 = BRIDGE.pid
note(f"next prepare restarted it: process {pid2} (starts={BRIDGE.starts})")
BRIDGE.initialize()
note(f"before the in-flight step the bridge runs process {BRIDGE.pid} (the restarted one: {BRIDGE.pid == pid2})")
def kill_in_flight(popen):
    BRIDGE.after_send = None  # one kill: a restart's initialize request is never the target
    popen.kill()
    popen.wait()
    note(f"toolchain process {popen.pid} killed after the request was sent, and waited for")
BRIDGE.after_send = kill_in_flight
in_flight = None
qdrant = vdbc._core_connection("qdrant")
try:
    qdrant.prepare(program("qdrant_demo"))
except vdbc.Error as error:
    in_flight = {"code": error.code, "class": type(error).__name__, "message": str(error)}
    note(f"the prepare in flight raised {error.code} ({type(error).__name__}): {error}")
BRIDGE.after_send = None
note(f"process {pid2} gone before the next step: {gone(pid2)}; exit events so far "
     f"{[p for n, p in LIFE if n == 'toolchain.exit']}")
qdrant.prepare(program("qdrant_demo"))
pid3 = BRIDGE.pid
note(f"next prepare restarted it again: process {pid3} (starts={BRIDGE.starts})")
exits = [e for e in EVENTS if e[0] == "toolchain.exit"]
note(f"lifecycle events with process ids: {LIFE}")
print(json.dumps({"pids": [pid1, pid2, pid3], "starts": BRIDGE.starts, "inFlight": in_flight,
                  "exitEvents": len(exits), "startEvents": len([e for e in EVENTS if e[0] == "toolchain.start"]),
                  "log": LOG}))
"""

TC3 = CHILD_PRELUDE + r"""
connection_a = vdbc._core_connection("duckdb")
connection_b = vdbc._core_connection("qdrant")
connection_a.prepare(program("duckdb_demo"))
note(f"warm-up prepare served by process {BRIDGE.pid}")
EVENTS.clear()
BRIDGE.served.clear()
barrier = threading.Barrier(2)
outcomes = {}
def run(name, connection, sample):
    barrier.wait()
    try:
        statement = connection.prepare(program(sample))
        outcomes[name] = {"ok": True, "statements": len(statement.statements())}
    except Exception as error:
        outcomes[name] = {"ok": False, "error": repr(error)}
threads = [threading.Thread(target=run, args=("a", connection_a, "duckdb_full")),
           threading.Thread(target=run, args=("b", connection_b, "qdrant_full"))]
for thread in threads:
    thread.start()
for thread in threads:
    thread.join()
prepares = [(e[0], e[1], e[2]) for e in EVENTS if e[0] in ("prepare.start", "prepare.end")]
for name, stamp, target in prepares:
    note(f"event {name} {target} at {stamp}")
served = [(s.method, s.begin_ns, s.end_ns) for s in BRIDGE.served]
for method, begin, end in served:
    note(f"toolchain request {method} served from {begin} to {end}")
serve_log = [line for line in BRIDGE.stderr_lines() if " prepare " in line]
print(json.dumps({"outcomes": outcomes, "events": prepares, "served": served, "serveLog": serve_log[-8:],
                  "starts": BRIDGE.starts, "log": LOG}))
"""


def check_tc(check: str, evidence: Path) -> tuple[str, str]:
    script = {"T-TC-1": TC1, "T-TC-2": TC2, "T-TC-3": TC3}[check]
    cache = tempfile.mkdtemp(prefix="vdbc-tck-tc-")
    log_path = evidence / f"toolchain-{check}.serve.log"
    env = {"XDG_CACHE_HOME": cache, "LOCALAPPDATA": cache, "VECDSL_TOOLCHAIN_LOG": str(log_path)}
    if log_path.exists():
        log_path.unlink()
    result = child(script, env)
    lifecycle = evidence / "toolchain-lifecycle-python.log"
    with lifecycle.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"== {check}\n" + "\n".join(result.get("log", [])) + "\n")
    if check == "T-TC-1":
        ok = result["starts"] == 1 and result["startEvents"] == 1 and len(result["pids"]) == 1 and (
            result["pid1"] == result["pid4"])
        return ("pass" if ok else "fail",
                f"four prepares on three connections and the registry: {result['starts']} toolchain start(s), "
                f"process ids {result['pids']}")
    if check == "T-TC-2":
        pids = result["pids"]
        in_flight = result["inFlight"] or {}
        ok = (len(set(pids)) == 3 and result["starts"] == 3 and in_flight.get("code") == "VI000"
              and in_flight.get("class") == "DriverInternalError")
        return ("pass" if ok else "fail",
                f"killed while idle, the next prepare restarted it; killed in flight, the prepare raised "
                f"{in_flight.get('code')}; processes {pids}, {result['starts']} starts")
    outcomes = result["outcomes"]
    events = [name for name, _stamp, _target in result["events"]]
    served = result["served"]
    sequential = all(served[i][2] <= served[i + 1][1] for i in range(len(served) - 1))
    alternating = events == ["prepare.start", "prepare.end", "prepare.start", "prepare.end"]
    ok = all(o.get("ok") for o in outcomes.values()) and len(outcomes) == 2 and alternating and sequential
    return ("pass" if ok else "fail",
            f"two concurrent prepares: {sorted(k for k, o in outcomes.items() if o.get('ok'))} succeeded; events "
            f"{events}; {len(served)} toolchain requests, served one after the other: {sequential}")


def samples() -> list[Path]:
    folder = ROOT / "spec" / "conformance"
    return sorted(p for p in folder.iterdir() if (p / "ir.json").is_file() and (p / "program.vecDSL").is_file())


LITERAL = r"(\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*')"
REFUSAL = re.compile(r"\brt\.unsupported\(\s*" + LITERAL + r"\s*,\s*" + LITERAL + r"\s*\)")


GEN2 = CHILD_PRELUDE + r"""
import shutil, tempfile
from pathlib import Path
from vecdsl import _cache
cache_dir = tempfile.mkdtemp(prefix="vdbc-tck-gen2-cache-")
aot_dir = tempfile.mkdtemp(prefix="vdbc-tck-gen2-aot-")
CACHE = []
class Caches(vdbc.Listener):
    def on_event(self, event):
        if event.name == "prepare.end":
            CACHE.append(event.cache)
vdbc.add_listener(Caches())
connection = vdbc.connect("vecdsl:duckdb::memory:", options={"cache.dir": cache_dir, "aot.dir": aot_dir})
def requests():
    return len(BRIDGE.served)
out = {}
text = program("duckdb_demo")
before = requests()
first = connection.prepare(text)
out["first"] = {"cache": CACHE[-1], "requests": requests() - before}
before = requests()
relaid = "\n".join("  " + line if line.strip() else line for line in text.split("\n")) + "\n\n// layout only\n"
second = connection.prepare(relaid)
out["layout"] = {"cache": CACHE[-1], "requests": requests() - before, "sameHash": first._ir_hash() == second._ir_hash()}
before = requests()
other = vdbc._core_connection("lancedb")
other.prepare("\n".join(line for line in text.split("\n") if not line.startswith("targets")))
out["target"] = {"cache": CACHE[-1], "requests": requests() - before}
state = first._state()
key = _cache.Key(state.ir_hash, state.target, "python", state.toolchain, state.build)
out["keyParts"] = {
    "same": _cache.lookup(Path(cache_dir), key) is not None,
    "toolchain": _cache.lookup(Path(cache_dir), _cache.Key(state.ir_hash, state.target, "python", state.toolchain + "-other", state.build)) is not None,
    "host": _cache.lookup(Path(cache_dir), _cache.Key(state.ir_hash, state.target, "typescript", state.toolchain, state.build)) is not None,
}
# ahead of time: the module's folder becomes an AOT module; the cache is emptied so only the AOT directory can serve it
aot_module = Path(aot_dir, "duckdb_demo")
shutil.copytree(state.module.folder, aot_module)
for entry in Path(cache_dir).iterdir():
    shutil.rmtree(entry, ignore_errors=True)
before = requests()
connection.prepare(text)
out["aot"] = {"cache": CACHE[-1], "requests": requests() - before}
# a manifest that differs in a key part (the toolchain version, then the host) is not loaded
for part, value in (("toolchain", state.toolchain + "-other"), ("lang", "typescript")):
    for entry in Path(cache_dir).iterdir():
        shutil.rmtree(entry, ignore_errors=True)
    manifest_path = aot_module / "vecdsl-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    saved = manifest[part]
    manifest[part] = value
    manifest_path.write_text(json.dumps(manifest, indent=1), encoding="utf-8", newline="\n")
    before = requests()
    connection.prepare(text)
    out["aot_" + part] = {"cache": CACHE[-1], "requests": requests() - before}
    manifest[part] = saved
    manifest_path.write_text(json.dumps(manifest, indent=1), encoding="utf-8", newline="\n")
connection.close()
shutil.rmtree(cache_dir, ignore_errors=True)
shutil.rmtree(aot_dir, ignore_errors=True)
print(json.dumps(out))
"""


def check_gen2() -> tuple[str, str]:
    """T-GEN-2 (the TypeScript adapter's checkGen2 for the Python core): a layout-only change hits the
    module cache and calls no generator; another target misses; a cache lookup with another toolchain version or host
    misses; an ahead-of-time module whose manifest matches is loaded without the generator, one whose manifest differs
    in the toolchain version or the host is not. Run in a child process with a fresh cache and AOT directory."""
    result = child(GEN2, {"VECDSL_EVENTS": ""})
    ok = (result["first"]["cache"] == "miss" and result["first"]["requests"] == 2
          and result["layout"]["cache"] == "hit" and result["layout"]["requests"] == 1 and result["layout"]["sameHash"]
          and result["target"]["cache"] == "miss" and result["target"]["requests"] == 2
          and result["keyParts"]["same"] and not result["keyParts"]["toolchain"] and not result["keyParts"]["host"]
          and result["aot"]["cache"] == "aot" and result["aot"]["requests"] == 1
          and result["aot_toolchain"]["cache"] == "miss" and result["aot_toolchain"]["requests"] == 2
          and result["aot_lang"]["cache"] == "miss" and result["aot_lang"]["requests"] == 2)
    return ("pass" if ok else "fail",
            f"first prepare {result['first']['cache']} ({result['first']['requests']} toolchain requests); layout-only "
            f"change {result['layout']['cache']} ({result['layout']['requests']} request, same IR hash "
            f"{result['layout']['sameHash']}); another target {result['target']['cache']}; cache lookup with another "
            f"toolchain version or host: "
            f"{'found' if result['keyParts']['toolchain'] or result['keyParts']['host'] else 'miss'}; ahead-of-time "
            f"module {result['aot']['cache']} ({result['aot']['requests']} request, no generation); ahead-of-time "
            f"manifest with another toolchain version {result['aot_toolchain']['cache']}, another host "
            f"{result['aot_lang']['cache']}")


def check_prep6() -> tuple[str, str]:
    """Every refusal call the generators wrote into the generated Python program files of every sample, for every
    target, is a VC003 finding of the core, and executing its statement is refused before any vendor call."""
    targets = sorted(p.stem for p in (ROOT / "org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/index").glob("*.json"))
    calls = findings = refused = skipped_statements = programs = 0
    problems: list[str] = []
    unplanned: list[str] = []
    for sample in samples():
        text = (sample / "program.vecDSL").read_text(encoding="utf-8")
        for target in targets:
            program_text = with_targets(text, None if target == "duckdb" else target)
            # Every environment variable resolves, so that the binding part of the pre-flight check passes and the
            # refusal is what execution reports.
            with vdbc._core_connection(target, env=lambda _name: "set") as connection:
                try:
                    prepared = connection.prepare(program_text)
                except vdbc.Error as error:
                    problems.append(f"{sample.name}@{target}: prepare raised {error.code}")
                    continue
                programs += 1
                module = prepared._prepared.module
                if module is None:
                    unplanned.append(f"{sample.name}@{target}")
                    continue
                in_files = 0
                for entry in module.manifest.get("files", []):
                    name = str(entry["path"]).rsplit("/", 1)[-1]
                    if not name.endswith(".py") or name.endswith("_runtime.py"):
                        continue
                    in_files += len(REFUSAL.findall((module.folder / entry["path"]).read_text(encoding="utf-8")))
                found = [d for d in prepared.diagnostics() if d.code == "VC003"]
                calls += in_files
                findings += len(found)
                if in_files != len(found):
                    problems.append(f"{sample.name}@{target}: {in_files} refusal calls, {len(found)} VC003 findings")
                for statement in {d.statement_index for d in found}:
                    if statement is None:
                        problems.append(f"{sample.name}@{target}: a VC003 finding names no statement")
                        continue
                    info = prepared.statement(statement)
                    first = next(d for d in info.findings if d.code in ("VC001", "VC002", "VC003"))
                    try:
                        prepared.execute(statement)
                        problems.append(f"{sample.name}@{target} {info.label}: execute did not raise")
                    except vdbc.Error as error:
                        if info.kind is vdbc.ResultKind.SKIPPED:
                            skipped_statements += 1
                            if error.code != "VC005":
                                problems.append(f"{sample.name}@{target} {info.label}: a connection statement "
                                                f"raised {error.code}")
                        elif error.code != first.code:
                            problems.append(f"{sample.name}@{target} {info.label}: execute raised {error.code}, "
                                            f"expected {first.code}")
                        else:
                            refused += 1
    reason = (f"{programs} programs prepared of {len(samples()) * len(targets)} (samples x targets): {calls} refusal calls in the generated Python program "
              f"files, {findings} VC003 findings at prepare; {refused} statements refused in the pre-flight check, "
              f"{skipped_statements} connection statements (never executed, no vendor call)")
    if unplanned:
        reason += (f"; {len(unplanned)} programs have no generated module because the toolchain's generator failed "
                   f"(a VI000 finding at prepare, execution refused): {', '.join(unplanned)}")
    if problems:
        return "fail", reason + "; problems: " + "; ".join(problems[:5])
    return "pass", reason


def check_err2() -> tuple[str, str]:
    """Raise every VDBC error the core can raise at level Core and check its code, class, category and transient flag
    against SPEC 8.2 and 11; every error the run raised before is checked too."""
    expected_class = {
        "VP": "PrepareError", "VV": "PrepareError", "VC004": "PrepareError", "VC005": "CapabilityError",
        "VC001": "CapabilityError", "VC002": "CapabilityError", "VC003": "CapabilityError",
        "VC006": "CapabilityError", "VC007": "CapabilityError", "VB001": "BindingError", "VB003": "BindingError",
        "VB004": "BindingError", "VB002": "BindingDataError", "VB005": "BindingDataError",
        "VN": "VdbcConnectionError", "VS": "StateError", "VI": "DriverInternalError",
        "VE": "VendorError", "VE002": "VendorConflictError", "VT": "VdbcTimeoutError",
    }
    bases = {"PrepareError": "ProgrammingError", "BindingError": "ProgrammingError", "BindingDataError": "DataError",
             "CapabilityError": "NotSupportedError", "VdbcConnectionError": "OperationalError",
             "StateError": "InterfaceError", "DriverInternalError": "InternalError", "VendorError": "DatabaseError",
             "VendorConflictError": "IntegrityError", "VdbcTimeoutError": "OperationalError"}
    categories = {"VP": "parse", "VV": "validation", "VC": "capability", "VB": "binding", "VN": "connection",
                  "VS": "state", "VI": "internal", "VE": "vendor", "VT": "timeout"}
    provoked: dict[str, Any] = {}

    def attempt(name: str, action: Any) -> None:
        try:
            action()
            provoked[name] = None
        except vdbc.Error as error:
            provoked[name] = error

    def text(name: str) -> str:
        return (ROOT / "spec" / "conformance" / name / "program.vecDSL").read_text(encoding="utf-8")

    def tck(name: str) -> str:
        return (ROOT / "vdbc-tck" / "programs" / name).read_text(encoding="utf-8")

    duck = vdbc._core_connection("duckdb")
    attempt("VP000", lambda: duck.prepare("script broken\nx: drop\n"))  # vecdsl-lint: ignore (broken on purpose)
    attempt("VV000", lambda: duck.prepare(text("wf_recall_one")))
    attempt("VV001", lambda: duck.prepare(text("linking_unknown_field")))
    attempt("VV002", lambda: duck.prepare_ir(json.loads(tck("T-VER-1/ir-2.0.json"))))
    attempt("VC004", lambda: vdbc._core_connection("milvus").prepare(tck("T-PREP-1/program.vecDSL")))
    attempt("VC005", lambda: vdbc.connect("vecdsl:novendor:x"))
    attempt("VC005 execute", lambda: duck.prepare(text("duckdb_demo")).execute("createProducts"))
    attempt("VC002", lambda: vdbc._core_connection("qdrant").prepare(tck("T-PREP-4/program.vecDSL")).execute("grouped"))
    attempt("VC006", lambda: duck.prepare(tck("T-PREP-5/program.vecDSL"), concealed=vdbc.ConcealedPolicy.DENY)
            .execute("similar"))
    attempt("VC007 rollback", lambda: duck.rollback())
    attempt("VC007 continue", lambda: duck.prepare(text("duckdb_demo")).execute(on_error=vdbc.OnError.CONTINUE))
    attempt("VC007 native score", lambda: duck.prepare(text("duckdb_demo"), native_score=True))
    attempt("VB001", lambda: duck.prepare(tck("T-BIND-1/program.vecDSL")).bind("nope", 1))
    attempt("VB002", lambda: duck.prepare(tck("T-BIND-2/program.vecDSL")).bind("n", 1.5))
    attempt("VB003", lambda: duck.prepare(tck("T-BIND-3/program.vecDSL")).execute("similar"))
    attempt("VB005", lambda: duck.prepare(tck("T-BIND-4/program.vecDSL")).bind("queryVector", [0.1]))
    attempt("VN000", lambda: vdbc.connect("not-a-url"))
    attempt("VN002", lambda: vdbc.connect("vecdsl:qdrant:http://localhost:6333", options={"apiKey": "secret"}))
    attempt("VN002 url", lambda: vdbc.connect("vecdsl:qdrant:http://user:secret@localhost:6333"))
    closed = vdbc._core_connection("duckdb")
    closed.close()
    attempt("VS000", lambda: closed.prepare(text("duckdb_demo")))
    refusal = None
    for sample in samples():
        for target in ("qdrant", "redis", "pinecone"):
            prepared = vdbc._core_connection(target).prepare(with_targets(sample.joinpath(
                "program.vecDSL").read_text(encoding="utf-8"), target))
            for statement in prepared.statements():
                codes = [d.code for d in statement.findings if d.code in ("VC001", "VC002", "VC003")]
                if codes and codes[0] == "VC003" and statement.kind is not vdbc.ResultKind.SKIPPED:
                    refusal = (prepared, statement.index)
                    break
            if refusal:
                break
        if refusal:
            break
    if refusal:
        attempt("VC003", lambda: refusal[0].execute(refusal[1]))
    internal = child("from vecdsl import vdbc\nimport json\n"
                     "try:\n"
                     "    vdbc.prepare('script s\\n', 'duckdb', toolchain=vdbc.ToolchainOptions("
                     "command=['/nonexistent/vecdsl', 'serve']))\n"
                     "    print(json.dumps({'code': None}))\n"
                     "except vdbc.Error as e:\n"
                     "    print(json.dumps({'code': e.code, 'class': type(e).__name__, 'transient': e.transient,"
                     " 'category': e.category, 'message': str(e)}))\n")
    problems = []
    seen = []
    for name, error in provoked.items():
        if error is None:
            problems.append(f"{name}: nothing raised")
            continue
        seen.append((error.code, type(error).__name__, error.transient, error.category))
        if not name.startswith(error.code):
            problems.append(f"{name}: raised {error.code}")
    if internal.get("code") != "VI000":
        problems.append(f"missing toolchain: raised {internal.get('code')}")
    else:
        seen.append((internal["code"], internal["class"], internal["transient"], internal["category"]))
    for code, cls, transient, category in seen + RAISED:
        if code not in SPEC_CODES:
            problems.append(f"{code} is not a code of SPEC 8.2")
            continue
        if transient != SPEC_CODES[code]:
            problems.append(f"{code} has transient {transient}")
        want = expected_class.get(code) or expected_class.get(code[:2])
        if want and cls != want:
            problems.append(f"{code} raised as {cls}, expected {want}")
        if category != categories.get(code[:2]):
            problems.append(f"{code} has category {category}")
    for cls, base in bases.items():
        if not issubclass(getattr(vdbc, cls), getattr(vdbc, base)):
            problems.append(f"{cls} does not derive from {base}")
    if hasattr(vdbc, "ConnectionError") or hasattr(vdbc, "TimeoutError"):
        problems.append("the module exports ConnectionError or TimeoutError")
    codes = sorted({s[0] for s in seen + RAISED})
    reason = (f"{len(provoked) + 1} errors provoked and {len(RAISED)} raised by earlier cases; codes {', '.join(codes)}"
              f"; each in SPEC 8.2 with its transient flag, class and DB-API base")
    if refusal is None:
        problems.append("no statement with a VC003 finding was found to execute")
    return ("fail", reason + "; problems: " + "; ".join(problems[:6])) if problems else ("pass", reason)


def check_err3() -> tuple[str, str]:
    checked = 0
    problems = []
    texts = [("duckdb", (ROOT / "spec/conformance/wf_recall_one/program.vecDSL").read_text(encoding="utf-8")),
             ("duckdb", (ROOT / "spec/conformance/syntax_params_order/program.vecDSL").read_text(encoding="utf-8")),
             ("qdrant", (ROOT / "vdbc-tck/programs/T-PREP-4/program.vecDSL").read_text(encoding="utf-8")),
             ("oracledb", with_targets((ROOT / "spec/conformance/milvus_demo/program.vecDSL").read_text(
                 encoding="utf-8"), "oracledb"))]
    for target, text in texts:
        try:
            diagnostics = list(vdbc._core_connection(target).prepare(text).diagnostics())
        except vdbc.Error as error:
            diagnostics = list(error.diagnostics)
        for d in diagnostics:
            lsp = d.to_lsp_diagnostic()
            checked += 1
            start = lsp["range"]["start"]
            if d.range is None or start != {"line": d.range.line - 1, "character": d.range.column - 1}:
                problems.append(f"{d.code}: range {lsp['range']} for {d.range}")
            if lsp["code"] != d.detail or lsp["source"] != "vecdsl" or lsp["data"]["vdbc"] != d.code:
                problems.append(f"{d.code}: code {lsp['code']}, source {lsp['source']}, data {lsp['data']}")
            if d.coverage is not None and lsp["data"]["coverage"]["construct"] != d.coverage.construct:
                problems.append(f"{d.code}: coverage row missing from data")
            projected = d.to_ir_diagnostic()
            if projected["code"] != d.detail or projected["line"] != d.range.line:
                problems.append(f"{d.code}: projection 1 {projected}")
    reason = f"{checked} diagnostics projected to LSP (zero-based range, code = detail, source vecdsl, data.vdbc)"
    return ("fail", reason + "; " + "; ".join(problems[:4])) if problems else ("pass", reason)


def check_host() -> tuple[str, str]:
    caps = vdbc.capabilities("duckdb")
    host = caps.versions().host
    if host != platform.python_version():
        return "fail", f"versions().host is {host}, the interpreter is {platform.python_version()}"
    package_root = str(Path(vdbc.__file__).resolve().parent.parent)
    probe = f"import sys; sys.path.insert(0, {package_root!r}); import vecdsl"
    older: list[list[str]] = []
    for name in ("python3.10", "python3.9"):
        found = shutil.which(name)
        if found:
            older.append([found])
    if os.name == "nt" and shutil.which("py"):
        for version in ("-3.10", "-3.9"):
            check = subprocess.run(["py", version, "-c", "pass"], capture_output=True)
            if check.returncode == 0:
                older.append(["py", version])
    if older:
        command = older[0]
        completed = subprocess.run(command + ["-c", probe], capture_output=True, text=True)
        refused = completed.returncode != 0 and "3.11" in completed.stderr
        how = f"{' '.join(command)} refused to import the core"
    else:
        simulated = ("import sys; sys.version_info = (3, 10, 12, 'final', 0); "
                     f"sys.path.insert(0, {package_root!r}); import vecdsl")
        completed = subprocess.run([sys.executable, "-c", simulated], capture_output=True, text=True)
        refused = completed.returncode != 0 and "3.11" in completed.stderr
        how = ("no Python below 3.11 is installed here, so the import guard was run with sys.version_info set to "
               "3.10.12; it refused")
    last = completed.stderr.strip().splitlines()[-1] if completed.stderr.strip() else ""
    if not refused:
        return "fail", f"the core loaded below the minimum: {last}"
    return "pass", f"versions().host = {host}; {how}: {last}"


def check_api2(evidence: Path) -> tuple[str, str]:
    try:
        import mypy  # noqa: F401
    except ImportError:
        return "skip", "mypy is not installed in this environment (pip install -e vdbc-python/core[dev])"
    env = dict(os.environ)
    env["MYPYPATH"] = str(ROOT / "vdbc" / "api" / "python")
    with tempfile.TemporaryDirectory() as tmp:
        completed = subprocess.run([sys.executable, "-m", "mypy.stubtest", "vecdsl"], capture_output=True, text=True,
                                   env=env, cwd=tmp, timeout=900)
    output = (completed.stdout + completed.stderr).strip()
    (evidence / "stubtest-python.txt").write_text(output + f"\nexit {completed.returncode}\n", encoding="utf-8", newline="\n")
    last = output.splitlines()[-1] if output else ""
    if completed.returncode == 0:
        return "pass", f"python -m mypy.stubtest vecdsl against vdbc/api/python: {last}"
    return "fail", f"stubtest exit {completed.returncode}: {last}"


class Collector(vdbc.Listener if vdbc is not None else object):  # type: ignore[misc]
    def __init__(self, include_program_text: bool = False) -> None:
        self.include_program_text = include_program_text
        self.events: list[Any] = []

    def on_event(self, event: Any) -> None:
        self.events.append(event)


def check_ins1() -> tuple[str, str]:
    connection = vdbc._core_connection("duckdb")
    collector = Collector()
    connection.add_listener(collector)
    prepared = connection.prepare((ROOT / "spec/conformance/duckdb_demo/program.vecDSL").read_text(encoding="utf-8"))
    try:
        prepared.execute("createProducts")
    except vdbc.Error:
        pass
    connection.close()
    names = [e.name for e in collector.events]
    wanted = ["prepare.start", "prepare.end", "execute.start", "error", "connection.close"]
    ok = names == wanted
    return ("pass" if ok else "fail", f"events of prepare, execute and close: {names}")


def remove_folder(folder: str, attempts: int = 20) -> None:
    """Remove a folder a finished child process used, retrying while Windows still holds a handle in it (WinError 32:
    the toolchain process the child started may be leaving it); a folder that stays is left in the temp folder."""
    for _ in range(attempts):
        try:
            shutil.rmtree(folder)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.25)
    log(f"could not remove {folder}; it stays in the temporary folder")


def check_ins2() -> tuple[str, str]:
    # The child's working folder is a plain folder: the parent holds no open file or folder object in it while the
    # child runs, lists it after the child has exited, and removes it last (no TemporaryDirectory or
    # NamedTemporaryFile whose cleanup races the child's toolchain process on Windows).
    tmp = tempfile.mkdtemp(prefix="vdbc-tck-ins2-")
    try:
        script = ("import json, os\nfrom vecdsl import vdbc\nfrom vecdsl.vdbc import _LISTENERS\n"
                  "from vecdsl._toolchain import BRIDGE\n"
                  "p = vdbc._core_connection('duckdb').prepare(open(os.path.join(os.environ['VDBC_ROOT'], 'spec', "
                  "'conformance', 'duckdb_demo', 'program.vecDSL'), encoding='utf-8').read())\n"
                  "listeners = len(_LISTENERS)\nBRIDGE.shutdown()\n"
                  "print(json.dumps({'listeners': listeners}))\n")
        env = {k: v for k, v in os.environ.items() if k != "VECDSL_EVENTS"}
        env["VDBC_ROOT"] = str(ROOT)
        completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, cwd=tmp, env=env,
                                   timeout=600)
        files = sorted(os.listdir(tmp))
    finally:
        remove_folder(tmp)
    if completed.returncode != 0:
        return "fail", f"child process failed: {completed.stderr[-400:]}"
    listeners = json.loads(completed.stdout.strip().splitlines()[-1])["listeners"]
    ok = listeners == 0 and not files
    return ("pass" if ok else "fail",
            f"a prepare with no listener registered: {listeners} listeners, files written in the working folder: "
            f"{files or 'none'}")


def check_ins3() -> tuple[str, str]:
    from importlib import metadata
    requires = metadata.requires("vecdsl") or []
    declared = [r for r in requires if "opentelemetry" in r.lower() and "extra ==" not in r]
    result = child("import json, sys\nfrom vecdsl import vdbc, aio, spi\n"
                   "print(json.dumps({'modules': sorted(m for m in sys.modules if 'opentelemetry' in m)}))\n")
    loaded = result["modules"]
    ok = not declared and not loaded
    return ("pass" if ok else "fail",
            f"declared runtime dependencies {requires or 'none'}; OpenTelemetry modules loaded by the import: "
            f"{loaded or 'none'}")


def recorded(path: Path) -> list[dict[str, Any]]:
    """The lines of a recorder's file as objects ([] when it was not written)."""
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def check_ins4() -> tuple[str, str]:
    """T-INS-4 (SPEC 13, item 5): the recorder by VECDSL_EVENTS (a child process) and in code, without and with the
    program-text flag; the kit's sentinels in a bound value, a string literal, a URL's host and a credential variable."""
    if tck_programs is None:
        return "fail", "tcklib.execute is not importable"
    sentinels = dict(tck_programs.INS_SENTINELS)
    program = program_of("tck_ins")
    tmp = tempfile.mkdtemp(prefix="vdbc-tck-ins4-")
    # The check runs at level VDBC Core: the child hides an installed Oracle driver (in the drivers' venv
    # the oracledb driver is installed and refuses the sentinel URL before prepare runs).
    script = ("import json, os, sys\nfrom vecdsl import vdbc\n"
              "_found = vdbc._driver_for\n"
              "vdbc._driver_for = lambda vendor: None if vendor == 'oracledb' else _found(vendor)\n"
              "flag = sys.argv[1] == 'code-flag'\n"
              "if sys.argv[1] != 'env':\n"
              "    vdbc.add_listener(vdbc.JsonLinesRecorder(sys.argv[2], include_program_text=flag))\n"
              "c = vdbc.connect('vecdsl:oracledb:oracle://' + sys.argv[3] + '.invalid:1521/x')\n"
              "p = c.prepare(open(sys.argv[4], encoding='utf-8').read())\n"
              "p.bind('title', sys.argv[5])\n"
              "code = None\ntry:\n    p.execute()\nexcept vdbc.Error as e:\n    code = e.code\n"
              "c.close()\nprint(json.dumps({'code': code}))\n")
    try:
        source = Path(tmp, "tck_ins.vecDSL")
        source.write_text(program, encoding="utf-8", newline="\n")
        runs = {}
        for mode in ("env", "code", "code-flag"):
            path = Path(tmp, f"{mode}.jsonl")
            env = {sentinels["variable"]: sentinels["credential"]}
            if mode == "env":
                env["VECDSL_EVENTS"] = str(path)
            answer = child(script.replace("sys.argv[1]", repr(mode)).replace("sys.argv[2]", repr(str(path)))
                           .replace("sys.argv[3]", repr(sentinels["url"])).replace("sys.argv[4]", repr(str(source)))
                           .replace("sys.argv[5]", repr(sentinels["bound"])), env=env)
            runs[mode] = (answer.get("code"), recorded(path), path.read_text(encoding="utf-8") if path.is_file() else "")
    finally:
        remove_folder(tmp)
    problems = []
    for mode, (code, lines, text) in runs.items():
        if not lines:
            problems.append(f"{mode}: no line recorded")
            continue
        for line in lines:
            missing = [k for k in ("v", "session", "seq", "name", "timestamp_ns") if k not in line]
            if missing or line.get("v") != 1:
                problems.append(f"{mode}: line {line.get('seq')} lacks {missing} or v {line.get('v')!r}")
                break
        if [line["seq"] for line in lines] != list(range(1, len(lines) + 1)) or len({l["session"] for l in lines}) != 1:
            problems.append(f"{mode}: seq or session not one counting session")
        names = [line["name"] for line in lines]
        if "prepare.start" not in names or "prepare.end" not in names:
            problems.append(f"{mode}: no prepare.start and prepare.end in {names}")
        elif next(l for l in lines if l["name"] == "prepare.end").get("cache") not in ("hit", "miss", "aot"):
            problems.append(f"{mode}: prepare.end without cache")
        for kind in ("bound", "url", "credential"):
            if sentinels[kind] in text:
                problems.append(f"{mode}: the {kind} sentinel is in the file")
        literal_lines = [l for l in lines if sentinels["literal"] in json.dumps(l)]
        if mode == "code-flag":
            if not literal_lines or any(sentinels["literal"] in json.dumps({k: v for k, v in l.items()
                                                                            if k != "program_text"})
                                        for l in literal_lines):
                problems.append(f"{mode}: the literal is not in program_text only")
        elif literal_lines:
            problems.append(f"{mode}: the literal sentinel is in the file without the flag")
        if code not in ("VC005", "VC001"):
            problems.append(f"{mode}: execute raised {code}, expected VC005 at level Core")
    counts = {mode: len(lines) for mode, (_, lines, _) in runs.items()}
    return ("fail", "; ".join(problems[:5])) if problems else (
        "pass", f"recorder by VECDSL_EVENTS and in code (lines {counts}): v, session, seq on every line, prepare.end "
                "with cache, no bound, URL or credential sentinel, the literal only as program text with the flag")


def check_ins5(url: str) -> tuple[str, str]:
    """T-INS-5 (SPEC 13, item 5): one statement.end per statement run with label, construct, kind, outcome and
    duration; a failing statement with outcome failed, its VDBC code and the vendor's error type, never its message;
    a refused program (onError continue on a writing program, VC007) writes no statement.end."""
    target = vendor_of(url)
    tmp = tempfile.mkdtemp(prefix="vdbc-tck-ins5-")
    path = Path(tmp, "events.jsonl")
    problems: list[str] = []
    try:
        with Fresh(url) as fresh:
            connection = fresh.connect()
            connection.add_listener(vdbc.JsonLinesRecorder(path))
            prepared = connection.prepare(program_of(tck_programs.exec_program(target)))
            labels = [s.label for s in prepared.statements()]
            prepared.execute()
            ok_lines = [l for l in recorded(path) if l["name"] == "statement.end"]
            if [l.get("label") for l in ok_lines] != labels:
                problems.append(f"statement.end labels {[l.get('label') for l in ok_lines]}, ran {labels}")
            for line in ok_lines:
                if line.get("outcome") not in ("ok", "skipped") or line.get("duration_ms") is None \
                        or not line.get("construct") or not line.get("kind"):
                    problems.append(f"statement.end {line.get('label')}: {line}")
                    break
            before = len(recorded(path))
            failing = connection.prepare(order_program(target))  # The order program of the target
            message = ""
            try:
                failing.execute()
                problems.append("tck_order did not fail")
            except vdbc.ExecutionError as error:
                cause = error.__cause__
                vendor = next((d.vendor for d in getattr(cause, "diagnostics", []) if d.vendor is not None), None)
                message = vendor.message if vendor is not None else ""
            lines = recorded(path)[before:]
            failed = [l for l in lines if l["name"] == "statement.end" and l.get("label") == "countMissing"]
            if len(failed) != 1 or failed[0].get("outcome") != "failed" or len(failed[0].get("codes", [])) < 2 \
                    or not str(failed[0]["codes"][1]).startswith("VE") or not failed[0].get("vendor_error_type"):
                problems.append(f"the failing statement's line: {failed}")
            if message and len(message) > 8 and message in path.read_text(encoding="utf-8"):
                problems.append("the vendor's error message is in the file")
            before = len(recorded(path))
            refused = connection.prepare(program_of(tck_programs.exec_program(target)))
            try:
                refused.execute(on_error=vdbc.OnError.CONTINUE)
                problems.append("the writing program was not refused under onError continue")
            except vdbc.Error as error:
                if error.code != "VC007":
                    problems.append(f"refused with {error.code}, expected VC007")
            after = [l for l in recorded(path)[before:] if l["name"] == "statement.end"]
            if after:
                problems.append(f"a refused program wrote {len(after)} statement.end lines")
            connection.close()
    finally:
        remove_folder(tmp)
    return ("fail", "; ".join(problems[:4])[:400]) if problems else (
        "pass", f"{len(labels)} statement.end lines with label, construct, kind, outcome and duration; the failing "
                "statement failed with its VE code and the vendor's error type, not its message; the refused program "
                "wrote none")


def check_sec4() -> tuple[str, str]:
    sentinel_text = "SENTINEL-VALUE-7f3a"
    sentinel_vector = [0.123456789, 0.987654321, 0.5, 0.25]
    text = (ROOT / "vdbc-tck/programs/T-BIND-5/program.vecDSL").read_text(encoding="utf-8")
    plain, consenting = Collector(False), Collector(True)
    connection = vdbc._core_connection("duckdb")
    connection.add_listener(plain)
    connection.add_listener(consenting)
    prepared = connection.prepare(text)
    prepared.bind("queryText", sentinel_text)
    prepared.bind("queryVector", sentinel_vector)
    for statement in ("keywords", "similar", None):
        try:
            prepared.execute(statement)
        except vdbc.Error:
            pass
    connection.close()
    dump = json.dumps([e._as_json() for e in plain.events])
    leaked = [v for v in (sentinel_text, "0.123456789", "0.987654321") if v in dump]
    with_text = [e for e in consenting.events if e.program_text]
    without_text = [e for e in plain.events if e.program_text]
    ok = not leaked and not without_text and bool(with_text)
    return ("pass" if ok else "fail",
            f"{len(plain.events)} events: bound values found {leaked or 'none'}; program text in "
            f"{len(without_text)} events without consent and {len(with_text)} with consent")


def self_check(check: str, evidence: Path) -> tuple[str, str]:
    if check in ("T-TC-1", "T-TC-2", "T-TC-3"):
        return check_tc(check, evidence)
    if check == "T-PREP-6":
        return check_prep6()
    if check == "T-GEN-2":
        return check_gen2()
    if check == "T-ERR-2":
        return check_err2()
    if check == "T-ERR-3":
        return check_err3()
    if check == "T-HOST-1":
        return check_host()
    if check == "T-API-2":
        return check_api2(evidence)
    if check == "T-INS-1":
        return check_ins1()
    if check == "T-INS-2":
        return check_ins2()
    if check == "T-INS-3":
        return check_ins3()
    if check == "T-INS-4":
        return check_ins4()
    return check_sec4()


# ----------------------------------------------------------------------------------------------- Execute checks


sys.path.insert(0, str(ROOT / "vdbc-tck"))
try:
    from tcklib import execute as tck_programs  # the kit's programs for the Execute checks (inputs, not expectations)
except ImportError:  # pragma: no cover - the adapter runs from the repository root
    tck_programs = None  # type: ignore[assignment]
from tcklib import servers  # noqa: E402 - the reset of a server between cases
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/: also when loaded by path
import deadline_checks  # noqa: E402 - T-EXEC-8 and T-CONN-6 (D33)

RESULT_CHECKS = ("T-RS-1", "T-EXEC-1")
EXECUTE_SELF = ("T-LVL-1", "T-VER-2", "T-VER-3", "T-REG-2", "T-REG-3", "T-CONN-1", "T-CONN-2", "T-CONN-3", "T-CONN-4",
                "T-CONN-5", "T-BIND-6", "T-EXEC-2", "T-EXEC-3", "T-EXEC-4", "T-EXEC-5", "T-EXEC-6", "T-RS-3", "T-RS-4",
                "T-RS-5", "T-CAP-4", "T-ERR-1", "T-SEC-2", "T-SEC-3", "T-SPI-1", "T-SPI-2", "T-SPI-3")
EXECUTE_SELF += ("T-EXEC-8", "T-CONN-6")  # tools/deadline_checks.py
EXECUTE_SELF += ("T-INS-5", "T-EXEC-7")
EXECUTE_SELF += ("T-SEM-1",)  # The steps of tck_null_rule, judged by tcklib
REFUSALS = ("VC001", "VC002", "VC003", "VC006")


def vendor_of(url: str) -> str:
    return url.split(":", 2)[1] if url.startswith("vecdsl:") and url.count(":") >= 2 else ""


class Fresh:
    """A fresh instance of the kind the case's URL names: `:memory:` stays; a file or folder moves to a fresh
    temporary folder under the same base name; `{tmp}` is that folder. The folder is removed on exit, the working
    directory restored."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.folder = tempfile.mkdtemp(prefix="vdbc-tck-exec-")
        self._cwd = os.getcwd()

    def __enter__(self) -> Fresh:
        return self

    def __exit__(self, *exc: object) -> None:
        os.chdir(self._cwd)
        shutil.rmtree(self.folder, ignore_errors=True)

    def instance(self, name: str = "db") -> str:
        vendor = vendor_of(self.url)
        part = self.url.split(":", 2)[2]
        base = self.folder.replace("\\", "/")
        if part == ":memory:" or servers.is_server(self.url):
            return self.url  # a fresh in-memory instance per connection, or the run's server (reset after the case)
        mode = re.match(r"^([a-z]+:)(?!//)", part)  # lite:<file.db> (Milvus Lite), local:<folder> (Qdrant)
        prefix = mode.group(1) if mode and not re.match(r"^[A-Za-z]:[/\\]", part) else ""
        part = part[len(prefix):]
        if "{tmp}" in part:
            Path(base, name).mkdir(parents=True, exist_ok=True)  # Milvus Lite creates its file, not the folder
            return f"vecdsl:{vendor}:{prefix}" + part.replace("{tmp}", f"{base}/{name}")
        leaf = Path(part).name or "db"
        return f"vecdsl:{vendor}:{prefix}{base}/{name}-{leaf}"

    def connect(self, name: str = "db", **kwargs: Any) -> Any:
        if vendor_of(self.url) == "weaviate" and os.environ.get(servers.WEAVIATE_GRPC_PORT):
            kwargs["options"] = {"grpcPort": weaviate_grpc_port(), **(kwargs.get("options") or {})}
        if server_options(self.url):
            kwargs["options"] = {**server_options(self.url), **(kwargs.get("options") or {})}
        return vdbc.connect(self.instance(name), **kwargs)

    def chdir(self, files: dict[str, str]) -> None:
        """Files written into a fixture folder, its sub-folder `python` the working directory."""
        fixture = Path(self.folder) / "fixture"
        (fixture / "python").mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            (fixture / name).write_text(content, encoding="utf-8", newline="")
        os.chdir(fixture / "python")


def program_of(name: str) -> str:
    if tck_programs is None:
        raise RuntimeError("tcklib.execute is not importable")
    return str(tck_programs.PROGRAMS[name])


def order_program(target: str) -> str:
    """The program of T-EXEC-3 and T-ERR-1 for a target: `tck_order`, whose second statement fails at the vendor. MongoDB
    answers a read of a missing collection with no documents (its count is 0), so there the second statement is a
    collMod of the missing collection (`tck_order_alter`); Vespa's query endpoint is down without an application, so
    there it is a describe (`tck_order_describe`); without it the     adapter carries the same texts."""
    if tck_programs is not None and hasattr(tck_programs, "order_program"):
        return str(tck_programs.PROGRAMS[tck_programs.order_program(target)])
    if target in READ_OF_MISSING_IS_EMPTY:
        return TCK_ORDER_ALTER
    if target in READ_WITHOUT_APPLICATION_IS_UNREACHABLE:
        return TCK_ORDER_ALTER.replace('alter items { set description = "tck" }', "describe items")
    return program_of("tck_order")


READ_OF_MISSING_IS_EMPTY = ("mongodb",)
READ_WITHOUT_APPLICATION_IS_UNREACHABLE = ("vespa",)
"""Vespa's query endpoint does not listen while no application is deployed, so a count after the drop of the last
collection is a refused connection (VN000); the statement that fails at the vendor is a `describe` (config server 404)."""
TCK_ORDER_ALTER = """script tckOrder

dropItems: drop items if-exists

countMissing: alter items { set description = "tck" }

createItems: create collection items {
    primary id
    field id type int
    vector-field embedding type float_vector dim 2 metric cosine
} if-not-exists
"""


def sample_text(name: str, target: str) -> str:
    text = (ROOT / "spec" / "conformance" / name / "program.vecDSL").read_text(encoding="utf-8")
    return with_targets(text, None if target == "duckdb" else target)


def runnable_sample(target: str) -> str:
    """A demo sample with no refused statement on the target (the TCK's results cases use the same ones): the
    target's own demo for DuckDB, Qdrant and pgvector, vespa_demo for LanceDB (lancedb_demo is refused there)."""
    return "vespa_demo" if target == "lancedb" else f"{target}_demo"


class CountingDriver:
    """A proxy of the installed driver's implementation that records every plan handed to `execute`."""

    def __init__(self, driver: Any) -> None:
        self._driver = driver
        self._impl = driver._impl
        self.plans: list[Any] = []

    def __enter__(self) -> CountingDriver:
        outer = self

        class Proxy:
            def __getattr__(self, name: str) -> Any:
                return getattr(outer._impl, name)

            def execute(self, session: Any, plan: Any, bindings: Any, context: Any) -> Any:
                outer.plans.append(plan)
                return outer._impl.execute(session, plan, bindings, context)

        self._driver._impl = Proxy()
        return self

    def __exit__(self, *exc: object) -> None:
        self._driver._impl = self._impl


def installed_driver(target: str) -> Any:
    return vdbc.driver(target)


def check_lvl1(url: str) -> tuple[str, str]:
    target = vendor_of(url)
    level = installed_driver(target).conformance()
    record = os.environ.get("VECDSL_TCK_CI_RECORD")
    if level is vdbc.Conformance.CONFORMANT and not record:
        return "fail", f"the {target} driver reports {level.value} without a recorded CI run of the TCK"
    return "pass", (f"the {target} driver reports {level.value}; CONFORMANT needs a recorded CI run for the reported "
                    "versions, and none is recorded (checkable part only: no CI record exists for any driver yet)")


OLD_SDK = {"duckdb": "duckdb==1.5.6", "lancedb": "lancedb==0.40.0", "qdrant": "qdrant-client==1.19.0",
           "pgvector": "psycopg==3.2.10", "milvus": "pymilvus==3.0.1", "elasticsearch": "elasticsearch==9.5.0",
           "chroma": "chromadb-client==1.5.8", "weaviate": "weaviate-client==4.24.0",
           "opensearch": "opensearch-py==3.1.0", "redis": "redis==8.0.1", "mongodb": "pymongo==4.19.0",
           "oracledb": "oracledb==26.0.1", "pinecone": "pinecone==10.2.0"}
NO_SDK = ("vespa",)
"""Targets whose generated code uses the host's standard library only: no SDK range, so T-VER-2 does not apply and
T-VER-3 checks that the generated requirements.txt pins nothing."""


def check_ver2(url: str, evidence: Path) -> tuple[str, str]:
    """An SDK outside the driver's range raises VN003 at connect: the old SDK is installed into a folder of its own
    (pip --target) and put first on the path of a child process, so the child really imports it."""
    target = vendor_of(url)
    if target in NO_SDK:
        return "skip", (f"{target}: the generated code uses the Python standard library only, so there is no vendor SDK "
                        "whose version could fall outside a range; not applicable")
    requirement = OLD_SDK[target]
    folder = evidence / f"old-sdk-{target}"
    how = f"{requirement} installed with pip --target into {folder.name}/ and put first on the child's path"
    if not (folder / ".complete").is_file():
        shutil.rmtree(folder, ignore_errors=True)
        completed = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--no-deps", "--target",
                                    str(folder), requirement], capture_output=True, text=True, timeout=900)
        if completed.returncode != 0:
            return "skip", (f"{requirement} could not be installed for the check (pip: "
                            f"{completed.stderr.strip().splitlines()[-1:]}); needs network access to PyPI")
        (folder / ".complete").write_text("ok", encoding="utf-8", newline="\n")
    script = ("import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom importlib import metadata\nfrom vecdsl import vdbc\n"
              "installed = metadata.version(sys.argv[2])\n"
              "try:\n    vdbc.connect(sys.argv[3]).close()\n    print(json.dumps({'installed': installed, 'code': None}))\n"
              "except vdbc.Error as e:\n    print(json.dumps({'installed': installed, 'code': e.code, "
              "'class': type(e).__name__, 'message': str(e)}))\n")
    with Fresh(url) as fresh:
        completed = subprocess.run([sys.executable, "-c", script, str(folder), OLD_SDK[target].split("==")[0],
                                    fresh.instance()], capture_output=True, text=True, timeout=600, cwd=fresh.folder)
    lines = [line for line in completed.stdout.splitlines() if line.startswith("{")]
    if not lines:
        return "fail", f"child failed: {completed.stderr[-600:]}"
    result = json.loads(lines[-1])
    ok = result.get("code") == "VN003" and result.get("class") == "VdbcConnectionError"
    return ("pass" if ok else "fail",
            f"{how}: the child saw {OLD_SDK[target].split('==')[0]} {result.get('installed')}; connect raised "
            f"{result.get('code')} "
            f"({result.get('class')}): {str(result.get('message'))[:160]}")


def check_ver3(url: str) -> tuple[str, str]:
    target = vendor_of(url)
    supported = installed_driver(target).sdk().supported
    connection = vdbc._core_connection(target)
    prepared = connection.prepare(sample_text(runnable_sample(target), target))
    module = prepared._prepared.module
    requirements = next(Path(module.folder, e["path"]) for e in module.manifest["files"]
                        if str(e["path"]).endswith("requirements.txt"))
    package = installed_driver(target).sdk().package
    if target in NO_SDK:
        lines = [line.strip() for line in requirements.read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.strip().startswith("#")]
        connection.close()
        return ("pass" if not lines else "fail",
                f"{target}: the driver names {package} ({installed_driver(target).sdk().supported}); the generated "
                f"requirements.txt pins {lines or 'nothing'} (toolchain {prepared._prepared.toolchain})")
    pinned = [line.strip() for line in requirements.read_text(encoding="utf-8").splitlines()
              if re.match(rf"^{re.escape(package)}(\[[^\]]*\])?\s*[<>=!~]", line.strip())]
    connection.close()
    ok = pinned == [supported]
    return ("pass" if ok else "fail",
            f"driver range {supported!r}; the generated requirements.txt pins {pinned} (toolchain "
            f"{prepared._prepared.toolchain})")


def expect_error(code: str, action: Any) -> tuple[bool, str]:
    try:
        action()
    except vdbc.Error as error:
        RAISED.append((error.code, type(error).__name__, error.transient, error.category))
        return error.code == code, f"{error.code}"
    return False, "nothing raised"


def check_reg2(url: str) -> tuple[str, str]:
    target = vendor_of(url)
    cases = {
        "userinfo": lambda: vdbc.connect(f"vecdsl:{target}:s3://user:secret@bucket/data"),
        "password option": lambda: vdbc.connect(url.replace("{tmp}", tempfile.gettempdir()),
                                                options={"password": "secret"}),
        "apiKey option": lambda: vdbc.connect(url.replace("{tmp}", tempfile.gettempdir()), options={"apiKey": "s"}),
    }
    outcomes = {name: expect_error("VN002", action) for name, action in cases.items()}
    ok = all(o[0] for o in outcomes.values())
    naming: dict[str, dict[str, Any]] = {"duckdb": {"extensionDirectoryEnv": "VDBC_TCK_NONE"}, "lancedb": {"readConsistencySeconds": 0},
              "qdrant": {"apiKeyEnv": "VECDSL_QDRANT_API_KEY"}, "pgvector": {"passwordEnv": "VECDSL_PGVECTOR_PASSWORD"},
              "milvus": {"tokenEnv": servers.MILVUS_TOKEN},
              "elasticsearch": {"passwordEnv": servers.ES_PASSWORD, "apiKeyEnv": servers.ES_API_KEY},
              "chroma": {"tokenEnv": servers.CHROMA_TOKEN},
              "weaviate": {"apiKeyEnv": servers.WEAVIATE_KEY, "grpcPort": weaviate_grpc_port()},
              "opensearch": {"passwordEnv": servers.OS_PASSWORD}, "redis": {"passwordEnv": servers.REDIS_PASSWORD},
              "mongodb": {"passwordEnv": servers.MONGODB_PASSWORD}, "vespa": {"tokenEnv": servers.VESPA_TOKEN},
              "oracledb": {"passwordEnv": servers.ORACLEDB_PASSWORD}, "pinecone": {"apiKeyEnv": servers.PINECONE_API_KEY}}
    accepted = "an option that names an environment variable is accepted"
    with Fresh(url) as fresh:
        instance = fresh.instance()
        options = naming[target]
        if target == "qdrant" and not servers.is_server(url):
            instance = "vecdsl:qdrant:http://127.0.0.1:9"  # a key applies to a server URL; the client connects lazily
        if target == "milvus" and not servers.is_server(url):
            # Milvus Lite has no authentication (tokenEnv is refused there with VN000) and pymilvus connects at once,
            # so a closed server port cannot stand in: the option that names a variable is checked on a server run
            options = {"database": "default"}
            accepted = "Milvus Lite: a non-secret option (database) is accepted; tokenEnv applies to a server URL"
        named = vdbc.connect(instance, options={**server_options(instance), **options})
        named.close()
    return ("pass" if ok else "fail",
            "; ".join(f"{name}: {o[1]}" for name, o in outcomes.items()) + f"; {accepted}")


def check_reg3(url: str) -> tuple[str, str]:
    from importlib import metadata
    target = vendor_of(url)
    points = {e.name: e.value for e in metadata.entry_points(group="vecdsl.drivers")}
    found = {d.vendor(): d for d in vdbc.drivers()}
    with Fresh(url) as fresh:
        connection = fresh.connect()
        level = repr(connection)
        connection.close()
    ok = target in points and target in found and vdbc.driver(target) is found[target] and "VDBC Execute" in level
    return ("pass" if ok else "fail",
            f"entry points vecdsl.drivers {points}; drivers() {sorted(found)}; driver({target!r}) is the same "
            f"object; connect gives {level}")


def vendor_client(target: str, url: str, fresh: Fresh) -> tuple[Any, Any]:
    """An application's own client of the target (for wrap), and a probe that uses it."""
    if target == "duckdb":
        import duckdb
        return duckdb.connect(":memory:"), lambda c: c.execute("SELECT 42").fetchone()[0] == 42
    if target == "lancedb":
        import lancedb
        return lancedb.connect(fresh.folder + "/wrapped"), lambda c: isinstance(c.list_tables().tables, list)
    part = url.split(":", 2)[2]
    client: Any
    if target == "qdrant":
        from qdrant_client import QdrantClient
        if part == ":memory:":
            client = QdrantClient(location=":memory:")
        elif part.startswith("local:"):
            client = QdrantClient(path=fresh.folder + "/wrapped")
        else:
            client = QdrantClient(url=part, api_key=os.environ.get(servers.QDRANT_KEY) or None)
        return client, lambda c: isinstance(c.get_collections().collections, list)
    if target == "pgvector":
        import psycopg
        client = psycopg.connect(part, password=os.environ.get(servers.PG_PASSWORD))
        return client, lambda c: c.execute("SELECT 42").fetchone()[0] == 42
    if target == "milvus":
        from pymilvus import MilvusClient  # type: ignore[import-untyped]
        if part.startswith("lite:"):
            client = MilvusClient(uri=fresh.folder.replace("\\", "/") + "/wrapped.db")
        else:
            client = MilvusClient(uri=part, token=os.environ.get(servers.MILVUS_TOKEN) or "")
        return client, lambda c: isinstance(c.list_collections(), list)
    if target == "elasticsearch":
        return servers._es(part), lambda c: bool(c.info()["version"]["number"])
    if target == "chroma":
        # chromadb-client marks a closed client and keeps answering on it, so "closed" is the client's own mark
        def chroma_probe(c: Any) -> bool:
            if getattr(c, "_closed", False):
                raise RuntimeError("the chromadb client is closed")
            return bool(c.heartbeat())
        return servers._chroma(part, "default_database"), chroma_probe
    if target == "weaviate":
        return servers._weaviate(part), lambda c: isinstance(c.collections.list_all(simple=True), dict)
    if target == "opensearch":
        def opensearch_probe(c: Any) -> bool:
            # opensearch-py's close() drops the pools and the next request builds them again, so "closed" is the
            # client's own mark: every connection without a pool
            connections = list(c.transport.connection_pool.connections)
            if connections and all(getattr(conn, "pool", 0) is None for conn in connections):
                raise RuntimeError("the OpenSearch client is closed")
            return bool(c.info()["version"]["number"])
        return servers._os(part), opensearch_probe
    if target == "redis":
        import redis
        from urllib.parse import urlsplit

        endpoint = urlsplit(part)

        def redis_probe(c: Any) -> bool:
            # redis-py's close() is not terminal (the next command takes a new connection from the pool), so a
            # single-connection client's "closed" is its own mark: the connection it gave up
            if getattr(c, "_single_connection_client", False) and c.connection is None:
                raise RuntimeError("the redis client is closed")
            return bool(c.ping())
        # an application's client as redis-py makes it by default (RESP3), the driver's own connection reads RESP2
        return redis.Redis(host=endpoint.hostname or "127.0.0.1", port=endpoint.port or 6379,
                           username=os.environ.get(servers.REDIS_USER_ENV) or None,
                           password=os.environ.get(servers.REDIS_PASSWORD), ssl=endpoint.scheme == "rediss"), redis_probe
    if target == "mongodb":
        # PyMongo's close() is terminal: a closed MongoClient raises InvalidOperation on its next command
        return servers._mongo(part), lambda c: float(c.admin.command("ping").get("ok", 0)) == 1.0
    if target == "vespa":
        def vespa_probe(c: Any) -> bool:
            # the runtime's Client holds no connection (urllib per request), so "closed" is the mark the driver's close()
            # sets on an owned client
            if getattr(c, "closed", False):
                raise RuntimeError("the Vespa client is closed")
            status, _ = c.request("GET", c.config_url, "/state/v1/health")
            return bool(status == 200)
        return servers._vespa(part), vespa_probe
    if target == "oracledb":
        # python-oracledb's close() is terminal: a closed connection raises DPY-1001 on its next call
        def oracle_probe(c: Any) -> bool:
            c.ping()
            return True
        return servers._oracle(part), oracle_probe
    if target == "pinecone":
        from pinecone import Pinecone
        # the SDK's close() is terminal: a closed client raises on its next request
        return (Pinecone(api_key=os.environ.get(servers.PINECONE_API_KEY) or "", host=part),
                lambda c: isinstance(list(c.indexes.list()), list))
    raise ValueError(f"no application client for {target}")


def server_options(url: str) -> dict[str, Any]:
    """Connection options the kit adds for a server URL: Vespa's config server from VECDSL_VESPA_CONFIG_URL when it is set
    (the driver's default is the URL's host with port 19071, the compose file's)."""
    if vendor_of(url) == "vespa" and os.environ.get(servers.VESPA_CONFIG_URL):
        return {"configUrl": os.environ[servers.VESPA_CONFIG_URL]}
    return {}


def weaviate_grpc_port() -> int:
    """The gRPC port of the Weaviate server of the run (VECDSL_WEAVIATE_GRPC_PORT, default 50051)."""
    return int(os.environ.get(servers.WEAVIATE_GRPC_PORT) or 50051)


def check_conn1(url: str) -> tuple[str, str]:
    target = vendor_of(url)
    with Fresh(url) as fresh:
        client, probe = vendor_client(target, url, fresh)
        wrapped = vdbc.wrap(client, target)
        same = wrapped.unwrap() is client
        wrapped.prepare(program_of("tck_exec")).execute("total" if False else "dropItems")
        wrapped.close()
        usable = probe(client)
        owned = fresh.connect()
        owned_client = owned.unwrap()
        owned.close()
        try:
            probe(owned_client)
            closed = False
        except Exception:  # noqa: BLE001 - the closed client raises the vendor's error
            closed = True
    ok = same and usable and closed
    return ("pass" if ok else "fail",
            f"wrap: unwrap() is the application's client {same}, usable after close() {usable}; owned: the client "
            f"is closed by close() {closed}")


def duckdb_extension_path(name: str) -> str | None:
    """The extension file of the duckdb-core-ext wheel for the installed DuckDB, if any."""
    import duckdb
    try:
        import duckdb_core_ext_vss
    except ImportError:
        return None
    base = Path(duckdb_core_ext_vss.get_extensions_dir()) / f"v{duckdb.__version__}"
    found = sorted(base.glob(f"*/{name}.duckdb_extension"))
    return str(found[0]) if found else None


def check_conn2(url: str) -> tuple[str, str]:
    target = vendor_of(url)
    declared = list(installed_driver(target).features().session_settings)
    if target == "duckdb":
        import duckdb
        client = duckdb.connect(":memory:")

        def state() -> tuple[dict[str, str], set[str]]:
            settings = {r[0]: str(r[1]) for r in client.execute("SELECT name, value FROM duckdb_settings()").fetchall()}
            loaded = {r[0] for r in client.execute("SELECT extension_name FROM duckdb_extensions() WHERE loaded")
                      .fetchall()}
            return settings, loaded

        before = state()
        wrapped = vdbc.wrap(client, target)
        after = state()
        loaded = sorted(after[1] - before[1])
        # A reference connection with the same extensions loaded by hand: a setting an extension adds is compared
        # with its default there, so only what the driver set differs.
        reference = duckdb.connect(":memory:")
        for name in loaded:
            path = duckdb_extension_path(name)
            reference.execute("LOAD '" + path.replace("'", "''") + "'" if path else f"LOAD {name}")
        defaults = {r[0]: str(r[1]) for r in reference.execute("SELECT name, value FROM duckdb_settings()").fetchall()}
        reference.close()
        differing = sorted(k for k in after[0] if defaults.get(k, before[0].get(k)) != after[0][k])
        set_by_driver = [s for s in declared if not s.startswith("extension ")]
        values = {k: after[0].get(k) for k in set_by_driver}
        observed_extensions = sorted(f"extension {name} loaded" for name in loaded)
        declared_extensions = sorted(s for s in declared if s.startswith("extension "))
        reported = sorted(wrapped._session.settings)
        wrapped.close()
        client.close()
        ok = (set(differing) <= set(set_by_driver) and all(str(v).lower() == "true" for v in values.values())
              and observed_extensions == declared_extensions and reported == sorted(declared))
        return ("pass" if ok else "fail",
                f"features().sessionSettings {declared}; on a fresh wrapped client the driver loaded {loaded}, and "
                f"the settings that differ from a connection with the same extensions are {differing}; the declared "
                f"settings hold {values}; the session reports {reported}")
    if target == "pgvector":
        with Fresh(url) as fresh:
            client, _probe = vendor_client(target, url, fresh)
            settings = "SELECT name, setting FROM pg_settings"
            server_before = dict(client.execute(settings).fetchall())
            client.rollback()
            autocommit_before = client.autocommit
            wrapped = vdbc.wrap(client, target)
            server_after = dict(client.execute(settings).fetchall())
            reported = sorted(wrapped._session.settings)
            autocommit_after = client.autocommit
            wrapped.close()
            client.close()
        differing = sorted(k for k in server_after if k in server_before and server_before[k] != server_after[k])
        # Settings that did not exist before are the ones an extension adds when wrap creates it (pgvector's hnsw.* and
        # ivfflat.*); they count only when wrap did not report the extension.
        added = sorted(k for k in server_after if k not in server_before)
        unexplained = added if "extension vector" not in reported else []
        ok = (not differing and not unexplained and set(reported) <= set(declared) and autocommit_after is True
              and ("autocommit" in reported) == (autocommit_before is False))
        return ("pass" if ok else "fail",
                f"features().sessionSettings {declared}; on a fresh psycopg connection (autocommit "
                f"{autocommit_before}) wrap reported {reported}; autocommit is now {autocommit_after}; server settings "
                f"that differ after wrap: {differing or 'none'}"
                + (f"; settings the created extension added: {added}" if added else ""))
    with Fresh(url) as fresh:
        client, _probe = vendor_client(target, url, fresh)
        wrapped = vdbc.wrap(client, target)
        reported = list(wrapped._session.settings)
        wrapped.close()
    ok = declared == [] and reported == []
    kind = {"lancedb": "LanceDB connections", "milvus": "Milvus clients", "elasticsearch": "Elasticsearch clients",
            "chroma": "chromadb clients", "weaviate": "Weaviate clients", "opensearch": "OpenSearch clients",
            "redis": "Redis connections", "mongodb": "MongoDB clients",
            "vespa": "Vespa runtime clients", "oracledb": "Oracle connections (call_timeout is kept)",
            "pinecone": "Pinecone clients"}.get(target, "Qdrant clients")
    return ("pass" if ok else "fail", f"features().sessionSettings {declared}; the wrapped session changed "
                                      f"{reported} ({kind} have no session settings)")


def check_conn3(url: str) -> tuple[str, str]:
    target = vendor_of(url)
    with Fresh(url) as fresh:
        client, _probe = vendor_client(target, url, fresh)
        wrapped = vdbc.wrap(client, target)
        valid_before = wrapped.is_valid()
        client.close()
        note = ""
        if target == "redis":
            # redis-py's close() is not terminal and the driver reads RESP2 on a connection of its own: the
            # application's client still answers after close(), and so does the wrapped connection. The closed client is
            # the driver's connection ended by the server (CLIENT KILL ID), checked right after.
            still = bool(client.ping()) and wrapped.is_valid()
            identifier = wrapped._session.runtime_client.call("CLIENT", "ID")
            killer, _ = vendor_client(target, url, fresh)
            killer.execute_command("CLIENT", "KILL", "ID", str(identifier))
            killer.close()
            note = (f"; Redis: after the application's close() its client and the wrapped connection still answer "
                    f"{still} (redis-py reconnects), and the driver's own connection was ended with CLIENT KILL")
        if target == "vespa":
            # the runtime's Client.close() is a no-op (urllib holds no connection), so an application cannot close it:
            # a wrapped Vespa client stays valid while the node answers; the owned half is checked as on every target
            note = ("; Vespa: the runtime's Client has no closed state (its close() is a no-op), so the wrapped client "
                    "stays valid after the application's close() while the node answers")
        valid_after = wrapped.is_valid()
        wrapped.close()
        owned = fresh.connect()
        owned_valid = owned.is_valid()
        owned.close()
        owned_closed = owned.is_valid()
    ok = valid_before and (valid_after if target == "vespa" else not valid_after) and owned_valid and not owned_closed
    return ("pass" if ok else "fail",
            f"wrapped: isValid {valid_before} before and {valid_after} after the application closed the client; "
            f"owned: {owned_valid} open, {owned_closed} closed{note} ("
            + ("server target: the kit does not stop the server" if servers.is_server(url) else
               "embedded target: no server to stop") + ")")


def check_conn4(url: str) -> tuple[str, str]:
    with Fresh(url) as fresh:
        connection = fresh.connect()
        prepared = connection.prepare(program_of("tck_exec"))
        connection.close()
        operations = {
            "target": connection.target, "capabilities": connection.capabilities,
            "prepare": lambda: connection.prepare(program_of("tck_exec")),
            "prepare_ir": lambda: connection.prepare_ir(prepared.ir()),
            "execute": lambda: connection.execute(program_of("tck_exec")), "commit": connection.commit,
            "rollback": connection.rollback, "unwrap": connection.unwrap,
            "statement.execute": lambda: prepared.execute("total"),
            "statement.bind": lambda: prepared.bind("title", "x"),
        }
        outcomes = {name: expect_error("VS000", action) for name, action in operations.items()}
        connection.close()
    bad = {name: o[1] for name, o in outcomes.items() if not o[0]}
    return ("fail", f"not VS000: {bad}") if bad else (
        "pass", f"{len(outcomes)} operations on a closed connection raised VS000; close() again does nothing; "
                "isValid() is false")


def check_conn5(url: str) -> tuple[str, str]:
    target = vendor_of(url)
    with Fresh(url) as fresh:
        connection = fresh.connect()
        connection.commit()
        ok_rollback, raised = expect_error("VC007", connection.rollback)
        transactions = connection.capabilities().features().transactions
        connection.close()
    ok = ok_rollback and transactions == "none"
    return ("pass" if ok else "fail",
            f"{target}: features().transactions {transactions!r}; commit() did nothing; rollback() raised {raised}")


def run_steps(connection: Any, text: str, binds: dict[str, Any] | None = None, statement: Any = None,
              **options: Any) -> Any:
    prepared = connection.prepare(text, **options)
    for name, value in (binds or {}).items():
        prepared.bind(name, value)
    return prepared, prepared.execute(statement)


def check_bind6(url: str) -> tuple[str, str]:
    process_value = os.environ.get("VDBC_TCK_NOTE")
    os.environ["VDBC_TCK_NOTE"] = "from-process"
    try:
        with Fresh(url) as fresh:
            # The resolver answers every name the connection asks for (a server driver also reads its credential
            # through it): VDBC_TCK_NOTE its own way, any other name from the process.
            connection = fresh.connect(env=lambda name: "from-resolver" if name == "VDBC_TCK_NOTE" else
                                       os.environ.get(name))
            prepared, executed = run_steps(connection, program_of("tck_env"))
            note = executed["readBack"].rows().fetch_all()[0].fields.get("note")
            connection.close()
            missing = fresh.connect("other", env=lambda name: None if name == "VDBC_TCK_NOTE" else os.environ.get(name))
            ok_missing, raised = expect_error("VB004", lambda: missing.prepare(program_of("tck_env")).execute())
            missing.close()
    finally:
        if process_value is None:
            os.environ.pop("VDBC_TCK_NOTE", None)
        else:
            os.environ["VDBC_TCK_NOTE"] = process_value
    ok = note == "from-resolver" and ok_missing
    return ("pass" if ok else "fail",
            f"env(\"VDBC_TCK_NOTE\") stored {note!r} (the process has 'from-process', the resolver 'from-resolver'); "
            f"a resolver without the variable: {raised}")


def check_exec2(url: str) -> tuple[str, str]:
    """A program with a refused statement (a concealed construct under policy deny) makes no vendor call."""
    target = vendor_of(url)
    with Fresh(url) as fresh:
        connection = fresh.connect()
        collector = Collector()
        connection.add_listener(collector)
        prepared = connection.prepare(sample_text(runnable_sample(target), target),
                                      concealed=vdbc.ConcealedPolicy.DENY)
        refused = [s.label for s in prepared.statements() if any(d.code == "VC006" for d in s.findings)]
        with CountingDriver(installed_driver(target)) as counting:
            ok_refused, raised = expect_error("VC006", prepared.execute)
        connection.close()
    names = [e.name for e in collector.events]
    ok = bool(refused) and ok_refused and not counting.plans and "statement.end" not in names
    return ("pass" if ok else "fail",
            f"{runnable_sample(target)} under concealed=deny: statements {refused} refused (VC006); execute raised "
            f"{raised}; plans the driver received {len(counting.plans)}; statement.end events "
            f"{names.count('statement.end')}")


def check_exec3(url: str) -> tuple[str, str]:
    with Fresh(url) as fresh:
        connection = fresh.connect()
        prepared = connection.prepare(order_program(vendor_of(url)))
        try:
            prepared.execute()
            return "fail", "the program did not fail"
        except vdbc.ExecutionError as error:
            if isinstance(error.__cause__, vdbc.Error):
                cause_error = error.__cause__
                RAISED.append((cause_error.code, type(cause_error).__name__, cause_error.transient,
                               cause_error.category))
            completed = [r.label for r in error.completed]
            cause = error.__cause__
            ok = (error.failed_index == 1 and error.failed_label == "countMissing" and completed == ["dropItems"]
                  and isinstance(cause, vdbc.Error) and cause.code == error.code)
            reason = (f"statement 1 (countMissing) failed: ExecutionError {error.code}, failed index "
                      f"{error.failed_index}, completed {completed}, cause {type(cause).__name__} {cause}")
        finally:
            connection.close()
    return ("pass" if ok else "fail", reason[:400])


def slow_rows(count: int = 100000) -> str:
    import random
    generator = random.Random(7)
    return "".join(json.dumps({"id": i, "title": f"t{i}", "embedding": [generator.random() for _ in range(4)]}) + "\n"
                   for i in range(1, count + 1))


def check_exec4(url: str) -> tuple[str, str]:
    target = vendor_of(url)
    with Fresh(url) as fresh:
        fresh.chdir({"big.jsonl": slow_rows()})
        connection = fresh.connect()
        prepared = connection.prepare(program_of("tck_slow"))
        prepared.execute("dropItems")
        prepared.execute("createItems")
        prepared.set_timeout(100)
        started = time.monotonic()
        try:
            prepared.execute("bulkLoad")
            return "fail", "the import finished within 100 ms; the check needs a slower statement"
        except vdbc.Error as error:
            RAISED.append((error.code, type(error).__name__, error.transient, error.category))
            elapsed = (time.monotonic() - started) * 1000
            code, transient, cls = error.code, error.transient, type(error).__name__
        prepared.set_timeout(None)
        after = prepared.execute("total").value()
        mode = connection.capabilities().features().timeout
        connection.close()
    ok = code == "VT000" and transient is True and cls == "VdbcTimeoutError"
    return ("pass" if ok else "fail",
            f"{target} (timeout enforced by the {mode}): a bulk import of 100000 rows with a 100 ms timeout raised "
            f"{code} ({cls}, transient {transient}) after {elapsed:.0f} ms; the connection then counted {after} rows")


def check_exec6(url: str, case: str) -> tuple[str, str]:
    """T-EXEC-6, two cases. `running`: `cancel()` from another thread while a bulk import runs; the statement raises
    VT002 (VdbcTimeoutError, transient) with the vendor's interrupt error as its cause, and the connection stays usable.
    `not-started`: `cancel()` from a listener when the statement before the import has ended, inside one execution of
    the whole program; the import, which had not started, raises VT002 without a vendor call. On a driver whose
    `features().cancel` is false, `cancel()` raises VC007 in both situations and the statements run to their end."""
    target = vendor_of(url)
    features = installed_driver(target).features()
    running = case.startswith("running")
    with Fresh(url) as fresh:
        fresh.chdir({"big.jsonl": slow_rows()})
        connection = fresh.connect()
        prepared = connection.prepare(program_of("tck_slow"))
        labels = [s.label for s in prepared.statements()]
        refusals: list[str] = []

        def cancel() -> None:
            try:
                prepared.cancel()
                refusals.append("none")
            except vdbc.Error as refused:
                RAISED.append((refused.code, type(refused).__name__, refused.transient, refused.category))
                refusals.append(refused.code)

        try:
            if running:
                prepared.execute("dropItems")
                prepared.execute("createItems")
                timer = threading.Timer(0.2, cancel)
                timer.start()
                started = time.monotonic()
                try:
                    prepared.execute("bulkLoad")
                    failure: Any = None
                except vdbc.Error as error:
                    RAISED.append((error.code, type(error).__name__, error.transient, error.category))
                    failure = error
                elapsed = (time.monotonic() - started) * 1000
                timer.join()
                after = prepared.execute("total").value()
                if not features.cancel:
                    ok = refusals == ["VC007"] and failure is None and after == 100000
                    return ("pass" if ok else "fail",
                            f"{target}: features().cancel false; cancel() during a running import raised "
                            f"{refusals[:1]} and the import ran to its end ({after} rows, "
                            f"{'no error' if failure is None else failure.code})")
                if failure is None:
                    return "fail", f"the import finished in {elapsed:.0f} ms before cancel() stopped it"
                cause = failure.__cause__
                detail = failure.diagnostics[0].detail if failure.diagnostics else None
                vendor_cause = cause is not None and not isinstance(cause, vdbc.Error)
                ok = (failure.code == "VT002" and failure.transient is True and type(failure).__name__ ==
                      "VdbcTimeoutError" and vendor_cause and detail == "vecdsl.cancelled")
                return ("pass" if ok else "fail",
                        f"{target}: cancel() 200 ms into a bulk import of 100000 rows: {failure.code} "
                        f"({type(failure).__name__}, transient {failure.transient}, detail {detail}) after "
                        f"{elapsed:.0f} ms; cause {type(cause).__module__}.{type(cause).__qualname__}: "
                        f"{str(cause)[:60]!r}; the connection then counted {after} rows")
            collector = Collector()

            class CancelAfter(Collector):
                def on_event(self, event: Any) -> None:
                    super().on_event(event)
                    if event.name == "statement.end" and getattr(event, "statement_index", None) == 1:
                        cancel()  # createItems has ended; bulkLoad has not started

            connection.add_listener(collector)
            connection.add_listener(CancelAfter())
            with CountingDriver(installed_driver(target)) as counting:
                try:
                    prepared.execute()
                    stopped: Any = None
                except vdbc.ExecutionError as error:
                    if isinstance(error.__cause__, vdbc.Error):  # the statement's own error (T-ERR-2 counts classes)
                        cause_error = error.__cause__
                        RAISED.append((cause_error.code, type(cause_error).__name__, cause_error.transient,
                                       cause_error.category))
                    stopped = error
            received = [p.label for p in counting.plans]
            after = prepared.execute("total").value()
            if not features.cancel:
                ok = refusals == ["VC007"] and stopped is None and received == labels
                return ("pass" if ok else "fail",
                        f"{target}: features().cancel false; cancel() between two statements raised {refusals[:1]} "
                        f"and the execution ran {received} ({after} rows)")
            if stopped is None:
                return "fail", f"the execution was not stopped; the driver received {received}"
            inner = stopped.__cause__
            ok = (stopped.code == "VT002" and stopped.transient is True and stopped.failed_label == "bulkLoad"
                  and [r.label for r in stopped.completed] == ["dropItems", "createItems"]
                  and isinstance(inner, vdbc.Error) and inner.code == "VT002" and inner.__cause__ is None
                  and received == ["dropItems", "createItems"] and after == 0)
            return ("pass" if ok else "fail",
                    f"{target}: cancel() after createItems ended, in one execution of {labels}: ExecutionError "
                    f"{stopped.code} (transient {stopped.transient}) at {stopped.failed_label}, completed "
                    f"{[r.label for r in stopped.completed]}; the statement's error {inner.code if isinstance(inner, vdbc.Error) else inner} "
                    f"({str(inner)[:70]!r}) has no vendor cause; plans the driver received {received}; then "
                    f"{after} rows")
        finally:
            connection.close()


def check_exec5(url: str) -> tuple[str, str]:
    with Fresh(url) as fresh:
        connection = fresh.connect()
        refused, raised = expect_error("VC007", lambda: connection.prepare(program_of("tck_exec")).execute(
            on_error=vdbc.OnError.CONTINUE))
        readonly = tck_programs.readonly_program(vendor_of(url)) if tck_programs is not None else "tck_readonly"
        executed = connection.prepare(program_of(readonly)).execute(on_error=vdbc.OnError.CONTINUE)
        entries = executed.entries()
        connection.close()
    kinds = [e.result.kind.value for e in entries if e.result is not None]
    ok = refused and len(entries) == 3 and all(e.result is not None for e in entries)
    return ("pass" if ok else "fail",
            f"onError continue on tck_exec (writes, schema changes): {raised}; on {readonly} (three list "
            f"statements): {len(entries)} positions, kinds {kinds}. Not checkable: a read-only program with an "
            "AwaitIndex, or with a statement that fails, because a program must declare every collection and index "
            "it names in a create statement (D3), which is not read-only")


def check_rs3(url: str) -> tuple[str, str]:
    target = vendor_of(url)
    source = {"duckdb": "SQL", "pgvector": "SQL", "lancedb": "the runtime's own grouping",
              "qdrant": "Qdrant's point groups and the runtime", "milvus": "Milvus's grouping search and the runtime",
              "elasticsearch": "Elasticsearch's collapse and aggregations",
              "chroma": "the runtime; Chroma has no grouping or aggregation",
              "weaviate": "Weaviate's aggregate and the runtime",
              "opensearch": "OpenSearch's collapse and aggregations; only a hybrid search's result-shape clauses run "
                            "in the shared module",
              "redis": "the Query Engine's FT.AGGREGATE and the runtime",
              "mongodb": "the pipelines' $group and $facet stages; boost, mmr and a hybrid search's result-shape clauses "
                         "run in the shared module",
              "vespa": "Vespa's grouping and the runtime", "oracledb": "SQL",
              "pinecone": "the runtime; Pinecone has no grouping or aggregation"}.get(target, "the generated code")
    return "skip", (f"{target} is not wired to the shared result-shape module (SHAPES): its groups, totals and "
                    f"aggregations come from the generated code ({source}), so the module's fixture does not apply; "
                    "T-RS-1 compares the grouped and totalled statements of the full samples instead")


def check_rs4(url: str) -> tuple[str, str]:
    target = vendor_of(url)
    with Fresh(url) as fresh:
        connection = fresh.connect()
        declared = connection.capabilities().features().native_score
        ok_request, raised = expect_error("VC007", lambda: connection.prepare(
            sample_text(runnable_sample(target), target), native_score=True))
        prepared, executed = run_steps(connection, sample_text(runnable_sample(target), target))
        natives = [h.native_score for r in executed if r.kind is vdbc.ResultKind.ROWS for h in r.rows()._hits]
        connection.close()
    ok = declared is False and ok_request and all(n is None for n in natives)
    return ("pass" if ok else "fail",
            f"features().nativeScore {declared}; prepare(native_score=True) raised {raised}; {len(natives)} hits "
            "without a native score")


def check_rs5(url: str) -> tuple[str, str]:
    target = vendor_of(url)
    with Fresh(url) as fresh:
        connection = fresh.connect()
        prepared, executed = run_steps(connection, sample_text(runnable_sample(target), target))
        problems = []
        compared = 0
        for result in executed:
            if result.kind is not vdbc.ResultKind.ROWS:
                continue
            declared = [(c.name, c.type) for c in prepared.columns(result.index)]
            got = [(c.name, c.type) for c in result.rows().columns()]
            fields = {name for h in result.rows()._hits for name in h.fields}
            compared += 1
            if declared != got or not fields <= {name for name, _type in declared}:
                problems.append(f"{result.label}: prepared {declared}, result {got}, fields {sorted(fields)}")
        connection.close()
    return ("fail", "; ".join(problems[:3])) if problems or not compared else (
        "pass", f"{compared} ROWS statements of {runnable_sample(target)}: columns() before execution equal the "
                "result's columns, and every hit's fields are among them")


def check_cap4(url: str) -> tuple[str, str]:
    import asyncio
    from vecdsl import aio
    target = vendor_of(url)
    features = installed_driver(target).features()
    notes = []
    problems = []
    if features.transactions != "none":
        problems.append(f"transactions {features.transactions}")
    if features.streaming is not False:
        problems.append("streaming is not false")
    if features.async_style != "executor":
        problems.append(f"async {features.async_style}")
    with Fresh(url) as fresh:
        fresh.chdir({"big.jsonl": slow_rows()})
        connection = fresh.connect()
        prepared = connection.prepare(program_of("tck_slow"))
        prepared.execute("dropItems")
        prepared.execute("createItems")
        if features.cancel:
            timer = threading.Timer(0.2, prepared.cancel)
            timer.start()
            try:
                prepared.execute("bulkLoad")
                problems.append("cancel() did not stop the import")
            except vdbc.Error as error:
                RAISED.append((error.code, type(error).__name__, error.transient, error.category))
                notes.append(f"cancel() stopped a running import ({error.code}: {str(error)[:60]})")
            timer.join()
        else:
            ok, raised = expect_error("VC007", prepared.cancel)
            notes.append(f"cancel() raised {raised}")
            if not ok:
                problems.append("cancel() did not raise VC007")
        ok, raised = expect_error("VC007", lambda: connection.prepare(program_of("tck_exec"), native_score=True))
        if features.native_score is False and not ok:
            problems.append("native score requested without the feature did not raise VC007")
        notes.append(f"nativeScore {features.native_score} (prepare with it: {raised})")
        connection.close()

    async def use_aio() -> Any:
        async with await aio.connect(fresh_aio.instance()) as connection:
            statement = await connection.prepare(program_of(tck_programs.readonly_program(target)))
            return await statement.execute()

    with Fresh(url) as fresh_aio:
        executed = asyncio.run(use_aio())
        notes.append(f"vecdsl.aio ran {len(executed.results())} statements in the executor")
    notes.append(f"timeout {features.timeout} (T-EXEC-4 exercises it), streaming false, transactions none, "
                 f"windowedTotals {features.windowed_totals} (totals over every match, as the target's coverage rows of "
                 "withTotal and aggregations describe)")
    return ("fail", "; ".join(problems)) if problems else ("pass", "; ".join(notes))


def check_err1(url: str) -> tuple[str, str]:
    target = vendor_of(url)
    with Fresh(url) as fresh:
        connection = fresh.connect()
        prepared = connection.prepare(order_program(target))
        try:
            prepared.execute("countMissing")
            return "fail", "counting a missing table did not fail"
        except vdbc.Error as error:
            RAISED.append((error.code, type(error).__name__, error.transient, error.category))
            cause = error.__cause__
            vendor = error.diagnostics[0].vendor
            module = type(cause).__module__.split(".")[0] if cause is not None else None
            ok = (cause is not None and vendor is not None and vendor.message == str(cause) == str(error)
                  and vendor.exception_type.endswith(type(cause).__qualname__) and error.diagnostics[0].source == "vendor"
                  and error.code.startswith("VE"))
            reason = (f"{target}: {error.code} ({type(error).__name__}); cause {module}.{type(cause).__qualname__}; "
                      f"vendor code {vendor.code if vendor else None}; message kept verbatim: "
                      f"{vendor is not None and vendor.message == str(cause)}: {str(cause)[:80]!r}")
        finally:
            connection.close()
    return ("pass" if ok else "fail", reason)


TRICKY = tck_programs.TRICKY if tck_programs is not None else ""


def check_sec2(url: str) -> tuple[str, str]:
    with Fresh(url) as fresh:
        connection = fresh.connect()
        prepared = connection.prepare(program_of("tck_exec"))
        prepared.bind("title", TRICKY)
        executed = prepared.execute()
        found = executed["findBound"].rows().fetch_all()
        prepared.bind("title", "' OR '1'='1")
        none = prepared.execute("findBound").rows().fetch_all()
        total = executed["total"].value()
        connection.close()
    ok = [h.fields.get("title") for h in found] == [TRICKY] and [h.key for h in found] == [3] and not none and total == 3
    return ("pass" if ok else "fail",
            f"bound {TRICKY!r}: stored and matched {len(found)} row(s), title equal {ok}; an injection attempt "
            f"matched {len(none)} rows; count {total}")


def check_sec3(url: str) -> tuple[str, str]:
    with Fresh(url) as fresh:
        connection = fresh.connect()
        prepared, executed = run_steps(connection, program_of("tck_literals"))
        literal = tck_programs.LITERAL if tck_programs is not None else None
        found = executed["findLiteral"].rows().fetch_all()
        stored = [h.fields.get("title") for h in executed["everything"].rows().fetch_all()]
        connection.close()
    ok = [h.fields.get("title") for h in found] == [literal] and literal in stored
    return ("pass" if ok else "fail",
            f"the program literal {literal!r} (quotes, backslash, braces, $1, %s) was stored and matched literally: "
            f"{ok}")


def check_spi1(url: str) -> tuple[str, str]:
    """The plan's collections against what the generated code passes to the runtime: the runtime's functions are
    wrapped during one execution and their `table` arguments (LanceDB) or SQL texts (DuckDB) recorded."""
    target = vendor_of(url)
    runtime = __import__(f"vecdsl_{target}_runtime")
    seen: list[Any] = []
    originals: dict[str, Any] = {}
    sql = target in ("duckdb", "pgvector", "oracledb")
    if target in ("milvus", "elasticsearch", "opensearch", "redis", "mongodb", "vespa", "pinecone"):
        return check_spi1_calls(url, target, runtime)
    names = {"duckdb": ("query", "value", "change", "execute"),
             "pgvector": ("query", "value", "exists", "execute", "transaction", "autocommit", "import_file"),
             "oracledb": ("query", "value", "exists", "modify", "execute", "transaction", "import_file"),
             "qdrant": ("vector_search", "keyword_search", "hybrid_search", "get_rows", "count", "scroll",
                        "insert_rows", "upsert_rows", "update_rows", "delete_rows", "recommend", "create_collection",
                        "sample_rows", "import_file"),
             "chroma": ("vector_search", "recommend", "get_rows", "count", "scroll", "insert_rows", "upsert_rows",
                        "update_rows", "delete_rows", "create_collection", "sample_rows", "import_file",
                        "lookup_vector", "distance_matrix"),
             "weaviate": ("vector_search", "keyword_search", "hybrid_search", "get_rows", "count", "scroll",
                          "insert_rows", "upsert_rows", "update_rows", "delete_rows", "recommend_vector",
                          "lookup_vector", "create_collection", "sample", "import_file", "distance_matrix"),
             }.get(target, ("vector_search", "keyword_search", "hybrid_search", "get_rows", "count", "scroll",
                            "insert", "update", "delete", "recommend", "create_table"))
    for name in names:
        function = getattr(runtime, name)
        originals[name] = function

        def recorder(*args: Any, __f: Any = function, __n: str = name, **kwargs: Any) -> Any:
            if sql:
                seen.append(kwargs.get("sql") or kwargs.get("steps"))
            elif target in ("qdrant", "chroma", "weaviate"):
                seen.append({"call": __n, "collection": kwargs.get("collection"), "name": kwargs.get("name"),
                             "vectors": kwargs.get("vectors"), "field": kwargs.get("field"),
                             "metric": kwargs.get("metric")})
            else:
                seen.append(kwargs.get("table"))
            return __f(*args, **kwargs)

        setattr(runtime, name, recorder)
    problems: list[str] = []
    try:
        with Fresh(url) as fresh:
            connection = fresh.connect()
            prepared = connection.prepare(sample_text(runnable_sample(target), target))
            with CountingDriver(installed_driver(target)) as counting:
                executed = 0
                for plan_statement in prepared.statements():
                    if plan_statement.kind is vdbc.ResultKind.SKIPPED:
                        continue
                    before = len(seen)
                    prepared.execute(plan_statement.index)
                    executed += 1
                    plan = counting.plans[-1]
                    calls = seen[before:]
                    for info in plan.collections.values():
                        if sql:
                            text = json.dumps(calls)
                            if f'\\"{info.name}\\"' not in text and info.name not in text:
                                problems.append(f"{plan.label}: collection {info.name} not in the generated SQL")
                        elif target == "qdrant":
                            problems += qdrant_spi1(plan.label, info, calls)
                        elif target == "chroma":
                            problems += chroma_spi1(plan.label, info, calls)
                        elif target == "weaviate":
                            problems += weaviate_spi1(plan.label, info, calls)
                        else:
                            tables = [t for t in calls if isinstance(t, dict)]
                            for table in tables:
                                if table.get("name") == info.name and "key" in table and table["key"] != info.key_field:
                                    problems.append(f"{plan.label}: key {table['key']} vs plan {info.key_field}")
                                if table.get("name") == info.name and "vectors" in table and set(table["vectors"]) != set(
                                        info.vector_fields):
                                    problems.append(f"{plan.label}: vectors {table['vectors']} vs plan "
                                                    f"{sorted(info.vector_fields)}")
                                if table.get("name") == info.name:
                                    for field, metric in (table.get("vectors") or {}).items():
                                        if info.vector_fields.get(field, {}).get("metric") != metric:
                                            problems.append(f"{plan.label}: metric of {field}")
            connection.close()
    finally:
        for name, function in originals.items():
            setattr(runtime, name, function)
    how = ("the collection's quoted name in every generated SQL text" if sql else
           "name, key, vector fields, metrics and dimensions of every `collection` argument and created collection"
           if target == "qdrant" else
           "name, key, embedding field, metric and dimension of every `collection` argument and the metric of a created "
           "collection" if target == "chroma" else
           "name, key, named vectors and searched metric of every `collection` argument and the vectors and distances "
           "of a created collection" if target == "weaviate" else
           "name, key and vector fields with their metrics of every `table` argument")
    return ("fail", "; ".join(problems[:4])) if problems else (
        "pass", f"{executed} statements of {runnable_sample(target)}: the plans' collections match {how}")


MILVUS_METRIC = {"cosine": "COSINE", "dot": "IP", "ip": "IP", "euclidean": "L2", "l2": "L2", "hamming": "HAMMING",
                 "jaccard": "JACCARD", "bm25": "BM25"}
ES_SIMILARITY = {"cosine": ("cosine",), "dot": ("dot_product", "max_inner_product"), "ip": ("dot_product",
                 "max_inner_product"), "euclidean": ("l2_norm",), "l2": ("l2_norm",), "manhattan": ("l1_norm",),
                 "hamming": ("hamming",)}
MILVUS_CALLS = ("insert_rows", "upsert_rows", "update_rows", "delete_rows", "get_rows", "count", "scroll",
                "recommend_vector", "lookup_vector", "sample_rows", "delete_matching", "distance_matrix", "describe")
MILVUS_CLIENT_CALLS = ("search", "hybrid_search", "create_collection")
ES_CALLS = ("search", "fetch", "write", "recommend", "hybrid", "distance_matrix", "import_file", "request")
OS_CALLS = ("search", "fetch", "write", "recommend", "hybrid", "distance_matrix", "import_file", "request")
OS_SPACE = {"cosine": ("cosinesimil",), "dot": ("innerproduct",), "ip": ("innerproduct",), "euclidean": ("l2",),
            "l2": ("l2",), "manhattan": ("l1",), "hamming": ("hamming", "hammingbit")}
REDIS_CALLS = ("command", "write", "update", "delete", "search", "scroll", "hybrid", "count", "get", "sample",
               "distance_matrix", "describe", "await_index", "import_file", "truncate", "drop_collection")
REDIS_METRIC = {"cosine": "COSINE", "dot": "IP", "ip": "IP", "euclidean": "L2", "l2": "L2"}
MONGO_CALLS = ("command", "aggregate", "write", "update", "delete", "ensure_search_index", "update_search_index",
               "await_index", "exists", "import_file", "recommend", "hybrid")
MONGO_SIMILARITY = {"cosine": "cosine", "dot": "dotProduct", "ip": "dotProduct", "euclidean": "euclidean",
                    "l2": "euclidean"}
PINECONE_CALLS = ("create_collection", "insert_rows", "upsert_rows", "update_rows", "delete_rows", "get_rows", "count",
                  "scroll", "vector_search", "keyword_search", "hybrid_search", "recommend_vector", "lookup_vector",
                  "import_file", "describe")
PINECONE_METRIC = {"cosine": "cosine", "dot": "dotproduct", "ip": "dotproduct", "euclidean": "euclidean",
                   "l2": "euclidean"}
VESPA_CALLS = ("deploy", "search", "count", "write", "get", "update", "delete", "reindex", "describe", "hybrid",
               "await_ready", "import_file", "distance_matrix")
VESPA_METRIC = {"cosine": ("angular", "prenormalized-angular"), "dot": ("dotproduct",), "ip": ("dotproduct",),
                "euclidean": ("euclidean",), "l2": ("euclidean",), "hamming": ("hamming",)}


def _milvus_call(name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
    """What one Milvus call of a statement says about its collection: the runtime's helpers name it (collection_name,
    primary_key, field, metric); the client's search and create calls carry the searched field and its metric, and the
    created schema with its index parameters."""
    seen: dict[str, Any] = {"call": name, "collection": kwargs.get("collection_name"),
                            "key": kwargs.get("primary_key"), "field": kwargs.get("field") or kwargs.get("anns_field"),
                            "metric": kwargs.get("metric") or (kwargs.get("search_params") or {}).get("metric_type")}
    if name == "hybrid_search":
        seen["legs"] = [(r.anns_field, (r.param or {}).get("metric_type")) for r in kwargs.get("reqs") or []]
    if name == "create_collection" and kwargs.get("schema") is not None:
        fields = kwargs["schema"].fields
        seen["key"] = next((f.name for f in fields if f.is_primary), None)
        seen["vectors"] = {f.name: (f.params or {}).get("dim") for f in fields
                           if "VECTOR" in str(getattr(f.dtype, "name", f.dtype))}
        seen["metrics"] = {i.field_name: (getattr(i, "_configs", None) or {}).get("metric_type")
                           for i in (kwargs.get("index_params") or [])}
    return seen


def _es_call(name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
    """What one Elasticsearch runtime call says about its index: the index and key the runtime functions take, and the
    mapping of an index the statement creates (a PUT of `/<index>` with `mappings`)."""
    seen: dict[str, Any] = {"call": name, "collection": kwargs.get("index"), "key": kwargs.get("key"),
                            "field": kwargs.get("field")}
    body = kwargs.get("body")
    path = str(kwargs.get("path") or "")
    if name == "request" and kwargs.get("method") == "PUT" and isinstance(body, dict) and "mappings" in body:
        seen["collection"] = path.strip("/").split("/")[0]
        properties = (body["mappings"] or {}).get("properties") or {}
        seen["vectors"] = {n: (p.get("dims"), p.get("similarity")) for n, p in properties.items()
                           if p.get("type") == "dense_vector"}
    return seen


def _os_call(name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
    """What one OpenSearch runtime call says about its index: the index and key the runtime functions take, and the
    mapping of an index the statement creates (a PUT of `/<index>` with `mappings`: knn_vector fields with their
    dimension and space type)."""
    seen: dict[str, Any] = {"call": name, "collection": kwargs.get("index"), "key": kwargs.get("key"),
                            "field": kwargs.get("field")}
    body = kwargs.get("body")
    path = str(kwargs.get("path") or "")
    if name == "request" and kwargs.get("method") == "PUT" and isinstance(body, dict) and "mappings" in body:
        seen["collection"] = path.strip("/").split("/")[0]
        properties = (body["mappings"] or {}).get("properties") or {}
        seen["vectors"] = {n: (p.get("dimension"), (p.get("method") or {}).get("space_type") or p.get("space_type"))
                           for n, p in properties.items() if p.get("type") == "knn_vector"}
    return seen


def _redis_call(name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
    """What one Redis runtime call says about its collection: the index a command or search names (or the key prefix
    of a write), the key field, the searched vector field of a KNN query with its metric, and the vector attributes of
    an FT.CREATE with their dimension and DISTANCE_METRIC."""
    command = [str(a) for a in (kwargs.get("command") or kwargs.get("args") or [])]
    index = kwargs.get("index") or (command[1] if len(command) > 1 and command[0].upper().startswith("FT.") else None)
    prefix = kwargs.get("prefix")
    seen: dict[str, Any] = {"call": name, "collection": index or (str(prefix).rstrip(":") if prefix else None),
                            "key": kwargs.get("key"), "field": None, "metric": None}
    found = re.search(r"KNN\s+\S+\s+@([A-Za-z0-9_]+)", " ".join(command))
    if found:
        seen["field"], seen["metric"] = found.group(1), kwargs.get("metric")
    if command[:1] == ["FT.CREATE"] and "SCHEMA" in command:
        vectors: dict[str, Any] = {}
        schema = command[command.index("SCHEMA") + 1:]
        for position, token in enumerate(schema):
            if token == "VECTOR" and position >= 2 and schema[position - 2] == "AS":
                attributes = schema[position + 3:position + 3 + int(schema[position + 2])]
                pairs = dict(zip(attributes[0::2], attributes[1::2]))
                vectors[schema[position - 1]] = (pairs.get("DIM"), pairs.get("DISTANCE_METRIC"))
        seen["vectors"] = vectors
        seen["call"] = "create_collection"
    return seen


def _mongo_call(name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
    """What one MongoDB runtime call says about its collection: the collection a call or a command names, the key, the
    path of a pipeline's $vectorSearch (or a recommendation's field), and the vector fields of a createSearchIndexes with
    their dimensions and similarities."""
    given = kwargs.get("command")
    command: dict[str, Any] = given if isinstance(given, dict) else {}
    verb = next(iter(command), None) if command else None
    collection = kwargs.get("collection") or (command.get(verb) if verb and isinstance(command.get(verb), str) else None)
    seen: dict[str, Any] = {"call": name, "collection": collection, "key": kwargs.get("key"), "field": kwargs.get("field")}
    for stage in kwargs.get("pipeline") or []:
        if isinstance(stage, dict) and isinstance(stage.get("$vectorSearch"), dict):
            seen["field"] = stage["$vectorSearch"].get("path")
    if verb == "createSearchIndexes":
        vectors: dict[str, Any] = {}
        for index in command.get("indexes") or []:
            for field in ((index or {}).get("definition") or {}).get("fields") or []:
                if field.get("type") == "vector":
                    vectors[field.get("path")] = (field.get("numDimensions"), field.get("similarity"))
        seen["vectors"] = vectors
        seen["call"] = "create_collection"
    return seen


def _vespa_call(name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
    """What one Vespa runtime call says about its collection: the document type a call names (or the YQL's `from`), the
    key, the field of a nearestNeighbor, and the tensor fields of a deployed schema the statement creates with their
    dimensions and distance metrics."""
    given = kwargs.get("body")
    body: dict[str, Any] = given if isinstance(given, dict) else {}
    yql = str(body.get("yql") or "")
    source = re.search(r"\bfrom\s+([A-Za-z0-9_]+)", yql)
    near = re.search(r"nearestNeighbor\(\s*([A-Za-z0-9_]+)\s*,", yql)
    seen: dict[str, Any] = {"call": name, "collection": kwargs.get("document_type") or (source.group(1) if source else None),
                            "key": kwargs.get("key"), "field": near.group(1) if near else None}
    created = list(kwargs.get("created") or [])
    if name == "deploy" and created:
        schema = str((kwargs.get("files") or {}).get(f"schemas/{created[0]}.sd") or "")
        vectors: dict[str, Any] = {}
        for found in re.finditer(r"field\s+([A-Za-z0-9_]+)\s+type\s+tensor<\w+>\(\w\[(\d+)\]\)\s*\{(.*?)\n        \}",
                                 schema, re.S):
            metric = re.search(r"distance-metric:\s*([a-z-]+)", found.group(3))
            vectors[found.group(1)] = (found.group(2), metric.group(1) if metric else None)
        seen.update(collection=created[0], vectors=vectors, call="create_collection")
    return seen


def _pinecone_index(name: str) -> str:
    """The Pinecone index name of a collection: its lower-case words joined by '-' (PineconeSchema.resourceName)."""
    return "-".join(word.lower() for word in re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", name))


def _pinecone_call(name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
    """What one Pinecone runtime call says about its collection: the index and key of the `collection` layout (or the
    `name` of a control-plane call), the searched field and metric, and the dense fields of a created index with their
    dimensions and metrics."""
    layout = kwargs.get("collection")
    seen: dict[str, Any] = {"call": name, "collection": layout.get("name") if isinstance(layout, dict) else
                            kwargs.get("name"), "key": layout.get("key") if isinstance(layout, dict) else None,
                            "field": kwargs.get("field"), "metric": kwargs.get("metric")}
    if name == "create_collection":
        seen["vectors"] = {field: (spec.get("dimension"), spec.get("metric"))
                           for field, spec in (kwargs.get("fields") or {}).items()
                           if isinstance(spec, dict) and spec.get("type") == "dense_vector"}
    return seen


def check_spi1_calls(url: str, target: str, runtime: Any) -> tuple[str, str]:
    """T-SPI-1 on Milvus and Elasticsearch: the runtime's functions (and Milvus's client methods the generated code
    calls directly) are wrapped during one execution, and the collection they name is compared with the plan's."""
    seen: list[dict[str, Any]] = []
    patched: list[tuple[Any, str, Any]] = []

    def patch(owner: Any, name: str, describe: Any) -> None:
        function = getattr(owner, name)

        def recorder(*args: Any, __f: Any = function, __n: str = name, **kwargs: Any) -> Any:
            try:
                seen.append(describe(__n, kwargs))
            except Exception as error:  # noqa: BLE001 - a call the kit cannot read is reported, never raised
                seen.append({"call": __n, "collection": None, "unreadable": f"{type(error).__name__}: {error}"})
            return __f(*args, **kwargs)

        patched.append((owner, name, function))
        setattr(owner, name, recorder)

    if target == "milvus":
        from pymilvus import MilvusClient  # type: ignore[import-untyped]
        for name in MILVUS_CALLS:
            patch(runtime, name, _milvus_call)
        for name in MILVUS_CLIENT_CALLS:
            patch(MilvusClient, name, _milvus_call)
    elif target == "opensearch":
        for name in OS_CALLS:
            patch(runtime, name, _os_call)
    elif target == "redis":
        for name in REDIS_CALLS:
            patch(runtime, name, _redis_call)
    elif target == "mongodb":
        for name in MONGO_CALLS:
            patch(runtime, name, _mongo_call)
    elif target == "vespa":
        for name in VESPA_CALLS:
            patch(runtime, name, _vespa_call)
    elif target == "pinecone":
        for name in PINECONE_CALLS:
            patch(runtime, name, _pinecone_call)
    else:
        for name in ES_CALLS:
            patch(runtime, name, _es_call)
    problems: list[str] = []
    executed = 0
    try:
        with Fresh(url) as fresh:
            connection = fresh.connect()
            prepared = connection.prepare(sample_text(runnable_sample(target), target))
            with CountingDriver(installed_driver(target)) as counting:
                for plan_statement in prepared.statements():
                    if plan_statement.kind is vdbc.ResultKind.SKIPPED:
                        continue
                    before = len(seen)
                    prepared.execute(plan_statement.index)
                    executed += 1
                    plan = counting.plans[-1]
                    for info in plan.collections.values():
                        problems += named_calls_spi1(target, plan.label, info, seen[before:])
            connection.close()
    finally:
        for owner, name, function in patched:
            setattr(owner, name, function)
    how = ("name, key, searched field and metric of every runtime and client call, and the created schema's vector "
           "fields, dimensions and metrics" if target == "milvus" else
           "index and key of every runtime call, and the created mapping's knn_vector fields, dimensions and space "
           "types" if target == "opensearch" else
           "index or key prefix, key field, KNN field and metric of every runtime call, and the vector attributes of "
           "the FT.CREATE with their dimensions and distance metrics" if target == "redis" else
           "collection, key and $vectorSearch path of every runtime call, and the vector fields of the "
           "createSearchIndexes with their dimensions and similarities" if target == "mongodb" else
           "document type, key and nearestNeighbor field of every runtime call, and the tensor fields of the deployed "
           "schema with their dimensions and distance metrics" if target == "vespa" else
           "index (the collection's words joined by '-'), key, searched field and metric of every runtime call, and "
           "the dense fields of a created index with their dimensions and metrics" if target == "pinecone" else
           "index and key of every runtime call, and the created mapping's dense vector fields, dimensions and "
           "similarities")
    return ("fail", "; ".join(problems[:4])) if problems else (
        "pass", f"{executed} statements of {runnable_sample(target)}: the plans' collections match the {how}")


def named_calls_spi1(target: str, label: Any, info: Any, calls: list[dict[str, Any]]) -> list[str]:
    problems: list[str] = []
    planned_metric = {name: str((spec or {}).get("metric") or "").lower() for name, spec in info.vector_fields.items()}
    planned_dim = {name: (spec or {}).get("dimension") for name, spec in info.vector_fields.items()}
    own = _pinecone_index(info.name) if target == "pinecone" else info.name
    for call in calls:
        if call.get("collection") != own:
            continue
        if call.get("key") is not None and call["key"] != info.key_field:
            problems.append(f"{label}: {call['call']} key {call['key']} vs plan {info.key_field}")
        legs = call.get("legs") or ([(call["field"], call.get("metric"))] if call.get("field") else [])
        for field, metric in legs:
            if field not in info.vector_fields:
                if target == "milvus" or call["call"] != "search":
                    problems.append(f"{label}: searched field {field} is not a vector field of the plan")
                continue
            wanted = MILVUS_METRIC.get(planned_metric[field]) if target == "milvus" else \
                planned_metric[field].upper() if target == "redis" else \
                PINECONE_METRIC.get(planned_metric[field], "").upper() or None if target == "pinecone" else None
            if wanted is not None and metric is not None and str(metric).upper() != wanted:
                problems.append(f"{label}: metric {metric} of {field} vs plan {planned_metric[field]}")
        for field, created in (call.get("vectors") or {}).items():
            if field not in info.vector_fields:
                problems.append(f"{label}: created vector field {field} is not in the plan")
                continue
            dims = created if target == "milvus" else created[0]
            planned = planned_dim[field]
            if planned is not None and dims is not None and int(dims) != int(str(planned)):
                problems.append(f"{label}: dimension of {field} {dims} vs plan {planned_dim[field]}")
            if target == "elasticsearch" and planned_metric[field] in ES_SIMILARITY and created[1] not in \
                    ES_SIMILARITY[planned_metric[field]]:
                problems.append(f"{label}: similarity of {field} {created[1]} vs plan {planned_metric[field]}")
            if target == "opensearch" and planned_metric[field] in OS_SPACE and created[1] not in \
                    OS_SPACE[planned_metric[field]]:
                problems.append(f"{label}: space type of {field} {created[1]} vs plan {planned_metric[field]}")
            if target == "redis" and planned_metric[field] in REDIS_METRIC and \
                    str(created[1]).upper() != REDIS_METRIC[planned_metric[field]]:
                problems.append(f"{label}: distance metric of {field} {created[1]} vs plan {planned_metric[field]}")
            if target == "mongodb" and planned_metric[field] in MONGO_SIMILARITY and \
                    created[1] != MONGO_SIMILARITY[planned_metric[field]]:
                problems.append(f"{label}: similarity of {field} {created[1]} vs plan {planned_metric[field]}")
            if target == "vespa" and planned_metric[field] in VESPA_METRIC and \
                    created[1] not in VESPA_METRIC[planned_metric[field]]:
                problems.append(f"{label}: distance metric of {field} {created[1]} vs plan {planned_metric[field]}")
            if target == "pinecone" and planned_metric[field] in PINECONE_METRIC and \
                    created[1] != PINECONE_METRIC[planned_metric[field]]:
                problems.append(f"{label}: metric of {field} {created[1]} vs plan {planned_metric[field]}")
        for field, metric in (call.get("metrics") or {}).items():
            wanted = MILVUS_METRIC.get(planned_metric.get(field, ""))
            if wanted is not None and metric is not None and str(metric).upper() != wanted:
                problems.append(f"{label}: index metric {metric} of {field} vs plan {planned_metric[field]}")
        if call.get("call") == "create_collection":
            dense = {f for f in info.vector_fields if "sparse" not in str((info.vector_fields[f] or {}).get("type"))
                     .lower()}
            missing = dense - set(call.get("vectors") or {})
            if missing:
                problems.append(f"{label}: dense vector fields {sorted(missing)} of the plan not created")
    return problems


QDRANT_DISTANCE = {"cosine": "Cosine", "dot": "Dot", "euclidean": "Euclid", "l2": "Euclid", "manhattan": "Manhattan"}


def qdrant_spi1(label: Any, info: Any, calls: list[Any]) -> list[str]:
    """The plan's collection against the Qdrant runtime calls of one statement: the `collection` dict (name, key,
    vector field names), the `field` and `metric` of a search, and the vectors of a created collection."""
    problems: list[str] = []
    for call in calls:
        collection = call.get("collection")
        if isinstance(collection, dict) and collection.get("name") == info.name:
            if collection.get("key") != info.key_field:
                problems.append(f"{label}: key {collection.get('key')} vs plan {info.key_field}")
            # The runtime's `vectors` are the stored named vectors. A sparse field Qdrant computes from a text index
            # (BM25) is a vector field of the plan that Qdrant does not store; it may be absent, nothing else may.
            if "vectors" in collection and not set(collection["vectors"]) <= set(info.vector_fields):
                problems.append(f"{label}: vectors {collection['vectors']} vs plan {sorted(info.vector_fields)}")
            missing = set(collection.get("vectors") or info.vector_fields) ^ set(info.vector_fields)
            dense_missing = [f for f in missing if "sparse" not in str((info.vector_fields.get(f) or {}).get("type"))
                             .lower()]
            if dense_missing:
                problems.append(f"{label}: dense vector fields {sorted(dense_missing)} of the plan not passed")
            searched, metric = call.get("field"), call.get("metric")
            if searched is not None and metric is not None:
                planned = str((info.vector_fields.get(searched) or {}).get("metric") or "").lower()
                if planned != str(metric).lower():
                    problems.append(f"{label}: metric {metric} of {searched} vs plan {planned}")
        if call.get("call") == "create_collection" and call.get("name") == info.name:
            for created, params in (call.get("vectors") or {}).items():
                field_info: dict[str, Any] = dict(info.vector_fields.get(created) or {})
                if params.get("size") != field_info.get("dimension"):
                    problems.append(f"{label}: size of {created} {params.get('size')} vs plan "
                                    f"{field_info.get('dimension')}")
                wanted = QDRANT_DISTANCE.get(str(field_info.get("metric") or "").lower())
                if wanted is not None and params.get("distance") != wanted:
                    problems.append(f"{label}: distance of {created} {params.get('distance')} vs plan {wanted}")
    return problems


CHROMA_SPACE = {"cosine": "cosine", "dot": "ip", "ip": "ip", "euclidean": "l2", "l2": "l2"}
WEAVIATE_DISTANCE = {"cosine": "cosine", "dot": "dot", "ip": "dot", "euclidean": "l2-squared", "l2": "l2-squared",
                     "manhattan": "manhattan", "hamming": "hamming"}


def chroma_spi1(label: Any, info: Any, calls: list[Any]) -> list[str]:
    """The plan's collection against the Chroma runtime calls of one statement: the `collection` dict (name, key, the
    one embedding field, its metric and dimension) and the metric of a created collection."""
    problems: list[str] = []
    dense = {name: field for name, field in info.vector_fields.items()}
    for call in calls:
        collection = call.get("collection")
        if isinstance(collection, dict) and collection.get("name") == info.name:
            if collection.get("key") != info.key_field:
                problems.append(f"{label}: key {collection.get('key')} vs plan {info.key_field}")
            vector = collection.get("vector")
            if vector is not None and vector not in dense:
                problems.append(f"{label}: embedding field {vector} vs plan {sorted(dense)}")
            field = dict(dense.get(vector) or {})
            if collection.get("metric") is not None and str(collection["metric"]).lower() != str(
                    field.get("metric") or "").lower():
                problems.append(f"{label}: metric {collection['metric']} of {vector} vs plan {field.get('metric')}")
            if collection.get("dim") is not None and collection["dim"] != field.get("dimension"):
                problems.append(f"{label}: dimension {collection['dim']} of {vector} vs plan {field.get('dimension')}")
        if call.get("call") == "create_collection" and call.get("name") == info.name and len(dense) == 1:
            planned = str(next(iter(dense.values())).get("metric") or "").lower()
            wanted = CHROMA_SPACE.get(planned, planned)
            if call.get("metric") not in (planned, wanted):
                problems.append(f"{label}: created metric {call.get('metric')} vs plan {planned}")
    return problems


def weaviate_spi1(label: Any, info: Any, calls: list[Any]) -> list[str]:
    """The plan's collection against the Weaviate runtime calls of one statement: the `collection` dict (its name is
    the plan's with a capital first letter, Weaviate's class naming; key; named vectors), the `field` and `metric` of a
    search, and the named vectors and distances of a created collection."""
    problems: list[str] = []
    weaviate_name = info.name[:1].upper() + info.name[1:]
    for call in calls:
        collection = call.get("collection")
        if isinstance(collection, dict) and collection.get("name") == weaviate_name:
            if collection.get("key") != info.key_field:
                problems.append(f"{label}: key {collection.get('key')} vs plan {info.key_field}")
            if "vectors" in collection and not set(collection["vectors"]) <= set(info.vector_fields):
                problems.append(f"{label}: vectors {collection['vectors']} vs plan {sorted(info.vector_fields)}")
            searched, metric = call.get("field"), call.get("metric")
            if searched is not None and metric is not None:
                planned = str((info.vector_fields.get(searched) or {}).get("metric") or "").lower()
                if WEAVIATE_DISTANCE.get(planned, planned) != str(metric).lower():
                    problems.append(f"{label}: metric {metric} of {searched} vs plan {planned}")
        if call.get("call") == "create_collection" and call.get("name") == weaviate_name:
            for vector in call.get("vectors") or []:
                planned = str((info.vector_fields.get(vector.get("name")) or {}).get("metric") or "").lower()
                if vector.get("name") not in info.vector_fields:
                    problems.append(f"{label}: created vector {vector.get('name')} not in the plan")
                elif WEAVIATE_DISTANCE.get(planned, planned) != str(vector.get("distance")).lower():
                    problems.append(f"{label}: distance of {vector.get('name')} {vector.get('distance')} vs plan "
                                    f"{planned}")
    return problems


def check_spi2(url: str) -> tuple[str, str]:
    """A refusal the runtime raises at run time (injected: the runtime function the statement calls raises the
    runtime's own UnsupportedFeature) surfaces as VC003 with the runtime's message."""
    target = vendor_of(url)
    runtime = __import__(f"vecdsl_{target}_runtime")
    name = {"duckdb": "value", "pgvector": "value", "elasticsearch": "request", "opensearch": "request",
            "mongodb": "aggregate", "oracledb": "value"}.get(target, "count")
    original = getattr(runtime, name)
    message = f"a value the generator could not see is not supported for target {target}"

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise runtime.UnsupportedFeature(message)

    with Fresh(url) as fresh:
        connection = fresh.connect()
        prepared = connection.prepare(program_of("tck_exec"))
        prepared.execute("dropItems")
        prepared.execute("createItems")
        setattr(runtime, name, refuse)
        same = False
        try:
            ok, raised = expect_error("VC003", lambda: prepared.execute("total"))
            try:
                prepared.execute("total")
            except vdbc.Error as error:
                same = str(error) == message and isinstance(error.__cause__, runtime.UnsupportedFeature)
        finally:
            setattr(runtime, name, original)
        connection.close()
    return ("pass" if ok and same else "fail",
            f"injected runtime refusal in {name}(): execute raised {raised}, the runtime's message and exception "
            f"kept: {same}")


def check_spi3(url: str) -> tuple[str, str]:
    target = vendor_of(url)
    with Fresh(url) as fresh:
        connection = fresh.connect()
        prepared = connection.prepare(sample_text(runnable_sample(target), target), concealed=vdbc.ConcealedPolicy.DENY)
        refused = [s.index for s in prepared.statements() if any(d.code in REFUSALS for d in s.findings)]
        allowed = [s.index for s in prepared.statements() if s.index not in refused and
                   s.kind is not vdbc.ResultKind.SKIPPED]
        with CountingDriver(installed_driver(target)) as counting:
            for index in prepared.statements():
                try:
                    prepared.execute(index.index)
                except vdbc.Error as error:
                    RAISED.append((error.code, type(error).__name__, error.transient, error.category))
        connection.close()
    received = sorted({p.index for p in counting.plans})
    ok = bool(refused) and not set(received) & set(refused) and set(received) <= set(allowed)
    return ("pass" if ok else "fail",
            f"every statement of {runnable_sample(target)} executed one by one under concealed=deny: refused "
            f"{refused}, plans the driver received {received}")


def check_err2_execute(url: str) -> tuple[str, str]:
    """The Execute part of T-ERR-2: errors raised through a driver have the code, class and transient flag of SPEC 8.2
    and 11."""
    target = vendor_of(url)
    expected = {"VE000": ("VendorError", False), "VE001": ("VendorError", True), "VE002": ("VendorConflictError", False),
                "VE003": ("VendorError", False), "VN000": ("VdbcConnectionError", True),
                "VN001": ("VdbcConnectionError", True), "VN002": ("VdbcConnectionError", False),
                "VN003": ("VdbcConnectionError", False), "VN004": ("VdbcConnectionError", False),
                "VT000": ("VdbcTimeoutError", True), "VT002": ("VdbcTimeoutError", True), "VS000": ("StateError", False),
                "VT001": ("VdbcTimeoutError", True),  # T-CONN-6 (D33) raises it through a driver
                "VC003": ("CapabilityError", False), "VC007": ("CapabilityError", False)}
    with Fresh(url) as fresh:
        expect_error("VN004", lambda: vdbc.wrap(object(), target))
        expect_error("VN000", lambda: vdbc.connect(f"vecdsl:{target}:", options={"unknownOption": 1}))
        connection = fresh.connect()
        prepared = connection.prepare(order_program(target))
        expect_error("VE003", lambda: prepared.execute("countMissing"))
        connection.close()
        expect_error("VS000", connection.target)
    problems = []
    seen = sorted({r for r in RAISED if r[0][:2] in ("VE", "VN", "VT", "VS") or r[0] in ("VC003", "VC007")})
    for code, cls, transient, category in seen:
        want = expected.get(code)
        if want is None:
            problems.append(f"{code} is not expected from a driver")
        elif (cls, transient) != want and not (code.startswith("VE") and cls == "ExecutionError"):
            problems.append(f"{code}: {cls} transient {transient}, expected {want}")
    codes = sorted({s[0] for s in seen})
    return ("fail", "; ".join(problems[:5])) if problems else (
        "pass", f"Execute part: codes {', '.join(codes)} raised through the {target} driver, each with its class and "
                "transient flag")


def execute_self_check(check: str, url: str, evidence: Path, case: str = "") -> tuple[str, str]:
    handlers: dict[str, Any] = {
        "T-EXEC-6": lambda u: check_exec6(u, case),
        "T-LVL-1": check_lvl1, "T-VER-2": lambda u: check_ver2(u, evidence), "T-VER-3": check_ver3,
        "T-REG-2": check_reg2, "T-REG-3": check_reg3, "T-CONN-1": check_conn1, "T-CONN-2": check_conn2,
        "T-CONN-3": check_conn3, "T-CONN-4": check_conn4, "T-CONN-5": check_conn5, "T-BIND-6": check_bind6,
        "T-EXEC-2": check_exec2, "T-EXEC-3": check_exec3, "T-EXEC-4": check_exec4, "T-EXEC-5": check_exec5,
        "T-RS-3": check_rs3, "T-RS-4": check_rs4, "T-RS-5": check_rs5, "T-CAP-4": check_cap4,
        "T-ERR-1": check_err1, "T-SEC-2": check_sec2, "T-SEC-3": check_sec3, "T-SPI-1": check_spi1,
        "T-SPI-2": check_spi2, "T-SPI-3": check_spi3, "T-INS-5": check_ins5,
        "T-EXEC-8": lambda u: deadline_checks.check_exec8(u, case, sys.modules[__name__]),
        "T-CONN-6": lambda u: deadline_checks.check_conn6(u, case, sys.modules[__name__]),
    }
    result: tuple[str, str] = handlers[check](url)
    return result


# ----------------------------------------------------------------------------------------------- the loop


def answer_case(message: dict[str, Any], evidence: Path) -> dict[str, Any]:
    """One case. Against a server (a Qdrant or PostgreSQL URL, tcklib/servers.py) the adapter takes an inventory of
    the server's objects before the case and drops what the case created after it, so no case sees another's
    leftovers and a run leaves the server as it found it."""
    url = str((message.get("inputs") or {}).get("connection") or "core")
    if IMPORT_ERROR or url == "core" or not servers.is_server(url):
        return answer_one(message, evidence)
    try:
        with servers.clean(url) as dropped:
            reply = answer_one(message, evidence)
    except Exception as error:  # noqa: BLE001 - a failing inventory or reset fails the case, never the run
        log(traceback.format_exc())
        return {"type": "result", "check": message["check"], "case": message["case"], "status": "fail",
                "reason": f"the reset of the server between cases failed: {type(error).__name__}: {error}"}
    if dropped:
        log(f"reset after {message['check']} {message['case']}: dropped {', '.join(dropped)}")
    return reply


def answer_one(message: dict[str, Any], evidence: Path) -> dict[str, Any]:
    check = message["check"]
    reply: dict[str, Any] = {"type": "result", "check": check, "case": message["case"]}
    if IMPORT_ERROR:
        return {**reply, "status": "skip", "reason": IMPORT_ERROR}
    inputs = message["inputs"]
    url = str(inputs.get("connection") or "core")
    if check in NOT_YET:
        return {**reply, "status": "skip", "reason": NOT_YET[check]}
    if url != "core":
        target = vendor_of(url)
        if not any(d.vendor() == target for d in vdbc.drivers()):
            return {**reply, "status": "skip",
                    "reason": f"level VDBC Execute: no Python vendor driver for {target!r} is installed "
                              f"(vecdsl-driver-{target})"}
    if check in SELF_CHECKS:
        try:
            status, reason = self_check(check, evidence)
            if check == "T-ERR-2" and url != "core" and status == "pass":
                status, more = execute_self_check_err2(url)
                reason = f"{reason}; {more}"
        except Exception as error:  # noqa: BLE001 - a crash of a self check is its failure
            status, reason = "fail", f"{type(error).__name__}: {error}"
            log(traceback.format_exc())
        log(f"{check}: {status}: {reason}")
        return {**reply, "status": status, "reason": reason, "observed": {"steps": []}}
    if check in STEP_CHECKS:
        return {**reply, "status": "pass", "observed": perform(message)}
    if url == "core":
        return {**reply, "status": "skip", "reason": "an Execute check needs a connection URL (--url)"}
    if check in RESULT_CHECKS or (check in EXECUTE_SELF and inputs.get("steps")):
        observed = perform(message)
        refused = next((step["raised"] for step in observed["steps"]
                        if step.get("raised") and step["raised"].get("code") in REFUSALS), None)
        if refused is not None and check in RESULT_CHECKS:
            reason = (f"VDBC refuses the program in the pre-flight check, so the recorded standalone run cannot be "
                      f"reproduced: {refused['code']} {refused['message']}")
            return {**reply, "status": "skip", "reason": reason[:400], "observed": observed}
        limit = (stand_in_limit(inputs, observed, url) or server_limit(observed, url)) if check in RESULT_CHECKS \
            else None
        if limit is not None:
            return {**reply, "status": "skip", "reason": limit[:400], "observed": observed}
        return {**reply, "status": "pass", "observed": observed}
    if check in EXECUTE_SELF:
        try:
            status, reason = execute_self_check(check, url, evidence, str(message.get("case") or ""))
        except Exception as error:  # noqa: BLE001 - a crash of a self check is its failure
            status, reason = "fail", f"{type(error).__name__}: {error}"
            log(traceback.format_exc())
        log(f"{check}: {status}: {reason}")
        answer = {**reply, "status": status, "reason": reason, "observed": {"steps": []}}
        return answer
    return {**reply, "status": "skip", "reason": "not implemented by the Python adapter"}


STAND_INS = {"qdrant": "qdrant-client's local mode", "milvus": "Milvus Lite"}
"""Embedded engines that stand in for a server target in a run without the server (ADAPTER.md, "Results cases")."""


def stand_in_limit(inputs: dict[str, Any], observed: dict[str, Any], url: str) -> str | None:
    """The skip reason of a results case whose file connects to `{connection}` (recorded for a server target), run on
    an embedded stand-in of that server, when the execution stopped at a vendor error: the stand-in lacks what the
    statement needs (qdrant_full's shard keys and snapshots in local mode, milvus_full's snapshots on Milvus Lite), so
    the server's recording cannot be reproduced. A run that completes is compared as usual."""
    target = vendor_of(url)
    if target not in STAND_INS or servers.is_server(url):
        return None
    if not any(step.get("op") == "connect" and "{connection}" in str(step.get("url")) for step in
               inputs.get("steps") or []):
        return None
    failed = next((step.get("raised") for step in observed.get("steps") or [] if step.get("op") == "execute"
                   and step.get("raised") and str(step["raised"].get("code") or "").startswith("VE")), None)
    if failed is None:
        return None
    where = failed.get("failedLabel") or (failed.get("statement") or {}).get("label")
    return (f"the file was recorded for the {target} server, and {STAND_INS[target]} ({url}) cannot run statement "
            f"{failed.get('failedIndex')} ({where}): {failed['code']} {str((failed.get('vendor') or {}).get('message') or failed.get('message'))[:160]}; "
            f"needs a {target} server")


BACKUP_EXISTS = re.compile(r'backup "([^"]+)" already exists')


def server_limit(observed: dict[str, Any], url: str) -> str | None:
    """The skip reason of a results case on a Weaviate server whose execution stopped because a backup the program
    creates is on the server already: Weaviate has no API that deletes a backup, so the kit's reset cannot remove the
    one an earlier run (a recording, or the other results case of the same file) made, and the file can run once per
    server volume (weaviate_full's `nightly`). Any other failure is compared as usual."""
    if vendor_of(url) != "weaviate" or not servers.is_server(url):
        return None
    failed = next((step.get("raised") for step in observed.get("steps") or [] if step.get("op") == "execute"
                   and step.get("raised") and str(step["raised"].get("code") or "") == "VE002"), None)
    message = str(((failed or {}).get("vendor") or {}).get("message") or (failed or {}).get("message") or "")
    match = BACKUP_EXISTS.search(message)
    if failed is None or match is None:
        return None
    where = failed.get("failedLabel") or (failed.get("statement") or {}).get("label")
    return (f"statement {failed.get('failedIndex')} ({where}) creates backup {match.group(1)!r}, which an earlier run "
            f"left on the Weaviate server ({url}): Weaviate has no API that deletes a backup, so the case runs once per "
            "server volume (docker compose down -v, then up)")


def execute_self_check_err2(url: str) -> tuple[str, str]:
    return check_err2_execute(url)


def main() -> int:
    # The protocol is UTF-8 on every platform; a Windows pipe would otherwise use the locale's code page.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace" if stream is sys.stderr else "strict")
    evidence = ROOT / "vdbc-tck" / "work"
    for line in sys.stdin:
        if not line.strip():
            continue
        message = json.loads(line)
        kind = message.get("type")
        if kind == "hello":
            options = message.get("hostOptions") or {}
            evidence = Path(options.get("evidence") or evidence)
            evidence.mkdir(parents=True, exist_ok=True)
            lifecycle = evidence / "toolchain-lifecycle-python.log"
            lifecycle.write_text("", encoding="utf-8", newline="\n")
            if vdbc is not None:
                cache = options.get("cacheDir") or tempfile.mkdtemp(prefix="vdbc-tck-cache-")
                core = {"cache.dir": cache}
                if options.get("jar"):
                    global JAR
                    JAR = str(Path(options["jar"]).resolve())
                    core["toolchain.jar"] = JAR
                vdbc._apply_core_options(None, core)
            reply = {"type": "hello", "protocol": PROTOCOL, "adapter": ADAPTER,
                     "version": vdbc._core_version() if vdbc is not None else "-", "host": message.get("host"),
                     "implements": sorted(STEP_CHECKS + SELF_CHECKS + RESULT_CHECKS + EXECUTE_SELF)}
        elif kind == "case":
            log(f"case {message['check']} {message['case']}")
            reply = answer_case(message, evidence)
        elif kind == "shutdown":
            sys.stdout.write(json.dumps({"type": "bye"}) + "\n")
            sys.stdout.flush()
            return 0
        else:
            reply = {"type": "error", "message": f"unknown message type {kind!r}"}
        sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
