#!/usr/bin/env python3
"""Platform linter of the repository's scripts and tools (decision D35).

Encodes the platform contract of docs/internals/platforms.md: each rule is a class of bug that only a Windows run shows, not Linux
CI. Bash is read with a small quote-aware parser (logical lines, command substitutions, heredocs skipped, a taint
analysis of POSIX path variables); Python with ast; JavaScript with patterns.

  python ci/lint_scripts.py                         lint the repository (ci/, every tool, test and script); exit 1
                                                    on an error that is neither marked nor in the baseline
  python ci/lint_scripts.py --audit DIR [DIR ...]   lint script folders outside the repository: every
                                                    <name>/tools/** file and the bash blocks of <name>/*.md;
                                                    a report, exit 0
  python ci/lint_scripts.py --list-rules            the rules
  python ci/lint_scripts.py FILE ...                lint the named files only (classed by their path)

Options: --root DIR (default: the parent of ci/), --baseline FILE (default ci/lint_scripts_baseline.jsonl),
--json FILE (every finding, for the report), --markdown FILE (the audit table).

A finding is accepted on its line with a comment "platform-ok: PLn <reason>" on that line or the line above, or by an
entry of the baseline (rule, path, the stripped source line, reason). Standard library only; Python 3.10 or later.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import re
import subprocess
import sys
import warnings
from dataclasses import asdict, dataclass
from pathlib import Path

RULES: dict[str, str] = {
    "PL1": "a POSIX path (from $ROOT, $PWD, pwd, dirname, mktemp, $HOME, /tmp, /c/...) handed to a Windows-native tool "
           "(python, node, npm, java, javac, mvn, docker, curl) where MSYS_NO_PATHCONV may be 1; use native, pwd -W or "
           "cygpath -m",
    "PL2": "curl writes to /dev/null by an option (curl.exe opens it as a file on Windows); use -s and > /dev/null",
    "PL3": "shutil.rmtree without onexc/onerror: a read-only file (the JDK's classes.jsa, .git objects) stops it on "
           "Windows",
    "PL4": "rmtree onexc= without a sys.version_info gate: onexc exists from Python 3.12, the tools support 3.10",
    "PL5": "text-mode write without newline=: Python writes CRLF on Windows",
    "PL6": "odd number of apostrophes inside a ${NAME?...}, ${NAME:-...} expansion: bash waits for a closing quote",
    "PL7": "JVM folder lib/server named without bin/server: the JVM library is in bin/server on Windows",
    "PL8": "carriage return in a file that must be LF",
    "PL9": "python3 or bash spawned by name: python3 is the Microsoft Store stub on Windows, and a program started "
           "from Python, Node or Java finds System32\\bash.exe (WSL) before Git's",
    "PL10": "a venv's bin/python without the Scripts/python.exe of Windows",
    "PL11": "a shell script with a shebang that no eol=lf attribute of .gitattributes covers",
    "PL12": "import.meta.url .pathname is /C:/... on Windows; use fileURLToPath",
    "PL13": "a repository path longer than 150 characters: with a checkout folder it passes Windows' MAX_PATH (260)",
}
MAX_PATH_CHARS = 150
WARNING_RULES = {"PL3w"}

NATIVE_TOOLS = {"python", "python3", "py", "pip", "pip3", "node", "npm", "npx", "java", "javac", "javap", "jar",
                "jshell", "jlink", "mvn", "mvnw", "docker", "curl", "tsc", "pytest", "uv", "vecdsl"}
NATIVE_VAR = re.compile(r"(?i)(python|^py$|_py$|^py_|pip|^node|^java|^jdk_?java|mvn|^curl)")
PREFIX_WORDS = {"if", "then", "else", "elif", "while", "until", "do", "!", "{", "time", "exec", "command", "nohup",
                "builtin", "env", "xargs"}
NOT_COMMANDS = {"fi", "done", "esac", "}", "in", ";;"}
TAINT_SEEDS = {"HOME", "PWD", "OLDPWD", "TMPDIR", "TMP", "TEMP", "0", "BASH_SOURCE"}
NAME = r"[A-Za-z_][A-Za-z0-9_]*"
ASSIGN = re.compile(rf"^({NAME})(\[[^\]]*\])?(\+?)=(.*)$", re.S)
LITERAL_POSIX = re.compile(r"(?:^|[=:;,])(/tmp(?:/|$)|/[c-z]/|/dev/null(?:$|[^\w]))")
REDIRECT = re.compile(r"^(\d*|&)(>>?|<<<|<>|<)$")
REDIRECT_JOINED = re.compile(r"^(\d*|&)?(>>?|<<<|<|>&|<&)\S+$")

# CR is allowed in these (PL8), each for a reason
CRLF_ALLOWED: list[tuple[str, str]] = [
    ("*.cmd", "cmd.exe scripts"), ("*.bat", "cmd.exe scripts"), ("*.ps1", "PowerShell reads both"),
    ("*/.classpath", "Eclipse metadata"), ("*/.project", "Eclipse metadata"), ("*/.settings/*", "Eclipse metadata"),
    ("*/META-INF/MANIFEST.MF", "Eclipse metadata"), ("*/build.properties", "Eclipse metadata"),
    ("*/plugin.xml", "Eclipse metadata"), ("*.launch", "Eclipse metadata"), ("*/model/generated/*", "EMF output"),
    ("org.ftn.vecDSL*/src/*", "written by Eclipse and Xtext"), ("org.ftn.vecDSL*/xtend-gen/*", "Xtend output"),
    ("org.ftn.vecDSL*/src-gen/*", "Xtext output"), ("spec/*.xtext", "the grammar as Eclipse saved it"),
    ("vecdsl-mcp/src/vecdsl_mcp/data/*.xtext", "a byte copy of spec/VecDSL-1.1.xtext"),
    ("spec/csv/*.csv", "exported by Excel, read with the csv module"),
    ("vecdsl-lint/fixtures/*/crlf*", "deliberate CRLF fixture"), ("vecdsl-lint/fixtures/*/Crlf*", "deliberate CRLF fixture"),
    ("vecdsl-lint/tests/data/stress.vecDSL", "deliberate CRLF fixture"),
]
SKIP_DIRS = {".git", "node_modules", "target", "build", "dist", "out", "out-test", "__pycache__", ".work", ".venv",
             ".vscode-test", ".mypy_cache", ".pytest_cache", "work", "_stage"}
SKIP_PATHS = ["org.ftn.vecDSL.tests/generated/*", "org.ftn.vecDSL.tests/samples/generated/*", "coverage-site/site/*",
              "vscode-vecdsl/server/*", "*/bin/*", "*/test-bin/*", "*.egg-info/*", "*-artifacts/*", "* outputs/*",
               ".venv*"]
KEEP_PATHS = ["vecdsl-cli/bin/*", "vecdsl-lsp/bin/*"]
BINARY_EXT = {".jar", ".zip", ".tgz", ".gz", ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".class", ".vsix", ".ico",
              ".woff", ".woff2", ".ttf", ".db", ".parquet", ".lance", ".npy", ".bin", ".so", ".dll", ".exe", ".xlsx",
              ".docx", ".pptx", ".jsa", ".arrow", ".whl", ".pyc"}
TEXT_EXT_LF_ONLY = {".sh", ".env", ".bash"}


@dataclass
class Finding:
    rule: str
    path: str
    line: int
    text: str
    detail: str
    accepted: str = ""   # "", "marked", "baseline: <reason>"
    facing: str = ""     # audit only: "external" (an external document or a tool one names) or "cloud"

    @property
    def severity(self) -> str:
        return "warning" if self.rule in WARNING_RULES else "error"


# ----------------------------------------------------------------------------------------------------------- bash
@dataclass
class Word:
    raw: str
    pos: int


@dataclass
class Command:
    words: list[Word]
    line: int


class BashFile:
    """One shell file (or one bash block of a document): logical lines, commands, path taint, conversion scope."""

    def __init__(self, text: str, path: str, line_offset: int = 0, sources: dict[str, "BashFile"] | None = None,
                 file_path: Path | None = None, start_scope: str = "maybe") -> None:
        self.text = text.replace("\r\n", "\n")
        self.path = path
        self.line_offset = line_offset
        self.file_path = file_path
        self.sources = sources if sources is not None else {}
        self.start_scope = start_scope
        self.lines = self.text.split("\n")
        self.logical = self._logical_lines()
        self.commands: list[tuple[Command, int]] = []   # (command, depth): depth > 0 inside $( )
        for start, body in self.logical:
            self._parse(body, start, 0)
        self.tainted, self.sanitized = self._taint()

    # logical lines: newlines outside quotes, $( ) and heredoc bodies; comments removed
    def _logical_lines(self) -> list[tuple[int, str]]:
        text = self.text
        out: list[tuple[int, str]] = []
        i, n, line = 0, len(text), 1
        buf: list[str] = []
        start = 1
        depth = 0           # $( ) and ( ) nesting
        quote = ""          # "'" or '"'
        heredocs: list[tuple[str, bool]] = []
        while i < n:
            c = text[i]
            if quote == "'":
                buf.append(c)
                if c == "'":
                    quote = ""
                if c == "\n":
                    line += 1
                i += 1
                continue
            if c == "\\" and i + 1 < n:
                if text[i + 1] == "\n":
                    buf.append("  ")
                    i += 2
                    line += 1
                    continue
                buf.append(text[i:i + 2])
                i += 2
                continue
            if quote == '"':
                buf.append(c)
                if c == '"':
                    quote = ""
                    i += 1
                    continue
                if c == "$" and text[i + 1:i + 2] == "(":
                    j = self._balanced(text, i + 2)
                    seg = text[i + 1:j]
                    buf.append(seg)
                    line += seg.count("\n")
                    i = j
                    continue
                if c == "\n":
                    line += 1
                i += 1
                continue
            if c == "#" and (not buf or buf[-1][-1:] in (" ", "\t", ";", "(", "&", "|", "\n")):
                while i < n and text[i] != "\n":
                    i += 1
                continue
            if c in "'\"":
                quote = c
                buf.append(c)
                i += 1
                continue
            if c == "(":
                depth += 1
            elif c == ")" and depth > 0:
                depth -= 1
            elif c == "<" and text[i:i + 2] == "<<" and text[i:i + 3] != "<<<" and (i == 0 or text[i - 1] != "<"):
                m = re.match(r"<<(-?)\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2", text[i:])
                if m:
                    heredocs.append((m.group(3), m.group(1) == "-"))
            if c == "\n":
                line += 1
                if depth == 0:
                    body = "".join(buf)
                    if body.strip():
                        out.append((start, body))
                    buf = []
                    # skip heredoc bodies
                    while heredocs and i + 1 < n:
                        term, strip = heredocs.pop(0)
                        j = i + 1
                        while j < n:
                            k = text.find("\n", j)
                            k = n if k < 0 else k
                            row = text[j:k]
                            line += 1
                            if (row.lstrip("\t") if strip else row) == term:
                                j = k
                                break
                            j = k + 1
                        i = j
                    start = line
                    i += 1
                    continue
            buf.append(c)
            i += 1
        body = "".join(buf)
        if body.strip():
            out.append((start, body))
        return out

    @staticmethod
    def _balanced(text: str, i: int) -> int:
        """Index just past the ")" closing the "(" at text[i - 1]."""
        depth, quote, n = 1, "", len(text)
        while i < n:
            c = text[i]
            if quote == "'":
                if c == "'":
                    quote = ""
            elif c == "\\":
                i += 1
            elif quote == '"':
                if c == '"':
                    quote = ""
                elif c == "$" and text[i + 1:i + 2] == "(":
                    i = BashFile._balanced(text, i + 2) - 1
            elif c in "'\"":
                quote = c
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    return i + 1
            i += 1
        return n

    def _tokens(self, text: str) -> list[tuple[str, str, int]]:
        """("w", raw, pos) words and ("o", op, pos) operators of one logical line."""
        toks: list[tuple[str, str, int]] = []
        i, n = 0, len(text)
        cur: list[str] = []
        cur_pos = 0

        def flush() -> None:
            nonlocal cur
            if cur:
                toks.append(("w", "".join(cur), cur_pos))
                cur = []

        while i < n:
            c = text[i]
            if c in " \t\n":
                flush()
                i += 1
                continue
            if not cur:
                cur_pos = i
            if c == "\\":
                cur.append(text[i:i + 2])
                i += 2
                continue
            if c == "'":
                j = text.find("'", i + 1)
                j = n - 1 if j < 0 else j
                cur.append(text[i:j + 1])
                i = j + 1
                continue
            if c == '"':
                j = i + 1
                while j < n and text[j] != '"':
                    if text[j] == "\\":
                        j += 2
                        continue
                    if text[j] == "$" and text[j + 1:j + 2] == "(":
                        j = self._balanced(text, j + 2)
                        continue
                    if text[j] == "`":
                        k = text.find("`", j + 1)
                        j = n if k < 0 else k + 1
                        continue
                    j += 1
                cur.append(text[i:j + 1])
                i = j + 1
                continue
            if c == "$" and text[i + 1:i + 2] == "(":
                j = self._balanced(text, i + 2)
                cur.append(text[i:j])
                i = j
                continue
            if c in "<>" and text[i + 1:i + 2] == "(" and not cur:
                j = self._balanced(text, i + 2)
                cur.append(text[i:j])
                i = j
                continue
            if c == "`":
                j = text.find("`", i + 1)
                j = n - 1 if j < 0 else j
                cur.append(text[i:j + 1])
                i = j + 1
                continue
            if c == "(" and cur and "".join(cur).endswith("="):
                j = self._balanced(text, i + 1)
                cur.append(text[i:j])
                i = j
                continue
            two = text[i:i + 2]
            if two in ("&&", "||", ";;"):
                flush()
                toks.append(("o", two, i))
                i += 2
                continue
            if c == "&" and (("".join(cur)).endswith(">") or text[i + 1:i + 2] == ">"):
                cur.append(c)
                i += 1
                continue
            if c in ";|&()":
                flush()
                toks.append(("o", c, i))
                i += 1
                continue
            cur.append(c)
            i += 1
        flush()
        return toks

    def _line_of(self, start: int, body: str, pos: int) -> int:
        return start + body.count("\n", 0, pos) + self.line_offset

    def _parse(self, body: str, start: int, depth: int) -> None:
        words: list[Word] = []
        for kind, raw, pos in self._tokens(body):
            if kind == "o":
                if words:
                    self.commands.append((Command(words, self._line_of(start, body, words[0].pos)), depth))
                words = []
                continue
            words.append(Word(raw, pos))
            for inner, offset in self._substitutions(raw):
                self._parse(inner, self._line_of(start, body, pos + offset) - self.line_offset, depth + 1)
        if words:
            self.commands.append((Command(words, self._line_of(start, body, words[0].pos)), depth))

    def _substitutions(self, raw: str) -> list[tuple[str, int]]:
        out: list[tuple[str, int]] = []
        i, n, quote = 0, len(raw), ""
        while i < n:
            c = raw[i]
            if quote == "'":
                if c == "'":
                    quote = ""
            elif c == "\\":
                i += 1
            elif c == "'" and quote != '"':
                quote = "'"
            elif c == '"':
                quote = "" if quote == '"' else '"'
            elif (c == "$" or (c in "<>" and i == 0)) and raw[i + 1:i + 2] == "(":
                if raw[i + 2:i + 3] == "(":   # $(( arithmetic ))
                    i = self._balanced(raw, i + 2)
                    continue
                j = self._balanced(raw, i + 2)
                out.append((raw[i + 2:j - 1], i + 2))
                i = j
                continue
            i += 1
        return out

    # ------------------------------------------------------------------ taint
    def _sourced(self, cmd: Command) -> "BashFile | None":
        w = [unquote(x.raw) for x in cmd.words]
        if not w or w[0] not in ("source", ".") or len(w) < 2:
            return None
        target = w[1]
        if self.file_path is None:
            return None
        name = target.rsplit("/", 1)[-1]
        candidate = self.file_path.parent / name
        if not candidate.is_file():
            return None
        key = str(candidate.resolve())
        if key not in self.sources:
            self.sources[key] = None  # type: ignore[assignment]
            self.sources[key] = BashFile(candidate.read_text(encoding="utf-8", errors="replace"), name,
                                         sources=self.sources, file_path=candidate)
        return self.sources[key]

    def _assignments(self) -> list[tuple[str, str]]:
        found: list[tuple[str, str]] = []
        for cmd, _ in self.commands:
            words = [w.raw for w in cmd.words]
            if words and words[0] in ("local", "export", "declare", "readonly", "typeset"):
                words = [x for x in words[1:] if not x.startswith("-")]
            elif words and unquote(words[0]) == "for" and len(words) >= 3 and words[2] == "in":
                found.append((words[1], " ".join(words[3:])))
                continue
            while words and unquote(words[0]) in PREFIX_WORDS:
                words = words[1:]
            for raw in words:
                m = ASSIGN.match(raw)
                if not m:
                    break
                found.append((m.group(1), m.group(4)))
        return found

    def _taint(self) -> tuple[set[str], set[str]]:
        tainted = set(TAINT_SEEDS)
        sanitized: set[str] = set()
        for cmd, _ in self.commands:
            src = self._sourced(cmd)
            if src is not None:
                tainted |= src.tainted
                sanitized |= src.sanitized
        assignments = self._assignments()
        for name, value in assignments:
            if is_sanitizer_value(value):
                sanitized.add(name)
        tainted -= sanitized
        changed = True
        while changed:
            changed = False
            for name, value in assignments:
                if name in tainted or name in sanitized:
                    continue
                if word_taint(value, tainted) is not None:
                    tainted.add(name)
                    changed = True
        return tainted, sanitized

    # ------------------------------------------------------------------ checks
    def check(self) -> list[Finding]:
        findings: list[Finding] = []
        scope = self.start_scope
        venv_file = "Scripts/python" in self.text or "Scripts\\python" in self.text or "Scripts/pip" in self.text
        for cmd, depth in self.commands:
            words = cmd.words
            raws = [w.raw for w in words]
            plain = [unquote(r) for r in raws]
            for r in raws:
                if re.search(r"\$\{?\w+\}?(/[^\s\"'/]+)*/bin/(python|pip)", r) and not venv_file:
                    findings.append(self._finding("PL10", cmd, r, "no Scripts/python.exe alternative in the file"))
            # scope changes
            if self._sourced(cmd) is not None and plain[1].endswith("lib.sh"):
                scope = "on"
            if plain and plain[0] == "unset" and "MSYS_NO_PATHCONV" in plain[1:]:
                scope = "on"
            prefix_off = False
            i = 0
            if plain and plain[0] in ("export", "declare", "readonly", "local"):
                for r in raws[1:]:
                    m = ASSIGN.match(r)
                    if m and m.group(1) == "MSYS_NO_PATHCONV":
                        scope = "off" if unquote(m.group(4)) not in ("", "0") else "on"
                    elif m and m.group(1) != "PATH" and plain[0] == "export" and scope != "on":
                        bad = word_taint(m.group(4), self.tainted)
                        if bad:
                            findings.append(self._finding("PL1", cmd, r, f"exported {m.group(1)} holds {bad}"))
                continue
            env_assign: list[str] = []
            while i < len(raws):
                m = ASSIGN.match(raws[i])
                if not m:
                    break
                if m.group(1) == "MSYS_NO_PATHCONV":
                    if i == len(raws) - 1 or all(ASSIGN.match(x) for x in raws[i:]):
                        scope = "off" if unquote(m.group(4)) not in ("", "0") else "on"
                    else:
                        prefix_off = unquote(m.group(4)) not in ("", "0")
                else:
                    env_assign.append(raws[i])
                i += 1
            while i < len(raws) and (plain[i] in PREFIX_WORDS or (plain[i] == "timeout" and i + 1 < len(raws))):
                i += 2 if plain[i] == "timeout" else 1
            if i >= len(raws) or plain[i] in NOT_COMMANDS:
                continue
            tool_raw, tool = raws[i], plain[i]
            args = raws[i + 1:]
            base = tool.replace("\\", "/").rsplit("/", 1)[-1].lower()
            base = base[:-4] if base.endswith(".exe") else base
            if base == "python3" and not tool.startswith("$"):
                findings.append(self._finding("PL9", cmd, tool_raw, "python3 by name (use $PYTHON)"))
            if base == "curl":
                bad = curl_devnull(args)
                if bad:
                    findings.append(self._finding("PL2", cmd, bad, "curl option writes to /dev/null"))
            native = base in NATIVE_TOOLS or bool(re.fullmatch(r"\$\{?(" + NAME + r")(\[@\])?\}?", tool) and
                                                  NATIVE_VAR.search(re.sub(r"[${}\[\]@]", "", tool))) \
                or tool in ("${VECDSL_CMD[@]}",)
            if not native or not (scope != "on" or prefix_off):
                continue
            if tool in ("vecdsl", "${VECDSL_CMD[@]}") and "VECDSL_CMD" in self.tainted and scope == "off":
                findings.append(self._finding("PL1", cmd, tool_raw, "VECDSL_CMD holds a POSIX jar path"))
            for a in env_assign:
                m = ASSIGN.match(a)
                assert m
                bad = word_taint(m.group(4), self.tainted)
                if bad and m.group(1) != "PATH":
                    findings.append(self._finding("PL1", cmd, a, f"{m.group(1)} given {bad} for {tool}"))
            skip_next = False
            for a in args:
                if skip_next:
                    skip_next = False
                    continue
                if REDIRECT.match(a):
                    skip_next = True
                    continue
                if REDIRECT_JOINED.match(a):
                    continue
                bad = word_taint(a, self.tainted)
                if bad and not (base == "curl" and bad == "/dev/null"):
                    findings.append(self._finding("PL1", cmd, a, f"{bad} handed to {base}"))
        return findings

    def _finding(self, rule: str, cmd: Command, snippet: str, detail: str) -> Finding:
        line = cmd.line
        local = line - self.line_offset
        text = self.lines[local - 1].strip() if 0 < local <= len(self.lines) else snippet
        for k in range(local, min(local + 30, len(self.lines) + 1)):   # the physical line holding the snippet
            if snippet.strip() and snippet.strip()[:40] in self.lines[k - 1]:
                line, text = k + self.line_offset, self.lines[k - 1].strip()
                break
        return Finding(rule, self.path, line, text, detail)


def unquote(raw: str) -> str:
    out, i, n, quote = [], 0, len(raw), ""
    while i < n:
        c = raw[i]
        if quote == "'":
            if c == "'":
                quote = ""
            else:
                out.append(c)
        elif c == "\\" and i + 1 < n:
            out.append(raw[i + 1])
            i += 1
        elif c == "'" and quote != '"':
            quote = "'"
        elif c == '"':
            quote = "" if quote == '"' else '"'
        else:
            out.append(c)
        i += 1
    return "".join(out)


def _last_command(inner: str) -> str:
    parts = re.split(r"&&|\|\||;|\|", inner)
    return parts[-1].strip().strip("{} ").strip() if parts else ""


def classify_substitution(inner: str, tainted: set[str]) -> str:
    """"safe" (a native path), "taint" (a POSIX path), or "neutral"."""
    s = inner.strip()
    if re.search(r"\bpwd\s+-W\b", s):
        return "safe"
    if re.match(r"(native|cygpath)\b", s):
        return "safe"
    last = _last_command(s)
    head = last.split()[0] if last.split() else ""
    if head == "pwd" or head in ("dirname", "mktemp", "realpath") or last.startswith("readlink -f"):
        return "taint"
    if head in ("ls", "find", "echo", "printf") and word_taint(last, tainted, top=False):
        return "taint"
    return "neutral"


def is_sanitizer_value(value: str) -> bool:
    v = value.strip()
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        v = v[1:-1]
    if v.startswith("$(") and BashFile._balanced(v, 2) == len(v):
        return classify_substitution(v[2:-1], set()) == "safe"
    return False


def word_taint(raw: str, tainted: set[str], top: bool = True) -> str | None:
    """What makes the word a POSIX path ("$ROOT", "$(pwd)", "/tmp/..."), or None."""
    text, lit, i, n, quote = [], [], 0, len(raw), ""
    while i < n:
        c = raw[i]
        if quote == "'":
            if c == "'":
                quote = ""
            else:
                lit.append(c)
            i += 1
            continue
        if c == "\\":
            lit.append(raw[i + 1:i + 2])
            i += 2
            continue
        if c == "'" and quote != '"':
            quote = "'"
            i += 1
            continue
        if c == '"':
            quote = "" if quote == '"' else '"'
            i += 1
            continue
        if c == "$" and raw[i + 1:i + 2] == "(":
            if raw[i + 2:i + 3] == "(":
                i = BashFile._balanced(raw, i + 2)
                continue
            j = BashFile._balanced(raw, i + 2)
            kind = classify_substitution(raw[i + 2:j - 1], tainted)
            if kind == "taint":
                return "$(" + raw[i + 2:j - 1].strip()[:40] + ")"
            text.append(" ")
            lit.append(" ")
            i = j
            continue
        if c == "`":
            j = raw.find("`", i + 1)
            j = n - 1 if j < 0 else j
            if classify_substitution(raw[i + 1:j], tainted) == "taint":
                return raw[i:j + 1]
            i = j + 1
            continue
        text.append(c)
        lit.append(c)
        i += 1
    flat = "".join(text)
    for m in re.finditer(r"\$\{?(" + NAME + r"|[0-9])", flat):
        if m.group(1) in tainted:
            return "$" + m.group(1)
    if top:
        m = LITERAL_POSIX.search("".join(lit))
        if m:
            return m.group(1).rstrip("/") if m.group(1) != "/dev/null" else "/dev/null"
    return None


def curl_devnull(args: list[str]) -> str | None:
    file_opts_long = {"--output", "--dump-header", "--cookie-jar", "--trace", "--trace-ascii", "--stderr"}
    file_opts_short = set("oDc")
    plain = [unquote(a) for a in args]
    for k, a in enumerate(plain):
        nxt = plain[k + 1] if k + 1 < len(plain) else ""
        if a in file_opts_long and nxt == "/dev/null":
            return f"{a} {nxt}"
        if any(a == f"{o}=/dev/null" for o in file_opts_long):
            return a
        if re.fullmatch(r"-[A-Za-z]+", a) and a[-1] in file_opts_short and nxt == "/dev/null":
            return f"{a} {nxt}"
        m = re.fullmatch(r"-([A-Za-z]*?)([oDc])(/dev/null)", a)
        if m:
            return a
    return None


def param_quote_findings(text: str, path: str, line_offset: int = 0) -> list[Finding]:
    """PL6: ${NAME?word} and the like whose word holds an odd number of apostrophes."""
    out = []
    lines = text.split("\n")
    for m in re.finditer(r"\$\{(" + NAME + r"|[0-9]+)(:?[?=+-])", text):
        i, depth, n = m.end(), 1, len(text)
        while i < n and depth:
            if text[i] == "\\":
                i += 2
                continue
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
            elif text[i] == "\n":
                break
            i += 1
        word = text[m.end():i - 1]
        stripped = re.sub(r"\\.", "", word)
        if stripped.count("'") % 2 == 1:
            line = text.count("\n", 0, m.start()) + 1
            out.append(Finding("PL6", path, line + line_offset, lines[line - 1].strip(),
                               f"{m.group(0)}...}} has an odd number of apostrophes"))
    return out


# ----------------------------------------------------------------------------------------------------------- python
SUBPROCESS_CALLS = {"run", "Popen", "call", "check_call", "check_output"}
NON_TEXT_OPENERS = {"os", "gzip", "bz2", "lzma", "tarfile", "zipfile", "webbrowser", "dbm", "shelve", "wave", "tempfile"}


def python_findings(text: str, path: str, klass: str) -> list[Finding]:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except SyntaxError as error:
        return [Finding("PL0", path, error.lineno or 1, "", f"not parsed: {error.msg}")]
    lines = text.splitlines()
    out: list[Finding] = []
    rmtree_names = {"rmtree"} if re.search(r"from\s+shutil\s+import[^\n]*\brmtree\b", text) else set()
    has_version_gate = "version_info" in text

    def add(rule: str, node: ast.AST, detail: str) -> None:
        line = getattr(node, "lineno", 1)
        out.append(Finding(rule, path, line, lines[line - 1].strip() if line <= len(lines) else "", detail))

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        kw = {k.arg for k in node.keywords}
        # PL3, PL4
        is_rmtree = (isinstance(func, ast.Attribute) and func.attr == "rmtree" and isinstance(func.value, ast.Name)
                     and func.value.id == "shutil") or (isinstance(func, ast.Name) and func.id in rmtree_names)
        if is_rmtree:
            ignore = any(k.arg == "ignore_errors" and isinstance(k.value, ast.Constant) and k.value.value is True
                         for k in node.keywords) or (len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)
                                                     and node.args[1].value is True)
            if not ({"onexc", "onerror"} & kw) and None not in kw and len(node.args) < 3:
                if ignore:
                    add("PL3w", node, "ignore_errors=True leaves read-only files behind on Windows (best-effort only)")
                else:
                    add("PL3", node, "no onexc/onerror")
            if "onexc" in kw and not has_version_gate:
                add("PL4", node, "onexc without a sys.version_info gate")
        # PL5
        if klass in ("ci", "tool"):
            mode = None
            if isinstance(func, ast.Name) and func.id == "open":
                mode = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "mode"), None)
                mode = mode if mode is not None else ast.Constant("r")
            elif isinstance(func, ast.Attribute) and func.attr == "open" and not (
                    isinstance(func.value, ast.Name) and func.value.id in NON_TEXT_OPENERS):
                if isinstance(func.value, ast.Name) and func.value.id in ("io", "codecs"):
                    mode = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "mode"), None)
                else:
                    mode = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "mode"), None)
            if isinstance(mode, ast.Constant) and isinstance(mode.value, str) and \
                    any(ch in mode.value for ch in "wax+") and "b" not in mode.value and "newline" not in kw:
                add("PL5", node, f"open mode {mode.value!r} without newline=")
            if isinstance(func, ast.Attribute) and func.attr == "write_text" and "newline" not in kw:
                add("PL5", node, "write_text without newline=")
        # PL9
        is_spawn = (isinstance(func, ast.Attribute) and func.attr in SUBPROCESS_CALLS and isinstance(func.value, ast.Name)
                    and func.value.id == "subprocess") or (isinstance(func, ast.Name) and func.id in SUBPROCESS_CALLS)
        if is_spawn and node.args:
            first = node.args[0]
            head = None
            if isinstance(first, (ast.List, ast.Tuple)) and first.elts and isinstance(first.elts[0], ast.Constant):
                head = first.elts[0].value
            elif isinstance(first, ast.Constant) and isinstance(first.value, str):
                head = first.value.split(" ", 1)[0]
            if head in ("python3", "bash", "sh"):
                add("PL9", node, f"{head!r} spawned by name (sys.executable; a bash found by a full path)")
    return out


# ----------------------------------------------------------------------------------------------------------- generic
JVM_LIB = re.compile(r"lib[/\\]+server(?![\w.])|[\"']lib[\"'][\s,/]+[\"']server[\"']")
JVM_BIN = re.compile(r"bin[/\\]+server(?![\w.])|[\"']bin[\"'][\s,/]+[\"']server[\"']")


def jvm_findings(text: str, path: str) -> list[Finding]:
    if not JVM_LIB.search(text) or JVM_BIN.search(text):
        return []
    lines = text.split("\n")
    return [Finding("PL7", path, k + 1, row.strip(), "lib/server without bin/server")
            for k, row in enumerate(lines) if JVM_LIB.search(row)]


def js_findings(text: str, path: str) -> list[Finding]:
    out = []
    for k, row in enumerate(text.split("\n")):
        if re.search(r"import\.meta\.url\s*\)?\s*\.pathname", row):
            out.append(Finding("PL12", path, k + 1, row.strip(), "use fileURLToPath(import.meta.url)"))
        if re.search(r"\b(spawn|spawnSync|execFile|execFileSync)\(\s*[\"'](python3|bash)[\"']", row):
            out.append(Finding("PL9", path, k + 1, row.strip(), "python3 or bash spawned by name"))
    return out


def crlf_findings(data: bytes, path: str) -> list[Finding]:
    if b"\r" not in data:
        return []
    lines = data.split(b"\n")
    count = sum(1 for row in lines if row.endswith(b"\r"))
    first = next(k for k, row in enumerate(lines) if b"\r" in row)
    return [Finding("PL8", path, first + 1, lines[first].decode("utf-8", "replace").strip(),
                    f"{count} of {len(lines)} lines end with CR")]


def markdown_bash_blocks(text: str) -> list[tuple[int, str]]:
    blocks, lines, k = [], text.split("\n"), 0
    while k < len(lines):
        m = re.match(r"^\s*```\s*(bash|sh|shell|console)?\s*$", lines[k])
        if m and m.group(1):
            start, body = k + 1, []
            k += 1
            while k < len(lines) and not re.match(r"^\s*```", lines[k]):
                body.append(lines[k])
                k += 1
            blocks.append((start, "\n".join(body)))
        elif m:   # an unlabelled fence: skip its body
            k += 1
            while k < len(lines) and not re.match(r"^\s*```", lines[k]):
                k += 1
        k += 1
    return blocks


def gitattributes_lf(root: Path) -> list[str]:
    path = root / ".gitattributes"
    if not path.is_file():
        return []
    patterns = []
    for row in path.read_text(encoding="utf-8").splitlines():
        parts = row.split()
        if len(parts) >= 2 and not row.lstrip().startswith("#") and "eol=lf" in parts[1:]:
            patterns.append(parts[0])
    return patterns


# ----------------------------------------------------------------------------------------------------------- driver
def classify(rel: str) -> str:
    """ci, tool, test, src (a package's code), or external (a local output folder)."""
    if re.search(r"(?:^|/)[^/]+ outputs/", rel):
        return "external"
    if rel.startswith("ci/") or rel.startswith(".github/"):
        return "ci"
    parts = rel.split("/")
    name = parts[-1]
    if "tests" in parts or "test" in parts or name.startswith("test_") or name.endswith("_test.py") or \
            ".test." in name:
        return "test"
    if "tools" in parts or "scripts" in parts or name.endswith(".sh") or rel.startswith("vdbc-tck/") or \
            rel.startswith("builders/generator/") or "spikes" in parts:
        return "tool"
    return "src"


def lint_text(rel: str, data: bytes, root: Path, sources: dict, lf_patterns: list[str], file_path: Path | None,
              crlf: bool = True) -> list[Finding]:
    text = data.decode("utf-8", errors="replace")
    klass = classify(rel)
    suffix = Path(rel).suffix.lower()
    out: list[Finding] = []
    if crlf and b"\r" in data and not any(fnmatch.fnmatchcase(rel, g) for g, _ in CRLF_ALLOWED):
        out += crlf_findings(data, rel)
    if suffix in (".sh", ".bash") or (not suffix and text.startswith("#!") and "sh" in text.split("\n", 1)[0]):
        bash = BashFile(text, rel, sources=sources, file_path=file_path)
        out += bash.check()
        out += param_quote_findings(bash.text, rel)
        if text.startswith("#!") and not any(fnmatch.fnmatchcase(Path(rel).name, p) or fnmatch.fnmatchcase(rel, p)
                                             for p in lf_patterns) and klass != "external":
            out.append(Finding("PL11", rel, 1, text.split("\n", 1)[0], "no eol=lf attribute covers it"))
    elif suffix == ".py":
        out += python_findings(text, rel, klass)
    elif suffix in (".mjs", ".js", ".cjs", ".ts", ".mts"):
        out += js_findings(text, rel)
    elif suffix == ".md" and klass == "external":
        for start, body in markdown_bash_blocks(text):
            bash = BashFile(body, rel, line_offset=start, sources=sources)
            out += [f for f in bash.check() if f.rule in ("PL1", "PL2", "PL9")]
            out += param_quote_findings(body, rel, start)
    if suffix in (".sh", ".py", ".mjs", ".js", ".ts", ".java", ".md", ".ps1", ".cmd") or klass == "external":
        out += jvm_findings(text, rel)
    return out


def marked(f: Finding, lines: list[str]) -> bool:
    rule = f.rule.rstrip("w")
    for k in (f.line - 1, f.line - 2):
        if not 0 <= k < len(lines):
            continue
        if k == f.line - 2 and not lines[k].lstrip().startswith(("#", "//")):
            continue
        if re.search(r"platform-ok:\s*" + rule + r"\b", lines[k]):
            return True
    return False


def _skipped(rel: str) -> bool:
    """A path the linter does not read: SKIP_DIRS and SKIP_PATHS, KEEP_PATHS excepted."""
    if any(part in SKIP_DIRS or part.startswith(".venv") for part in rel.split("/")[:-1]):
        return True
    return any(fnmatch.fnmatchcase(rel, g) for g in SKIP_PATHS) and not any(fnmatch.fnmatchcase(rel, g) for g in KEEP_PATHS)


def repo_files(root: Path) -> list[str]:
    if (root / ".git").exists():
        try:
            listed = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others",
                                     "--exclude-standard"], capture_output=True, check=True).stdout
            # the same folders and paths as the walk below (a checkout with .git, as in CI and on a developer's machine)
            return sorted(p for p in listed.decode("utf-8").split("\0") if p and (root / p).is_file() and not _skipped(p))
        except (OSError, subprocess.CalledProcessError):
            pass
    allow: list[str] = []
    ignored: list[str] = []
    gitignore = root / ".gitignore"
    if gitignore.is_file():
        rows = [r.strip() for r in gitignore.read_text(encoding="utf-8").splitlines()]
        allow = [m.group(1) for r in rows for m in [re.match(r"^!/([^/]+)/?$", r)] if m]
        ignored = [r for r in rows if r and not r.startswith(("#", "!")) and r != "/*"]
    exclude = []
    info = root / ".git" / "info" / "exclude"
    if info.is_file():
        exclude = [r.strip() for r in info.read_text(encoding="utf-8").splitlines() if r.strip() and not r.startswith("#")]
    out = []
    for top in sorted(set(allow) or {p.name for p in root.iterdir()}):
        base = root / top
        if base.is_file():
            out.append(top)
            continue
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            if not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            if any(part in SKIP_DIRS or part.startswith(".venv") for part in rel.split("/")[:-1]):
                continue
            if any(fnmatch.fnmatchcase(rel, g) for g in SKIP_PATHS) and not any(fnmatch.fnmatchcase(rel, g) for g in KEEP_PATHS):
                continue
            if any(fnmatch.fnmatchcase(rel, g.rstrip("/") + ("*" if g.endswith("/") else "")) for g in exclude):
                continue
            if any(ignore_match(rel, g) for g in ignored) and not any(fnmatch.fnmatchcase(rel, g) for g in KEEP_PATHS):
                continue
            out.append(rel)
    return out


