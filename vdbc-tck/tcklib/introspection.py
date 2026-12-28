"""D31: the values of introspection statements compared by kind and by the keys the program names.

`describe <collection>` (with `stats` and `index progress`: the samples' `info`) and `await index` (Method Describe and
Method AwaitIndex of the IR, the two statements whose VALUE is the server's own description, SERVER_STATE_CONSTRUCTS of
compare.py) return what the vendor's SDK returns, and the SDKs of one vendor shape the same answer differently: pymilvus
flattens an index description into one dict, the Node SDK returns the gRPC message (parameters as a key/value list,
the index parameters as a JSON string, server ids and versions), and the Java core writes the Java SDK's response
objects as their toString. For a target with a mapping below, the TCK compares the statement's
kind (in compare_results, as before) and the *view* of its value: the keys the program names, normalized by the
vendor's mapping. Everything else in the value (ids, channels, versions, timestamps, the server's defaults, progress
counters) is not compared. A target without a mapping, and a value no mapping recognizes, is compared as before
(stable_describe, rule 8 of record_results.py), so D31 changes nothing else.

The view, per statement (one mapping per vendor, documented in DECISIONS.md D31 and vdbc-tck/expected/README.md):

  await index   {"index": name, "field", "type", "metric", "params": {declared parameter: text}}
  describe      {"collection": {"name", "description", "aliases" (sorted), "ttlSeconds",
                                "fields": [{"name", "type", "element", "primary", "nullable", "dim", "maxLength",
                                            "maxCapacity", "analyzer", "match"}] (by name),
                                "functions": [{"name", "type", "input", "output"}] (by name)},
                 "count": the stats' row count, "indexes": [the await-index view of each index] (by name)}

Comparison of two views (the recording's, `want`, and the observation's, `got`): every key the recording's view holds
must be equal in the observation's view, except a key the observing host does not report at all (None: the generated
runtime of that host does not return it, for example the Java runtime's await index returns the name and the state it
waited for, not the index's type), which is listed apart and not a difference. The identifying keys (an index's name,
a collection's name) are always required. Names and types compare as text, case and underscores aside
(FLOAT_VECTOR = FloatVector), parameters as text (16 = "16").
"""

from __future__ import annotations

import ast
import json
from collections.abc import Callable
from typing import Any

INTROSPECTION = frozenset({"Method Describe", "Method AwaitIndex"})
"""The constructs D31 applies to (the IR's Describe and AwaitIndex; compare.SERVER_STATE_CONSTRUCTS)."""

# ---------------------------------------------------------------- the Java SDK's toString (Milvus)


class _Text:
    """A small reader of the Java SDK's toString: Name{k=v, ...}, {k=v, ...}, [a, b], 'quoted', bare."""

    def __init__(self, text: str) -> None:
        self.s = text
        self.i = 0

    def peek(self) -> str:
        return self.s[self.i] if self.i < len(self.s) else ""

    def skip(self) -> None:
        while self.peek() == " ":
            self.i += 1

    def value(self) -> Any:
        self.skip()
        c = self.peek()
        if c == "'":
            end = self.i + 1
            while end < len(self.s) and not (self.s[end] == "'" and (end + 1 == len(self.s) or self.s[end + 1] in ",}]")):
                end += 1
            out = self.s[self.i + 1:end]
            self.i = end + 1
            return out
        if c == "[":
            self.i += 1
            items: list[Any] = []
            self.skip()
            if self.peek() == "]":
                self.i += 1
                return items
            while True:
                items.append(self.value())
                self.skip()
                if self.peek() == ",":
                    self.i += 1
                    continue
                if self.peek() == "]":
                    self.i += 1
                return items
        if c == "{":
            return self.members(None)
        start = self.i
        while self.i < len(self.s) and self.s[self.i] not in ",}]{":
            self.i += 1
        word = self.s[start:self.i].strip()
        if self.peek() == "{" and word and word.replace("$", "").replace(".", "").isidentifier():
            return self.members(word)
        return None if word == "null" else word

    def members(self, name: str | None) -> dict[str, Any]:
        self.i += 1  # {
        out: dict[str, Any] = {} if name is None else {"__class__": name}
        while True:
            self.skip()
            if self.peek() == "}":
                self.i += 1
                return out
            if self.peek() == "":
                return out
            start = self.i
            while self.i < len(self.s) and self.s[self.i] not in "=,}":
                self.i += 1
            key = self.s[start:self.i].strip()
            if self.peek() == "=":
                self.i += 1
                out[key] = self.value()
            else:
                out[key] = None
            self.skip()
            if self.peek() == ",":
                self.i += 1


