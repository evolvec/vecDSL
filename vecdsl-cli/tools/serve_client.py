#!/usr/bin/env python3
"""A client of `vecdsl serve` (vecdsl-cli/PROTOCOL.md) that checks the server against the vecdsl commands.

  --quick   a handful of checks against the jar in a few seconds: initialize, framing (CRLF, notification, blank
            line), the error codes, prepare of a sample (IR, hash, module, manifest), an excluded target, a program
            with errors, a program given as IR, two concurrent clients, kill and restart, shutdown
  --sweep   every sample of spec/conformance through every target and every host, as written and with its targets
            line removed, in one serve process; each answer is compared with vecdsl check, ir, ir --hash, explain
            and gen --manifest run as separate commands; prints the counts and writes a JSON report. The reference
            results are kept in <out>/sweep; --reuse takes them from there instead of running the commands again
            (after a change to the server only)

Python 3.11 or later, standard library only. Run from anywhere:

  python tools/serve_client.py --quick --jar target/vecdsl-cli.jar
  python tools/serve_client.py --sweep --jar target/vecdsl-cli.jar [--jobs 8] [--out <folder>]

Exit status: 0 when every check passed, 1 otherwise, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import ast
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

HOSTS = ["python", "typescript", "java"]
LANG = {"python": "py", "typescript": "ts", "java": "java"}
TARGETS_LINE = re.compile(r"^targets \[[^\]]*\]\r?$", re.MULTILINE)
SCRIPT_LINE = re.compile(r"^(script[ \t]+[A-Za-z_][A-Za-z0-9_]*)", re.MULTILINE)
MANIFEST = "vecdsl-manifest.json"

# The refusal call of each host (PROTOCOL.md, "Refusals"), written independently of the server's scanner.
LITERAL = r"(\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*')"
ARGUMENTS = r"\(\s*" + LITERAL + r"\s*,\s*" + LITERAL + r"\s*\)"
REFUSAL = {
    "python": re.compile(r"\brt\.unsupported" + ARGUMENTS),
    "typescript": re.compile(r"\brt\.unsupported" + ARGUMENTS),
    "java": re.compile(r"\bthrow\s+(?:[A-Za-z_$][\w$]*\.)*unsupported" + ARGUMENTS),
}


# ----------------------------------------------------------------------------------------------- canonical JSON

class Number(str):
    """A JSON number kept as the text of the document it was read from."""


def read_raw(text: str) -> Any:
    """A JSON document with its numbers kept as text and its objects as lists of pairs (key order kept)."""
    return json.loads(text, parse_float=Number, parse_int=Number, parse_constant=Number,
                      object_pairs_hook=lambda pairs: ("object", pairs))


def canonical(value: Any) -> str:
    """Canonical JSON: keys sorted by code point, no whitespace, JSON escapes only, numbers as written."""
    if isinstance(value, tuple) and value and value[0] == "object":
        pairs = sorted(value[1], key=lambda pair: pair[0])
        return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + canonical(v) for k, v in pairs) + "}"
    if isinstance(value, list):
        return "[" + ",".join(canonical(item) for item in value) + "]"
    if isinstance(value, Number):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    raise TypeError(f"not a JSON value: {value!r}")


def ir_hash_of_text(ir_text: str) -> str:
    """The IR hash of an IR document's text: SHA-256 of the canonical JSON of its program member."""
    document = dict(read_raw(ir_text)[1])
    return hashlib.sha256(canonical(document["program"]).encode("utf-8")).hexdigest()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ----------------------------------------------------------------------------------------------- the client

class ServerExited(Exception):
    """The serve process ended before answering."""