def ignore_match(rel: str, pattern: str) -> bool:
    """A .gitignore pattern (the forms the repository uses) against a file path."""
    anchored = pattern.startswith("/") or "/" in pattern.rstrip("/")
    pat = pattern.lstrip("/").rstrip("/")
    pat = pat.replace("**/", "*")
    parts = rel.split("/")
    prefixes = ["/".join(parts[:k]) for k in range(1, len(parts) + 1)]
    if anchored:
        return any(fnmatch.fnmatchcase(p, pat) for p in prefixes)
    return any(fnmatch.fnmatchcase(part, pat) for part in parts)


def audit_files(folders: list[Path]) -> list[tuple[Path, str]]:
    out = []
    for folder in folders:
        for entry in sorted(p for p in folder.iterdir() if p.is_dir()):
            for p in sorted(entry.rglob("*")):
                rel_parts = p.relative_to(entry).parts
                if not p.is_file() or "node_modules" in rel_parts or "__pycache__" in rel_parts:
                    continue
                in_tools = "tools" in rel_parts[:-1]
                top_md = len(rel_parts) == 1 and p.suffix == ".md"
                if (in_tools and p.suffix in (".sh", ".py", ".mjs", ".js", ".ps1", ".bash")) or top_md:
                    out.append((p, f"local outputs/{entry.name}/" + "/".join(rel_parts)))
    return out


