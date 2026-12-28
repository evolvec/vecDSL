"""Paths, the corpus, JSON writing, canonical JSON and the vecdsl command line, shared by the runner and the tools."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

KIT = Path(__file__).resolve().parent.parent
ROOT = KIT.parent
KIT_VERSION = "vdbc-tck/0.1"
VDBC_VERSION = "0.1"

CONFORMANCE = "spec/conformance"
INDEX_DIR = "org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/index"
TRACEABILITY = "vdbc/TRACEABILITY.md"
CHECKS_MD = "vdbc-tck/CHECKS.md"
HOSTS = ("python", "typescript", "java")

_TARGETS_LINE = re.compile(r"^targets\s*\[([^\]]*)\]\s*$")


def rel(path: Path, root: Path = ROOT) -> str:
    """The path relative to the repository root, with forward slashes."""
    return path.resolve().relative_to(root.resolve()).as_posix()


def vendors(root: Path = ROOT) -> list[str]:
    """The fourteen targets: the vendor ids that have a coverage index, in name order."""
    return sorted(p.stem for p in (root / INDEX_DIR).glob("*.json"))


@dataclass(frozen=True)
class Program:
    """A program of the conformance corpus."""

    name: str
    folder: Path

    @property
    def program(self) -> Path:
        return self.folder / "program.vecDSL"

    @property
    def ir(self) -> Path | None:
        path = self.folder / "ir.json"
        return path if path.is_file() else None

    @property
    def diagnostics(self) -> Path:
        return self.folder / "diagnostics.json"

    @property
    def valid(self) -> bool:
        return self.ir is not None


def corpus(root: Path = ROOT) -> list[Program]:
    """Every program of spec/conformance (samples with an IR, rejected programs without), in name order."""
    return [
        Program(p.name, p)
        for p in sorted((root / CONFORMANCE).iterdir())
        if p.is_dir() and (p / "program.vecDSL").is_file()
    ]


def read_text(path: Path) -> str:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return handle.read()


def targets_of(text: str) -> list[str]:
    """The vendor ids of the program's `targets [...]` line, empty when it writes none."""
    for line in text.splitlines():
        match = _TARGETS_LINE.match(line.strip())
        if match:
            return [t.strip() for t in match.group(1).split(",") if t.strip()]
    return []


def with_targets(text: str, target: str | None) -> str:
    """The program text with its targets line replaced by `targets [ t ]` (or blanked when target is None).

    Line numbers are kept: an existing targets line is replaced in place; a program without one gets the clause at the
    end of its `script` line.
    """
    lines = text.splitlines(keepends=True)
    clause = f"targets [ {target} ]" if target is not None else ""
    for i, line in enumerate(lines):
        body = line.rstrip("\r\n")
        if _TARGETS_LINE.match(body.strip()):
            lines[i] = clause + line[len(body):]
            return "".join(lines)
    if target is None:
        return text
    for i, line in enumerate(lines):
        body = line.rstrip("\r\n")
        if body.startswith("script "):
            lines[i] = f"{body} {clause}" + line[len(body):]
            return "".join(lines)
    raise ValueError("program has no script line")


def _scalar(value: Any) -> bool:
    return not isinstance(value, (dict, list)) or (isinstance(value, list) and all(_scalar(v) for v in value)
                                                  and len(value) <= 8)


def _dump(value: Any, indent: int) -> str:
    pad = "  " * (indent + 1)
    if isinstance(value, dict) and value and not all(_scalar(v) for v in value.values()):
        items = [f"{pad}{json.dumps(k, ensure_ascii=False)}: {_dump(v, indent + 1)}" for k, v in value.items()]
        return "{\n" + ",\n".join(items) + "\n" + "  " * indent + "}"
    if isinstance(value, list) and value and not all(_scalar(v) for v in value):
        items = [pad + _dump(v, indent + 1) for v in value]
        return "[\n" + ",\n".join(items) + "\n" + "  " * indent + "]"
    return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))


def dump(value: Any) -> str:
    """The kit's file form of a JSON value: two-space indent, an object or list of scalars on one line, UTF-8
    characters, LF, a final newline."""
    return _dump(value, 0) + "\n"


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(dump(value))


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


class _Number:
    """A JSON number kept as its text, so that canonical JSON writes it as the toolchain wrote it."""

    def __init__(self, text: str) -> None:
        self.text = text


def _canonical(value: Any) -> str:
    if isinstance(value, _Number):
        return value.text
    if isinstance(value, dict):
        items = sorted(value.items(), key=lambda kv: kv[0])
        return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + _canonical(v) for k, v in items) + "}"
    if isinstance(value, list):
        return "[" + ",".join(_canonical(v) for v in value) + "]"
    return json.dumps(value, ensure_ascii=False)


def canonical_number(text: str) -> str:
    """A number in the canonical form of SEMANTICS.md N14: integral values below 10^15 without a fraction, others in
    the shortest form that reads back to the same double."""
    number = Decimal(text)
    if number == number.to_integral_value() and abs(number) < Decimal(10) ** 15:
        return str(int(number))
    return repr(float(text))


def canonical_json(text: str) -> bytes:
    """Canonical JSON of a JSON text: keys sorted by code point, no whitespace, UTF-8, numbers per N14."""
    value = json.loads(
        text,
        parse_int=lambda s: _Number(canonical_number(s)),
        parse_float=lambda s: _Number(canonical_number(s)),
    )
    return _canonical(value).encode("utf-8")


def ir_hash(ir_document_text: str) -> str:
    """The IR hash: SHA-256 hex of the canonical JSON of the IR body (the `program` member)."""
    document = json.loads(ir_document_text)
    body = json.dumps(document["program"], ensure_ascii=False)
    return hashlib.sha256(canonical_json(body)).hexdigest()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def vecdsl_command(jar: str | None, override: str | None = None) -> list[str]:
    """The vecdsl command line: `override` (words), else VECDSL from the environment, else java -jar <jar>, with the
    option the launchers pass from Java 24 on (JEP 498)."""
    words = override or os.environ.get("VECDSL")
    if words:
        return words.split()
    if not jar:
        raise SystemExit("name the vecdsl-cli jar with --jar, or set VECDSL")
    java = shutil.which("java")
    if java is None:
        raise SystemExit("no java on the PATH")
    command = [java]
    version = subprocess.run([java, "-version"], capture_output=True, text=True, check=False).stderr
    match = re.search(r'version "(\d+)', version)
    if match and int(match.group(1)) >= 24:
        command.append("--sun-misc-unsafe-memory-access=allow")
    command += ["-jar", str(Path(jar).resolve())]
    return command


@dataclass
class Run:
    status: int
    stdout: str
    stderr: str


def run(command: list[str], *args: str, cwd: Path = ROOT) -> Run:
    process = subprocess.run(
        [*command, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=False
    )
    return Run(process.returncode, process.stdout, process.stderr)
