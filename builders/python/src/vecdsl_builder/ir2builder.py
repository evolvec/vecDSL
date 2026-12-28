"""ir2builder: an IR document to Python builder source (BUILDERS.md, section 8).

    python -m vecdsl_builder.ir2builder program.ir.json [-o program.py] [--style short|nodes] [--name program]
    vecdsl ir program.vecDSL | python -m vecdsl_builder.ir2builder -

The output is a formatted module that imports what it uses from `vecdsl_builder`, binds the `Script` to a module
variable and passes `mypy --strict`. Running it and calling `to_ir()` gives back the input's program without its
derived parts (`$norm`, spans, literals), which the TCK checks for every sample (round trip).

`--style nodes` writes the node layer only; `--style short` (default) writes literals and slots with the short forms
of the ergonomic layer (`vector`, `lit`, `param`, `env`), which build the same nodes.

Generic over the generated tables: no node, field or enumeration is named here.
"""

from __future__ import annotations

import argparse
import enum
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from . import _enums
from . import _nodes  # noqa: F401  (registers the classes)
from ._runtime import CLASSES, Node

WIDTH = 110
_ENUM_CLASSES: Mapping[str, type[enum.Enum]] = _enums.ENUM_CLASSES


# ---------------------------------------------------------------- IR -> nodes


def from_json(value: Any, code: str = "u:Script.any") -> Any:
    """Node-layer objects from an IR value of the given type code. `$norm` members are dropped (they are derived)."""
    if value is None:
        return None
    if code.startswith("?"):
        return from_json(value, code[1:])
    if code.startswith("["):
        return [from_json(item, code[1:]) for item in value]
    if code.startswith("x:"):
        return {vendor: [[from_json(item, code[2:]) for item in block] for block in blocks]
                for vendor, blocks in value.items()}
    if code.startswith("m:"):
        return {k: from_json(v, code[2:]) for k, v in value.items()}
    if code.startswith("e:"):
        return _ENUM_CLASSES[code[2:]](value)
    if code.startswith("u:"):
        if not isinstance(value, Mapping) or "$type" not in value:
            raise ValueError(f"expected an IR node for {code[2:]}, got {type(value).__name__}")
        cls = CLASSES[str(value["$type"])]
        kwargs = {attribute: from_json(value.get(key), field_code)
                  for attribute, key, field_code in cls._FIELDS if key in value}
        return cls(**kwargs)
    return value


def program_of(document: Mapping[str, Any]) -> Node:
    if "program" not in document:
        raise ValueError("not an IR document: no member 'program' (a diagnostics document has none)")
    result = from_json(document["program"], "u:Script")
    assert isinstance(result, Node)
    return result


# ---------------------------------------------------------------- nodes -> source


def _default(code: str, value: Any) -> bool:
    if code.startswith("?"):
        return value is None
    if code.startswith("["):
        return len(value) == 0
    if code.startswith(("x:", "m:")):
        return len(value) == 0
    if code == "b":
        return value is False
    return False