def load_baseline(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()
            if row.strip() and not row.startswith("#")]


def run(root: Path, files: list[str] | None, baseline: list[dict]) -> list[Finding]:
    sources: dict = {}
    lf = gitattributes_lf(root)
    findings: list[Finding] = []
    for rel in files if files is not None else repo_files(root):
        p = root / rel
        if p.suffix.lower() in BINARY_EXT:
            continue
        data = p.read_bytes()
        if b"\0" in data[:8192]:
            continue
        found = lint_text(rel, data, root, sources, lf, p)
        if len(rel) > MAX_PATH_CHARS:
            found.append(Finding("PL13", rel, 1, "", f"{len(rel)} characters"))
        lines = data.decode("utf-8", "replace").replace("\r\n", "\n").split("\n")
        for f in found:
            if marked(f, lines):
                f.accepted = "marked"
            else:
                for b in baseline:
                    if b["rule"] == f.rule and b["path"] == f.path and b["line_text"] == f.text:
                        f.accepted = "baseline: " + b["reason"]
                        break
        findings += found
    return findings


def audit(folders: list[Path]) -> list[Finding]:
    sources: dict = {}
    findings: list[Finding] = []
    documents: dict[str, str] = {}
    for folder in folders:
        for entry in folder.iterdir():
            if entry.is_dir():
                documents[entry.name] = "\n".join(p.read_text(encoding="utf-8", errors="replace")
                                                     for p in entry.glob("*.md"))
    for p, rel in audit_files(folders):
        data = p.read_bytes()
        if b"\0" in data[:8192]:
            continue
        found = lint_text(rel, data, p.parent, sources, ["*.sh"], p, crlf=p.suffix in TEXT_EXT_LF_ONLY)
        entry = rel.split("/")[1]
        facing = "external" if p.suffix == ".md" or re.search(r"(?<![\w.-])" + re.escape(p.name) + r"(?![\w.-])",
                                                         documents.get(entry, "")) else "other"
        for f in found:
            f.facing = facing
        findings += found
    return findings