class Serve:
    """One `vecdsl serve` process. Thread-safe: requests from several threads are written one line at a time and
    each caller waits for the response with its id."""

    def __init__(self, command: list[str], log: Path):
        self.log_path = log
        self._log = open(log, "ab")
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._log)
        self._write = threading.Lock()
        self._state = threading.Condition()
        self._responses: dict[Any, dict] = {}
        self._unmatched: list[dict] = []
        self._eof = False
        self._next = 0
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        for raw in self.process.stdout:
            line = raw.decode("utf-8")
            message = json.loads(line)
            with self._state:
                if message.get("id") is None:
                    self._unmatched.append(message)
                else:
                    self._responses[message["id"]] = message
                self._state.notify_all()
        with self._state:
            self._eof = True
            self._state.notify_all()

    def send_line(self, line: str, end: str = "\n") -> None:
        with self._write:
            self.process.stdin.write((line + end).encode("utf-8"))
            self.process.stdin.flush()

    def new_id(self) -> int:
        with self._state:
            self._next += 1
            return self._next

    def call(self, method: str, params: dict | None = None, end: str = "\n", timeout: float = 600) -> dict:
        """Sends a request and returns its response object (with result or error)."""
        request_id = self.new_id()
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        self.send_line(json.dumps(message, ensure_ascii=False), end)
        return self.wait(request_id, timeout)

    def wait(self, request_id: Any, timeout: float = 600) -> dict:
        deadline = time.monotonic() + timeout
        with self._state:
            while request_id not in self._responses:
                if self._eof:
                    raise ServerExited(f"vecdsl serve exited before answering request {request_id}")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"no response to request {request_id} in {timeout} s")
                self._state.wait(remaining)
            return self._responses.pop(request_id)

    def next_unmatched(self, timeout: float = 30) -> dict:
        """The next response without an id (answers to unparsable lines and invalid requests)."""
        deadline = time.monotonic() + timeout
        with self._state:
            while not self._unmatched:
                if self._eof:
                    raise ServerExited("vecdsl serve exited")
                self._state.wait(max(0.0, deadline - time.monotonic()))
                if time.monotonic() >= deadline and not self._unmatched:
                    raise TimeoutError("no response without an id")
            return self._unmatched.pop(0)

    def pending_responses(self) -> int:
        with self._state:
            return len(self._responses) + len(self._unmatched)

    def alive(self) -> bool:
        return self.process.poll() is None

    def kill(self) -> None:
        self.process.kill()
        self.process.wait(timeout=30)
        self._reader.join(timeout=30)
        self._log.close()

    def shutdown(self) -> tuple[dict, int]:
        response = self.call("shutdown")
        code = self.process.wait(timeout=60)
        self._reader.join(timeout=30)
        self._log.close()
        return response, code


def java_major() -> int:
    out = subprocess.run(["java", "-version"], capture_output=True, text=True).stderr
    match = re.search(r'version "(\d+)', out)
    return int(match.group(1)) if match else 0


def vecdsl_command(args: argparse.Namespace) -> list[str]:
    if args.command:
        return args.command.split()
    command = ["java"]
    if java_major() >= 24:
        command.append("--sun-misc-unsafe-memory-access=allow")
    command += args.java_option
    command += ["-jar", str(Path(args.jar).resolve())]
    return command


def log_intervals(log: Path) -> list[tuple[str, str]]:
    """(begin|end, request label) per logged request line, in log order."""
    events = []
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.search(r" (#\d+ \S+.*?) (begin|end)\b", line)
        if match:
            events.append((match.group(2), match.group(1)))
    return events


def serialized(events: list[tuple[str, str]]) -> bool:
    """Whether every request ended before the next one began."""
    open_label = None
    for kind, label in events:
        if kind == "begin":
            if open_label is not None:
                return False
            open_label = label
        else:
            if open_label != label:
                return False
            open_label = None
    return open_label is None


# ----------------------------------------------------------------------------------------------- shared helpers

