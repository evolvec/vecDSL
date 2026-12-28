"""Canonical JSON and the IR hash, as `org.ftn.vecDSL.cli.Canonical` computes them (SPEC 2, "IR hash").

The IR hash is the SHA-256 of the canonical JSON of the document's `program` member: object keys sorted by code
point, no whitespace, numbers in the form of SEMANTICS N14, strings with the escapes `\\" \\\\ \\n \\r \\t \\b \\f`
and `\\u00XX` for other control characters, UTF-8. Spans and literals are outside `program`, so they are not part
of the hash; `$norm` is inside it.

`program_identity(document)` is the comparison the builder TCK uses: the program without `$norm`, which the
toolchain derives (BUILDERS.md, section 6). Equal identities are equal programs up to layout.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping
from typing import Any


def number(value: int | float) -> str:
    """SEMANTICS N14 as the IR writer (Java) prints numbers: integral values below 10^15 without a fraction, any other
    value as Java's `Double.toString` (the shortest decimal of at least two digits that reads back to the same
    double: `1.0E-5`, `0.001`, `6.68404379925E10`, `1.5E21`). Values outside 10^-3 to 10^7 were
    written in Python's form (`1E-5`, `66840437992.5`), which differs from `Canonical.java`."""
    if isinstance(value, bool):
        raise TypeError("a bool is not a number")
    if isinstance(value, int):
        return str(value)
    if math.isnan(value) or math.isinf(value):
        raise ValueError("NaN and infinity have no JSON form")
    if value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    x = abs(value)
    digits, e = _digits(x)
    if x >= 1e-3 and x < 1e7:
        if e >= 0:
            whole = digits[:e + 1].ljust(e + 1, "0")
            fraction = digits[e + 1:] or "0"
            text = f"{whole}.{fraction}"
        else:
            text = "0." + "0" * (-e - 1) + digits
    else:
        text = f"{digits[0]}.{digits[1:] or '0'}E{e}"
    return "-" + text if value < 0 else text


def _digits(x: float) -> tuple[str, int]:
    """The decimal digits (no trailing zeros) and the exponent of the shortest representation of `x` with at least
    two digits, as Java selects it."""
    # repr gives the shortest round-trip digits; normalize them to d.ddd and an exponent
    mantissa, _, exp = repr(x).partition("e")
    exponent = int(exp) if exp else 0
    whole, _, fraction = mantissa.partition(".")
    digits = (whole + fraction).lstrip("0")
    point = len(whole.lstrip("0")) if whole.strip("0") else -(len(fraction) - len(fraction.lstrip("0")))
    e = exponent + point - 1
    digits = digits.rstrip("0") or "0"
    if len(digits) == 1:
        two = f"{x:.1e}"
        mantissa2, _, exp2 = two.partition("e")
        digits = mantissa2.replace(".", "").rstrip("0") or "0"
        e = int(exp2)
    return digits, e


def _string(value: str, out: list[str]) -> None:
    out.append('"')
    for ch in value:
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\b":
            out.append("\\b")
        elif ch == "\f":
            out.append("\\f")
        elif ord(ch) < 0x20:
            out.append(f"\\u{ord(ch):04x}")
        else:
            out.append(ch)
    out.append('"')


def _write(value: Any, out: list[str]) -> None:
    if value is None:
        out.append("null")
    elif isinstance(value, bool):
        out.append("true" if value else "false")
    elif isinstance(value, (int, float)):
        out.append(number(value))
    elif isinstance(value, str):
        _string(value, out)
    elif isinstance(value, Mapping):
        out.append("{")
        for index, key in enumerate(sorted(value, key=lambda k: [ord(c) for c in str(k)])):
            if index:
                out.append(",")
            _string(str(key), out)
            out.append(":")
            _write(value[key], out)
        out.append("}")
    elif isinstance(value, (list, tuple)):
        out.append("[")
        for index, item in enumerate(value):
            if index:
                out.append(",")
            _write(item, out)
        out.append("]")
    else:
        raise TypeError(f"not JSON: {type(value).__name__}")


def canonical(value: Any) -> str:
    out: list[str] = []
    _write(value, out)
    return "".join(out)


def ir_hash(document: Mapping[str, Any]) -> str:
    """The IR hash of an IR document (with `$norm` as the document carries it)."""
    return hashlib.sha256(canonical(document["program"]).encode("utf-8")).hexdigest()


def without_norm(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: without_norm(v) for k, v in value.items() if k != "$norm"}
    if isinstance(value, (list, tuple)):
        return [without_norm(v) for v in value]
    return value


def program_identity(document: Mapping[str, Any]) -> str:
    """Canonical JSON of the program without `$norm`: equal for a parsed program and its builder program."""
    return canonical(without_norm(document["program"]))
