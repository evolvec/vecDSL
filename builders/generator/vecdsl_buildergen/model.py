"""The host-neutral model the builder generators work from.

Inputs (both read from the repository, no network):

- `spec/ir/vecdsl-ir-1.1.schema.json`: every `$def` becomes one host construct (enumeration, node type, union, or a
  document-level type). The schema is the only source of the shape of the IR.
- `spec/GRAMMAR.md` (generated from `VecDSL-1.1.xtext`): the grammar decides which single-valued attributes every
  derivation of a class assigns. The schema cannot say this, because N1 makes every unwritten attribute `null` and
  the inferred Ecore model has no lower bounds (METAMODEL.md: every feature 0..1 or 0..*), so a builder that took
  required-ness from the schema alone would have no required argument at all.

The model is plain data. Host emitters (`emit_python`, `emit_typescript`, `emit_java`) read it and the naming map
(`naming`), and nothing else.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

QNAME_PATTERN = "^[^.#/]+(\\.[^.#/]+)*(#[1-9][0-9]*)?$"


# ---------------------------------------------------------------- type expressions


@dataclass(frozen=True)
class Prim:
    """string, integer, number or boolean."""

    name: str


@dataclass(frozen=True)
class QName:
    """A reference: the qualified path of its target (SEMANTICS N12), a string with the schema's pattern."""


@dataclass(frozen=True)
class EnumRef:
    name: str


@dataclass(frozen=True)
class NodeRef:
    """A `$ref` to a node `$def` or to a union `X.any`."""

    name: str


@dataclass(frozen=True)
class Array:
    item: "TypeExpr"


@dataclass(frozen=True)
class Nullable:
    inner: "TypeExpr"


@dataclass(frozen=True)
class VendorMap:
    """`extensions`: an object keyed by vendor id, each value a list of blocks, each block a list of items (N13)."""

    item: "TypeExpr"


@dataclass(frozen=True)
class StringMap:
    """An object with arbitrary string keys (the document's `spans` and `literals`)."""

    value: "TypeExpr"


@dataclass(frozen=True)
class Const:
    value: str


@dataclass(frozen=True)
class EnumInline:
    """An inline `enum` of strings (the document's `vecdsl-ir`)."""

    values: tuple[str, ...]


TypeExpr = Prim | QName | EnumRef | NodeRef | Array | Nullable | VendorMap | StringMap | Const | EnumInline


# ---------------------------------------------------------------- definitions


@dataclass
class Prop:
    json: str
    type: TypeExpr
    required: bool = False  # a keyword argument without default in every host (grammar-derived)
    order: int = 0


def is_required(prop: Prop) -> bool:
    """A required argument in every host: assigned by every grammar derivation, or a non-null member that N1
    gives no default (the integers of a span, a diagnostic's message)."""
    if prop.required:
        return True
    expr = prop.type
    return not isinstance(expr, (Nullable, Array, VendorMap, StringMap, Const, EnumInline)) and expr != Prim("boolean")


@dataclass
class EnumDef:
    name: str
    values: tuple[str, ...]


@dataclass
class NodeDef:
    name: str  # the $def name
    tag: str | None  # the `$type` constant, None for document-level types (span, document, ...)
    props: list[Prop]
    norm: bool  # the schema allows a derived `$norm` member (never a builder input)
    unions: list[str] = field(default_factory=list)  # the `.any` unions that admit this node


@dataclass
class UnionDef:
    name: str  # "Alias.any"
    members: tuple[str, ...]


@dataclass
class Gap:
    where: str
    what: str


@dataclass
class Model:
    schema_id: str
    ir_version: str
    enums: list[EnumDef]
    nodes: list[NodeDef]
    unions: list[UnionDef]
    gaps: list[Gap]
    defs_total: int
    required_source: dict[str, list[str]]  # class -> required features, as the grammar gives them
    omitted_norm: list[str]  # node names whose `$norm` member is not a builder input

    def node(self, name: str) -> NodeDef:
        for node in self.nodes:
            if node.name == name:
                return node
        raise KeyError(name)

    @property
    def covered(self) -> int:
        return len(self.enums) + len(self.nodes) + len(self.unions)