def run(command: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(command, capture_output=True, cwd=cwd)


def samples(workspace: Path) -> list[Path]:
    folder = workspace / "spec" / "conformance"
    return sorted(path for path in folder.iterdir() if (path / "ir.json").is_file())


def read_text(path: Path) -> str:
    with open(path, encoding="utf-8", newline="") as stream:
        return stream.read()


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as stream:
        stream.write(text)


def targets_of(text: str) -> list[str]:
    match = TARGETS_LINE.search(text)
    if not match:
        return []
    inner = match.group(0).strip()[len("targets"):].strip().strip("[]")
    return [item.strip() for item in inner.split(",") if item.strip()]


def untargeted(text: str) -> str:
    """The program without its targets line (as ci/samples.sh removes it)."""
    return re.sub(r"^targets \[[^\]]*\]\r?\n", "", text, count=1, flags=re.MULTILINE)


def retargeted(text: str, target: str) -> str | None:
    """The program with `targets [t]` and the same line numbers (every target has a vendor id)."""
    if TARGETS_LINE.search(text):
        return TARGETS_LINE.sub(lambda m: f"targets [ {target} ]" + ("\r" if m.group(0).endswith("\r") else ""),
                                text, count=1)
    return SCRIPT_LINE.sub(lambda m: m.group(1) + f" targets [ {target} ]", text, count=1)


def check_lines(output: str, path: str) -> list[dict]:
    """The issues of `vecdsl check` text output for one file, as diagnostics objects."""
    issues = []
    for line in output.splitlines():
        if not line.startswith(path + ":"):
            continue
        rest = line[len(path) + 1:]
        match = re.match(r"(\d+):(\d+): (\w+) (\S+) (.*)$", rest)
        if match:
            issues.append({"severity": match.group(3), "code": None if match.group(4) == "-" else match.group(4),
                           "message": match.group(5), "line": int(match.group(1)), "column": int(match.group(2))})
    return issues


def files_under(folder: Path) -> dict[str, bytes]:
    result = {}
    if folder.is_dir():
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                result[path.relative_to(folder).as_posix()] = path.read_bytes()
    return result


def runtime_file(path: str) -> bool:
    """A runtime library the generators copy next to the program (vecdsl_<v>_runtime.py, vecdsl<V>Runtime.ts,
    <V>Runtime.java); its own checks are not refusals of the generator."""
    return "runtime" in path.rsplit("/", 1)[-1].lower()


def refusal_calls(host: str, files: dict[str, bytes]) -> list[tuple[str, int, str, str]]:
    calls = []
    for path, data in files.items():
        for number, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
            for match in REFUSAL[host].finditer(line):
                calls.append((path, number, ast.literal_eval(match.group(1)), ast.literal_eval(match.group(2))))
    return calls


class Checks:
    def __init__(self) -> None:
        self.passed = 0
        self.failed: list[str] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        if ok:
            self.passed += 1
            print(f"ok    {name}")
        else:
            self.failed.append(name)
            print(f"FAIL  {name}" + (f": {detail}" if detail else ""))
        return ok


# ----------------------------------------------------------------------------------------------- --quick

def quick(args: argparse.Namespace, workspace: Path, command: list[str], out: Path) -> int:
    start = time.monotonic()
    checks = Checks()
    serve_command = command + ["serve"]
    log = out / "serve-quick.log"
    log.unlink(missing_ok=True)
    server = Serve(serve_command, log)
    conformance = workspace / "spec" / "conformance"
    index = workspace / "org.ftn.vecDSL" / "src" / "org" / "ftn" / "vecDSL" / "coverage" / "index"

    # 1 initialize over a CRLF line
    init = server.call("initialize", end="\r\n").get("result") or {}
    targets = init.get("targets", [])
    wrong = [t["id"] for t in targets if not (index / f"{t['id']}.json").is_file()
             or sha256((index / f"{t['id']}.json").read_bytes()) != t["coverageSha256"]]
    checks.check("initialize (CRLF line): 14 targets with the SHA-256 of their coverage index, 3 hosts, language 1.1, "
                 "writes IR 1.1, reads IR 1.0 and 1.1",
                 len(targets) == 14 and not wrong and init.get("hosts") == HOSTS and init.get("language") == "1.1"
                 and init.get("ir", {}).get("writes") == ["1.1"] and init.get("ir", {}).get("reads") == ["1.0", "1.1"],
                 f"{init} wrong: {wrong}")

    # 2 framing: a notification and a blank line get no response, ids are echoed in order
    server.send_line(json.dumps({"jsonrpc": "2.0", "method": "initialize"}))
    server.send_line("")
    response = server.call("coverage", {"target": "duckdb"})
    rows = response.get("result", {}).get("rows", [])
    checks.check("notification and blank line answered by nothing; coverage of duckdb answered with its rows",
                 response.get("id") is not None and len(rows) > 0 and server.pending_responses() == 0,
                 json.dumps(response)[:300])

    # 3 error codes; the process stays up
    server.send_line("{not json")
    parse_error = server.next_unmatched()
    unknown = server.call("frobnicate")
    invalid = server.call("prepare", {"text": "script x", "target": "nowhere"})
    checks.check("invalid line -32700 (id null), unknown method -32601, invalid params -32602, process alive",
                 parse_error.get("error", {}).get("code") == -32700 and parse_error.get("id") is None
                 and unknown.get("error", {}).get("code") == -32601
                 and invalid.get("error", {}).get("code") == -32602 and server.alive(),
                 f"{parse_error} {unknown} {invalid}")

    # 4 prepare of a sample with generate: IR, hash (computed here from ir.json), module and manifest
    sample = conformance / "lancedb_demo"
    text = read_text(sample / "program.vecDSL")
    ir_text = read_text(sample / "ir.json")
    result = server.call("prepare", {"text": text, "target": "lancedb", "host": "python", "generate": True,
                                     "uri": "file:///lancedb_demo.vecDSL"}).get("result") or {}
    module = result.get("module") or {}
    manifest = module.get("manifest") or {}
    listed = {entry["path"]: entry["sha256"] for entry in manifest.get("files", [])}
    actual = {entry["path"]: sha256(entry["content"].encode("utf-8")) for entry in module.get("files", [])}
    checks.check("prepare lancedb_demo for lancedb/python: admitted, IR equals ir.json, irHash equals the hash of "
                 "ir.json computed by this client, manifest lists every file with its SHA-256",
                 result.get("admitted") is True and result.get("ir") == json.loads(ir_text)
                 and result.get("irHash") == ir_hash_of_text(ir_text) and listed == actual and listed
                 and manifest.get("irHash") == result.get("irHash") and manifest.get("lang") == "python",
                 json.dumps({k: result.get(k) for k in ("admitted", "irHash")}))

    # 5 an excluded target
    excluded = server.call("prepare", {"text": text, "target": "qdrant", "host": "python", "generate": True})
    excluded = excluded.get("result") or {}
    checks.check("prepare lancedb_demo for qdrant (excluded by its targets line): admitted false, no module",
                 excluded.get("admitted") is False and "module" not in excluded and excluded.get("refusals") is None)

    # 6 a program with errors: the error diagnostics equal diagnostics.json
    negative = conformance / "wf_recall_one"
    errors = server.call("prepare", {"text": read_text(negative / "program.vecDSL"), "target": "milvus",
                                     "host": "python", "generate": True}).get("result") or {}
    expected = json.loads(read_text(negative / "diagnostics.json"))["diagnostics"]
    got = [d for d in errors.get("diagnostics", []) if d["severity"] == "error"]
    checks.check("prepare of wf_recall_one: errors equal diagnostics.json, no IR, no module",
                 got == expected and errors.get("ir") is None and "module" not in errors, json.dumps(got))

    # 7 a program given as IR: same hash, same program member; the same document labelled IR 1.0 is read too
    from_ir = server.call("prepare", {"ir": json.loads(ir_text), "target": "lancedb"}).get("result") or {}
    as_10 = dict(json.loads(ir_text), **{"vecdsl-ir": "1.0"})
    from_10 = server.call("prepare", {"ir": as_10, "target": "lancedb"}).get("result") or {}
    checks.check("prepare from ir.json, and from it labelled IR 1.0: irHash and IR program equal those of the text",
                 from_ir.get("irHash") == result.get("irHash")
                 and (from_ir.get("ir") or {}).get("program") == json.loads(ir_text)["program"]
                 and from_10.get("irHash") == result.get("irHash") and from_10.get("ir") == from_ir.get("ir"))

    # 8 two clients at once on one process: both answers right, the log shows them one after the other
    answers: dict[str, dict] = {}

    def client(name: str, target: str) -> None:
        answers[name] = server.call("prepare", {"text": text, "target": target, "host": "typescript",
                                                "generate": True})

    untargeted_text = untargeted(text)
    threads = [threading.Thread(target=lambda: client("a", "lancedb")),
               threading.Thread(target=lambda: answers.__setitem__("b", server.call(
                   "prepare", {"text": untargeted_text, "target": "duckdb", "host": "typescript",
                               "generate": True})))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    a = answers.get("a", {}).get("result") or {}
    b = answers.get("b", {}).get("result") or {}
    time.sleep(0.2)
    checks.check("two concurrent clients: both answered (lancedb and duckdb modules), served one after the other",
                 a.get("module", {}).get("manifest", {}).get("target") == "lancedb"
                 and b.get("module", {}).get("manifest", {}).get("target") == "duckdb"
                 and serialized(log_intervals(log)))

    # 9 kill, then a second process serves the next request
    first_pid = server.process.pid
    server.kill()
    server = Serve(serve_command, log)
    again = server.call("initialize").get("result") or {}
    checks.check("after a kill a new process serves the next request",
                 server.process.pid != first_pid and len(again.get("targets", [])) == 14)

    # 10 shutdown
    response, code = server.shutdown()
    checks.check("shutdown: result null, exit status 0", "result" in response and response["result"] is None
                 and code == 0, f"{response} exit {code}")

    elapsed = time.monotonic() - start
    total = checks.passed + len(checks.failed)
    print(f"serve_client --quick: {checks.passed} of {total} checks passed in {elapsed:.1f} s (log {log})")
    return 0 if not checks.failed else 1


# ----------------------------------------------------------------------------------------------- --sweep

def sweep(args: argparse.Namespace, workspace: Path, command: list[str], out: Path) -> int:
    start = time.monotonic()
    work = out / "sweep"
    saved = work / "references.json"
    if not args.reuse:
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
    elif not saved.is_file():
        print(f"--reuse: no {saved}", file=sys.stderr)
        return 2
    vendors = [line for line in (workspace / "ci" / "expected.env").read_text(encoding="utf-8").splitlines()
               if line.startswith("VENDORS=")][0].split("=", 1)[1].strip('"').split()
    known = set()
    for line in (workspace / "ci" / "expected.env").read_text(encoding="utf-8").splitlines():
        if line.startswith("GEN_ALL_KNOWN_FAILURES="):
            known = {tuple(pair.split(":")) for pair in line.split("=", 1)[1].strip('"').split()}

    # programs: every sample as written and without its targets line
    programs = []
    for sample in samples(workspace):
        text = read_text(sample / "program.vecDSL")
        for variant, body in (("original", text), ("untargeted", untargeted(text))):
            if variant == "untargeted" and body == text:
                continue
            path = work / "programs" / variant / f"{sample.name}.vecDSL"
            write_text(path, body)
            programs.append((sample.name, variant, path, body))
    print(f"sweep: {len(programs)} programs ({len(samples(workspace))} samples), {len(vendors)} targets, "
          f"{len(HOSTS)} hosts", flush=True)

    # references: the commands, run as separate processes
    jobs: list[tuple[str, list[str]]] = []
    for name, variant, path, body in programs:
        key = f"{variant}/{name}"
        jobs.append((f"ir {key}", command + ["ir", str(path)]))
        jobs.append((f"hash {key}", command + ["ir", str(path), "--hash"]))
        retarget_folder = work / "retargeted" / variant / name
        for target in vendors:
            jobs.append((f"explain {key} {target}", command + ["explain", str(path), "--target", target, "--json"]))
            again = retargeted(body, target)
            if again is not None:
                write_text(retarget_folder / f"{target}.vecDSL", again)
        jobs.append((f"check {key}", command + ["check", str(retarget_folder)]))
        jobs.append((f"checkjson {key}", command + ["check", "--json", str(path)]))
        admitted_any = targets_of(body)
        for target in vendors:
            admitted = not admitted_any or target in admitted_any
            for host in HOSTS if admitted else HOSTS[:1]:
                folder = work / "gen" / variant / name / target / host
                jobs.append((f"gen {key} {target} {host}", command + [
                    "gen", str(path), "--target", target, "--lang", LANG[host], "-o", str(folder), "--manifest"]))
    references: dict[str, subprocess.CompletedProcess] = {}
    if args.reuse:
        for label, kept in json.loads(saved.read_text(encoding="utf-8")).items():
            references[label] = subprocess.CompletedProcess([], kept["status"], kept["out"].encode("utf-8"), b"")
        missing = [label for label, _ in jobs if label not in references]
        print(f"sweep: {len(references)} reference results reused from {saved}, {len(missing)} missing", flush=True)
        if missing:
            return 2
    else:
        print(f"sweep: {len(jobs)} reference commands on {args.jobs} workers", flush=True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {pool.submit(run, job): label for label, job in jobs}
            for done, future in enumerate(concurrent.futures.as_completed(futures), 1):
                references[futures[future]] = future.result()
                if done % 200 == 0:
                    print(f"  {done} of {len(jobs)} ({time.monotonic() - start:.0f} s)", flush=True)
        saved.write_text(json.dumps({label: {"status": result.returncode, "out": result.stdout.decode("utf-8")}
                                     for label, result in references.items()}), encoding="utf-8")
    reference_seconds = time.monotonic() - start

    # the server: one process for the whole sweep
    log = out / "serve-sweep.log"
    log.unlink(missing_ok=True)
    server = Serve(command + ["serve"], log)
    pid = server.process.pid
    server.call("initialize")
    counts = {key: 0 for key in (
        "requests", "answered", "errors_vi000", "known_failures", "diagnostics_equal", "diagnostics_errors_equal",
        "diagnostics_warnings_equal", "warnings_not_expressible", "ir_equal_command", "ir_equal_conformance",
        "hash_equal_command", "hash_equal_client", "statements_equal", "admitted_equal", "modules", "modules_equal",
        "manifests_equal", "not_admitted", "refusal_entries", "refusal_calls", "refusal_entries_without_statement",
        "runtime_library_calls")}
    per_host = {host: {"entries": 0, "calls": 0} for host in HOSTS}
    mismatches: list[str] = []
    tuples: list[dict] = []
    serve_seconds = 0.0
    for name, variant, path, body in programs:
        key = f"{variant}/{name}"
        ir_ref = references[f"ir {key}"].stdout.decode("utf-8")
        hash_ref = references[f"hash {key}"].stdout.decode("utf-8").strip()
        check_ref = references[f"check {key}"].stdout.decode("utf-8")
        errors_ref = json.loads(references[f"checkjson {key}"].stdout.decode("utf-8"))["diagnostics"]
        conformance_ir = read_text(workspace / "spec" / "conformance" / name / "ir.json")
        for target in vendors:
            explain_ref = json.loads(references[f"explain {key} {target}"].stdout.decode("utf-8"))["statements"]
            retarget_path = str(work / "retargeted" / variant / name / f"{target}.vecDSL")
            warnings_ref = [d for d in check_lines(check_ref, retarget_path) if d["severity"] != "error"]
            for host in HOSTS:
                counts["requests"] += 1
                label = f"{key} {target} {host}"
                began = time.monotonic()
                try:
                    response = server.call("prepare", {"text": body, "target": target, "host": host,
                                                       "generate": True, "uri": path.as_uri()})
                except ServerExited as exc:
                    mismatches.append(f"{label}: {exc}")
                    print(f"FAIL  {label}: {exc}")
                    return finish_sweep(counts, per_host, mismatches, tuples, out, start, False, pid, log, 0, 0)
                serve_seconds += time.monotonic() - began
                gen = references.get(f"gen {key} {target} {host}") or references.get(
                    f"gen {key} {target} {HOSTS[0]}")
                if "error" in response:
                    is_known = (name, target) in known and variant == "untargeted"
                    if response["error"].get("data", {}).get("code") == "VI000":
                        counts["errors_vi000"] += 1
                    if is_known and gen.returncode == 3:
                        counts["known_failures"] += 1
                    else:
                        mismatches.append(f"{label}: error {response['error']} (gen exit {gen.returncode})")
                    continue
                counts["answered"] += 1
                result = response["result"]
                errors = [d for d in result["diagnostics"] if d["severity"] == "error"]
                warnings = [d for d in result["diagnostics"] if d["severity"] != "error"]
                errors_ok = errors == errors_ref
                counts["diagnostics_errors_equal"] += errors_ok
                if warnings_ref is None:
                    counts["warnings_not_expressible"] += 1
                    warnings_ok = True
                else:
                    warnings_ok = warnings == warnings_ref
                    counts["diagnostics_warnings_equal"] += warnings_ok
                counts["diagnostics_equal"] += errors_ok and warnings_ok and warnings_ref is not None
                if not (errors_ok and warnings_ok):
                    mismatches.append(f"{label}: diagnostics differ")
                ir_ok = result["ir"] == json.loads(ir_ref)
                counts["ir_equal_command"] += ir_ok
                if variant == "original":
                    counts["ir_equal_conformance"] += result["ir"] == json.loads(conformance_ir)
                hash_ok = result["irHash"] == hash_ref
                counts["hash_equal_command"] += hash_ok
                counts["hash_equal_client"] += result["irHash"] == ir_hash_of_text(ir_ref)
                statements_ok = result["statements"] == explain_ref
                counts["statements_equal"] += statements_ok
                if not (ir_ok and hash_ok and statements_ok):
                    mismatches.append(f"{label}: ir {ir_ok} hash {hash_ok} statements {statements_ok}")
                folder = work / "gen" / variant / name / target / host
                written = files_under(folder)
                gen_admitted = gen.returncode == 0 and bool(written)
                admitted_ok = result["admitted"] == gen_admitted
                counts["admitted_equal"] += admitted_ok
                if not admitted_ok:
                    mismatches.append(f"{label}: admitted {result['admitted']}, gen exit {gen.returncode}")
                if not result["admitted"]:
                    counts["not_admitted"] += 1
                    if "module" in result:
                        mismatches.append(f"{label}: module for a target that is not admitted")
                    continue
                counts["modules"] += 1
                module = result["module"]
                served = {f["path"]: f["content"].encode("utf-8") for f in module["files"]}
                manifest_ref = written.pop(MANIFEST, None)
                files_ok = served == written
                counts["modules_equal"] += files_ok
                if not files_ok:
                    differ = sorted(p for p in set(served) | set(written) if served.get(p) != written.get(p))
                    mismatches.append(f"{label}: module differs from gen in {differ[:5]}")
                manifest_ok = manifest_ref is not None and json.loads(manifest_ref) == module["manifest"]
                counts["manifests_equal"] += manifest_ok
                if not manifest_ok:
                    mismatches.append(f"{label}: manifest differs from gen --manifest")
                calls = refusal_calls(host, {p: d for p, d in written.items() if not runtime_file(p)})
                counts["runtime_library_calls"] += len(refusal_calls(
                    host, {p: d for p, d in written.items() if runtime_file(p)}))
                entries = result["refusals"]
                counts["refusal_entries"] += len(entries)
                counts["refusal_calls"] += len(calls)
                per_host[host]["entries"] += len(entries)
                per_host[host]["calls"] += len(calls)
                served_calls = sorted((e["path"], e["line"], e["vendor"], e["feature"]) for e in entries)
                if served_calls != sorted(calls):
                    mismatches.append(f"{label}: refusals {len(entries)} entries, {len(calls)} calls in gen output")
                for entry in entries:
                    if entry["statement"] is None:
                        counts["refusal_entries_without_statement"] += 1
                    tuples.append({"variant": variant, "sample": name, "target": target, "host": host,
                                   "statement": entry["statement"], "feature": entry["feature"],
                                   "path": entry["path"], "line": entry["line"]})
        print(f"  {key}: done ({time.monotonic() - start:.0f} s, {counts['requests']} requests)", flush=True)
    alive = server.alive() and server.process.pid == pid
    server.shutdown()
    return finish_sweep(counts, per_host, mismatches, tuples, out, start, alive, pid, log, reference_seconds,
                        serve_seconds)


def finish_sweep(counts, per_host, mismatches, tuples, out, start, alive, pid, log, reference_seconds,
                 serve_seconds) -> int:
    distinct = sorted({(t["sample"], t["target"], t["statement"] or "", t["feature"]) for t in tuples})
    report = {"counts": counts, "perHost": per_host, "oneProcess": alive, "pid": pid,
              "serialized": serialized(log_intervals(log)), "mismatches": mismatches, "refusals": tuples,
              "distinctRefusalTuples": [list(t) for t in distinct],
              "seconds": {"total": round(time.monotonic() - start, 1), "references": round(reference_seconds, 1),
                          "serve": round(serve_seconds, 1)}}
    (out / "sweep-report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for key, value in counts.items():
        print(f"  {key}: {value}")
    for host, numbers in per_host.items():
        print(f"  refusals {host}: {numbers['entries']} entries, {numbers['calls']} calls in the gen output")
    print(f"  distinct (sample, target, statement, feature) tuples: {len(distinct)}")
    print(f"  one serve process for the whole sweep: {alive}; requests served one at a time: "
          f"{report['serialized']}")
    for line in mismatches[:40]:
        print(f"MISMATCH {line}")
    ok = not mismatches and alive and report["serialized"] and counts["requests"] > 0
    print(f"serve_client --sweep: {counts['requests']} requests, {len(mismatches)} mismatches, "
          f"{'passed' if ok else 'FAILED'} in {time.monotonic() - start:.0f} s (report {out / 'sweep-report.json'})")
    return 0 if ok else 1


# ----------------------------------------------------------------------------------------------- main

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--quick", action="store_true")
    mode.add_argument("--sweep", action="store_true")
    parser.add_argument("--jar", help="the vecdsl-cli jar (default: target/vecdsl-cli.jar of vecdsl-cli)")
    parser.add_argument("--command", help="the vecdsl command line instead of java -jar <jar> (words split at spaces)")
    parser.add_argument("--java-option", action="append", default=[], help="an option for java before -jar")
    parser.add_argument("--workspace", help="the repository root (default: the parent of vecdsl-cli)")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 2, help="parallel reference commands (sweep)")
    parser.add_argument("--out", help="folder for logs and the sweep report (default: a new temporary folder)")
    parser.add_argument("--reuse", action="store_true", help="sweep: reuse the reference results kept in --out")
    args = parser.parse_args()
    here = Path(__file__).resolve().parent.parent
    workspace = Path(args.workspace).resolve() if args.workspace else here.parent
    if not (workspace / "spec" / "conformance").is_dir():
        print(f"no spec/conformance under {workspace}; pass --workspace", file=sys.stderr)
        return 2
    if not args.command:
        args.jar = args.jar or str(here / "target" / "vecdsl-cli.jar")
        if not Path(args.jar).is_file():
            print(f"no jar at {args.jar}; build it (mvn -q clean package) or pass --jar", file=sys.stderr)
            return 2
    out = Path(args.out).resolve() if args.out else Path(tempfile.mkdtemp(prefix="serve-client-"))
    out.mkdir(parents=True, exist_ok=True)
    command = vecdsl_command(args)
    return quick(args, workspace, command, out) if args.quick else sweep(args, workspace, command, out)


if __name__ == "__main__":
    sys.exit(main())
