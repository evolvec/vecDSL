"""Views of an IR document (vecdsl-ir 1.0) that the core reads: kinds, parameters, slots, collections, spans."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

KINDS: dict[str, tuple[str, ...]] = {
    "ROWS": ("VectorSearch", "KeywordSearch", "HybridSearch", "RecommendSearch", "GetById", "Scroll", "Sample",
             "GenerativeSearch"),
    "COUNT": ("Insert", "Upsert", "Update", "Delete", "BulkImport"),
    "VALUE": ("Count", "Describe", "DistanceMatrix", "ListObjects", "AwaitIndex"),
    "DONE": ("Create", "Alter", "Drop", "Load", "Release", "Flush", "Compact", "Snapshot", "Restore", "DropSnapshot",
             "Clone", "RebuildIndex", "SwapAlias", "RefreshExternal", "Truncate", "EmbeddingMigration"),
    "BATCH": ("BatchQuery", "Transaction"),
}
KIND_OF = {cls: kind for kind, classes in KINDS.items() for cls in classes}
SECRET_ATTRIBUTES = ("apiKey", "password", "token")


def is_connection(method: dict[str, Any]) -> bool:
    definition = method.get("definition")
    return method.get("$type") == "Create" and isinstance(definition, dict) and definition.get("$type") == "Connection"


def kind(method: dict[str, Any]) -> str:
    """The result kind of a statement: SKIPPED for a connection statement, else the table of SPEC 6.5."""
    if is_connection(method):
        return "SKIPPED"
    return KIND_OF.get(str(method.get("$type")), "DONE")


def literal(value: Any) -> Any:
    """The JSON value of an IR literal node."""
    if not isinstance(value, dict):
        return value
    node = value.get("$type")
    if node in ("StringLit", "NumberLit", "BoolLit"):
        return value.get("value")
    if node == "NullLit":
        return None
    if node == "ListLit":
        return [literal(v) for v in value.get("items", [])]
    if node == "SparseLit":
        return {k: literal(v) for k, v in value.items() if k not in ("$type", "$norm")}
    return {k: literal(v) for k, v in value.items() if k not in ("$type", "$norm")}


def walk(node: Any, path: str = "") -> Iterator[tuple[str, dict[str, Any]]]:
    """Every object of a subtree with its JSON pointer, in document order ($norm members excluded)."""
    if isinstance(node, dict):
        yield path, node
        for key, value in node.items():
            if key != "$norm":
                yield from walk(value, f"{path}/{_escape(key)}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from walk(value, f"{path}/{index}")


def _escape(key: str) -> str:
    return key.replace("~", "~0").replace("/", "~1")


def slots(method: dict[str, Any], kind_of_slot: str = "param") -> list[str]:
    """The names of the parameters (or environment variables) a statement reads, in document order, each once."""
    found: list[str] = []
    for _path, node in walk(method):
        norm = node.get("$norm")
        if isinstance(norm, dict):
            slot = norm.get("slot")
            if isinstance(slot, dict) and slot.get("kind") == kind_of_slot and slot.get("name") not in found:
                found.append(str(slot.get("name")))
    return found


def collections(program: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The collection definitions of the program by name (`create collection` statements, nested ones included)."""
    found: dict[str, dict[str, Any]] = {}
    for _path, node in walk(program.get("methods", [])):
        if node.get("$type") == "VectorCollection" and isinstance(node.get("name"), str):
            found.setdefault(str(node["name"]), node)
    return found


def vector_dimensions(program: dict[str, Any]) -> dict[str, int]:
    """The declared dimension of every vector field, by qualified name `collection.field`."""
    dims: dict[str, int] = {}
    for name, collection in collections(program).items():
        for field in collection.get("fields", []):
            if isinstance(field, dict) and field.get("$type") == "VectorField" and isinstance(field.get("dimension"), int):
                dims[f"{name}.{field['name']}"] = int(field["dimension"])
    return dims


def query_vector_uses(program: dict[str, Any]) -> list[tuple[int, str, str, int]]:
    """(statement index, parameter, vector field, dimension) for every parameter a statement uses as the query vector
    of a field with a declared dimension."""
    dims = vector_dimensions(program)
    uses: list[tuple[int, str, str, int]] = []
    for index, method in enumerate(program.get("methods", [])):
        _query_uses(method, None, index, dims, uses)
    return uses


