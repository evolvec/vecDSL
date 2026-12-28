"""Where an interpolation of the `vecdsl` tag may stand (EMBEDDING.md, section 9).

A port of vdbc-typescript/tag/src/positions.ts, rule for rule: the tag binds every `${...}` as a parameter, so an
interpolation is allowed exactly where the grammar takes a Literal; anywhere else it is VL001, an error the tag raises
when it runs. Both implementations are tested against fixtures/tag/positions.json, which tools/oracle.mjs of the tag
package records from the toolchain's parser.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SLOT = ""

STATEMENT_KEYWORDS = frozenset({
    "alter", "await-index", "batch-query", "bulk-import", "clone", "compact", "count", "create", "delete", "describe",
    "distance-matrix", "drop", "drop-snapshot", "flush", "generate", "get", "hybrid-search", "insert", "list", "load",
    "migrate-embeddings", "rebuild-index", "recommend", "refresh", "release", "restore", "sample", "scroll", "search",
    "snapshot", "swap-alias", "transaction", "truncate", "update", "upsert", "vector-search",
})
FILTER_OPERATORS = frozenset({
    "eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "like", "prefix", "contains", "contains_any", "contains_all",
    "match", "match_all_terms", "match_any_term", "phrase", "fuzzy", "wildcard", "regex", "contains_text",
})
QUERY_MODES = frozenset({"vector", "sparse_vector", "multi_vector", "text", "id", "image"})
LITERAL_KEYWORDS = frozenset({
    "as-of", "single-prompt", "grouped-task", "from-param", "target", "context", "vs", "example", "origin", "scale",
    "between",
})
VALUE_LIST_KEYWORDS = frozenset({"ids", "positive", "negative"})
_LIMIT_KEYWORDS = frozenset({"cluster-limit", "collection-limit", "field-limit"})
_HEADER_STRING_KEYWORDS = frozenset({"version", "description", "created", "modified"})

_WORD = re.compile(r"\^?[A-Za-z_][A-Za-z0-9_]*(?:-[A-Za-z0-9_]+)*")
_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?")
_NAME_CHAR = re.compile(r"[A-Za-z0-9_]")

REASONS = {
    "string": "inside a string literal; interpolate the whole value instead",
    "comment": "inside a comment",
    "joined": "joined to a name or keyword",
    "header": "in the program header, which takes literals only",
    "position": "in a name, keyword or other non-value position",
}


@dataclass(frozen=True)
class Token:
    kind: str  # word, string, number, punct, slot
    text: str
    start: int
    slot: int = -1


@dataclass(frozen=True)
class Verdict:
    slot: int
    offset: int
    refusal: str | None  # None: a value position; else a key of REASONS


@dataclass
class _Frame:
    bracket: str
    values: bool
    records: bool
    record: bool
    filter: bool = False


def _tokenize(joined: str) -> tuple[list[Token], dict[int, str]]:
    tokens: list[Token] = []
    early: dict[int, str] = {}
    slot = 0
    i = 0
    n = len(joined)
    while i < n:
        c = joined[i]
        if c in " \t\r\n\f":
            i += 1
            continue
        if joined.startswith("//", i):
            j = i + 2
            while j < n and joined[j] != "\n":
                if joined[j] == SLOT:
                    early[slot] = "comment"
                    slot += 1
                j += 1
            i = j
            continue
        if joined.startswith("/*", i):
            j = i + 2
            while j < n and not joined.startswith("*/", j):
                if joined[j] == SLOT:
                    early[slot] = "comment"
                    slot += 1
                j += 1
            i = min(n, j + 2)
            continue
        if c in "\"'":
            j = i + 1
            while j < n and joined[j] != c:
                if joined[j] == SLOT:
                    early[slot] = "string"
                    slot += 1
                if joined[j] == "\\" and j + 1 < n:
                    j += 1
                    if joined[j] == SLOT:
                        early[slot] = "string"
                        slot += 1
                j += 1
            j = min(n, j + 1)
            tokens.append(Token("string", joined[i:j], i))
            i = j
            continue
        if c == SLOT:
            before = joined[i - 1] if i > 0 else ""
            after = joined[i + 1] if i + 1 < n else ""
            if (_NAME_CHAR.match(before) or (before != "" and before in "$^.-") or _NAME_CHAR.match(after)
                    or after == "." or after == SLOT):
                early[slot] = "joined"
            tokens.append(Token("slot", SLOT, i, slot))
            slot += 1
            i += 1
            continue
        word = _WORD.match(joined, i)
        if word is not None:
            tokens.append(Token("word", word.group(0), i))
            i = word.end()
            continue
        number = _NUMBER.match(joined, i)
        if number is not None:
            tokens.append(Token("number", number.group(0), i))
            i = number.end()
            continue
        tokens.append(Token("punct", c, i))
        i += 1
    return tokens, early


def _skip_group(tokens: list[Token], k: int) -> int:
    depth = 0
    for j in range(k, len(tokens)):
        t = tokens[j].text
        if t in "[{(":
            depth += 1
        elif t in "]})":
            depth -= 1
            if depth == 0:
                return j + 1
        elif depth == 0:
            return j
    return len(tokens)


def _skip_literal(tokens: list[Token], k: int) -> int:
    if k >= len(tokens):
        return k
    t = tokens[k].text
    if t == "[":
        return _skip_group(tokens, k)
    if t in ("sparse", "env"):
        return _skip_group(tokens, k + 1)
    if t in ("$", "-"):
        return k + 2
    return k + 1


def header_length(tokens: list[Token]) -> int:
    """The number of tokens of the program header (rule Script up to its parameters)."""
    def text(j: int) -> str | None:
        return tokens[j].text if j < len(tokens) else None

    if text(0) != "script":
        return 0
    k = 2
    while True:
        if k >= len(tokens) or tokens[k].kind != "word":
            return k
        t = tokens[k].text
        if t == "targets":
            k = _skip_group(tokens, k + 1)
        elif t in _HEADER_STRING_KEYWORDS or t == "language":
            k += 2
        elif t == "hint":
            k += 4
        elif t == "provenance":
            k += 7
            if text(k) == "model-hash":
                k += 2
        elif t == "param":
            k += 4
            if text(k) == "=":
                k = _skip_literal(tokens, k + 1)
        else:
            return k


def analyze(joined: str) -> list[Verdict]:
    """One verdict per interpolation (SLOT character) of the joined template text, in order."""
    tokens, early = _tokenize(joined)
    header_end = header_length(tokens)
    verdicts: list[Verdict] = []
    stack: list[_Frame] = []
    state = {"filter": False, "between": False, "decay": False}
    declaration: list[str | None] = [None]

    def text_at(j: int) -> str | None:
        return tokens[j].text if 0 <= j < len(tokens) else None

    def value_at(k: int) -> bool:
        if k == 0:
            return False
        p = tokens[k - 1]
        top = stack[-1] if stack else None
        if p.kind == "punct":
            if p.text == "=":
                kw = tokens[k - 4] if k - 4 >= 0 else None
                return not (kw is not None and kw.kind == "word" and kw.text in _LIMIT_KEYWORDS)
            if p.text in ("[", ","):
                return top is not None and top.bracket == "[" and top.values
            if p.text == ":":
                return top is not None and top.bracket == "{" and top.record
            return False
        if p.kind != "word":
            return False
        w = p.text
        if (state["filter"] or any(frame.filter for frame in stack)) and w in FILTER_OPERATORS:
            return text_at(k - 2) != "length"
        if w == "to":
            return state["between"]
        if w in QUERY_MODES and text_at(k - 2) == "query":
            return True
        if w in LITERAL_KEYWORDS:
            return True
        if w == "offset":
            return state["decay"]
        if w == "default":
            return declaration[0] == "field"
        return False

    for k, t in enumerate(tokens):
        if state["between"] and text_at(k - 2) == "to":
            state["between"] = False
        if t.kind == "slot":
            refusal = early.get(t.slot)
            if refusal is None:
                refusal = "header" if k < header_end else (None if value_at(k) else "position")
            verdicts.append(Verdict(t.slot, t.start, refusal))
            continue
        if t.kind == "word":
            if t.text in STATEMENT_KEYWORDS and k >= header_end:
                state.update(filter=False, between=False, decay=False)
                declaration[0] = None
            if t.text in ("where", "when"):
                state["filter"] = True
            elif t.text == "between":
                state["between"] = True
            elif t.text == "decay":
                state["decay"] = True
            elif t.text in ("field", "vector-field"):
                declaration[0] = "field"
            elif t.text == "partition":
                declaration[0] = "partition"
            continue
        if t.kind == "punct":
            p = tokens[k - 1] if k > 0 else None
            if t.text == "[":
                listed = p is not None and p.kind == "word" and p.text in VALUE_LIST_KEYWORDS
                stack.append(_Frame("[", listed or value_at(k), p is not None and p.text == "values", False))
            elif t.text == "{":
                top = stack[-1] if stack else None
                record = (p is not None and p.text == "set") or (
                    top is not None and top.bracket == "[" and top.records and p is not None and p.text in ("[", ","))
                stack.append(_Frame("{", False, False, record))
            elif t.text == "(":
                # the condition of `within FIELD [collapse KIND [collapse-k N]] ( ... )` is a filter that ends with the bracket
                scope = any(tokens[k - back].kind == "word" and tokens[k - back].text == "within" for back in (2, 4, 6) if k >= back)
                stack.append(_Frame("(", False, False, False, scope))
            elif t.text in "]})" and stack:
                stack.pop()
    seen = {v.slot for v in verdicts}
    for index, refusal in sorted(early.items()):
        if index not in seen:
            verdicts.append(Verdict(index, _slot_offset(joined, index), refusal))
    verdicts.sort(key=lambda v: v.slot)
    return verdicts


def _slot_offset(joined: str, index: int) -> int:
    seen = -1
    for i, ch in enumerate(joined):
        if ch == SLOT:
            seen += 1
            if seen == index:
                return i
    return len(joined)
