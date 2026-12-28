"""Builder TCK fixtures (BUILDERS.md, section 9).

The toolchain is the vecdsl-cli jar: `VECDSL_CLI_JAR`, else `vecdsl-cli/target/vecdsl-cli.jar` of the repository.
Tests that need it are skipped with the reason when neither exists or Java is missing, and the TCK's summary
counts them as not run (the acceptance needs them run).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "org.ftn.vecDSL.tests" / "samples"
STRESS = ROOT / "vecdsl-lint" / "tests" / "data" / "stress.vecDSL"
EXAMPLES = ROOT / "builders" / "python" / "examples" / "samples"
TYPING = Path(__file__).resolve().parent / "typing"

SAMPLE_NAMES = sorted(p.stem for p in SAMPLES.glob("*.vecDSL"))


def target_of(sample: str) -> str:
    return sample.split("_", 1)[0]


def jar() -> Path | None:
    value = os.environ.get("VECDSL_CLI_JAR")
    candidate = Path(value) if value else ROOT / "vecdsl-cli" / "target" / "vecdsl-cli.jar"
    return candidate if candidate.is_file() else None


def java() -> str | None:
    home = os.environ.get("JAVA_HOME")
    if home:
        for name in ("java", "java.exe"):
            exe = Path(home) / "bin" / name
            if exe.is_file():
                return str(exe)
    return shutil.which("java")


def _require_toolchain() -> tuple[str, Path]:
    j, exe = jar(), java()
    if j is None or exe is None:
        pytest.skip("the toolchain is needed: set VECDSL_CLI_JAR to vecdsl-cli.jar and put Java 21 on PATH")
    return exe, j


class Toolchain:
    """`vecdsl serve` over JSON-RPC on standard streams (vecdsl-cli/PROTOCOL.md), one request at a time."""

    def __init__(self, exe: str, jar_path: Path) -> None:
        self.process = subprocess.Popen([exe, "-jar", str(jar_path), "serve"], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.lock = threading.Lock()
        self.ids = 0
        self.info = self.request("initialize")

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.lock:
            self.ids += 1
            message: dict[str, Any] = {"jsonrpc": "2.0", "id": self.ids, "method": method}
            if params is not None:
                message["params"] = params
            assert self.process.stdin and self.process.stdout
            self.process.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
            self.process.stdin.flush()
            answer = json.loads(self.process.stdout.readline())
        if "error" in answer:
            raise RuntimeError(f"toolchain {method}: {answer['error']}")
        return dict(answer["result"])

    def close(self) -> None:
        if self.process.stdin:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.process.kill()


@dataclass
class Parsed:
    """What the text gives: `vecdsl ir` (the export of the samples folder) and `vecdsl ir --hash`."""

    ir: dict[str, Any]
    hash: str


@pytest.fixture(scope="session")
def toolchain() -> Iterator[Toolchain]:
    exe, j = _require_toolchain()
    client = Toolchain(exe, j)
    yield client
    client.close()


@pytest.fixture(scope="session")
def parsed(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Parsed]:
    exe, j = _require_toolchain()
    out = tmp_path_factory.mktemp("ir")
    subprocess.run([exe, "-jar", str(j), "ir", "--export", str(SAMPLES), str(out)], check=True,
                   capture_output=True)

    def hash_of(name: str) -> str:
        done = subprocess.run([exe, "-jar", str(j), "ir", str(SAMPLES / f"{name}.vecDSL"), "--hash"], check=True,
                              capture_output=True, text=True)
        return done.stdout.strip().splitlines()[-1]

    with ThreadPoolExecutor(max_workers=4) as pool:
        hashes = dict(zip(SAMPLE_NAMES, pool.map(hash_of, SAMPLE_NAMES)))
    return {name: Parsed(json.loads((out / f"{name}.json").read_text(encoding="utf-8")), hashes[name])
            for name in SAMPLE_NAMES}


def run_module(path: Path) -> Any:
    """Run a builder module in a fresh namespace and return its `program`."""
    import runpy

    namespace = runpy.run_path(str(path))
    return namespace["program"]


def mypy(*paths: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "mypy", "--strict", "--config-file",
                           str(ROOT / "builders" / "python" / "pyproject.toml"), "--no-error-summary", "--hide-error-context",
                           "--no-color-output", "--show-column-numbers", "--cache-dir", os.devnull,
                           *[str(p) for p in paths]], capture_output=True, text=True, cwd=str(ROOT))
