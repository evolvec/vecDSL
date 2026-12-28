"""Thinness metrics per driver: hand-written lines, shipped runtime lines, share generated, cyclomatic complexity of the
hand-written code, and duplication between the drivers of one host.

Definitions (D38):
- a line counts (NCLOC) when it holds at least one character of code after comments and docstrings are removed; for
  Python a line that belongs only to a docstring (a string expression statement at the start of a module, class or
  function) does not count;
- hand-written lines: NCLOC of the files of model.Driver.hand; runtime lines: NCLOC of model.Driver.runtime;
- share generated: runtime / (runtime + hand);
- cyclomatic complexity (McCabe): per function 1 + decisions. Python counts if, elif, for, while, except, with-less
  boolean operators (each extra operand), conditional expressions, comprehension for and if clauses, match cases and
  assert; TypeScript and Java count if, for, while, case, catch, &&, ||, ?? and the conditional operator. The driver's
  total is the sum over its functions, max is its most complex function;
- duplication: the hand-written code of one host is normalized (comments removed, whitespace collapsed, lines with no
  letter or digit dropped, the vendor's name in any case replaced by VENDOR), and every window of W consecutive
  normalized lines (W = 6) that occurs in two or more drivers of the host marks its lines as duplicated. A driver's
  duplication is the share of its normalized lines that lie in such a window.
"""

from __future__ import annotations

import ast
import hashlib
import io
import re
import statistics
import tokenize
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import functions, lex
from .model import Driver, read

WINDOW = 6


@dataclass
class Metrics:
    driver: str
    host: str
    vendor: str
    placed: bool
    hand_lines: int = 0
    runtime_lines: int = 0
    files: int = 0
    functions: int = 0
    complexity: int = 0
    complexity_max: int = 0
    complexity_max_in: str = ""
    duplicated_lines: int = 0
    normalized_lines: int = 0
    duplicated_with: dict[str, int] = field(default_factory=dict)

    @property
    def share_generated(self) -> float:
        total = self.hand_lines + self.runtime_lines
        return self.runtime_lines / total if total else 0.0

    @property
    def unique_lines(self) -> int:
        """Normalized hand-written lines in no window shared with another driver of the host."""
        return self.normalized_lines - self.duplicated_lines

    @property
    def duplication(self) -> float:
        return self.duplicated_lines / self.normalized_lines if self.normalized_lines else 0.0

    def as_dict(self) -> dict:
        d = asdict(self)
        d["share_generated"] = round(self.share_generated, 4)
        d["duplication"] = round(self.duplication, 4)
        d["unique_lines"] = self.unique_lines
        return d


# ---------------------------------------------------------------- code lines

def python_code_lines(text: str) -> list[tuple[int, str]]:
    """(line number, code with comments removed) of every line that holds code; docstrings are not code."""
    tree = ast.parse(text)
    doc_lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                doc_lines.update(range(body[0].lineno, (body[0].end_lineno or body[0].lineno) + 1))
        # attribute docstrings: a bare string right after an assignment
        if isinstance(node, (ast.Module, ast.ClassDef)):
            for prev, cur in zip(node.body, node.body[1:]):
                if isinstance(prev, (ast.Assign, ast.AnnAssign)) and isinstance(cur, ast.Expr) \
                        and isinstance(cur.value, ast.Constant) and isinstance(cur.value.value, str):
                    doc_lines.update(range(cur.lineno, (cur.end_lineno or cur.lineno) + 1))
    lines: dict[int, list[str]] = defaultdict(list)
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type in (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
                        tokenize.ENDMARKER, tokenize.ENCODING):
            continue
        for number in range(tok.start[0], tok.end[0] + 1):
            if number in doc_lines:
                continue
            value = tok.string if tok.type != tokenize.STRING else '"S"'
            if number == tok.start[0]:
                lines[number].append(value)
            elif tok.type == tokenize.STRING:
                lines[number].append('"S"')
    return sorted((n, " ".join(parts)) for n, parts in lines.items())


def clike_code_lines(text: str, lang: str) -> list[tuple[int, str]]:
    masked = lex.scan(text, lang)
    return [(n, line) for n, line in enumerate(masked.code.split("\n"), start=1) if line.strip()]


def code_lines(path: Path, host: str) -> list[tuple[int, str]]:
    text = read(path)
    if host == "python":
        return python_code_lines(text)
    return clike_code_lines(text, "ts" if host == "typescript" else "java")


# ---------------------------------------------------------------- complexity

