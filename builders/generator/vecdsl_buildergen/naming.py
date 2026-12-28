"""The naming map from schema names to identifiers in Python, TypeScript and Java (BUILDERS.md, section 3).

One function per host and kind of name. The table in `builders/NAMING.md` is written from these functions by
`run.py naming`; it is never typed by hand.
"""

from __future__ import annotations

import keyword
import re

PY_RESERVED = frozenset(keyword.kwlist)  # soft keywords (match, case, type) are valid identifiers
# Names that a field must not take in a generated dataclass because the class body or the runtime uses them.
PY_CLASS_RESERVED = frozenset({"to_json", "to_ir", "TAG", "replace", "validate"})

TS_RESERVED = frozenset("""break case catch class const continue debugger default delete do else enum export extends
false finally for function if import in instanceof new null return super switch this throw true try typeof var void
while with as implements interface let package private protected public static yield any boolean number string
symbol type from of""".split())
# TypeScript property names may be reserved words; only type names must avoid them and the global types.
TS_TYPE_RESERVED = frozenset({"Function", "Object", "String", "Number", "Boolean", "Symbol", "Array", "Map", "Set",
                              "Record", "Partial", "Date", "Error", "Promise"})

JAVA_RESERVED = frozenset("""abstract assert boolean break byte case catch char class const continue default do double
else enum extends final finally float for goto if implements import instanceof int interface long native new package
private protected public return short static strictfp super switch synchronized this throw throws transient try void
volatile while true false null var record yield sealed permits non-sealed when""".split())
# Simple names of java.lang that a generated type must not shadow, and the names of record methods.
JAVA_LANG = frozenset("""Boolean Byte Character Class ClassLoader Compiler Double Enum Float Integer Long Math Module
Number Object Override Package Process Record Runtime Short StackWalker StrictMath String System Thread Throwable Void
Iterable Comparable Deprecated FunctionalInterface SafeVarargs SuppressWarnings""".split())
JAVA_RECORD_METHODS = frozenset({"hashCode", "toString", "equals", "getClass", "notify", "notifyAll", "wait",
                                 "clone", "finalize", "toJson"})


def _snake(name: str) -> str:
    name = name.replace("-", "_")
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    name = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name)
    return name.lower()


def _camel(name: str) -> str:
    parts = re.split(r"[-_]", name)
    return parts[0] + "".join(p[:1].upper() + p[1:] for p in parts[1:])


def type_name(def_name: str) -> str:
    """Host-neutral type name of a $def: `Alias.any` -> `AliasAny`, `span` -> `Span`."""
    if def_name.endswith(".any"):
        return def_name[:-4] + "Any"
    return def_name[:1].upper() + def_name[1:]


# ---------------------------------------------------------------- Python


def py_type(def_name: str) -> str:
    return type_name(def_name)


def py_field(json_key: str) -> str:
    name = _snake(json_key)
    if name in PY_RESERVED or name in PY_CLASS_RESERVED or not name.isidentifier():
        name += "_"
    return name


def py_enum_member(value: str) -> str:
    name = re.sub(r"\W", "_", value).upper()
    if not name or name[0].isdigit():
        name = "V_" + name
    if name in ("NAME", "VALUE", "MRO"):
        name += "_"
    return name


def py_enum_like(enum_name: str) -> str:
    """The annotation that accepts the enumeration or one of its literal strings."""
    return enum_name + "Like"


# ---------------------------------------------------------------- TypeScript


def ts_type(def_name: str) -> str:
    name = type_name(def_name)
    return name + "_" if name in TS_TYPE_RESERVED else name


def ts_field(json_key: str) -> str:
    """TypeScript keeps the JSON key: the type describes the IR object itself. Keys that are not identifiers are
    quoted."""
    return json_key if re.fullmatch(r"[A-Za-z_$][\w$]*", json_key) else f'"{json_key}"'


def ts_enum_member(value: str) -> str:
    return py_enum_member(value)


def ts_factory(def_name: str) -> str:
    """The factory function of a node or document type: the type name with a lower-case first letter
    (`VectorSearch` -> `vectorSearch`); a reserved word gets a trailing underscore (`Delete` -> `delete_`)."""
    name = ts_type(def_name)
    name = name[:1].lower() + name[1:]
    return name + "_" if name in TS_RESERVED else name


# ---------------------------------------------------------------- Java


def java_type(def_name: str) -> str:
    name = type_name(def_name)
    return name + "_" if name in JAVA_LANG else name


def java_field(json_key: str) -> str:
    name = _camel(json_key.lstrip("$"))
    if name in JAVA_RESERVED or name in JAVA_RECORD_METHODS or not name.isidentifier():
        name += "_"
    return name


def java_enum_member(value: str) -> str:
    name = py_enum_member(value)
    return name + "_" if name.lower() in JAVA_RESERVED else name


def java_builder_method(json_key: str) -> str:
    return java_field(json_key)
