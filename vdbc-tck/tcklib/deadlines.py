"""Cases of T-EXEC-8 and T-CONN-6: core-owned deadlines (D33).

Both checks are performed and judged by the adapter (kind `adapter`, no kit data, ADAPTER.md): they measure how long a
call takes to return, which steps cannot express. Each uses programs of `tcklib/execute.py` (inputs only) and, for a
server target, `tools/stall_proxy.py`, a TCP proxy that stops answering.

| check | case | what the adapter does | passes when |
|---|---|---|---|
| T-EXEC-8 | `slow@<target>` | `tck_slow`'s bulk import of 100000 rows with `setTimeout(100)`, then `close()` with `deadline.closeMs` 3000 | the import raises `VT000` (transient) within 100 ms plus `VENDOR_GRACE` (2 s, only when `features().timeout` is `vendor`) plus `BOUND_MS`, whatever the SDK does, and `close()` returns within 3000 ms plus `CLOSE_GRACE` plus `BOUND_MS` |
| T-EXEC-8 | `stall@<target>` | a server target through the proxy (`forward`); the first statement of the target's read-only program runs once, the proxy freezes, the statement runs again without `setTimeout` under `deadline.statementMs` 3000; then `close()` | the second run raises within 3000 ms plus `BOUND_MS` (`VT000` from the core, or a transient connection or timeout error of the SDK if that came first), and `close()` returns within its bound; skipped on an embedded target, and when the statement did not use the proxied port |
| T-CONN-6 | `blackhole@<target>` | a server target through the proxy (`blackhole`): `connect` under `deadline.connectMs` 3000; when the SDK connects lazily, `isValid()` under `deadline.validMs` 2000 and `close()` | `connect` raises a transient `VN` or `VT` error within 3000 ms plus `BOUND_MS`, or returns and then `isValid()` is false within 2000 ms plus `BOUND_MS` and `close()` returns within its bound; skipped on an embedded target, and when `isValid()` is true (the SDK reached the server on a port the proxy does not carry) |
| T-CONN-6 | `bounded@<target>` | every target: `connect`, `isValid(1000)`, `close()` | each returns within its deadline plus `BOUND_MS` and `isValid` is true |

`BOUND_MS` is 3000: what a loaded CI machine may add to a deadline (thread start, scheduling, the SDK's error path).
"""

from __future__ import annotations

from typing import Any

CHECKS = ("T-EXEC-8", "T-CONN-6")
BOUND_MS = 3000
VENDOR_GRACE_MS = 2000
CLOSE_GRACE_MS = 2000
STALL_DEADLINES = {"deadline.statementMs": 3000, "deadline.closeMs": 3000, "deadline.validMs": 2000,
                   "deadline.connectMs": 3000}
"""The connection options of the proxied cases."""


def _adapter_case(check: str, case: str, program: str | None, target: str) -> Any:
    from tcklib.cases import Case
    from tcklib.execute import PROGRAMS

    source = {"text": PROGRAMS[program], "name": program} if program else None
    inputs = {"program": source, "target": target, "connection": "core", "steps": [], "deadlines": STALL_DEADLINES,
              "boundMs": BOUND_MS}
    return Case(check, case, inputs, [], {"kind": "adapter"}, kit_data=False)


def build(check: str, targets: list[str]) -> list[Any]:
    """The cases of T-EXEC-8 and T-CONN-6 for the targets (each runs on the runner's --url; the adapter decides from
    the URL whether the target is a server)."""
    from tcklib.execute import readonly_program

    cases: list[Any] = []
    for target in targets:
        at = f"@{target}"
        if check == "T-EXEC-8":
            cases.append(_adapter_case(check, "slow" + at, "tck_slow", target))
            cases.append(_adapter_case(check, "stall" + at, readonly_program(target), target))
        elif check == "T-CONN-6":
            cases.append(_adapter_case(check, "blackhole" + at, None, target))
            cases.append(_adapter_case(check, "bounded" + at, None, target))
    return cases