# ---------------------------------------------------------------- schema reading


def _type(prop: dict[str, Any], where: str, gaps: list[Gap]) -> TypeExpr | None:
    if "anyOf" in prop:
        alternatives = [p for p in prop["anyOf"] if p.get("type") != "null"]
        nullable = len(alternatives) != len(prop["anyOf"])
        if len(alternatives) != 1:
            gaps.append(Gap(where, f"anyOf with {len(alternatives)} non-null alternatives"))
            return None
        inner = _type(alternatives[0], where, gaps)
        if inner is None:
            return None
        return Nullable(inner) if nullable else inner
    if "$ref" in prop:
        target = prop["$ref"].split("/")[-1]
        if target == "VendorId" or re.fullmatch(r"E[A-Z]\w*", target) and not target.endswith(".any"):
            return EnumRef(target)
        return NodeRef(target)
    if "const" in prop:
        return Const(str(prop["const"]))
    if "enum" in prop:
        return EnumInline(tuple(str(v) for v in prop["enum"]))
    kind = prop.get("type")
    if kind == "string" and "pattern" in prop:
        if prop["pattern"] != QNAME_PATTERN:
            gaps.append(Gap(where, f"string pattern {prop['pattern']} is not the qualified-name pattern"))
            return None
        return QName()
    if kind in ("string", "integer", "number", "boolean"):
        return Prim(kind)
    if kind == "array":
        item = _type(prop["items"], where + "[]", gaps)
        return Array(item) if item is not None else None
    if kind == "object":
        if prop.get("propertyNames", {}).get("$ref", "").endswith("/VendorId"):
            blocks = prop["additionalProperties"]
            if blocks.get("type") == "array" and blocks["items"].get("type") == "array":
                item = _type(blocks["items"]["items"], where + "{}[][]", gaps)
                return VendorMap(item) if item is not None else None
        if "additionalProperties" in prop and "properties" not in prop:
            value = _type(prop["additionalProperties"], where + "{}", gaps)
            return StringMap(value) if value is not None else None
    gaps.append(Gap(where, f"unmapped schema construct {json.dumps(prop, sort_keys=True)[:120]}"))
    return None


def load(schema_path: Path, grammar_path: Path) -> Model:
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    defs: dict[str, Any] = schema["$defs"]
    gaps: list[Gap] = []
    enums: list[EnumDef] = []
    nodes: list[NodeDef] = []
    unions: list[UnionDef] = []
    omitted_norm: list[str] = []
    for name, body in defs.items():
        if "enum" in body:
            enums.append(EnumDef(name, tuple(str(v) for v in body["enum"])))
        elif "oneOf" in body:
            members = []
            for alternative in body["oneOf"]:
                if "$ref" not in alternative:
                    gaps.append(Gap(name, "a union member that is not a $ref"))
                    continue
                members.append(alternative["$ref"].split("/")[-1])
            unions.append(UnionDef(name, tuple(members)))
        elif body.get("type") == "object" and "properties" in body:
            props: list[Prop] = []
            tag = None
            norm = False
            for order, (key, prop) in enumerate(body["properties"].items()):
                if key == "$type":
                    tag = prop.get("const")
                    continue
                if key == "$norm":
                    norm = True
                    continue
                expr = _type(prop, f"{name}.{key}", gaps)
                if expr is not None:
                    props.append(Prop(key, expr, order=order))
            if norm:
                omitted_norm.append(name)
            nodes.append(NodeDef(name, tag, props, norm))
        else:
            gaps.append(Gap(name, "a $def that is neither an enumeration, a union nor an object"))
    for union in unions:
        for member in union.members:
            for node in nodes:
                if node.name == member:
                    node.unions.append(union.name)
    required = grammar_required(grammar_path)
    for node in nodes:
        features = required.get(node.name, [])
        known = {p.json: p for p in node.props}
        for feature in features:
            prop = known.get(feature)
            if prop is None:
                gaps.append(Gap(f"{node.name}.{feature}", "a feature the grammar assigns that the schema lacks"))
                continue
            # Flags are booleans whose N1 default is false, lists default to empty: neither becomes required.
            inner = prop.type.inner if isinstance(prop.type, Nullable) else prop.type
            if isinstance(inner, (Array, VendorMap)) or inner == Prim("boolean"):
                continue
            prop.required = True
    version_values = defs["document"]["properties"]["vecdsl-ir"]["enum"]
    return Model(schema.get("$id", ""), str(version_values[-1]), enums, nodes, unions, gaps, len(defs),
                 {k: v for k, v in sorted(required.items())}, omitted_norm)


