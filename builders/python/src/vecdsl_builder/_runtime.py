"""Generic runtime of the generated node layer (BUILDERS.md, section 2).

Nothing here knows a node, a field or an enumeration by name: the generated module `_nodes.py` carries, for every
node class, a table of its fields (attribute, JSON key, type code), and this module interprets the table. The checks
are the ones BUILDERS.md, section 5, assigns to the builder: the Python type of each value, enumeration literals,
union membership and the qualified-name pattern of references. Names, linking, capability and the targets list are
the toolchain's (`prepare`), and no rule of the validator is repeated here.

Type codes (one string per field, written by the generator):

    s string   i integer   n number   b boolean   q qualified name (SEMANTICS N12)
    e:<Enum>   u:<Def> (a node class or a union X.any)   ?<code> nullable   [<code> list
    x:<code> vendor-keyed blocks (N13)   m:<code> string-keyed map   c:<value> constant   k:<v1>|<v2> inline enum
"""

from __future__ import annotations

import enum
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar, TypeAlias

JsonValue: TypeAlias = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]
QualifiedName: TypeAlias = str
"""A reference written as the qualified path of its target, for example `products.embedding` (SEMANTICS N12)."""

_QNAME = re.compile(r"^[^.#/]+(\.[^.#/]+)*(#[1-9][0-9]*)?$")


class BuilderError(TypeError):
    """A value the node layer cannot hold: a wrong type, an unknown enumeration literal or a node that its union does
    not admit. The message names the class, the field and the IR path of the value."""


class Node:
    """Base of every generated node. Subclasses are frozen dataclasses with keyword-only fields."""

    TAG: ClassVar[str | None] = None
    """The `$type` constant of the node, None for the document-level types (span, document, diagnostic)."""
    KIND: ClassVar[str] = ""
    """The schema `$def` name."""
    _FIELDS: ClassVar[tuple[tuple[str, str, str], ...]] = ()

    def __post_init__(self) -> None:
        for attribute, key, code in self._FIELDS:
            value = getattr(self, attribute)
            object.__setattr__(self, attribute, _check(value, code, f"{type(self).__name__}.{attribute}"))

    def to_json(self) -> dict[str, JsonValue]:
        """The IR object of this node: `$type` first, then every member in schema order, unwritten ones as N1 makes
        them (null, false, [] or {}). No `$norm`: normalization is the toolchain's (BUILDERS.md, section 6)."""
        out: dict[str, JsonValue] = {}
        if self.TAG is not None:
            out["$type"] = self.TAG
        for attribute, key, code in self._FIELDS:
            out[key] = _json(getattr(self, attribute), code)
        return out


class ProgramNode(Node):
    """The node class that the IR document's `program` member holds (Script). It adds the document form."""

    IR_VERSION: ClassVar[str] = ""

    def to_ir(self, *, validate: bool = False) -> dict[str, JsonValue]:
        """The IR document of this program: `vecdsl-ir`, `program`, and empty `spans` and `literals` (a builder
        program has no source text, so no positions and no literal texts, SEMANTICS N14). With `validate=True` the
        document is checked against the bundled IR JSON Schema (extra `schema`, package `jsonschema`)."""
        document: dict[str, JsonValue] = {"vecdsl-ir": self.IR_VERSION, "program": self.to_json(), "spans": {},
                                          "literals": {}}
        if validate:
            validate_document(document)
        return document


# ---------------------------------------------------------------- unions and enumerations (filled by _nodes.py)

UNIONS: dict[str, frozenset[str]] = {}
"""For every `X.any` union and every class `$def`: the `$def` names it admits."""
ENUMS: dict[str, frozenset[str]] = {}
CLASSES: dict[str, type[Node]] = {}
"""`$def` name -> generated class (for node classes the `$def` name is the `$type` tag)."""


def register(unions: Mapping[str, Sequence[str]], enums: Mapping[str, Sequence[str]],
             classes: Sequence[type[Node]]) -> None:
    for name, members in unions.items():
        UNIONS[name] = frozenset(members)
    for name, values in enums.items():
        ENUMS[name] = frozenset(values)
    for cls in classes:
        CLASSES[cls.KIND] = cls
        UNIONS.setdefault(cls.KIND, frozenset({cls.KIND}))


# ---------------------------------------------------------------- checks


def _fail(where: str, expected: str, value: object) -> BuilderError:
    shown = type(value).__name__ if not isinstance(value, (str, int, float)) else repr(value)
    return BuilderError(f"{where}: expected {expected}, got {shown}")