def audit_markdown(findings: list[Finding], entries: list[str], scanned: dict[str, int]) -> str:
    rules = sorted({f.rule for f in findings}, key=lambda r: (int(re.sub(r"\D", "", r) or 0), r))
    head = "| folder | files scanned | files with findings | " + " | ".join(rules) + " | documented | other |"
    rows = [head, "|" + "---|" * (len(rules) + 5)]
    for s in entries:
        mine = [f for f in findings if f.path.split("/")[1] == s]
        counts = [str(sum(1 for f in mine if f.rule == r) or "") for r in rules]
        external = sum(1 for f in mine if f.facing == "external")
        rows.append(f"| {s} | {scanned.get(s, 0)} | {len({f.path for f in mine}) or ''} | " + " | ".join(counts) +
                    f" | {external or ''} | {(len(mine) - external) or ''} |")
    totals = [str(sum(1 for f in findings if f.rule == r)) for r in rules]
    external = sum(1 for f in findings if f.facing == "external")
    rows.append(f"| all | {sum(scanned.values())} | {len({f.path for f in findings})} | " + " | ".join(totals) +
                f" | {external} | {len(findings) - external} |")
    return "\n".join(rows) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="*")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--audit", nargs="+", type=Path)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--markdown", type=Path)
    parser.add_argument("--list-rules", action="store_true")
    parser.add_argument("--quiet", action="store_true", help="print only what fails")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    if args.list_rules:
        for rule, text in RULES.items():
            print(f"{rule}: {text}")
        return 0
    if args.audit:
        findings = audit(args.audit)
        for f in findings:
            print(f"{f.path}:{f.line}: {f.rule} [{f.facing}] {f.detail}: {f.text[:140]}")
        scanned: dict[str, int] = {}
        for _, rel in audit_files(args.audit):
            scanned[rel.split("/")[1]] = scanned.get(rel.split("/")[1], 0) + 1
        entries = sorted(scanned)
        table = audit_markdown(findings, entries, scanned)
        print(table)
        if args.markdown:
            args.markdown.write_text(table, encoding="utf-8", newline="\n")
        if args.json:
            args.json.write_text(json.dumps([asdict(f) for f in findings], indent=1) + "\n", encoding="utf-8",
                                 newline="\n")
        return 0
    root = args.root.resolve()
    baseline = load_baseline(args.baseline or root / "ci" / "lint_scripts_baseline.jsonl")
    files = None
    if args.files:
        files = [Path(f).resolve().relative_to(root).as_posix() if Path(f).is_absolute() or Path(f).exists() else f
                 for f in args.files]
    findings = run(root, files, baseline)
    open_errors = [f for f in findings if not f.accepted and f.severity == "error"]
    for f in findings:
        if args.quiet and (f.accepted or f.severity != "error"):
            continue
        state = f"[{f.accepted}]" if f.accepted else ("" if f.severity == "error" else "[warning]")
        print(f"{f.path}:{f.line}: {f.rule} {f.detail}: {f.text[:140]} {state}".rstrip())
    used = {(f.rule, f.path, f.text) for f in findings if f.accepted.startswith("baseline")}
    stale = [b for b in baseline if (b["rule"], b["path"], b["line_text"]) not in used and files is None]
    for b in stale:
        print(f"{b['path']}: {b['rule']} baseline entry matches nothing (remove it): {b['line_text'][:100]}")
    if args.json:
        args.json.write_text(json.dumps([asdict(f) for f in findings], indent=1) + "\n", encoding="utf-8", newline="\n")
    accepted = sum(1 for f in findings if f.accepted)
    warnings = sum(1 for f in findings if not f.accepted and f.severity == "warning")
    print(f"lint_scripts: {len(open_errors)} error(s), {warnings} warning(s), {accepted} accepted, "
          f"{len(stale)} stale baseline entr{'y' if len(stale) == 1 else 'ies'}")
    return 1 if open_errors or stale else 0


if __name__ == "__main__":
    sys.exit(main())