def _query_uses(node: Any, field: str | None, index: int, dims: dict[str, int],
                uses: list[tuple[int, str, str, int]]) -> None:
    if isinstance(node, dict):
        own = node.get("vectorField")
        norm = node.get("$norm")
        if isinstance(own, str):
            field = own
        elif isinstance(norm, dict) and isinstance(norm.get("field"), str):
            field = str(norm["field"])
        if node.get("$type") == "QueryInput" and node.get("kind") == "vector":
            value = node.get("value")
            if isinstance(value, dict) and value.get("$type") == "ParamRef" and field in dims:
                assert field is not None
                entry = (index, str(value.get("param")), field, dims[field])
                if entry not in uses:
                    uses.append(entry)
        for key, value in node.items():
            if key != "$norm":
                _query_uses(value, field, index, dims, uses)
    elif isinstance(node, list):
        for value in node:
            _query_uses(value, field, index, dims, uses)


def binary32_fields(program: dict[str, Any]) -> dict[str, list[str]]:
    """Parameter of type records to the fields of the collections it is written into whose values are binary32: the
    `float` fields, and the `array` fields of element type `float`, of every collection that an insert, upsert or
    update with `from-param` writes it into. Only collections defined in the program are known; a collection defined
    elsewhere keeps the values as bound (its engine stores them in its own type)."""
    defined = collections(program)
    found: dict[str, list[str]] = {}
    for _path, node in walk(program.get("methods", [])):
        source = node.get("source")
        if not (isinstance(source, dict) and source.get("$type") == "ParamSource"):
            continue
        param = source.get("param")
        collection = defined.get(str(node.get("collection")))
        if not (isinstance(param, dict) and collection):
            continue
        names = found.setdefault(str(param.get("param")), [])
        for field in collection.get("fields", []):
            if (isinstance(field, dict) and field.get("$type") == "PayloadField"
                    and (field.get("type") == "float" or field.get("type") == "array" and field.get("elementType") == "float")
                    and field.get("name") not in names):
                names.append(str(field["name"]))
    return found


NULL_COMPARED = ("eq", "neq", "in", "not_in")


def null_compared(program: dict[str, Any]) -> dict[int, list[str]]:
    """Statement index to the parameters that a comparison eq, neq, in or not_in takes as its value, alone or as an item of
    a list: a null bound to one of them is the comparison with null that the validator refuses at
    check (wf.cmp.nullLiteral), so the pre-flight check refuses it the same way."""
    found: dict[int, list[str]] = {}
    for index, method in enumerate(program.get("methods", [])):
        names: list[str] = []
        for _path, node in walk(method):
            if node.get("$type") == "Predicate" and node.get("op") in NULL_COMPARED:
                for _inner, value in walk(node.get("value")):
                    if value.get("$type") == "ParamRef" and str(value.get("param")) not in names:
                        names.append(str(value.get("param")))
        if names:
            found[index] = names
    return found


def secret_literals(program: dict[str, Any]) -> list[tuple[int, str, str, str]]:
    """(statement index, JSON pointer, attribute, connection name) for every string literal written in a
    secret-bearing attribute of a connection."""
    found: list[tuple[int, str, str, str]] = []
    for index, method in enumerate(program.get("methods", [])):
        for path, node in walk(method, f"/methods/{index}"):
            if node.get("$type") != "Connection":
                continue
            for attribute in SECRET_ATTRIBUTES:
                value = node.get(attribute)
                if isinstance(value, dict) and value.get("$type") == "StringLit":
                    found.append((index, f"{path}/{attribute}", attribute, str(node.get("name"))))
    return found


def first_pointer(method: dict[str, Any], base: str, cls: str) -> str | None:
    """The JSON pointer of the first object of class `cls` inside a statement."""
    for path, node in walk(method, base):
        if node.get("$type") == cls:
            return path
    return None


def offset_of(text: str, line: int, column: int) -> int:
    """The UTF-16 offset of a 1-based line and column (the column counts UTF-16 code units, as the toolchain's)."""
    offset = 0
    current = 1
    position = 0
    while current < line and position < len(text):
        end = text.find("\n", position)
        if end < 0:
            break
        offset += _utf16(text[position:end + 1])
        position = end + 1
        current += 1
    return offset + max(0, column - 1)


def _utf16(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2
