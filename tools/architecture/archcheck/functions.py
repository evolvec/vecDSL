"""Functions and methods of TypeScript and Java source, found on masked code (lex.scan), for the cyclomatic complexity
of the metrics and for the names the rule checks give their findings.

A function is a block `{...}` whose header, the code between the previous `;`, `{` or `}` and the block, ends in a
parameter list (with an optional return type or throws clause) or in an arrow `=>` (TypeScript) or `->` (Java), and does
not start with a control keyword. Decisions inside a nested function count for the nested one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import lex

CONTROL = {"if", "for", "while", "switch", "catch", "synchronized", "with", "do", "else", "try", "finally", "return",
           "new", "throw", "case", "default", "static"}
DECISION = {
    "ts": re.compile(r"\b(if|for|while|case|catch)\b|&&|\|\||\?\?(?!=)|(?<![?.])\?(?![.?:)\],=])"),
    "java": re.compile(r"\b(if|for|while|case|catch)\b|&&|\|\||(?<![<,?])(?<![<,]\s)\?(?!\s*(extends|super)\b)(?![>,])"),
}


@dataclass
class Function:
    name: str
    start: int
    end: int
    decisions: int = 0

    @property
    def complexity(self) -> int:
        return 1 + self.decisions


def _header(code: str, brace: int) -> str:
    """The code before a block back to the previous statement end; a brace pair inside the header (a TypeScript object
    type as a return type or parameter type, `): { a: number } | null {`) is part of it."""
    k = brace - 1
    level = 0
    while k >= 0:
        ch = code[k]
        if ch in ")]":
            level += 1
        elif ch in "([":
            level -= 1
        elif level == 0 and ch == "}":
            depth, j = 0, k
            while j >= 0:
                if code[j] == "}":
                    depth += 1
                elif code[j] == "{":
                    depth -= 1
                    if depth == 0:
                        break
                j -= 1
            before = code[:j].rstrip()
            if j > 0 and before and before[-1] in ":|&<,(":
                k = j - 1
                continue
            break
        elif level == 0 and ch in ";{":
            break
        k -= 1
    return code[k + 1:brace]


def functions(code: str, lang: str) -> list[Function]:
    found: list[Function] = []
    for k, ch in enumerate(code):
        if ch != "{":
            continue
        header = _header(code, k).strip()
        if not header or header[-1] in ":<|&,(=?[!" or re.search(r"\b(as|satisfies|extends|implements|"
                                                                 r"interface|type|class|enum)\b[^()]*$", header):
            continue  # an object or type literal, or a type body, not a block of code
        arrow = header.endswith("=>") if lang == "ts" else header.endswith("->")
        name = None
        if arrow:
            m = re.search(r"([\w$]+)\s*(?::[^=]*)?=\s*(?:async\s+)?(?:\([^)]*\)|[\w$]+)\s*(?::[^=]*)?=>\s*$", header)
            name = m.group(1) if m else "<lambda>"
        else:
            ret = r"(?::[\s\S]+?)?" if lang == "ts" else ""
            m = re.search(r"([\w$]+)\s*(?:<[^()]*>)?\s*\((?:[^()]|\([^()]*\))*\)\s*" + ret +
                          r"\s*(?:throws\s+[\w.,\s]+)?$", header)
            if m is None:
                continue
            name = m.group(1)
            first = re.match(r"[\w$]+", header)
            if name in CONTROL or (first and first.group(0) in CONTROL - {"static", "new", "synchronized", "default"}):
                continue
            if re.search(r"\bnew\s+[\w$.<>]+\s*\((?:[^()]|\([^()]*\))*\)\s*$", header):
                name = "<anonymous>"
        found.append(Function(name, k, lex.matching_brace(code, k)))
    pattern = DECISION[lang]
    for m in pattern.finditer(code):
        owner = None
        for f in found:
            if f.start < m.start() < f.end and (owner is None or f.start > owner.start):
                owner = f
        if owner is not None:
            owner.decisions += 1
    return found


def enclosing(code: str, lang: str, offset: int, cache: dict | None = None) -> str:
    key = id(code)
    if cache is not None and key in cache:
        fs = cache[key]
    else:
        fs = functions(code, lang)
        if cache is not None:
            cache[key] = fs
    best = None
    for f in fs:
        if f.start < offset < f.end and (best is None or f.start > best.start) and not f.name.startswith("<"):
            best = f
    return best.name if best else "<module>"
