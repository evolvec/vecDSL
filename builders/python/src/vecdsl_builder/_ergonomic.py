"""The ergonomic layer (BUILDERS.md, section 2, layer b): short forms that only construct node-layer objects.

Nothing here adds meaning. Every function returns nodes of `_nodes.py` that the long form would give, and the
program builder returns a `Script`. A short form exists only where the grammar has one obvious IR shape: literals
(`lit`, `vector`, `sparse`), slots (`param`, `env`), references (`ref`), filters (`where` with `eq`, `lt`, ...,
`and_`, `or_`, `not_`), query inputs (`query_vector`, `query_text`), inline records (`records`), output lists
(`output`) and the list of statements of a program (`program(...).param(...).statement(...)`).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import TypeAlias, TypeVar

from . import _enums as e
from . import _nodes as n
from ._runtime import JsonValue

LiteralValue: TypeAlias = (
    str | int | float | bool | None | n.LiteralAny | Sequence["LiteralValue"] | Mapping[int, float]
)
"""What `lit` accepts: a Python value, or a literal node as it is."""

_LITERAL_NODES = (n.StringLit, n.NumberLit, n.BoolLit, n.NullLit, n.ListLit, n.SparseLit, n.ParamRef, n.EnvRef)


def lit(value: LiteralValue) -> n.LiteralAny:
    """The literal node of a Python value: str, int or float, bool, None, a list (ListLit, recursively), a mapping
    from int to float (SparseLit). A literal node is returned as it is."""
    if isinstance(value, _LITERAL_NODES):
        return value
    if isinstance(value, bool):
        return n.BoolLit(value=value)
    if value is None:
        return n.NullLit()
    if isinstance(value, (int, float)):
        return n.NumberLit(value=value)
    if isinstance(value, str):
        return n.StringLit(value=value)
    if isinstance(value, Mapping):
        return sparse(value)
    if isinstance(value, Sequence):
        return n.ListLit(items=[lit(item) for item in value])
    raise TypeError(f"lit: no vecDSL literal for {type(value).__name__}")


def vector(*values: float) -> n.ListLit:
    """A dense vector literal: `vector(0.9, 0.1, 0.0)`."""
    return n.ListLit(items=[n.NumberLit(value=v) for v in values])


def sparse(entries: Mapping[int, float]) -> n.SparseLit:
    """A sparse vector literal from index -> weight, in the mapping's order."""
    return n.SparseLit(entries=[n.SparseEntry(index=i, weight=w) for i, w in entries.items()])


def param(name: str) -> n.ParamRef:
    """`$name`: a reference to a program parameter (SEMANTICS N9)."""
    return n.ParamRef(param=name)


def env(variable: str) -> n.EnvRef:
    """`env("V")`: an environment reference, resolved at execution (SEMANTICS N9)."""
    return n.EnvRef(variable=variable)


class Ref:
    """Qualified names below a named object: `ref("products").title == "products.title"` (SEMANTICS N12)."""

    __slots__ = ("_path",)

    def __init__(self, path: str) -> None:
        self._path = path

    def __getattr__(self, name: str) -> str:
        if name.startswith("__"):
            raise AttributeError(name)
        return f"{self._path}.{name}"

    def __getitem__(self, name: str) -> str:
        return f"{self._path}.{name}"

    def child(self, name: str) -> "Ref":
        return Ref(f"{self._path}.{name}")

    def __str__(self) -> str:
        return self._path

    def __repr__(self) -> str:
        return f"ref({self._path!r})"


def ref(path: str) -> Ref:
    return Ref(path)


def field_path(field: str, *sub_fields: str) -> n.FieldPath:
    return n.FieldPath(field=field, sub_fields=list(sub_fields))


# ---------------------------------------------------------------- filters


def _predicate(field: str | n.FieldPathAny, op: e.EComparisonOpLike, value: LiteralValue) -> n.Predicate:
    target = field if isinstance(field, n.FieldPath) else n.FieldPath(field=str(field))
    return n.Predicate(target=target, op=op, value=lit(value))


def eq(field: str | n.FieldPathAny, value: LiteralValue) -> n.Predicate:
    return _predicate(field, e.EComparisonOp.EQ, value)


def neq(field: str | n.FieldPathAny, value: LiteralValue) -> n.Predicate:
    return _predicate(field, e.EComparisonOp.NEQ, value)


def lt(field: str | n.FieldPathAny, value: LiteralValue) -> n.Predicate:
    return _predicate(field, e.EComparisonOp.LT, value)


