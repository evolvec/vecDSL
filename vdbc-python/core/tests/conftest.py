"""Shared fixture of the core's tests: the vendors these tests use as "a vendor without a driver" stay driverless
whatever is installed.

Every vendor of the fourteen has a driver, so the tests hide the drivers of `DRIVERLESS`
from the core's lookup (`vdbc._driver_for`) for the whole run instead of relying on what is installed: `connect`,
`wrap` and `capabilities` then answer at level VDBC Core for them, as the tests expect. A test that installs a fake
driver of its own replaces `_driver_for` with monkeypatch, which wins over this fixture for that test. `vdbc.drivers()`
still lists every installed driver. A subprocess a test starts does not see this fixture (test_recorder.py hides the
driver in the child's own code).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from vecdsl import vdbc

DRIVERLESS = frozenset({"pinecone", "oracledb", "vespa"})
"""The vendors the core's tests use at level VDBC Core."""


@pytest.fixture(scope="session", autouse=True)
def driverless_vendors() -> Iterator[None]:
    original = vdbc._driver_for

    def lookup(vendor: str) -> Any:
        return None if vendor in DRIVERLESS else original(vendor)

    vdbc._driver_for = lookup
    try:
        yield
    finally:
        vdbc._driver_for = original
