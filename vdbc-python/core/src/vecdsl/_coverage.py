"""The coverage index files the core ships, byte for byte as the toolchain's runtime bundle holds them.

Every construct answer of the core comes from these files and from nothing else. Each file records the COVERAGE.md it
was built from (`source`) and that file's SHA-256 (`sourceSha256`), the identity every answer carries. The SHA-256 of
the index file itself is what the toolchain reports in `initialize`, so the core can prove that it and the toolchain
read the same index.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from dataclasses import dataclass
from importlib import resources
from typing import Any

PACKAGE = "vecdsl._index"
# Overlay: a folder of index files that replaces the shipped ones of the vendors it holds, for the TCK's synthetic coverage index fixtures (VC002 without a pending row); the toolchain reads the same variable, so both still read the same bytes. Leave it unset.
OVERLAY_ENV = "VECDSL_COVERAGE_INDEX_OVERLAY"


@dataclass(frozen=True)
class Row:
    vendor: str
    construct: str
    status: str
    pending: str
    reason: str | None
    reference: str | None
    calls: dict[str, str]


@dataclass(frozen=True)
class Index:
    vendor: str
    source: str
    source_sha256: str
    file_sha256: str
    rows: tuple[Row, ...]
    by_construct: dict[str, Row]


_LOCK = threading.Lock()
_CACHE: dict[str, Index] = {}


def vendors() -> list[str]:
    """The vendor ids with an index file, in name order."""
    names = [entry.name for entry in resources.files(PACKAGE).iterdir() if entry.name.endswith(".json")]
    return sorted(name[: -len(".json")] for name in names)


def file_bytes(vendor: str) -> bytes:
    overlay = os.environ.get(OVERLAY_ENV)
    if overlay and os.path.isfile(os.path.join(overlay, f"{vendor}.json")):
        with open(os.path.join(overlay, f"{vendor}.json"), "rb") as handle:
            return handle.read()
    return resources.files(PACKAGE).joinpath(f"{vendor}.json").read_bytes()


def _text(value: Any) -> str | None:
    return None if value is None else str(value)


def load(vendor: str) -> Index:
    """The index of a vendor; raises KeyError when the core ships none."""
    with _LOCK:
        cached = _CACHE.get(vendor)
        if cached is not None:
            return cached
        if vendor not in vendors():
            raise KeyError(vendor)
        data = file_bytes(vendor)
        document = json.loads(data.decode("utf-8"))
        rows = []
        for entry in document["constructs"]:
            calls = entry.get("calls") or {}
            rows.append(Row(vendor, str(entry["construct"]), str(entry["status"]), str(entry["pending"]),
                            _text(entry.get("reason")), _text(entry.get("reference")),
                            {k: str(v) for k, v in calls.items() if v is not None}))
        index = Index(str(document["vendor"]), str(document["source"]), str(document["sourceSha256"]),
                      hashlib.sha256(data).hexdigest(), tuple(rows), {row.construct: row for row in rows})
        _CACHE[vendor] = index
        return index