def java_text(value: Any) -> Any:
    """The parsed form of a Java SDK object written as its toString ("DescribeIndexResp{...}"); other values as they are."""
    if isinstance(value, str) and "{" in value and value.rstrip().endswith("}") and value.split("{", 1)[0].isidentifier():
        try:
            return _Text(value).value()
        except (IndexError, ValueError):
            return value
    if isinstance(value, dict):
        return {k: java_text(v) for k, v in value.items()}
    return value

# ---------------------------------------------------------------- Milvus


MILVUS_DATA_TYPES = {0: "None", 1: "Bool", 2: "Int8", 3: "Int16", 4: "Int32", 5: "Int64", 10: "Float", 11: "Double",
                     20: "String", 21: "VarChar", 22: "Array", 23: "JSON", 24: "Geometry", 25: "Text",
                     26: "Timestamptz", 100: "BinaryVector", 101: "FloatVector", 102: "Float16Vector",
                     103: "BFloat16Vector", 104: "SparseFloatVector", 105: "Int8Vector", 106: "ArrayOfVector",
                     200: "ArrayOfStruct", 201: "Struct"}
"""milvus.proto's DataType numbers, as pymilvus writes them in describe_collection (`type`, `element_type`)."""
MILVUS_FUNCTION_TYPES = {0: "Unknown", 1: "BM25", 2: "TextEmbedding", 3: "Rerank", 4: "MinHash"}
"""milvus.proto's FunctionType numbers, as pymilvus writes them (`functions[].type`)."""
_MILVUS_INDEX_KEYS = frozenset({"index_type", "metric_type", "field_name", "index_name", "total_rows", "indexed_rows",
                                "pending_index_rows", "state", "index_state_fail_reason", "indexID", "min_index_version",
                                "max_index_version", "params", "mmap.enabled"})
"""Keys of an index description that are not a declared parameter (pymilvus flattens the parameters among them)."""


