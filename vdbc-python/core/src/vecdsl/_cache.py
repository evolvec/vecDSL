"""The content-addressed module cache and the ahead-of-time directory.

A generated module is identified by five key parts: the IR hash, the target, the host language, the toolchain
version and the toolchain's build identity (`build` of the toolchain's `initialize` answer: the SHA-256 of its jar).
Two builds of one version, for example a generator change before the version moves, therefore never share a module.
The cache stores one folder per key (the folder name is the SHA-256 of the five parts), holding the generated files,
the manifest the toolchain wrote and the refusals the toolchain found in the files. A module is used only when its
manifest has the same first four key parts (the manifest does not carry the build) and every file has the SHA-256 the
manifest records; anything else is a miss. An ahead-of-time directory is matched on the four parts of its manifests.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MANIFEST = "vecdsl-manifest.json"
REFUSALS = "vecdsl-refusals.json"

_LITERAL = r"(\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*')"
_REFUSAL = re.compile(r"\brt\.unsupported\(\s*" + _LITERAL + r"\s*,\s*" + _LITERAL + r"\s*\)")
_DEF = re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(")


@dataclass(frozen=True)
class Key:
    ir_hash: str
    target: str
    lang: str
    toolchain: str
    build: str = ""
    """The toolchain's build identity; empty for a toolchain that does not report one."""

    def folder_name(self) -> str:
        parts = (self.ir_hash, self.target, self.lang, self.toolchain) + ((self.build,) if self.build else ())
        return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()

    def matches(self, manifest: dict[str, Any]) -> bool:
        return (manifest.get("irHash"), manifest.get("target"), manifest.get("lang"), manifest.get("toolchain")) == (
            self.ir_hash, self.target, self.lang, self.toolchain)


@dataclass(frozen=True)
class Module:
    folder: Path
    manifest: dict[str, Any]
    refusals: list[dict[str, Any]]
    origin: str
    """"cache", "aot" or "toolchain"."""


def default_dir() -> Path:
    """The per-user cache directory of the host."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        return Path(base) / "vecdsl" / "Cache" / "modules"
    if sys.platform == "darwin":
        return Path(os.path.expanduser("~")) / "Library" / "Caches" / "vecdsl" / "modules"
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return Path(base) / "vecdsl" / "modules"


def _verified(folder: Path, key: Key) -> dict[str, Any] | None:
    try:
        manifest = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict) or not key.matches(manifest):
        return None
    for entry in manifest.get("files") or []:
        path = folder / str(entry.get("path"))
        try:
            if hashlib.sha256(path.read_bytes()).hexdigest() != entry.get("sha256"):
                return None
        except OSError:
            return None
    return manifest


def lookup(cache_dir: Path, key: Key) -> Module | None:
    folder = cache_dir / key.folder_name()
    manifest = _verified(folder, key)
    if manifest is None:
        return None
    try:
        refusals = json.loads((folder / REFUSALS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return Module(folder, manifest, list(refusals), "cache")


def drop(module: Module) -> None:
    """Remove a cached module's folder (a module that failed a check after it was found)."""
    shutil.rmtree(module.folder, ignore_errors=True)


def store(cache_dir: Path, key: Key, files: list[dict[str, Any]], manifest: dict[str, Any],
          refusals: list[dict[str, Any]]) -> Module:
    """Write a module into the cache (atomically: a complete folder or none) and return it."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    final = cache_dir / key.folder_name()
    staging = Path(tempfile.mkdtemp(prefix=".partial-", dir=cache_dir))
    try:
        for entry in files:
            path = staging / str(entry["path"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(str(entry["content"]).encode("utf-8"))
        (staging / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        (staging / REFUSALS).write_text(json.dumps(refusals, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            os.replace(staging, final)
        except OSError:
            # Another process stored the same key first; its folder is equivalent.
            shutil.rmtree(staging, ignore_errors=True)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    module = lookup(cache_dir, key)
    if module is None:
        return Module(final, manifest, refusals, "toolchain")
    return Module(module.folder, module.manifest, module.refusals, "toolchain")


def scan_refusals(folder: Path, manifest: dict[str, Any], vendor: str, labels: list[str | None]) -> list[dict[str, Any]]:
    """Refusal calls in the program files of an ahead-of-time module, attributed to the statement whose generated
    method (a function named after the statement's label) contains them."""
    found: list[dict[str, Any]] = []
    for entry in manifest.get("files") or []:
        path = str(entry.get("path"))
        name = path.rsplit("/", 1)[-1]
        if not name.endswith(".py") or name.startswith("vecdsl_") and name.endswith("_runtime.py"):
            continue
        current: str | None = None
        lines = (folder / path).read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines, start=1):
            definition = _DEF.match(line)
            if definition:
                current = definition.group(1)
            for call in _REFUSAL.finditer(line):
                feature = _unquote(call.group(2))
                index = labels.index(current) if current in labels else None
                found.append({"statement": current if index is not None else None, "index": index,
                              "vendor": _unquote(call.group(1)) or vendor, "feature": feature,
                              "message": f"{feature} is not supported for target {vendor}", "path": path,
                              "line": number})
    return found


def _unquote(literal: str) -> str:
    try:
        value = json.loads('"' + literal[1:-1].replace('\\\'', '\'') + '"')
    except ValueError:
        return literal[1:-1]
    return str(value)


def lookup_aot(aot_dir: Path, key: Key) -> tuple[Path, dict[str, Any]] | None:
    """A module of the ahead-of-time directory whose manifest matches the key and whose files are intact."""
    if not aot_dir.is_dir():
        return None
    for manifest_path in sorted(aot_dir.rglob(MANIFEST)):
        folder = manifest_path.parent
        manifest = _verified(folder, key)
        if manifest is not None:
            return folder, manifest
    return None
