"""Shared helpers of the governance checks (D37): git's ignore rules without git, line endings, shell syntax.

No third-party package and no git,
and on a clean Windows Python. The ignore matcher follows gitignore(5): nested .gitignore files, then
.git/info/exclude; the last matching pattern decides; a path under an ignored directory is ignored and cannot be
re-included. tests/test_govlib.py compares it with `git check-ignore --no-index` on the whole tree.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional


# ---------------------------------------------------------------------------------------------------------------
# gitignore
# ---------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Pattern:
    base: str          # directory of the file that holds the pattern, "" for the root, no trailing slash
    raw: str
    negated: bool
    dir_only: bool
    anchored: bool     # the pattern holds a slash before its end: matched against the path relative to base
    regex: "re.Pattern[str]"


def _glob_to_regex(glob: str, anchored: bool) -> str:
    i, n, out = 0, len(glob), []
    while i < n:
        c = glob[i]
        if c == "*":
            if i + 1 < n and glob[i + 1] == "*":
                # "**" counts only as a whole path component; elsewhere it is a plain "*"
                before_ok = i == 0 or glob[i - 1] == "/"
                after = i + 2
                after_ok = after == n or glob[after] == "/"
                if anchored and before_ok and after_ok:
                    if after == n:                      # "a/**": everything inside a
                        out.append(".*")
                        i = after
                        continue
                    out.append("(?:.*/)?")              # "**/" : zero or more directories
                    i = after + 1
                    continue
                out.append("[^/]*")
                i += 2
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            j = i + 1
            if j < n and glob[j] in "!^":
                j += 1
            if j < n and glob[j] == "]":
                j += 1
            while j < n and glob[j] != "]":
                j += 1
            if j >= n:
                out.append(re.escape(c))
            else:
                body = glob[i + 1:j]
                if body[:1] in ("!", "^"):
                    body = "^" + body[1:]
                body = body.replace("\\", "\\\\")
                out.append("[" + body + "]")
                i = j
        elif c == "\\" and i + 1 < n:
            out.append(re.escape(glob[i + 1]))
            i += 1
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out)


def parse_ignore(text: str, base: str = "") -> list[Pattern]:
    patterns: list[Pattern] = []
    for line in text.splitlines():
        line = line.rstrip("\r")
        # trailing spaces are ignored unless escaped
        while line.endswith(" ") and not line.endswith("\\ "):
            line = line[:-1]
        if not line or line.startswith("#"):
            continue
        negated = False
        if line.startswith("!"):
            negated, line = True, line[1:]
        elif line.startswith("\\!") or line.startswith("\\#"):
            line = line[1:]
        dir_only = line.endswith("/")
        if dir_only:
            line = line.rstrip("/")
        if not line:
            continue
        anchored = "/" in line
        if line.startswith("/"):
            line = line[1:]
        rx = re.compile(_glob_to_regex(line, anchored) + r"\Z", re.DOTALL)
        patterns.append(Pattern(base, ("!" if negated else "") + line + ("/" if dir_only else ""),
                                negated, dir_only, anchored, rx))
    return patterns


class GitIgnore:
    """git's ignore decision for repository-relative paths ('a/b/c', forward slashes)."""

    def __init__(self, read: Callable[[str], Optional[str]], exclude_text: str = ""):
        # read(relpath) returns the text of the file at relpath or None
        self._read = read
        self._cache: dict[str, list[Pattern]] = {}
        self._exclude = parse_ignore(exclude_text, "")

    @classmethod
    def for_tree(cls, root: Path, overlay: Optional[dict[str, bytes]] = None,
                 exclude_file: Optional[Path] = None) -> "GitIgnore":
        overlay = overlay or {}

        def read(rel: str) -> Optional[str]:
            if rel in overlay:
                return overlay[rel].decode("utf-8", "replace")
            p = root / rel
            return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else None

        ex = ""
        if exclude_file is None:
            exclude_file = root / ".git" / "info" / "exclude"
        if exclude_file.is_file():
            ex = exclude_file.read_text(encoding="utf-8", errors="replace")
        return cls(read, ex)

    def _patterns_in(self, d: str) -> list[Pattern]:
        if d not in self._cache:
            text = self._read((d + "/" if d else "") + ".gitignore")
            self._cache[d] = parse_ignore(text, d) if text is not None else []
        return self._cache[d]

    @staticmethod
    def _match(p: Pattern, rel: str, is_dir: bool) -> bool:
        if p.dir_only and not is_dir:
            return False
        if p.base:
            if not rel.startswith(p.base + "/"):
                return False
            sub = rel[len(p.base) + 1:]
        else:
            sub = rel
        target = sub if p.anchored else sub.rsplit("/", 1)[-1]
        return p.regex.match(target) is not None

    def _decide(self, rel: str, is_dir: bool) -> Optional[bool]:
        parts = rel.split("/")
        # .gitignore files of every directory above rel, the root first: a deeper file overrides
        dirs = [""] + ["/".join(parts[:k]) for k in range(1, len(parts))]
        result: Optional[bool] = None
        for d in dirs:
            for p in self._patterns_in(d):
                if self._match(p, rel, is_dir):
                    result = not p.negated
        if result is None:
            for p in self._exclude:
                if self._match(p, rel, is_dir):
                    result = not p.negated
        return result

    def ignored(self, rel: str, is_dir: bool = False) -> bool:
        rel = rel.replace("\\", "/").strip("/")
        parts = rel.split("/")
        for k in range(1, len(parts)):
            if self._decide("/".join(parts[:k]), True):
                return True
        return bool(self._decide(rel, is_dir))

    def why(self, rel: str) -> str:
        """The pattern that decides, for messages."""
        rel = rel.replace("\\", "/").strip("/")
        parts = rel.split("/")
        for k in range(1, len(parts) + 1):
            sub, is_dir = "/".join(parts[:k]), k < len(parts)
            dirs = [""] + ["/".join(sub.split("/")[:j]) for j in range(1, len(sub.split("/")))]
            hit = None
            for d in dirs:
                for p in self._patterns_in(d):
                    if self._match(p, sub, is_dir):
                        hit = (d + "/.gitignore" if d else ".gitignore", p.raw, p.negated)
            if hit is None:
                for p in self._exclude:
                    if self._match(p, sub, is_dir):
                        hit = (".git/info/exclude", p.raw, p.negated)
            if hit and not hit[2]:
                return f"{hit[0]}: {hit[1]} (matches {sub}{'/' if is_dir else ''})"
        return ""