def _name(value: Any) -> str | None:
    """A type or enum name as text, case and underscores aside; numbers through MILVUS_DATA_TYPES."""
    if value is None or value == "None" or value == "":
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        value = MILVUS_DATA_TYPES.get(value, str(value))
    return str(value).replace("_", "").lower()


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _flag(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value.lower() == "true"
    return bool(value)


def _pairs(value: Any) -> dict[str, Any]:
    """A key/value list of the gRPC message ([{key, value}]) or a map, as a dict."""
    if isinstance(value, list):
        return {str(p.get("key")): p.get("value") for p in value if isinstance(p, dict) and "key" in p}
    if isinstance(value, dict):
        return dict(value)
    return {}


def milvus_index(value: Any) -> dict[str, Any] | None:
    """The await-index view of one index description in any of the three shapes; None when not recognized."""
    value = java_text(value)
    if isinstance(value, dict) and value.get("__class__") == "DescribeIndexResp":
        descriptions = value.get("indexDescriptions") or []
        value = descriptions[0] if descriptions else None
    if not isinstance(value, dict):
        return None
    if value.get("__class__") == "IndexDesc":  # Java SDK
        name, field, kind, metric = value.get("indexName"), value.get("fieldName"), value.get("indexType"), value.get("metricType")
        params: dict[str, str | None] | None = {k: _text(v) for k, v in (value.get("extraParams") or {}).items()
                                                 if k != "mmap.enabled"}
    elif isinstance(value.get("params"), list):  # Node SDK: the gRPC message
        pairs = _pairs(value["params"])
        kind, metric = pairs.pop("index_type", None), pairs.pop("metric_type", None)
        declared = pairs.pop("params", None)
        params = {}
        if isinstance(declared, str):
            try:
                params.update({k: _text(v) for k, v in json.loads(declared).items()})
            except (ValueError, AttributeError):
                params["params"] = declared
        params.update({k: _text(v) for k, v in pairs.items() if k != "mmap.enabled"})
        name, field = value.get("index_name"), value.get("field_name")
    elif "index_name" in value:  # pymilvus (flattened), or the Java runtime's await index (name and state only)
        name, field, kind, metric = value.get("index_name"), value.get("field_name"), value.get("index_type"), value.get("metric_type")
        params = {k: _text(v) for k, v in value.items() if k not in _MILVUS_INDEX_KEYS}
        if kind is None and field is None:
            params = None  # the Java runtime's await index reports no parameters
    else:
        return None
    if name is None:
        return None
    return {"index": str(name), "field": None if field is None else str(field),
            "type": None if kind is None else str(kind).upper(), "metric": None if metric in (None, "") else str(metric).upper(),
            "params": params}


def _milvus_field(field: dict[str, Any], python: bool) -> dict[str, Any]:
    if field.get("__class__") == "FieldSchema":  # Java SDK
        kind, element = _name(field.get("dataType")), _name(field.get("elementType"))
        view: dict[str, Any] = {"name": field.get("name"), "type": kind, "element": element, "primary": _flag(field.get("isPrimaryKey")),
                "nullable": _flag(field.get("isNullable")), "dim": _text(field.get("dimension")),
                "maxLength": _text(field.get("maxLength")), "maxCapacity": _text(field.get("maxCapacity")),
                "analyzer": _flag(field.get("enableAnalyzer")), "match": _flag(field.get("enableMatch"))}
    elif python:  # pymilvus: type numbers, parameters in `params`, false flags left out
        params = field.get("params") or {}
        view = {"name": field.get("name"), "type": _name(field.get("type")), "element": _name(field.get("element_type")),
                "primary": bool(field.get("is_primary", False)), "nullable": bool(field.get("nullable", False)),
                "dim": _text(params.get("dim")), "maxLength": _text(params.get("max_length")),
                "maxCapacity": _text(params.get("max_capacity")), "analyzer": _flag(params.get("enable_analyzer", False)),
                "match": _flag(params.get("enable_match", False))}
    else:  # Node SDK: names, type_params as a key/value list (also copied onto the field as text)
        params = _pairs(field.get("type_params"))
        view = {"name": field.get("name"), "type": _name(field.get("data_type") or field.get("dataType")),
                "element": _name(field.get("element_type")), "primary": _flag(field.get("is_primary_key")),
                "nullable": _flag(field.get("nullable")), "dim": _text(params.get("dim")),
                "maxLength": _text(params.get("max_length")), "maxCapacity": _text(params.get("max_capacity")),
                "analyzer": _flag(params.get("enable_analyzer", False)), "match": _flag(params.get("enable_match", False))}
    # the maximum length is declared for text and arrays only (the Java SDK reports its default 65535 on every field)
    if view["type"] not in ("varchar", "array", "string"):
        view["maxLength"] = None
    return view


def _names(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = ast.literal_eval(value)
        except (ValueError, SyntaxError):
            value = [value]
    return [str(v) for v in value] if isinstance(value, list) else None


def _milvus_function(function: dict[str, Any]) -> dict[str, Any]:
    if function.get("__class__") == "Function":  # Java SDK
        kind, inputs, outputs = function.get("functionType"), function.get("inputFieldNames"), function.get("outputFieldNames")
    else:
        kind, inputs, outputs = function.get("type"), function.get("input_field_names"), function.get("output_field_names")
    if isinstance(kind, int):
        kind = MILVUS_FUNCTION_TYPES.get(kind, str(kind))
    return {"name": function.get("name"), "type": _name(kind), "input": _names(inputs), "output": _names(outputs)}


def milvus_describe(value: Any) -> dict[str, Any] | None:
    """The describe view in any of the three shapes; None when not recognized."""
    value = java_text(value)
    if not isinstance(value, dict) or "collection" not in value:
        return None
    collection = value["collection"]
    if not isinstance(collection, dict):
        return None
    if collection.get("__class__") == "DescribeCollectionResp":  # Java SDK
        schema = collection.get("collectionSchema") or {}
        name, description = collection.get("collectionName"), collection.get("description")
        fields = [_milvus_field(f, False) for f in schema.get("fieldSchemaList") or [] if isinstance(f, dict)]
        functions = [_milvus_function(f) for f in schema.get("functionList") or [] if isinstance(f, dict)]
        properties = _pairs(collection.get("properties"))
    elif "schema" in collection:  # Node SDK
        schema = collection.get("schema") or {}
        name, description = collection.get("collection_name"), schema.get("description")
        fields = [_milvus_field(f, False) for f in schema.get("fields") or []]
        functions = [_milvus_function(f) for f in schema.get("functions") or []]
        properties = _pairs(collection.get("properties"))
    elif "collection_name" in collection:  # pymilvus
        name, description = collection.get("collection_name"), collection.get("description")
        fields = [_milvus_field(f, True) for f in collection.get("fields") or []]
        functions = [_milvus_function(f) for f in collection.get("functions") or []]
        properties = _pairs(collection.get("properties"))
    else:
        return None
    aliases = collection.get("aliases")
    view: dict[str, Any] = {"collection": {
        "name": name, "description": description,
        "aliases": sorted(str(a) for a in aliases) if isinstance(aliases, list) else None,
        "ttlSeconds": _text(properties.get("collection.ttl.seconds")),
        "fields": sorted(fields, key=lambda f: str(f["name"])),
        "functions": sorted(functions, key=lambda f: str(f["name"]))}}
    if "stats" in value:
        stats = value["stats"]
        count: Any = None
        if isinstance(stats, dict):
            if stats.get("__class__") == "GetCollectionStatsResp":
                count = stats.get("numOfEntities")
            elif isinstance(stats.get("data"), dict):
                count = stats["data"].get("row_count")
            else:
                count = stats.get("row_count")
        view["count"] = None if count is None else int(str(count))
    if "indexes" in value:
        items = value["indexes"]
        listed = list(items.values()) if isinstance(items, dict) else list(items or [])
        indexes = [milvus_index(i) for i in listed]
        if any(i is None for i in indexes):
            return None
        view["indexes"] = sorted((i for i in indexes if i is not None), key=lambda i: i["index"])
    return view

# ---------------------------------------------------------------- the rule


MAPPINGS: dict[str, dict[str, Callable[[Any], dict[str, Any] | None]]] = {"milvus": {"Method AwaitIndex": milvus_index, "Method Describe": milvus_describe}}
"""Per target and construct, the function from a value (any host's shape) to its view."""


def has_mapping(target: str | None, construct: str | None) -> bool:
    return construct in INTROSPECTION and construct in MAPPINGS.get(target or "", {})


def view(target: str | None, construct: str | None, value: Any) -> Any:
    """The D31 view of a value, or None when the target has no mapping or the mapping does not recognize the value."""
    mapping = MAPPINGS.get(target or "", {}).get(construct or "")
    if mapping is None:
        return None
    try:
        return mapping(value)
    except (TypeError, ValueError, AttributeError, KeyError):
        return None


IDENTITY = ("index", "name")
"""The keys a view always requires in the observation (an index's name, a collection's and a field's name)."""


def compare_views(want: Any, got: Any, path: str = "") -> tuple[list[str], list[str]]:
    """(differences, keys not reported by the observing host) between the recording's view and the observation's."""
    diffs: list[str] = []
    unreported: list[str] = []
    if isinstance(want, dict) and isinstance(got, dict):
        for key, wanted in want.items():
            here = f"{path}.{key}" if path else key
            have = got.get(key)
            if have is None and wanted is not None and key not in IDENTITY:
                unreported.append(here)
                continue
            d, u = compare_views(wanted, have, here)
            diffs += d
            unreported += u
        return diffs, unreported
    if isinstance(want, list) and isinstance(got, list):
        if len(want) != len(got):
            return [f"{path}: {len(got)} items, expected {len(want)} ({[_label(x) for x in got]} for {[_label(x) for x in want]})"], []
        for number, (wanted, have) in enumerate(zip(want, got)):
            d, u = compare_views(wanted, have, f"{path}[{_label(wanted) or number}]")
            diffs += d
            unreported += u
        return diffs, unreported
    if want is None:
        return [], []
    if want != got:
        return [f"{path} {got!r}, expected {want!r}"], []
    return [], []


def _label(item: Any) -> Any:
    if isinstance(item, dict):
        return item.get("index") or item.get("name")
    return None


def compare(target: str | None, construct: str | None, want: Any, got: Any) -> tuple[bool, str | None]:
    """(applied, difference): applied is False when D31 does not apply (no mapping, or a value no mapping recognizes),
    and the caller compares as before; else the difference of the two views, None when they agree."""
    if not has_mapping(target, construct):
        return False, None
    wanted, have = view(target, construct, want), view(target, construct, got)
    if wanted is None or have is None:
        return False, None
    diffs, _unreported = compare_views(wanted, have)
    if diffs:
        return True, "differs in the keys the program names (D31): " + "; ".join(diffs[:6])
    return True, None
