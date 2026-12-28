"""A tokenizer for TypeScript, JavaScript and Java that is exact about comments and literals.

It does not parse: it splits the text into comments, string literals (with template parts and Java text blocks),
identifiers, numbers, regular expression literals and punctuation, which is all the rules of EMBEDDING.md need. A
template's `${...}` expressions are tokenized too; their tokens follow the template token in the list.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Kind(str, Enum):
    COMMENT = "comment"
    STRING = "string"  # '...' or "..."
    TEMPLATE = "template"  # `...`
    TEXT_BLOCK = "textblock"  # Java """..."""
    CHAR = "char"  # Java 'c'
    IDENT = "ident"
    NUMBER = "number"
    REGEX = "regex"
    PUNCT = "punct"


class LexError(Exception):
    """Unterminated comment or template: the file cannot be tokenized reliably."""


@dataclass
class Token:
    kind: Kind
    start: int
    end: int
    text: str
    broken: bool = False  # an unterminated '...' or "..." (ends at the line break)
    parts: list[tuple[int, int]] = field(default_factory=list)  # template: text spans
    exprs: list[tuple[int, int]] = field(default_factory=list)  # template: ${...} spans, braces included
    nested: bool = False  # inside a template expression

    @property
    def is_literal(self) -> bool:
        return self.kind in (Kind.STRING, Kind.TEMPLATE, Kind.TEXT_BLOCK) and not self.broken


_REGEX_AFTER_KEYWORDS = {"return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw", "case", "do",
                         "else", "yield", "await"}
_PUNCT3 = (">>>=", "...", "===", "!==", "**=", "<<=", ">>=", ">>>", "&&=", "||=", "??=")
_PUNCT2 = ("=>", "==", "!=", "<=", ">=", "&&", "||", "??", "?.", "++", "--", "+=", "-=", "*=", "/=", "%=", "&=",
           "|=", "^=", "**", "<<", ">>", "::", "->")


def _ident_start(ch: str) -> bool:
    return ch.isalpha() or ch in "_$" or ord(ch) > 0x7F and ch.isidentifier()


def _ident_part(ch: str) -> bool:
    return ch.isalnum() or ch in "_$" or ord(ch) > 0x7F and ("a" + ch).isidentifier()


class _Lexer:
    def __init__(self, text: str, lang: str) -> None:
        self.text = text
        self.lang = lang  # "ts" or "java"
        self.tokens: list[Token] = []

    def regex_allowed(self, previous: Token | None) -> bool:
        if previous is None:
            return True
        if previous.kind == Kind.PUNCT:
            return previous.text not in (")", "]", "}", "++", "--")
        if previous.kind == Kind.IDENT:
            return previous.text in _REGEX_AFTER_KEYWORDS
        return False

    def run(self, i: int, stop_at_brace: bool, nested: bool) -> int:
        """Tokenizes from `i`; with `stop_at_brace`, returns the offset of the `}` that closes a template expression."""
        text = self.text
        n = len(text)
        depth = 0
        previous: Token | None = None
        while i < n:
            ch = text[i]
            if ch in " \t\r\n\f\v﻿   ":
                i += 1
                continue
            start = i
            nxt = text[i + 1] if i + 1 < n else ""
            if ch == "/" and nxt == "/":
                end = i
                while end < n and text[end] not in "\r\n  ":
                    end += 1
                self.add(Token(Kind.COMMENT, start, end, text[start:end], nested=nested))
                i = end
                continue
            if ch == "/" and nxt == "*":
                end = text.find("*/", i + 2)
                if end < 0:
                    raise LexError(f"unterminated comment at offset {i}")
                self.add(Token(Kind.COMMENT, start, end + 2, text[start:end + 2], nested=nested))
                i = end + 2
                continue
            if i == 0 and ch == "#" and nxt == "!" and self.lang == "ts":
                end = i
                while end < n and text[end] not in "\r\n":
                    end += 1
                self.add(Token(Kind.COMMENT, start, end, text[start:end]))
                i = end
                continue
            token: Token
            if self.lang == "java" and text.startswith('"""', i):
                token = self.text_block(i)
            elif ch == '"' or (ch == "'" and self.lang == "ts"):
                token = self.string(i, ch)
            elif ch == "'" and self.lang == "java":
                token = self.char(i)
            elif ch == "`" and self.lang == "ts":
                token = self.template(i)
            elif _ident_start(ch) or (ch == "\\" and nxt == "u"):
                end = i + 1
                while end < n and (_ident_part(text[end]) or (text[end] == "\\" and text[end + 1:end + 2] == "u")):
                    end += 1
                token = Token(Kind.IDENT, start, end, text[start:end])
            elif ch.isdigit() or (ch == "." and nxt.isdigit()):
                end = i + 1
                while end < n and (text[end].isalnum() or text[end] in "._" or
                                   (text[end] in "+-" and text[end - 1] in "eEpP" and not text[start:start + 2].lower()
                                    .startswith("0x"))):
                    end += 1
                token = Token(Kind.NUMBER, start, end, text[start:end])
            elif ch == "/" and self.lang == "ts" and self.regex_allowed(previous):
                token = self.regex(i)
            else:
                width = 1
                for candidates, size in ((_PUNCT3, 4), (_PUNCT3, 3), (_PUNCT2, 2)):
                    if text[i:i + size] in candidates:
                        width = size
                        break
                token = Token(Kind.PUNCT, start, i + width, text[i:i + width])
                if stop_at_brace:
                    if token.text == "{":
                        depth += 1
                    elif token.text == "}":
                        if depth == 0:
                            return i
                        depth -= 1
            token.nested = nested
            self.add(token)
            previous = token
            i = token.end
        if stop_at_brace:
            raise LexError("unterminated template expression")
        return i

    def add(self, token: Token) -> None:
        self.tokens.append(token)

    def string(self, i: int, quote: str) -> Token:
        text = self.text
        j = i + 1
        n = len(text)
        while j < n:
            ch = text[j]
            if ch == "\\":
                j += 2 if text[j + 1:j + 3] != "\r\n" else 3
                continue
            if ch == quote:
                return Token(Kind.STRING, i, j + 1, text[i:j + 1])
            if ch in "\r\n":
                break
            j += 1
        return Token(Kind.STRING, i, j, text[i:j], broken=True)

    def char(self, i: int) -> Token:
        text = self.text
        j = i + 1
        while j < len(text) and text[j] not in "'\r\n":
            j += 2 if text[j] == "\\" else 1
        end = j + 1 if j < len(text) and text[j] == "'" else j
        return Token(Kind.CHAR, i, end, text[i:end])

    def text_block(self, i: int) -> Token:
        text = self.text
        j = i + 3
        while j < len(text):
            if text[j] == "\\":
                j += 2
                continue
            if text.startswith('"""', j):
                return Token(Kind.TEXT_BLOCK, i, j + 3, text[i:j + 3])
            j += 1
        raise LexError(f"unterminated text block at offset {i}")

    def template(self, i: int) -> Token:
        text = self.text
        token = Token(Kind.TEMPLATE, i, i, "")
        j = i + 1
        part = j
        n = len(text)
        while j < n:
            ch = text[j]
            if ch == "\\":
                j += 2
                continue
            if ch == "`":
                token.parts.append((part, j))
                token.end = j + 1
                token.text = text[i:j + 1]
                return token
            if ch == "$" and text[j + 1:j + 2] == "{":
                token.parts.append((part, j))
                close = self.run(j + 2, True, True)
                token.exprs.append((j, close + 1))
                j = close + 1
                part = j
                continue
            j += 1
        raise LexError(f"unterminated template at offset {i}")

    def regex(self, i: int) -> Token:
        text = self.text
        j = i + 1
        in_class = False
        n = len(text)
        while j < n:
            ch = text[j]
            if ch == "\\":
                j += 2
                continue
            if ch in "\r\n":
                break
            if ch == "[":
                in_class = True
            elif ch == "]":
                in_class = False
            elif ch == "/" and not in_class:
                j += 1
                while j < n and _ident_part(text[j]):
                    j += 1
                return Token(Kind.REGEX, i, j, text[i:j])
            j += 1
        return Token(Kind.PUNCT, i, i + 1, "/")


def tokenize(text: str, lang: str) -> list[Token]:
    """Tokens of a TypeScript/JavaScript (`lang` "ts") or Java (`lang` "java") text, sorted by start."""
    lexer = _Lexer(text, lang)
    lexer.run(0, False, False)
    return sorted(lexer.tokens, key=lambda t: (t.start, t.nested))
