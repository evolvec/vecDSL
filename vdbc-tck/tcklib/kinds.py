"""The result kind of every statement class (SPEC 6.5) and the views of the IR the Core checks compare with."""

from __future__ import annotations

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


def kind(method: dict[str, Any]) -> str:
    """The kind of an IR method node: SKIPPED for a `create connection`, else the table of SPEC 6.5."""
    cls = str(method["$type"])
    definition = method.get("definition")
    if cls == "Create" and isinstance(definition, dict) and definition.get("$type") == "Connection":
        return "SKIPPED"
    return KIND_OF[cls]


def literal(value: Any) -> Any:
    """The JSON value of an IR literal node (StringLit, NumberLit, BoolLit, NullLit, ListLit, SparseLit)."""
    if not isinstance(value, dict):
        return value
    node = value.get("$type")
    if node in ("StringLit", "NumberLit", "BoolLit"):
        return value["value"]
    if node == "NullLit":
        return None
    if node == "ListLit":
        return [literal(v) for v in value["items"]]
    return {k: literal(v) for k, v in value.items() if k != "$type"}


def parameters(program: dict[str, Any]) -> list[dict[str, Any]]:
    """`PreparedStatement.parameters()` as T-PREP-2 expects it, from the IR body."""
    result = []
    for parameter in program.get("parameters", []):
        default = parameter.get("defaultValue")
        result.append({"name": parameter["name"], "type": parameter["type"], "hasDefault": default is not None,
                       "default": literal(default) if default is not None else None})
    return result


def slots(node: Any, found: list[str]) -> list[str]:
    """The parameter names a node reads, in document order, each once."""
    if isinstance(node, dict):
        norm = node.get("$norm")
        if isinstance(norm, dict):
            slot = norm.get("slot")
            if isinstance(slot, dict) and slot.get("kind") == "param" and slot["name"] not in found:
                found.append(str(slot["name"]))
        for key, value in node.items():
            if key != "$norm":
                slots(value, found)
    elif isinstance(node, list):
        for value in node:
            slots(value, found)
    return found


def statements(program: dict[str, Any], explain: dict[str, Any]) -> list[dict[str, Any]]:
    """`PreparedStatement.statements()` as T-PREP-3 expects it: index, label, construct id, kind, parameters read."""
    methods = program.get("methods", [])
    listed = explain["statements"]
    if len(methods) != len(listed):
        raise ValueError(f"IR has {len(methods)} statements, explain lists {len(listed)}")
    result = []
    for index, (method, statement) in enumerate(zip(methods, listed)):
        if method.get("name") != statement["label"]:
            raise ValueError(f"statement {index}: IR label {method.get('name')!r}, explain {statement['label']!r}")
        result.append({"index": index, "label": statement["label"], "construct": statement["statement"],
                       "kind": kind(method), "parameters": slots(method, [])})
    return result


def score_info(program: dict[str, Any]) -> list[dict[str, Any]]:
    """`scoreInfo()` per scored statement as T-RS-2 expects it: the statement's `$norm.score` and `$norm.metric`."""
    result = []
    for index, method in enumerate(program.get("methods", [])):
        norm = method.get("$norm")
        if isinstance(norm, dict) and "score" in norm:
            result.append({"index": index, "label": method.get("name"), "score": norm["score"],
                           "metric": norm.get("metric")})
    return result
