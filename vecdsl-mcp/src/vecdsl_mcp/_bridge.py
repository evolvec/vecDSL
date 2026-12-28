"""The one place where vecdsl-mcp reaches past the public API of the vecdsl core.

`vecdsl_generate` returns the module of a program for any host (Python, TypeScript, Java), and `vecdsl_validate`
without a target reports the language's own diagnostics; the core's public API covers neither (it generates only the
Python module, inside prepare, and always checks for one target). Both are a `prepare` request of the toolchain
protocol (vecdsl-cli/PROTOCOL.md, section 3). Instead of starting a second JVM, the server sends that request through
the core's own toolchain process, so one `vecdsl serve` serves the whole server and the core's checks of the
toolchain (protocol 1, language range, the fourteen coverage index hashes) apply to it as well.

The two functions used are private to the core (`vecdsl.vdbc._toolchain_initialize`, `_toolchain_request`). The
dependency range pins the core's minor version (`vecdsl>=0.2.0,<0.3`) and `tests/test_unit.py` fails when either
function disappears, so a core release that changes them is caught by CI before it reaches a user.
"""

from __future__ import annotations

from typing import Any

from vecdsl import vdbc

try:
    _initialize = vdbc._toolchain_initialize
    _request = vdbc._toolchain_request
except AttributeError as missing:  # pragma: no cover - guarded by the unit test
    raise ImportError(
        "vecdsl-mcp needs vecdsl 0.2 (the private toolchain functions _toolchain_initialize and _toolchain_request "
        "are missing from this vecdsl)") from missing


def initialize() -> dict[str, Any]:
    """The toolchain's `initialize` answer (raises vdbc.DriverInternalError, VI000, when it cannot start)."""
    return _initialize()


def prepare(text: str, target: str, host: str | None = None, generate: bool = False) -> dict[str, Any]:
    """One `prepare` request; the answer as PROTOCOL.md section 3 describes it."""
    params: dict[str, Any] = {"text": text, "target": target}
    if host is not None:
        params["host"] = host
        params["generate"] = generate
    return _request("prepare", params)
