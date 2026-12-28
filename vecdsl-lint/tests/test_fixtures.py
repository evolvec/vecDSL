"""The shared fixtures of EMBEDDING.md, section 7 (the extension's tests read the same files)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tools.fixture_json import expected, fixtures

FIXTURES = fixtures()


def test_every_host_has_fixtures() -> None:
    hosts = {path.parent.name for path in FIXTURES}
    assert hosts == {"python", "typescript", "javascript", "java"}
    assert any(path.read_bytes().count(b"\r\n") > 0 for path in FIXTURES)


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_fixture(path: Path) -> None:
    stored = json.loads(path.with_name(path.name + ".expected.json").read_text(encoding="utf-8"))
    assert expected(path) == stored


def test_every_form_in_every_host() -> None:
    seen: dict[str, set[str]] = {}
    for path in FIXTURES:
        stored = json.loads(path.with_name(path.name + ".expected.json").read_text(encoding="utf-8"))
        seen.setdefault(stored["host"], set()).update(f["form"] for f in stored["fragments"])
    assert seen["python"] == {"marker", "call"}
    assert seen["typescript"] == {"marker", "call", "tag"}
    assert seen["javascript"] >= {"call", "tag"}
    assert seen["java"] == {"marker", "call"}
