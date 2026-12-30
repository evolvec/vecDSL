#!/usr/bin/env python3
"""The clean-machine check of the packaged distributions (VDBC D19).

Usage (from the repository root, with the Python that creates the venv):

  python vdbc-python/toolchain/tools/install_test.py --dist <folder of the built wheels> \
      [--toolchain-wheel <vecdsl_toolchain-...whl>] [--venv <folder>]

A new venv; then, with no JAVA_HOME, no VECDSL_CLI_JAR and every PATH folder that holds a `java` removed:
`pip install` of the core with its duckdb extra, the DuckDB driver and the toolchain wheel, an assertion that no `java`
can be found from the venv, and the tutorial of vdbc-python/core/README.md (its first Python block) run as written, from
the repository root. Each wheel is named by its file, because pip may take a published package of the same version from
PyPI instead. Without --toolchain-wheel it runs the JDK case instead (java from the PATH, the jar from
VECDSL_CLI_JAR) and says so. Exit 0 when the tutorial printed hits."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
README = ROOT / "vdbc-python" / "core" / "README.md"

PROBE = r"""
import json, os, shutil, sys
from vecdsl import _toolchain
settings = _toolchain.Settings() if hasattr(_toolchain, "Settings") else None
command, origin = _toolchain.resolve_command(settings) if settings is not None else (None, None)
try:
    import vecdsl_toolchain
    bundled = vecdsl_toolchain.__file__
except ImportError:
    bundled = None
print(json.dumps({"java": shutil.which("java"), "JAVA_HOME": os.environ.get("JAVA_HOME"), "bundled": bundled,
                  "origin": origin, "python": sys.version.split()[0]}))
"""


def tutorial() -> str:
    text = README.read_text(encoding="utf-8")
    match = re.search(r"```python\n(.*?)```", text, re.S)
    if match is None:
        raise SystemExit(f"no Python block in {README}")
    return match.group(1)


def built(dist: Path, name: str) -> Path:
    """The wheel of the project in the folder; exactly one, so that the test installs what was just built."""
    wheels = sorted(dist.resolve().glob(f"{name}-*.whl"))
    if len(wheels) != 1:
        raise SystemExit(f"{len(wheels)} wheels of {name} in {dist}, expected 1")
    return wheels[0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dist", type=Path, required=True)
    parser.add_argument("--toolchain-wheel", type=Path, default=None)
    parser.add_argument("--venv", type=Path, default=None)
    args = parser.parse_args()
    venv = args.venv or Path(tempfile.mkdtemp(prefix="vecdsl-install-")) / "venv"
    if venv.exists():
        shutil.rmtree(venv)
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    env = {k: v for k, v in os.environ.items() if k not in ("JAVA_HOME", "VECDSL_CLI_JAR", "PYTHONPATH",
                                                             "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS")}
    if args.toolchain_wheel is not None:
        folders = env.get("PATH", "").split(os.pathsep)
        kept = [f for f in folders if f and not any(Path(f, n).exists() for n in ("java", "java.exe"))]
        env["PATH"] = os.pathsep.join(kept)
        print(f"PATH without java: {len(folders) - len(kept)} of {len(folders)} folders removed")
    else:
        if not os.environ.get("VECDSL_CLI_JAR"):
            raise SystemExit("the JDK case needs VECDSL_CLI_JAR")
        env["VECDSL_CLI_JAR"] = os.environ["VECDSL_CLI_JAR"]
        print("JDK case: no toolchain wheel; java from the PATH, the jar from VECDSL_CLI_JAR")
    install = [str(python), "-m", "pip", "install", "-q", f"{built(args.dist, 'vecdsl')}[duckdb]",
               str(built(args.dist, "vecdsl_driver_duckdb"))]
    if args.toolchain_wheel is not None:
        install.append(str(args.toolchain_wheel.resolve()))
    subprocess.run(install, check=True, env=env)
    listed = subprocess.run([str(python), "-m", "pip", "list"], check=True, env=env, capture_output=True, text=True)
    print("\n".join(l for l in listed.stdout.splitlines() if l.lower().startswith(("vecdsl", "duckdb "))))
    probe = subprocess.run([str(python), "-c", PROBE], check=True, env=env, capture_output=True, text=True, cwd=ROOT)
    print(probe.stdout.strip())
    if args.toolchain_wheel is not None and ('"java": null' not in probe.stdout or '"JAVA_HOME": null' not in probe.stdout):
        raise SystemExit("a java is reachable from the clean venv")
    cache = Path(tempfile.mkdtemp(prefix="vecdsl-install-cache-"))
    env["XDG_CACHE_HOME"] = str(cache)
    env["LOCALAPPDATA"] = str(cache)
    result = subprocess.run([str(python), "-c", tutorial()], env=env, capture_output=True, text=True, cwd=ROOT,
                            timeout=600)
    print(result.stdout.strip())
    if result.returncode != 0:
        print(result.stderr[-3000:], file=sys.stderr)
        raise SystemExit(f"the README tutorial failed (exit {result.returncode})")
    hits = [line for line in result.stdout.splitlines() if line.strip()]
    if not hits:
        raise SystemExit("the README tutorial printed no hit")
    if args.toolchain_wheel is not None:
        # the toolchain process outlives the tutorial's Python by the time it takes to see the closed pipe and dump the
        # archive (about 2 s), so the check waits up to 60 s for the file
        archive = subprocess.run([str(python), "-c", "import time, vecdsl_toolchain as t\np = t.archive_path()\n"
                                  "end = time.monotonic() + 60\nwhile not p.is_file() and time.monotonic() < end:\n"
                                  "    time.sleep(0.5)\nprint(p.name, p.is_file())"],
                                 env=env, capture_output=True, text=True, check=True)
        print(f"AppCDS archive after the first start: {archive.stdout.strip()}")
    print(f"install test passed: {'bundled runtime, no JDK' if args.toolchain_wheel else 'JDK case'}; "
          f"the README tutorial printed {len(hits)} hits")
    return 0


if __name__ == "__main__":
    sys.exit(main())