# ---------------------------------------------------------------------------------------------------------------
# line endings and attributes
# ---------------------------------------------------------------------------------------------------------------

def is_binary(data: bytes) -> bool:
    return b"\0" in data[:8192]


def eol_kind(data: bytes) -> str:
    """'none', 'lf', 'crlf', 'cr' or 'mixed'."""
    crlf = data.count(b"\r\n")
    lf = data.count(b"\n") - crlf
    cr = data.count(b"\r") - crlf
    kinds = [k for k, v in (("lf", lf), ("crlf", crlf), ("cr", cr)) if v]
    if not kinds:
        return "none"
    return kinds[0] if len(kinds) == 1 else "mixed"


def lf_required(rel: str, attributes_text: str) -> bool:
    """True when .gitattributes gives the path `eol=lf` (the last matching line decides)."""
    decision = False
    for line in attributes_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split()
        pat, attrs = fields[0], fields[1:]
        anchored = "/" in pat.rstrip("/")
        rx = re.compile(_glob_to_regex(pat.lstrip("/"), anchored) + r"\Z")
        target = rel if anchored else rel.rsplit("/", 1)[-1]
        if rx.match(target):
            eol = [a for a in attrs if a.startswith("eol=")]
            if eol:
                decision = eol[-1] == "eol=lf"
            elif "-text" in attrs or "-eol" in attrs or "!eol" in attrs:
                decision = False
    return decision


# ---------------------------------------------------------------------------------------------------------------
# shell
# ---------------------------------------------------------------------------------------------------------------

def find_bash() -> Optional[str]:
    for cand in ("bash",):
        p = shutil.which(cand)
        if p:
            return p
    for p in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files\Git\usr\bin\bash.exe"):
        if os.path.exists(p):
            return p
    return None


def bash_syntax(text: str, bash: Optional[str]) -> Optional[str]:
    """None when `bash -n` accepts the text, else bash's message (first line)."""
    if not bash:
        return None
    r = subprocess.run([bash, "-n"], input=text.replace("\r\n", "\n").encode("utf-8"),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    if r.returncode == 0:
        return None
    msg = r.stderr.decode("utf-8", "replace").strip().splitlines()
    return msg[0] if msg else f"bash -n exit {r.returncode}"


def iter_files(root: Path, skip_dirs: Iterable[str] = ("__pycache__", ".git", "node_modules")) -> Iterable[Path]:
    skip = set(skip_dirs)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in skip)
        for f in sorted(filenames):
            yield Path(dirpath) / f