class _McCabe(ast.NodeVisitor):
    def __init__(self) -> None:
        self.results: list[tuple[str, int]] = []
        self.stack: list[list] = []

    def _function(self, node) -> None:
        self.stack.append([node.name, 1])
        self.generic_visit(node)
        name, value = self.stack.pop()
        self.results.append((name, value))

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def _add(self, n: int = 1) -> None:
        if self.stack:
            self.stack[-1][1] += n

    def visit_If(self, node):
        self._add()
        self.generic_visit(node)

    def visit_IfExp(self, node):
        self._add()
        self.generic_visit(node)

    def _loop(self, node):
        self._add()
        self.generic_visit(node)

    visit_For = visit_AsyncFor = visit_While = _loop

    def visit_ExceptHandler(self, node):
        self._add()
        self.generic_visit(node)

    def visit_BoolOp(self, node):
        self._add(len(node.values) - 1)
        self.generic_visit(node)

    def visit_comprehension(self, node):
        self._add(1 + len(node.ifs))
        self.generic_visit(node)

    def visit_Assert(self, node):
        self._add()
        self.generic_visit(node)

    def visit_match_case(self, node):
        self._add()
        self.generic_visit(node)


def complexity(path: Path, host: str) -> list[tuple[str, int]]:
    text = read(path)
    if host == "python":
        visitor = _McCabe()
        visitor.visit(ast.parse(text))
        return visitor.results
    lang = "ts" if host == "typescript" else "java"
    return [(f.name, f.complexity) for f in functions.functions(lex.scan(text, lang).code, lang)]


# ---------------------------------------------------------------- duplication

def _normalize(line: str, vendor: str) -> str | None:
    line = re.sub(r"\s+", " ", line).strip()
    if not re.search(r"[A-Za-z0-9]", line):
        return None
    return re.sub(vendor, "VENDOR", line, flags=re.I)


def duplication(drivers: list[Driver], code: dict[str, list[tuple[str, int, str]]]) -> dict[str, tuple[int, int,
                                                                                                        dict[str, int]]]:
    """Per driver key: (duplicated lines, normalized lines, {other driver: lines shared with it})."""
    streams: dict[str, list[tuple[str, int, str]]] = {}
    for d in drivers:
        items = []
        for rel, number, line in code[d.key]:
            norm = _normalize(line, d.vendor)
            if norm is not None:
                items.append((rel, number, norm))
        streams[d.key] = items
    windows: dict[str, set[str]] = defaultdict(set)
    for key, items in streams.items():
        for k in range(len(items) - WINDOW + 1):
            digest = hashlib.sha1("\n".join(i[2] for i in items[k:k + WINDOW]).encode()).hexdigest()
            windows[digest].add(key)
    result = {}
    for key, items in streams.items():
        marked = [False] * len(items)
        shared: dict[str, set[int]] = defaultdict(set)
        for k in range(len(items) - WINDOW + 1):
            digest = hashlib.sha1("\n".join(i[2] for i in items[k:k + WINDOW]).encode()).hexdigest()
            owners = windows[digest]
            if len(owners) > 1:
                for j in range(k, k + WINDOW):
                    marked[j] = True
                for other in owners - {key}:
                    shared[other].update(range(k, k + WINDOW))
        result[key] = (sum(marked), len(items), {o: len(v) for o, v in sorted(shared.items())})
    return result


# ---------------------------------------------------------------- per driver

def measure(drivers: list[Driver]) -> list[Metrics]:
    out: list[Metrics] = []
    code: dict[str, list[tuple[str, int, str]]] = {}
    for d in drivers:
        m = Metrics(d.key, d.host, d.vendor, d.placed, files=len(d.hand))
        lines = []
        for path in d.hand:
            for number, line in code_lines(path, d.host):
                lines.append((d.rel(path), number, line))
            for name, value in complexity(path, d.host):
                m.functions += 1
                m.complexity += value
                if value > m.complexity_max:
                    m.complexity_max, m.complexity_max_in = value, f"{path.name}:{name}"
        m.hand_lines = len(lines)
        m.runtime_lines = sum(len(code_lines(p, d.host)) for p in d.runtime)
        code[d.key] = lines
        out.append(m)
    for host in ("python", "typescript", "java"):
        group = [d for d in drivers if d.host == host]
        for key, (dup, total, shared) in duplication(group, code).items():
            m = next(x for x in out if x.driver == key)
            m.duplicated_lines, m.normalized_lines, m.duplicated_with = dup, total, shared
    return out


def summary(metrics: list[Metrics], host: str, attribute: str) -> dict[str, float]:
    values = [getattr(m, attribute) for m in metrics if m.host == host]
    if not values:
        return {}
    q = statistics.quantiles(values, n=4, method="inclusive") if len(values) > 1 else [values[0]] * 3
    return {"median": statistics.median(values), "q1": q[0], "q3": q[2], "iqr": q[2] - q[0], "min": min(values),
            "max": max(values)}


def outliers(metrics: list[Metrics], host: str, attribute: str) -> list[str]:
    """Drivers above Q3 + 1.5 IQR or below Q1 - 1.5 IQR of their host (Tukey's fences)."""
    s = summary(metrics, host, attribute)
    if not s:
        return []
    high, low = s["q3"] + 1.5 * s["iqr"], s["q1"] - 1.5 * s["iqr"]
    return [m.driver for m in metrics if m.host == host and (getattr(m, attribute) > high or
                                                              getattr(m, attribute) < low)]