# ---------------------------------------------------------------- grammar: features every derivation assigns


@dataclass
class _Seq:
    items: list[Any]


@dataclass
class _Alt:
    options: list[Any]


@dataclass
class _Rep:
    item: Any
    op: str  # ? * +


@dataclass
class _Assign:
    feature: str
    op: str  # = += ?=


@dataclass
class _Call:
    rule: str


@dataclass
class _Action:
    cls: str
    feature: str | None


_TOKEN = re.compile(r"""\s*(?:
    (?P<kw>'(?:[^'\\]|\\.)*')
  | (?P<action>\{\s*(?P<acls>\w+)(?:\s*\.\s*(?P<afeat>\w+)\s*\+?=\s*current)?\s*\})
  | (?P<assign>(?P<feat>\w+)\s*(?P<aop>\+=|\?=|=))
  | (?P<ref>\[[^\]]*\])
  | (?P<punct>[()|?*+])
  | (?P<name>\w+)
)""", re.X)


def _tokens(text: str) -> list[tuple[str, str, Any]]:
    out: list[tuple[str, str, Any]] = []
    pos = 0
    text = text.strip()
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if not match or match.end() == pos:
            raise ValueError(f"grammar token at {text[pos:pos + 30]!r}")
        pos = match.end()
        if match.group("kw"):
            out.append(("kw", match.group("kw"), None))
        elif match.group("action"):
            out.append(("action", match.group("acls"), match.group("afeat")))
        elif match.group("assign"):
            out.append(("assign", match.group("feat"), match.group("aop")))
        elif match.group("ref"):
            out.append(("ref", match.group("ref"), None))
        elif match.group("punct"):
            out.append(("punct", match.group("punct"), None))
        else:
            out.append(("name", match.group("name"), None))
    return out


class _Parser:
    def __init__(self, tokens: list[tuple[str, str, Any]]) -> None:
        self.tokens = tokens
        self.pos = 0

    def peek(self) -> tuple[str, str, Any] | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def alt(self) -> Any:
        options = [self.seq()]
        while (token := self.peek()) and token[:2] == ("punct", "|"):
            self.pos += 1
            options.append(self.seq())
        return options[0] if len(options) == 1 else _Alt(options)

    def seq(self) -> _Seq:
        items: list[Any] = []
        while (token := self.peek()) and not (token[0] == "punct" and token[1] in "|)"):
            items.append(self.postfix())
        return _Seq(items)

    def postfix(self) -> Any:
        item = self.atom()
        token = self.peek()
        if token and token[0] == "punct" and token[1] in "?*+":
            self.pos += 1
            return _Rep(item, token[1])
        return item

    def atom(self) -> Any:
        token = self.tokens[self.pos]
        self.pos += 1
        kind, value, extra = token
        if kind == "punct" and value == "(":
            inner = self.alt()
            closing = self.tokens[self.pos]
            assert closing[:2] == ("punct", ")"), closing
            self.pos += 1
            return inner
        if kind == "assign":
            # the assigned element: a keyword, a cross-reference, a rule call or a parenthesized group
            self.atom()
            return _Assign(value, extra)
        if kind == "action":
            return _Action(value, extra)
        if kind == "name":
            return _Call(value)
        return None  # keyword or bare cross-reference