def _check(value: Any, code: str, where: str) -> Any:
    if code.startswith("?"):
        return None if value is None else _check(value, code[1:], where)
    if value is None:
        raise _fail(where, _describe(code), value)
    if code.startswith("["):
        if isinstance(value, (str, bytes, Mapping)) or not isinstance(value, Sequence):
            raise _fail(where, "a list", value)
        return tuple(_check(item, code[1:], f"{where}[{index}]") for index, item in enumerate(value))
    if code.startswith("x:"):
        if not isinstance(value, Mapping):
            raise _fail(where, "a mapping from vendor id to blocks", value)
        out: dict[str, tuple[tuple[Any, ...], ...]] = {}
        for vendor, blocks in value.items():
            vendor_id = _check(vendor, "e:VendorId", f"{where} key")
            if isinstance(blocks, (str, Mapping)) or not isinstance(blocks, Sequence):
                raise _fail(f"{where}[{vendor_id}]", "a list of blocks", blocks)
            out[vendor_id] = tuple(_check(block, "[" + code[2:], f"{where}[{vendor_id}][{index}]")
                                   for index, block in enumerate(blocks))
        return out
    if code.startswith("m:"):
        if not isinstance(value, Mapping):
            raise _fail(where, "a mapping", value)
        return {str(k): _check(v, code[2:], f"{where}[{k!r}]") for k, v in value.items()}
    if code.startswith("e:"):
        name = code[2:]
        raw = value.value if isinstance(value, enum.Enum) else value
        if not isinstance(raw, str) or raw not in ENUMS[name]:
            raise _fail(where, f"a literal of {name} ({', '.join(sorted(ENUMS[name]))})", value)
        return value
    if code.startswith("u:"):
        name = code[2:]
        kind = type(value).KIND if isinstance(value, Node) else None
        if kind is None or kind not in UNIONS[name]:
            raise _fail(where, f"a node of {name} ({', '.join(sorted(UNIONS[name]))})", value)
        return value
    if code.startswith("c:"):
        if value != code[2:]:
            raise _fail(where, repr(code[2:]), value)
        return value
    if code.startswith("k:"):
        if value not in code[2:].split("|"):
            raise _fail(where, " or ".join(repr(v) for v in code[2:].split("|")), value)
        return value
    if code == "s":
        if not isinstance(value, str):
            raise _fail(where, "a string", value)
        return value
    if code == "q":
        if not isinstance(value, str) or not _QNAME.match(value):
            raise _fail(where, "a qualified name such as 'products.embedding'", value)
        return value
    if code == "b":
        if not isinstance(value, bool):
            raise _fail(where, "a bool", value)
        return value
    if code == "i":
        if isinstance(value, bool) or not isinstance(value, int):
            raise _fail(where, "an int", value)
        return value
    if code == "n":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _fail(where, "a number", value)
        return value
    raise AssertionError(f"unknown type code {code}")


def _describe(code: str) -> str:
    return {"s": "a string", "q": "a qualified name", "b": "a bool", "i": "an int", "n": "a number"}.get(
        code, f"a value ({code})")


def _json(value: Any, code: str) -> JsonValue:
    if value is None:
        return None
    if code.startswith("?"):
        return _json(value, code[1:])
    if code.startswith("["):
        return [_json(item, code[1:]) for item in value]
    if code.startswith("x:"):
        return {vendor: [[_json(item, code[2:]) for item in block] for block in blocks]
                for vendor, blocks in value.items()}
    if code.startswith("m:"):
        return {k: _json(v, code[2:]) for k, v in value.items()}
    if isinstance(value, Node):
        return value.to_json()
    if isinstance(value, enum.Enum):
        return str(value.value)
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return int(value)  # N14: an integral number has no fraction in the IR
    return value  # type: ignore[no-any-return]


def validate_document(document: Mapping[str, Any]) -> None:
    """Check an IR document against the bundled IR JSON Schema. Raises `BuilderError` with the first violations."""
    try:
        import jsonschema
    except ImportError as error:  # pragma: no cover - depends on the extra
        raise BuilderError("validate=True needs the extra 'schema' (pip install vecdsl-builder[schema])") from error
    from importlib import resources

    schema = json.loads(resources.files("vecdsl_builder").joinpath("_schema/vecdsl-ir.schema.json")
                        .read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(document), key=lambda e: list(e.absolute_path))
    if errors:
        shown = "; ".join(f"/{'/'.join(str(p) for p in e.absolute_path)}: {e.message[:160]}" for e in errors[:3])
        raise BuilderError(f"the IR document does not validate against the IR schema: {shown}")