class _Writer:
    def __init__(self, style: str) -> None:
        self.style = style
        self.imports: set[str] = set()

    def expr(self, value: Any, code: str, indent: int) -> str:
        if value is None:
            return "None"
        if code.startswith("?"):
            return self.expr(value, code[1:], indent)
        if code.startswith("["):
            return self._call("[", "]", [self.expr(v, code[1:], indent + 4) for v in value], indent)
        if code.startswith("x:"):
            items = []
            for vendor, blocks in value.items():
                rendered = self._call("[", "]", [
                    self._call("[", "]", [self.expr(v, code[2:], indent + 12) for v in block], indent + 8)
                    for block in blocks], indent + 4)
                items.append(f"{json.dumps(str(getattr(vendor, 'value', vendor)))}: {rendered}")
            return self._call("{", "}", items, indent)
        if code.startswith("m:"):
            return self._call("{", "}", [f"{json.dumps(k)}: {self.expr(v, code[2:], indent + 4)}"
                                         for k, v in value.items()], indent)
        if isinstance(value, enum.Enum):
            name = type(value).__name__
            self.imports.add(name)
            return f"{name}.{value.name}"
        if isinstance(value, Node):
            return self.node(value, indent, code)
        if isinstance(value, bool):
            return "True" if value else "False"
        if isinstance(value, float):
            return repr(value)
        if isinstance(value, int):
            return str(value)
        if isinstance(value, str):
            return json.dumps(value, ensure_ascii=False)
        raise TypeError(f"no source form for {type(value).__name__}")

    def _short(self, node: Node, indent: int, code: str) -> str | None:
        # Short forms return the literal union, so they are used only where the field admits every literal.
        if self.style != "short" or code != "u:Literal.any":
            return None
        kind = type(node).KIND
        if kind == "ListLit":
            items = getattr(node, "items")
            if items and all(type(i).KIND == "NumberLit" and getattr(i, "value") is not None for i in items):
                self.imports.add("vector")
                return self._call("vector(", ")", [self.expr(getattr(i, "value"), "n", indent) for i in items],
                                  indent)
        if kind in ("NumberLit", "StringLit", "BoolLit") and getattr(node, "value") is not None:
            self.imports.add("lit")
            code = {"NumberLit": "n", "StringLit": "s", "BoolLit": "b"}[kind]
            return f"lit({self.expr(getattr(node, 'value'), code, indent)})"
        if kind == "NullLit":
            self.imports.add("lit")
            return "lit(None)"
        if kind == "ParamRef" and getattr(node, "param") is not None:
            self.imports.add("param")
            return f"param({json.dumps(getattr(node, 'param'))})"
        if kind == "EnvRef" and getattr(node, "variable") is not None:
            self.imports.add("env")
            return f"env({json.dumps(getattr(node, 'variable'), ensure_ascii=False)})"
        return None

    def node(self, node: Node, indent: int, code: str = "") -> str:
        short = self._short(node, indent, code)
        if short is not None:
            return short
        name = type(node).__name__
        self.imports.add(name)
        args = []
        for attribute, _key, code in node._FIELDS:
            value = getattr(node, attribute)
            if _default(code, value):
                continue
            args.append(f"{attribute}={self.expr(value, code, indent + 4)}")
        return self._call(f"{name}(", ")", args, indent)

    @staticmethod
    def _call(opening: str, closing: str, args: Sequence[str], indent: int) -> str:
        flat = opening + ", ".join(args) + closing
        if "\n" not in flat and indent + len(flat) <= WIDTH:
            return flat
        pad = " " * (indent + 4)
        return opening + "\n" + "".join(f"{pad}{arg},\n" for arg in args) + " " * indent + closing


def to_source(document: Mapping[str, Any], *, style: str = "short", variable: str = "program",
              title: str | None = None) -> str:
    """The Python module that builds the program of an IR document."""
    program = program_of(document)
    writer = _Writer(style)
    body = writer.node(program, 0)
    names = sorted(writer.imports | {type(program).__name__}, key=lambda s: (s[0].islower(), s))
    head = title or f"The program {getattr(program, 'name', '')} as builder code"
    lines = [f'"""{head} (generated by ir2builder, style {style})."""', "", "from __future__ import annotations",
             "", "import json", ""]
    joined = ", ".join(names)
    if len(f"from vecdsl_builder import {joined}") <= WIDTH:
        lines.append(f"from vecdsl_builder import {joined}")
    else:
        lines.append("from vecdsl_builder import (")
        line = "   "
        for name in names:
            if len(line) + len(name) + 2 > WIDTH:
                lines.append(line.rstrip())
                line = "   "
            line += f" {name},"
        lines.append(line.rstrip())
        lines.append(")")
    lines += ["", f"{variable}: {type(program).__name__} = {body}", "", 'if __name__ == "__main__":',
              f"    print(json.dumps({variable}.to_ir(), indent=2))", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vecdsl-ir2builder", description="IR document to Python builder code")
    parser.add_argument("ir", help="IR document (JSON); '-' reads standard input")
    parser.add_argument("-o", "--output", help="write the module here instead of standard output")
    parser.add_argument("--style", choices=["short", "nodes"], default="short")
    parser.add_argument("--name", default="program", help="the module variable that holds the Script")
    parser.add_argument("--title", help="the module docstring")
    args = parser.parse_args(argv)
    text = sys.stdin.read() if args.ir == "-" else Path(args.ir).read_text(encoding="utf-8")
    try:
        source = to_source(json.loads(text), style=args.style, variable=args.name, title=args.title)
    except (ValueError, KeyError, TypeError) as error:
        print(f"ir2builder: {error}", file=sys.stderr)
        return 1
    if args.output:
        Path(args.output).write_text(source, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(source)
    return 0


if __name__ == "__main__":
    sys.exit(main())
