"""Core identity (SPEC 3: the core behaves identically for every vendor): every vendor id that appears in the code of a
core, outside comments, and why it is there.

A grep for vendor names finds comments and documentation; this scan masks comments (and Python docstrings) and reports
every remaining occurrence of a vendor id, in a string literal or in an identifier, with its line. Each occurrence must
match an entry of the justification register (core-vendors.json: host, file, vendor, a pattern of the line, the reason);
an occurrence without one is a finding. The coverage indexes (`_index/*.json`, `index/*.json`) are data the core reads
per target and are not code; they are listed once per host and not scanned.
"""

from __future__ import annotations

import ast
import io
import json
import re
import tokenize
from dataclasses import asdict, dataclass
from pathlib import Path

from . import lex
from .model import VENDORS, cores, read

SDKS = ("psycopg", "pymongo", "opensearchpy", "pymilvus", "chromadb", "qdrant_client", "jedis", "lettuce", "asyncpg",
        "@zilliz", "@qdrant", "@lancedb", "@duckdb", "@elastic", "@opensearch-project", "@weaviate", "@pinecone",
        "io.milvus", "io.qdrant", "co.elastic", "org.opensearch", "io.weaviate", "redis.clients", "org.postgresql",
        "com.mongodb", "org.duckdb", "com.lancedb", "tech.amikos")
PATTERN = re.compile(r"(?i)(?<![a-z])(" + "|".join(list(VENDORS) + [re.escape(s) for s in SDKS]) + r")(?![a-z])")
BRANCH = re.compile(r"\b(vendor|target)\w*(\(\))?\s*(===?|!==?|\.equals\(|\s+(not\s+)?in\s)|"
                    r"switch\s*\(\s*[\w.]*(vendor|target)|(===?|!==?)\s*[\w.]*(vendor|target)\b|"
                    r"equals\(\s*[\w.]*(vendor|target)", re.I)
"""A comparison or switch on a value named vendor or target: where vendor-specific behavior would be keyed."""


@dataclass
class Occurrence:
    host: str
    file: str
    line: int
    vendor: str
    kind: str
    """"string" (a vendor id or SDK name inside a literal), "code" (in an identifier), "branch" (a comparison on a
    value named vendor or target; vendor is then "*")."""
    text: str
    reason: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def _python_masked(text: str) -> tuple[list[str], list[set[int]]]:
    """Per line: the code with comments and docstrings removed, and the columns that lie inside a string literal."""
    tree = ast.parse(text)
    doc: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                doc.update(range(body[0].lineno, (body[0].end_lineno or body[0].lineno) + 1))
        if isinstance(node, (ast.Module, ast.ClassDef)):
            for prev, cur in zip(node.body, node.body[1:]):
                if isinstance(prev, (ast.Assign, ast.AnnAssign)) and isinstance(cur, ast.Expr) \
                        and isinstance(cur.value, ast.Constant) and isinstance(cur.value.value, str):
                    doc.update(range(cur.lineno, (cur.end_lineno or cur.lineno) + 1))
    lines = text.split("\n")
    out = [list(line) for line in lines]
    strings: list[set[int]] = [set() for _ in lines]
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        (r1, c1), (r2, c2) = tok.start, tok.end
        if tok.type == tokenize.COMMENT or (tok.type == tokenize.STRING and r1 in doc):
            for r in range(r1, r2 + 1):
                a = c1 if r == r1 else 0
                b = c2 if r == r2 else len(lines[r - 1])
                for c in range(a, b):
                    out[r - 1][c] = " "
        elif tok.type == tokenize.STRING or getattr(tokenize, "FSTRING_MIDDLE", -1) == tok.type:
            for r in range(r1, r2 + 1):
                a = c1 if r == r1 else 0
                b = c2 if r == r2 else len(lines[r - 1])
                strings[r - 1].update(range(a, b))
    return ["".join(o) for o in out], strings


def scan(repo: Path) -> list[Occurrence]:
    found: list[Occurrence] = []
    for core in cores(repo):
        for path in core.files:
            text = read(path)
            rel = path.relative_to(repo).as_posix()
            if core.host == "python":
                masked_lines, string_cols = _python_masked(text)
            else:
                lang = "ts" if core.host == "typescript" else "java"
                m = lex.scan(text, lang)
                # put the literal text back so that vendor ids in strings are seen, comments stay blank
                chars = list(m.code)
                cols: set[int] = set()
                for start, end, _value in m.strings:
                    for k in range(start, end):
                        chars[k] = text[k]
                        cols.add(k)
                restored = "".join(chars)
                masked_lines = restored.split("\n")
                string_cols = []
                offset = 0
                for line in masked_lines:
                    string_cols.append({k - offset for k in range(offset, offset + len(line)) if k in cols})
                    offset += len(line) + 1
            for number, line in enumerate(masked_lines, start=1):
                for hit in BRANCH.finditer(line):
                    found.append(Occurrence(core.host, rel, number, "*", "branch",
                                            text.split("\n")[number - 1].strip()[:200]))
                for hit in PATTERN.finditer(line):
                    kind = "string" if hit.start() in string_cols[number - 1] else "code"
                    found.append(Occurrence(core.host, rel, number, hit.group(1).lower(), kind,
                                            text.split("\n")[number - 1].strip()[:200]))
    return found


def load_register(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return json.loads(read(path))["justified"]


def apply_register(found: list[Occurrence], register: list[dict]) -> list[dict]:
    used = [False] * len(register)
    for occ in found:
        for k, entry in enumerate(register):
            if entry["host"] != occ.host or not re.search(entry["file"], occ.file):
                continue
            if entry.get("vendor", "*") not in ("*", occ.vendor):
                continue
            if not re.search(entry["line"], occ.text):
                continue
            occ.reason = entry["reason"]
            used[k] = True
            break
    return [e for k, e in enumerate(register) if not used[k]]
