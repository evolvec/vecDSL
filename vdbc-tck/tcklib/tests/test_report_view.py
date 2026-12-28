"""The TCK's projection of a check report (T-CAP-2) takes a row's status from the list the core put it
in. A written search parameter the target does not apply conceals the statement's native row for that statement only,
so the core lists the native row among the statement's concealed rows."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import python_adapter  # noqa: E402


def row(construct: str, status: str) -> Any:
    return SimpleNamespace(construct=construct, status=SimpleNamespace(value=status))


def report(native: list[Any], concealed: list[Any]) -> Any:
    statement = SimpleNamespace(index=0, label="timed", construct="VectorSearch", runnable=True, native=native,
                                concealed=concealed, unsupported=[], pending=[], not_applicable=[])
    return SimpleNamespace(runnable=True, statements=[statement])


def statuses(view: dict[str, Any]) -> dict[str, str]:
    constructs = view["statements"][0]["constructs"]
    return {str(c["construct"] if isinstance(c, dict) else c[0]): str(c["status"] if isinstance(c, dict) else c[1])
            for c in constructs}


def test_a_native_row_in_the_concealed_list_is_reported_concealed() -> None:
    view = python_adapter.report_view(report([row("VectorSearch.topK", "native")],
                                             [row("VectorSearch.params", "native")]))
    assert statuses(view) == {"VectorSearch.topK": "native", "VectorSearch.params": "concealed"}


def test_a_concealed_row_stays_concealed() -> None:
    view = python_adapter.report_view(report([], [row("VectorSearch.prefetches", "concealed")]))
    assert statuses(view) == {"VectorSearch.prefetches": "concealed"}