def lte(field: str | n.FieldPathAny, value: LiteralValue) -> n.Predicate:
    return _predicate(field, e.EComparisonOp.LTE, value)


def gt(field: str | n.FieldPathAny, value: LiteralValue) -> n.Predicate:
    return _predicate(field, e.EComparisonOp.GT, value)


def gte(field: str | n.FieldPathAny, value: LiteralValue) -> n.Predicate:
    return _predicate(field, e.EComparisonOp.GTE, value)


def in_(field: str | n.FieldPathAny, values: Sequence[LiteralValue]) -> n.Predicate:
    return _predicate(field, e.EComparisonOp.IN, list(values))


def contains(field: str | n.FieldPathAny, value: LiteralValue) -> n.Predicate:
    return _predicate(field, e.EComparisonOp.CONTAINS, value)


def and_(first: n.ConditionAny, second: n.ConditionAny, *more: n.ConditionAny) -> n.AndCondition:
    """Left-nested, as the grammar parses `a and b and c` (`{AndCondition.left=current}`)."""
    out = n.AndCondition(left=first, right=second)
    for condition in more:
        out = n.AndCondition(left=out, right=condition)
    return out


def or_(first: n.ConditionAny, second: n.ConditionAny, *more: n.ConditionAny) -> n.OrCondition:
    out = n.OrCondition(left=first, right=second)
    for condition in more:
        out = n.OrCondition(left=out, right=condition)
    return out


def not_(operand: n.ConditionAny) -> n.NotCondition:
    return n.NotCondition(operand=operand)


def where(condition: n.ConditionAny) -> n.FilterBlock:
    return n.FilterBlock(condition=condition)


# ---------------------------------------------------------------- inputs, outputs, records


def query_vector(value: LiteralValue) -> n.QueryInput:
    return n.QueryInput(kind=e.EQueryInputMode.VECTOR, value=lit(value))


def query_text(value: LiteralValue) -> n.QueryInput:
    return n.QueryInput(kind=e.EQueryInputMode.TEXT, value=lit(value))


def output(*fields: str) -> n.OutputSpec:
    return n.OutputSpec(fields=list(fields))


def records(collection: str, *rows: Mapping[str, LiteralValue]) -> n.InlineRecords:
    """Inline records; each key is a field name of `collection` and becomes the qualified name `collection.key`."""
    return n.InlineRecords(records=[
        n.RecordLiteral(entries=[n.RecordEntry(field=f"{collection}.{key}", value=lit(value))
                                 for key, value in row.items()])
        for row in rows])


# ---------------------------------------------------------------- the program as a list of statements

M = TypeVar("M", bound=n.MethodAny)


def label(name: str, statement: M) -> M:
    """The statement with its label (`name: statement`)."""
    return dataclasses.replace(statement, name=name)


class ProgramBuilder:
    """A program built statement by statement: `program("p", targets=["duckdb"]).param(...).statement(...)`.
    `build()` returns the `Script`; `to_ir()` its IR document."""

    def __init__(self, name: str, *, targets: Sequence[e.VendorIdLike] = (), version: str | None = None,
                 description: str | None = None, host_language: e.EHostLanguageLike | None = None) -> None:
        self._name = name
        self._targets = list(targets)
        self._version = version
        self._description = description
        self._host_language = host_language
        self._parameters: list[n.ParameterAny] = []
        self._methods: list[n.MethodAny] = []

    def param(self, name: str, type: e.EParamTypeLike, default: LiteralValue | None = None) -> "ProgramBuilder":
        self._parameters.append(n.Parameter(name=name, type=type,
                                            default_value=lit(default) if default is not None else None))
        return self

    def statement(self, name: str | None, method: n.MethodAny) -> "ProgramBuilder":
        self._methods.append(label(name, method) if name is not None else method)
        return self

    def build(self) -> n.Script:
        return n.Script(name=self._name, targets=list(self._targets), version=self._version,
                        description=self._description, host_language=self._host_language,
                        parameters=list(self._parameters), methods=list(self._methods))

    def to_ir(self, *, validate: bool = False) -> dict[str, JsonValue]:
        return self.build().to_ir(validate=validate)


def program(name: str, *, targets: Sequence[e.VendorIdLike] = (), version: str | None = None,
            description: str | None = None, host_language: e.EHostLanguageLike | None = None) -> ProgramBuilder:
    return ProgramBuilder(name, targets=targets, version=version, description=description,
                          host_language=host_language)