def _must(node: Any, fragments: dict[str, Any], depth: int = 0) -> set[str]:
    if node is None or isinstance(node, _Action):
        return set()
    if isinstance(node, _Assign):
        return {node.feature}
    if isinstance(node, _Call):
        if node.rule in fragments and depth < 10:
            return _must(fragments[node.rule], fragments, depth + 1)
        return set()
    if isinstance(node, _Rep):
        return _must(node.item, fragments, depth) if node.op == "+" else set()
    if isinstance(node, _Seq):
        out: set[str] = set()
        for item in node.items:
            out |= _must(item, fragments, depth)
        return out
    if isinstance(node, _Alt):
        sets = [_must(option, fragments, depth) for option in node.options]
        return set.intersection(*sets) if sets else set()
    raise TypeError(node)


def _actions(node: Any, fragments: dict[str, Any], found: dict[str, list[set[str]]]) -> None:
    """For each action `{T}` or `{T.f=current}`: the features assigned after it in its sequence."""
    if isinstance(node, _Seq):
        for index, item in enumerate(node.items):
            if isinstance(item, _Action):
                rest = _must(_Seq(node.items[index + 1:]), fragments)
                if item.feature:
                    rest.add(item.feature)
                found.setdefault(item.cls, []).append(rest)
            else:
                _actions(item, fragments, found)
    elif isinstance(node, _Alt):
        for option in node.options:
            _actions(option, fragments, found)
    elif isinstance(node, _Rep):
        _actions(node.item, fragments, found)


def grammar_required(grammar_path: Path) -> dict[str, list[str]]:
    text = grammar_path.read_text(encoding="utf-8")
    sections = re.split(r"^### ", text, flags=re.M)[1:]
    bodies: dict[str, Any] = {}
    fragments: dict[str, Any] = {}
    returns: dict[str, str] = {}
    for section in sections:
        header = section.split("\n", 1)[0].strip()
        if header.startswith(("enum ", "datatype ", "terminal ")):
            continue
        block = re.search(r"```\n(.*?)\n```", section, re.S)
        if not block or "::=" not in block.group(1):
            continue
        rule, body = block.group(1).split("::=", 1)
        rule = rule.strip()
        parsed = _Parser(_tokens(body)).alt()
        if header.startswith("fragment "):
            fragments[rule] = parsed
            continue
        returned = re.search(r"\(returns (\w+)\)", header)
        if returned:
            returns[rule] = returned.group(1)
        bodies[rule] = parsed
    sites: dict[str, list[set[str]]] = {}
    for rule, parsed in bodies.items():
        _actions(parsed, fragments, sites)
        if rule in returns:
            continue
        leading = isinstance(parsed, _Seq) and parsed.items and isinstance(parsed.items[0], _Action)
        if not leading:
            sites.setdefault(rule, []).append(_must(parsed, fragments))
    return {cls: sorted(set.intersection(*sets)) for cls, sets in sites.items() if sets}


# ---------------------------------------------------------------- closure (the spikes emit a closed subset)


def _refs(expr: TypeExpr) -> set[str]:
    if isinstance(expr, Nullable):
        return _refs(expr.inner)
    if isinstance(expr, Array):
        return _refs(expr.item)
    if isinstance(expr, VendorMap):
        return _refs(expr.item) | {"VendorId"}
    if isinstance(expr, StringMap):
        return _refs(expr.value)
    if isinstance(expr, (EnumRef, NodeRef)):
        return {expr.name}
    return set()


def closure(model: Model, roots: list[str]) -> list[str]:
    """The $defs the roots need, in schema order."""
    nodes = {n.name: n for n in model.nodes}
    unions = {u.name: u for u in model.unions}
    seen: set[str] = set()
    todo = list(roots)
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        if name in nodes:
            for prop in nodes[name].props:
                todo.extend(_refs(prop.type))
        if name in unions:
            todo.extend(unions[name].members)
    order = [e.name for e in model.enums] + [n.name for n in model.nodes] + [u.name for u in model.unions]
    return [name for name in order if name in seen]
