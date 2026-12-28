#!/usr/bin/env python3
"""Start times of the Java core (in-process toolchain) and the Python core (vecdsl serve), for
D16. Each run is a fresh host process: Java, a JVM that loads the core and prepares duckdb_demo (StartTime); Python, an
interpreter that imports vecdsl and prepares it (the toolchain process started on the first prepare). Then a warm
prepare of the same text (a cache hit) and of a changed text (a cache miss, generation included). Every run has a fresh
module cache. Prints the medians of --runs runs and writes the runs as JSON.

  python vdbc-java/tools/start_times.py [--runs 5] [--out vdbc-java/target/start-times.json]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path.cwd()
PYTHON_RUN = r"""
import json, re, sys, time
started = time.monotonic()
from vecdsl import vdbc
from vecdsl._toolchain import BRIDGE
imported = time.monotonic()
vdbc._apply_core_options(None, {"cache.dir": sys.argv[3], "toolchain.jar": sys.argv[4]})
text = open(sys.argv[1], encoding="utf-8").read()
begin = time.monotonic(); vdbc.prepare(text, sys.argv[2]); first = time.monotonic() - begin
begin = time.monotonic(); vdbc.prepare(text, sys.argv[2]); hit = time.monotonic() - begin
begin = time.monotonic(); vdbc.prepare(re.sub(r"script (\w+)", r"script \1Again", text, count=1), sys.argv[2]); miss = time.monotonic() - begin
initialize = (BRIDGE.served[0].end_ns - BRIDGE.served[0].begin_ns) / 1e6 if BRIDGE.served else None
BRIDGE.shutdown()
print(json.dumps({"host": "python", "importMs": (imported - started) * 1000, "firstPrepareMs": first * 1000,
                  "processUptimeAtFirstPrepareMs": (time.monotonic() - started - hit - miss) * 1000,
                  "warmHitMs": hit * 1000, "warmMissMs": miss * 1000}))
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--out", default="vdbc-java/target/start-times.json")
    parser.add_argument("--jar", default=os.environ.get("VECDSL_CLI_JAR", "vecdsl-cli/target/vecdsl-cli.jar"))
    args = parser.parse_args()
    jar = str(Path(args.jar).resolve())
    sep = ";" if os.name == "nt" else ":"
    core = ROOT / "vdbc-java/core/target/vecdsl-driver-0.1.0.jar"
    tools = ROOT / "vdbc-java/tools/target/classes"
    tools.mkdir(parents=True, exist_ok=True)
    subprocess.run(["javac", "--release", "21", "-Xlint:all", "-Werror", "-encoding", "UTF-8", "-cp", str(core), "-d",
                    str(tools), str(ROOT / "vdbc-java/tools/src/org/ftn/vecdsl/vdbc/tools/StartTime.java")], check=True)
    program = str(ROOT / "spec/conformance/duckdb_demo/program.vecDSL")
    runs: dict[str, list[dict[str, float]]] = {"java": [], "python": []}
    for _ in range(args.runs):
        for host in ("java", "python"):
            cache = tempfile.mkdtemp(prefix="vdbc-start-")
            try:
                begin = time.monotonic()
                if host == "java":
                    command = ["java", "-cp", sep.join([str(core), jar, str(tools)]),
                               "org.ftn.vecdsl.vdbc.tools.StartTime", program, "duckdb", cache]
                else:
                    command = [sys.executable, "-c", PYTHON_RUN, program, "duckdb", cache, jar]
                done = subprocess.run(command, capture_output=True, text=True, check=True)
                wall = (time.monotonic() - begin) * 1000
                value = json.loads(done.stdout.strip().splitlines()[-1])
                value["processWallMs"] = wall
                runs[host].append(value)
            finally:
                shutil.rmtree(cache, ignore_errors=True)
    medians = {host: {k: statistics.median(r[k] for r in items if r.get(k) is not None)
                      for k in items[0] if k != "host"} for host, items in runs.items()}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({"runs": runs, "medians": medians}, indent=1), encoding="utf-8")
    for host, values in medians.items():
        print(host + ": " + ", ".join(f"{k} {v:.0f}" if v >= 100 else f"{k} {v:.1f}" for k, v in values.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
