#!/usr/bin/env python3
"""API, SPI, schema and protocol compatibility check of VDBC and the vecDSL toolchain (D36).

Every public contract of the inventory in vdbc/COMPATIBILITY.md has a dumper here. A dumper turns the contract's
source of truth (the interface sketches of vdbc/api, the IR schema files, the protocol documents, the error code table
of SPEC 8.2, the coverage index files, the CLI usage, ...) into a set of elements: a key, a normalized signature and,
where it matters, a role ("in" for what drivers or applications implement or send, "out" for what they call or read),
an optional flag, a parameter list and a set of literals. Two dumps are compared element by element and every
difference is classified as breaking or additive by the rules of D36. A breaking difference passes only when
vdbc/api/baseline/announced.json announces it for the contract's current version marker.

Commands (all paths relative to --root, the repository root; default: two folders above this file):
  dump      [--contract ID ...] [--out DIR]         print or write the dumps of the working tree
  update    [--contract ID ...]                     rewrite the committed baselines (vdbc/api/baseline/<id>.json)
  check     [--base-rev REV | --base-root DIR]      fail on a stale baseline or an unannounced breaking change
  diff      --base-root DIR                         classify the differences of two trees, print them, no verdict
  matrix                                            check the compatibility matrix (markers, package ranges)
  audit     --revs REV1 REV2 ...  --out FILE        compare each revision with its predecessor (git), write a report

Exit status: 0 no failure; 1 a check failed; 2 usage error or a missing tool. Python 3.11+, standard library only;
the TypeScript dumper needs node and the typescript package (npm ci --prefix vdbc/api/check), the Java dumper javac and
javap (Java 21), the CLI dumper a vecdsl-cli jar (--jar or VECDSL_CLI_JAR). A contract whose tool is missing is
reported as "skipped" with the reason and fails only with --strict.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = HERE.parent.parent.parent
BASELINE_DIR = Path("vdbc/api/baseline")
ANNOUNCED = BASELINE_DIR / "announced.json"
RELEASED = BASELINE_DIR / "released.json"
FORMAT = 1


class Skip(Exception):
    """A dumper cannot run here (a tool or an input is missing)."""


# ------------------------------------------------------------------------------------------------ the element model

def element(kind: str, sig: str, *, role: str = "out", optional: bool = False,
            params: list[dict[str, Any]] | None = None,
            returns: str | None = None, literals: list[str] | None = None, required_member: bool | None = None,
            section: str | None = None) -> dict[str, Any]:
    value: dict[str, Any] = {"kind": kind, "sig": sig, "role": role}
    if optional:
        value["optional"] = True
    if params is not None:
        value["params"] = params
    if returns is not None:
        value["returns"] = returns
    if literals is not None:
        value["literals"] = sorted(literals)
    if required_member is not None:
        value["required"] = required_member
    if section is not None:
        value["section"] = section
    return value


def parent_of(key: str) -> str | None:
    """The owner of a member key: "A.b" -> "A", "C#m(int)" -> "C", "file:/a/b" -> "file:/a"."""
    for sep in ("#", ".", "/"):
        head, found, _ = key.rpartition(sep)
        if found and head and not head.endswith(":"):
            return head
    return None


@dataclass
class Change:
    contract: str
    key: str
    change: str          # removed, added, changed
    verdict: str         # breaking, additive
    reason: str
    old: str | None = None
    new: str | None = None
    announced: str | None = None

    def line(self) -> str:
        text = f"{self.verdict:9} {self.change:8} {self.contract} {self.key}: {self.reason}"
        if self.announced:
            text += f" (announced: {self.announced})"
        return text


def _strip_optional(sig: str) -> str:
    return sig.replace("?:", ":").replace("?(", "(")


def _is_required_addition(value: dict[str, Any]) -> bool:
    if "required" in value:
        return bool(value["required"])
    return value.get("kind") in ("member", "field", "method", "property", "message", "op") and not value.get("optional")


def compare(contract: str, old: dict[str, dict[str, Any]], new: dict[str, dict[str, Any]]) -> list[Change]:
    changes: list[Change] = []
    removed = set(old) - set(new)
    added = set(new) - set(old)
    for key in sorted(removed):
        parent = parent_of(key)
        if parent is not None and parent in removed:
            continue  # reported with its owner
        changes.append(Change(contract, key, "removed", "breaking", "element removed", old[key]["sig"], None))
    for key in sorted(added):
        parent = parent_of(key)
        if parent is not None and parent in added:
            continue
        value = new[key]
        if value.get("role", "out") == "in" and _is_required_addition(value):
            changes.append(Change(contract, key, "added", "breaking",
                                  "required element added to a type or message that drivers, adapters or applications "
                                  "implement", None, value["sig"]))
        else:
            changes.append(Change(contract, key, "added", "additive", "element added", None, value["sig"]))
    for key in sorted(set(old) & set(new)):
        a, b = old[key], new[key]
        if a["sig"] == b["sig"] and a.get("literals") == b.get("literals") and a.get("role") == b.get("role"):
            continue
        verdict, reason = classify_change(a, b)
        changes.append(Change(contract, key, "changed", verdict, reason, a["sig"], b["sig"]))
    return changes


def classify_change(a: dict[str, Any], b: dict[str, Any]) -> tuple[str, str]:
    role = b.get("role", "out")
    la, lb = a.get("literals"), b.get("literals")
    if la is not None and lb is not None and _same_shape_except_literals(a, b):
        if set(lb) > set(la):
            return "additive", f"literals added: {', '.join(sorted(set(lb) - set(la)))}"
        if set(lb) == set(la):
            return "additive", "literals reordered"
        return "breaking", f"literals removed or replaced: {', '.join(sorted(set(la) - set(lb)))}"
    pa, pb = a.get("params"), b.get("params")
    if pa is not None and pb is not None and a.get("returns") == b.get("returns") and \
            a.get("optional", False) == b.get("optional", False):
        if len(pb) > len(pa) and pb[:len(pa)] == pa and all(p.get("optional") for p in pb[len(pa):]):
            if role == "in":
                return "additive", "optional parameter added (implementations may ignore it)"
            return "additive", "optional parameter added"
        return "breaking", "parameters changed"
    if _strip_optional(a["sig"]) == _strip_optional(b["sig"]) and a.get("optional", False) != b.get("optional", False):
        became_optional = b.get("optional", False)
        if role == "in":
            return ("additive", "became optional") if became_optional else ("breaking", "became required")
        return ("breaking", "became optional (callers must handle its absence)") if became_optional else \
            ("additive", "became required (always present)")
    if a.get("role") != b.get("role"):
        return "additive", f"role {a.get('role')} -> {b.get('role')} (classification only)"
    return "breaking", "signature changed"


def _same_shape_except_literals(a: dict[str, Any], b: dict[str, Any]) -> bool:
    def blank(value: dict[str, Any]) -> str:
        sig = value["sig"]
        for lit in sorted(value.get("literals") or [], key=len, reverse=True):
            sig = sig.replace(lit, "§")
        return re.sub(r"(§\s*\|\s*)+§|§", "§", sig)
    return blank(a) == blank(b)


# ------------------------------------------------------------------------------------------------ roles

TS_API_IN = {"PrepareOptions", "ExecuteOptions", "ConnectOptions", "ToolchainOptions", "Listener", "ParameterValue",
             "StatementSelector", "SparseVector", "JsonValue"}
TS_SPI_IN = {"Descriptor", "Session", "CandidateHit", "RawResult", "VendorFailure", "VendorDriver", "RuntimeLibrary",
             "RuntimeSupport"}
PY_API_IN = {"vdbc.Listener", "vdbc.ToolchainOptions", "vdbc.SparseVector", "vdbc.JsonValue"}
PY_SPI_IN = {"spi.Descriptor", "spi.Session", "spi.CandidateHit", "spi.RawResult", "spi.VendorFailure",
             "spi.VendorDriver"}
JAVA_API_IN = {"Listener", "Connection$PrepareOptions", "PreparedStatement$ExecuteOptions", "Registry$CoreOptions",
               "SparseVector"}
JAVA_SPI_IN = {"spi.Descriptor", "spi.Session", "spi.RawResult", "spi.VendorFailure", "spi.VendorDriver"}

# Version markers are reported, not compared as elements: their change is the announcement itself.
MARKER_KEYS = {"VDBC_VERSION", "vdbc.apilevel", "Vdbc#VERSION"}


def _top(key: str) -> str:
    for sep in ("#",):
        if sep in key:
            return key.split(sep)[0]
    return key.split(".")[0]


# ------------------------------------------------------------------------------------------------ TypeScript

def ts_module_dir(root: Path) -> str | None:
    for candidate in (os.environ.get("VECDSL_TS_MODULE"), str(HERE), str(root / "vdbc/api/check"),
                      str(root / "vdbc-typescript/core")):
        if candidate and (Path(candidate) / "node_modules/typescript/package.json").is_file():
            return candidate
    return None


def dump_typescript(root: Path) -> dict[str, dict[str, Any]]:
    node = shutil.which("node")
    if node is None:
        raise Skip("node not found")
    module = ts_module_dir(root)
    if module is None:
        raise Skip("the typescript package was not found (npm ci --prefix vdbc/api/check)")
    source = root / "vdbc/api/typescript/vdbc.d.ts"
    if not source.is_file():
        raise Skip(f"{source} missing")
    env = dict(os.environ, VECDSL_TS_MODULE=module)
    result = subprocess.run([node, str(HERE / "dump_ts.mjs"), str(source), "Driver SPI (SPEC 9)"],
                            capture_output=True, text=True, encoding="utf-8", env=env, check=False)
    if result.returncode != 0:
        raise Skip(f"dump_ts.mjs failed: {result.stderr.strip()[:300]}")
    raw: dict[str, dict[str, Any]] = json.loads(result.stdout)
    out: dict[str, dict[str, Any]] = {}
    for key, value in raw.items():
        if key in MARKER_KEYS:
            continue
        section = value.pop("section", "api")
        top = _top(key)
        value["role"] = "in" if top in (TS_SPI_IN if section == "spi" else TS_API_IN) else "out"
        value["section"] = section
        for name in ("params", "returns", "literals"):
            if value.get(name) is None:
                value.pop(name, None)
        if not value.get("optional"):
            value.pop("optional", None)
        out[key] = value
    return out


def _split_section(elements: dict[str, dict[str, Any]], section: str) -> dict[str, dict[str, Any]]:
    result = {}
    for key, value in elements.items():
        if value.get("section", "api") == section:
            copy = dict(value)
            copy.pop("section", None)
            result[key] = copy
    return result


def marker_typescript(root: Path) -> str:
    text = _read(root / "vdbc/api/typescript/vdbc.d.ts")
    match = re.search(r'VDBC_VERSION:\s*"([^"]+)"', text)
    return match.group(1) if match else "none"


# ------------------------------------------------------------------------------------------------ Python stubs

def _literals_of(node: ast.expr | None) -> list[str] | None:
    if node is None:
        return None
    if isinstance(node, ast.Subscript):
        name = ast.unparse(node.value)
        if name.split(".")[-1] == "Literal":
            items = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
            return sorted(ast.unparse(item) for item in items)
        return None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        left, right = _literals_of(node.left), _literals_of(node.right)
        if left is not None and right is not None:
            return sorted(left + right)
    return None


def _py_params(args: ast.arguments, method: bool) -> list[dict[str, Any]]:
    params: list[dict[str, Any]] = []
    positional = list(args.posonlyargs) + list(args.args)
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    for index, (arg, default) in enumerate(zip(positional, defaults)):
        if method and index == 0 and arg.arg in ("self", "cls"):
            continue
        params.append({"name": arg.arg, "type": ast.unparse(arg.annotation) if arg.annotation else "Any",
                       "optional": default is not None})
    if args.vararg:
        params.append({"name": "*" + args.vararg.arg, "type": ast.unparse(args.vararg.annotation)
                       if args.vararg.annotation else "Any", "optional": True})
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        params.append({"name": arg.arg + "=", "type": ast.unparse(arg.annotation) if arg.annotation else "Any",
                       "optional": default is not None})
    if args.kwarg:
        params.append({"name": "**" + args.kwarg.arg, "type": ast.unparse(args.kwarg.annotation)
                       if args.kwarg.annotation else "Any", "optional": True})
    return params


def _py_function(node: ast.FunctionDef | ast.AsyncFunctionDef, method: bool) -> dict[str, Any]:
    decorators = [ast.unparse(d) for d in node.decorator_list]
    prefix = "".join(f"@{d} " for d in decorators if d != "overload")
    word = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    returns = ast.unparse(node.returns) if node.returns else "None"
    sig = f"{prefix}{word} {node.name}({ast.unparse(node.args)}) -> {returns}"
    kind = "property" if "property" in decorators else ("method" if method else "function")
    return element(kind, sig, params=_py_params(node.args, method), returns=returns)


def _py_body(prefix: str, body: list[ast.stmt], out: dict[str, dict[str, Any]], role: str, in_class: bool) -> None:
    overloads: dict[str, list[dict[str, Any]]] = {}
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("_") and not (node.name.startswith("__") and node.name.endswith("__")):
                continue
            value = _py_function(node, in_class)
            value["role"] = role
            if in_class:
                value["kind"] = "member"
            key = f"{prefix}{node.name}"
            if any(ast.unparse(d) == "overload" for d in node.decorator_list):
                overloads.setdefault(key, []).append(value)
            else:
                out[key] = value
        elif isinstance(node, ast.ClassDef):
            if node.name.startswith("_"):
                continue
            key = f"{prefix}{node.name}"
            bases = [ast.unparse(b) for b in node.bases] + [ast.unparse(k) for k in node.keywords]
            is_enum = any(b.split(".")[-1] in ("Enum", "StrEnum", "IntEnum", "Flag") for b in bases)
            sig = f"class {node.name}({', '.join(bases)})" if bases else f"class {node.name}"
            if is_enum:
                names = [t.id for n in node.body if isinstance(n, ast.Assign) for t in n.targets
                         if isinstance(t, ast.Name)]
                names += [n.target.id for n in node.body if isinstance(n, ast.AnnAssign) and
                          isinstance(n.target, ast.Name) and n.value is not None]
                out[key] = element("enum", sig, role=role, literals=names)
                continue
            class_role = role
            out[key] = element("class", sig, role=class_role)
            _py_body(key + ".", node.body, out, class_role, True)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            name = node.target.id
            if name.startswith("_"):
                continue
            sig = f"{name}: {ast.unparse(node.annotation)}" + (f" = {ast.unparse(node.value)}" if node.value else "")
            out[f"{prefix}{name}"] = element("member" if in_class else "variable", sig, role=role,
                                             optional=node.value is not None and in_class,
                                             literals=_literals_of(node.annotation))
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and not target.id.startswith("_"):
                    out[f"{prefix}{target.id}"] = element("member" if in_class else "alias",
                                                          f"{target.id} = {ast.unparse(node.value)}", role=role,
                                                          optional=in_class, literals=_literals_of(node.value))
        elif isinstance(node, ast.ImportFrom) and not in_class:
            for alias in node.names:
                if alias.asname is not None and alias.asname == alias.name:
                    out[f"{prefix}{alias.name}"] = element(
                        "reexport", f"from {'.' * node.level}{node.module or ''} import {alias.name}", role=role)
        elif isinstance(node, ast.Import) and not in_class:
            for alias in node.names:
                if alias.asname is not None and alias.asname == alias.name.split(".")[-1]:
                    out[f"{prefix}{alias.asname}"] = element("reexport", f"import {alias.name}", role=role)
    for key, values in overloads.items():
        out[key] = element("member" if in_class else "function", " | ".join(v["sig"] for v in values), role=role)


def dump_python(root: Path, modules: tuple[str, ...]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for module in modules:
        path = root / f"vdbc/api/python/vecdsl/{module}.pyi"
        if not path.is_file():
            raise Skip(f"{path} missing")
        tree = ast.parse(_read(path), filename=str(path))
        local: dict[str, dict[str, Any]] = {}
        _py_body(f"{module}.", tree.body, local, "out", False)
        for key, value in local.items():
            if key in MARKER_KEYS:
                continue
            top = ".".join(key.split(".")[:2])
            if top in (PY_API_IN | PY_SPI_IN):
                value["role"] = "in"
            out[key] = value
    return out


def marker_python(root: Path) -> str:
    match = re.search(r'apilevel:\s*Literal\["vdbc-([^"]+)"\]', _read(root / "vdbc/api/python/vecdsl/vdbc.pyi"))
    return match.group(1) if match else "none"


# ------------------------------------------------------------------------------------------------ Java

JAVA_PREFIX = "org.ftn.vecdsl.vdbc."
_RECORD_NOISE = re.compile(r"^public final (java\.lang\.String toString|int hashCode|boolean equals)\(")


def dump_java(root: Path) -> dict[str, dict[str, Any]]:
    javac, javap = shutil.which("javac"), shutil.which("javap")
    if javac is None or javap is None:
        raise Skip("javac or javap not found")
    sources = sorted(str(p) for p in (root / "vdbc/api/java").rglob("*.java"))
    if not sources:
        raise Skip("vdbc/api/java has no sources")
    with tempfile.TemporaryDirectory(prefix="api-java-") as tmp:
        compiled = subprocess.run([javac, "--release", "21", "-nowarn", "-d", tmp, *sources], capture_output=True,
                                  text=True, check=False)
        if compiled.returncode != 0:
            raise Skip(f"javac failed: {compiled.stderr.strip()[-400:]}")
        classes = sorted(str(p.relative_to(tmp))[:-6].replace(os.sep, ".") for p in Path(tmp).rglob("*.class"))
        listed = subprocess.run([javap, "-public", "-cp", tmp, *classes], capture_output=True, text=True,
                                check=False)
        if listed.returncode != 0:
            raise Skip(f"javap failed: {listed.stderr.strip()[-400:]}")
    return parse_javap(listed.stdout)


def parse_javap(text: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    owner = None
    owner_interface = False
    enum_constants: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("Compiled from") or line.startswith("Picked up"):
            continue
        if line.endswith("{"):
            header = line[:-1].strip()
            match = re.search(r"(class|interface|enum|record)\s+(\S+)", header)
            if not match:
                continue
            owner = match.group(2).replace(JAVA_PREFIX, "")
            owner_interface = match.group(1) == "interface"
            enum_constants = []
            sig = header.replace(JAVA_PREFIX, "")
            is_enum = " extends java.lang.Enum<" in header
            out[owner] = element("enum" if is_enum else ("interface" if owner_interface else "class"), sig)
            if is_enum:
                out[owner]["literals"] = enum_constants
            continue
        if line == "}":
            if owner and out[owner].get("kind") == "enum":
                out[owner]["literals"] = sorted(enum_constants)
            owner = None
            continue
        if owner is None or not line.endswith(";"):
            continue
        sig = line[:-1].replace(JAVA_PREFIX, "")
        if _RECORD_NOISE.match(line):
            continue
        if out[owner].get("kind") == "enum":
            if re.match(rf"public static final {re.escape(owner)} \w+$", sig):
                enum_constants.append(sig.split()[-1])
                continue
            if re.search(r"\b(values|valueOf)\(", sig) and " static " in sig:
                continue
        method = re.search(r"([\w$<>]+)\((.*)\)(\s+throws .*)?$", sig)
        if method:
            name = method.group(1)
            simple = owner.split(".")[-1]
            if name == simple or name.endswith("." + simple) or name == simple.split("$")[-1]:
                name = "<init>"
            name = name.split(".")[-1]
            key = f"{owner}#{name}({method.group(2)})"
            required = owner_interface and " abstract " in f" {sig} "
            out[key] = element("method", sig, required_member=required)
        else:
            key = f"{owner}#{sig.split()[-1]}"
            out[key] = element("field", sig, required_member=False)
    return out


def _java_roles(elements: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    for key, value in elements.items():
        top = key.split("#")[0]
        if top in JAVA_API_IN or top in JAVA_SPI_IN:
            value["role"] = "in"
        value["section"] = "spi" if top.startswith("spi.") else "api"
    for key in list(elements):
        if key in MARKER_KEYS:
            del elements[key]
    return elements


def marker_java(root: Path) -> str:
    match = re.search(r'String VERSION\s*=\s*"([^"]+)"', _read(root / "vdbc/api/java/org/ftn/vecdsl/vdbc/Vdbc.java"))
    return match.group(1) if match else "none"


# ------------------------------------------------------------------------------------------------ IR schema

IR_DIR = Path("spec/ir")
IR_FILE = re.compile(r"^vecdsl-ir-(\d+)\.(\d+)\.schema\.json$")
IGNORED_SCHEMA_KEYS = {"description", "title", "$comment", "$id", "examples", "default"}


def ir_versions(root: Path) -> list[tuple[int, int, Path]]:
    found = []
    for path in sorted((root / IR_DIR).glob("vecdsl-ir-*.schema.json")):
        match = IR_FILE.match(path.name)
        if match:
            found.append((int(match.group(1)), int(match.group(2)), path))
    return sorted(found)


def dump_ir(root: Path) -> dict[str, dict[str, Any]]:
    versions = ir_versions(root)
    if not versions:
        raise Skip("spec/ir has no schema")
    out: dict[str, dict[str, Any]] = {}
    for major, minor, path in versions:
        schema = json.loads(_read(path))
        _flatten_schema(f"{major}.{minor}:", schema, out)
    return out


def _flatten_schema(prefix: str, node: Any, out: dict[str, dict[str, Any]]) -> None:
    """One element per schema node: its constraint keywords as the signature, enum and const values as literals,
    required property names as a literal set of their own (so a new required name is a narrowing)."""
    if not isinstance(node, dict):
        return
    own = {k: v for k, v in node.items() if k not in IGNORED_SCHEMA_KEYS and not isinstance(v, (dict, list))
           or k in ("type", "enum", "required")}
    sig_parts = []
    for key in sorted(own):
        if key in ("enum", "const", "required"):
            continue
        sig_parts.append(f"{key}={json.dumps(own[key], sort_keys=True)}")
    literals = None
    if "enum" in node or "const" in node:
        literals = sorted(json.dumps(v, sort_keys=True) for v in (node.get("enum") or [node.get("const")]))
    path = prefix.rstrip("/") or prefix
    value = element("schema", " ".join(sig_parts) or "{}", literals=literals)
    if "required" in node:
        value["requiredNames"] = sorted(node["required"])
    if "additionalProperties" in node and isinstance(node["additionalProperties"], bool):
        value["closed"] = not node["additionalProperties"]
    out[path] = value
    for key, child in node.items():
        if key in IGNORED_SCHEMA_KEYS:
            continue
        if isinstance(child, dict):
            if key in ("properties", "$defs", "definitions", "patternProperties"):
                for name, sub in child.items():
                    _flatten_schema(f"{path}/{key}/{name}", sub, out)
            else:
                _flatten_schema(f"{path}/{key}", child, out)
        elif isinstance(child, list) and key in ("anyOf", "oneOf", "allOf", "prefixItems"):
            for index, sub in enumerate(child):
                _flatten_schema(f"{path}/{key}/{index}", sub, out)


def compare_ir(contract: str, old: dict[str, dict[str, Any]], new: dict[str, dict[str, Any]]) -> list[Change]:
    """A schema node may widen (every document valid before stays valid: additive) or narrow (breaking). Within one
    version file nothing may change but by widening; a new version file of the same major must widen its predecessor
    (VERSIONING.md, "Patch, minor, major")."""
    changes: list[Change] = []
    old_versions = sorted({k.split(":")[0] for k in old}, key=_vkey)
    new_versions = sorted({k.split(":")[0] for k in new}, key=_vkey)
    for version in old_versions:
        if version not in new_versions:
            changes.append(Change(contract, f"{version}:", "removed", "breaking", "schema version file removed"))
            continue
        changes += _schema_delta(contract, version, version, old, new)
    for version in new_versions:
        if version in old_versions:
            continue
        previous = [v for v in new_versions if _vkey(v) < _vkey(version)]
        if not previous:
            changes.append(Change(contract, f"{version}:", "added", "additive", "first schema version"))
            continue
        base = previous[-1]
        if base.split(".")[0] != version.split(".")[0]:
            changes.append(Change(contract, f"{version}:", "added", "additive",
                                  f"new major schema version (not compared with {base})"))
            continue
        delta = _schema_delta(contract, base, version, new, new)
        for item in delta:
            item.reason = f"{version} against its predecessor {base}: {item.reason}"
        changes += delta
        if not any(c.verdict == "breaking" for c in delta):
            changes.append(Change(contract, f"{version}:", "added", "additive",
                                  f"new minor schema version, widens {base}"))
    return changes


def _vkey(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in version.split("."))


def _schema_delta(contract: str, va: str, vb: str, old: dict[str, dict[str, Any]],
                  new: dict[str, dict[str, Any]]) -> list[Change]:
    a = {k.split(":", 1)[1]: v for k, v in old.items() if k.startswith(va + ":")}
    b = {k.split(":", 1)[1]: v for k, v in new.items() if k.startswith(vb + ":")}
    changes: list[Change] = []
    for path in sorted(set(a) | set(b)):
        key = f"{vb}:{path}"
        x, y = a.get(path), b.get(path)
        if x is None:
            if y is None or parent_added(path, a):
                continue
            # a new property, definition or alternative admits more documents; a new subschema under any other
            # keyword (items, propertyNames, allOf, not, ...) constrains documents that were valid before
            widening = re.search(r"/(properties|\$defs|definitions|patternProperties)/[^/]+$|/(anyOf|oneOf)/\d+$", path)
            changes.append(Change(contract, key, "added", "additive" if widening else "breaking",
                                  "schema node added" if widening else "constraint added", None, y["sig"]))
            continue
        if y is None:
            if re.search(r"/(anyOf|oneOf)/\d+$", path) or "/properties/" in path:
                changes.append(Change(contract, key, "removed", "breaking",
                                      "alternative or property removed (documents valid before may be rejected)",
                                      x["sig"]))
            elif "/$defs/" in path and path.count("/") == 2:
                changes.append(Change(contract, key, "removed", "breaking", "definition removed", x["sig"]))
            continue
        lx, ly = set(x.get("literals") or []), set(y.get("literals") or [])
        if x.get("literals") is not None or y.get("literals") is not None:
            if x.get("literals") is None:
                changes.append(Change(contract, key, "changed", "breaking", "enum or const added (narrowing)"))
            elif y.get("literals") is None:
                changes.append(Change(contract, key, "changed", "additive", "enum or const removed (widening)"))
            elif ly > lx:
                changes.append(Change(contract, key, "changed", "additive",
                                      f"values added: {', '.join(sorted(ly - lx))}"))
            elif ly != lx:
                changes.append(Change(contract, key, "changed", "breaking",
                                      f"values removed: {', '.join(sorted(lx - ly)) or 'replaced'}"))
        rx, ry = set(x.get("requiredNames") or []), set(y.get("requiredNames") or [])
        if ry - rx:
            changes.append(Change(contract, key, "changed", "breaking",
                                  f"required properties added: {', '.join(sorted(ry - rx))}"))
        if rx - ry:
            changes.append(Change(contract, key, "changed", "additive",
                                  f"required properties dropped: {', '.join(sorted(rx - ry))}"))
        if x.get("closed") is False and y.get("closed") is True:
            changes.append(Change(contract, key, "changed", "breaking", "additionalProperties closed"))
        if x.get("closed") is True and y.get("closed") is False:
            changes.append(Change(contract, key, "changed", "additive", "additionalProperties opened"))
        if x["sig"] != y["sig"]:
            sx = re.sub(r"additionalProperties=(true|false)", "", x["sig"]).strip()
            sy = re.sub(r"additionalProperties=(true|false)", "", y["sig"]).strip()
            if sx != sy:
                tx, ty = _types(x["sig"]), _types(y["sig"])
                if tx is not None and ty is not None and tx < ty and \
                        re.sub(r"type=\S+", "", sx).strip() == re.sub(r"type=\S+", "", sy).strip():
                    changes.append(Change(contract, key, "changed", "additive", "types added", x["sig"], y["sig"]))
                else:
                    changes.append(Change(contract, key, "changed", "breaking", "constraint changed", x["sig"],
                                          y["sig"]))
    return changes


def parent_added(path: str, old: dict[str, dict[str, Any]]) -> bool:
    """True when an ancestor of path is new too (the change is reported once, at the highest new node)."""
    parts = path.split("/")
    for end in range(len(parts) - 1, 0, -1):
        ancestor = "/".join(parts[:end])
        if ancestor in old:
            return False
        if re.search(r"/(properties|\$defs|definitions|patternProperties|anyOf|oneOf)$", ancestor):
            continue
        if ancestor and ancestor not in old:
            return True
    return False


def _types(sig: str) -> set[str] | None:
    match = re.search(r"type=(\S+)", sig)
    if not match:
        return None
    value = json.loads(match.group(1))
    return set(value if isinstance(value, list) else [value])


def marker_ir(root: Path) -> str:
    versions = ir_versions(root)
    return f"{versions[-1][0]}.{versions[-1][1]}" if versions else "none"


# ------------------------------------------------------------------------------------------------ protocol documents

def markdown_tables(text: str) -> list[tuple[str, list[str], list[list[str]]]]:
    """(heading path, header cells, rows) for every pipe table of a Markdown document."""
    tables = []
    heading: list[str] = []
    lines = text.replace("\r\n", "\n").split("\n")
    index = 0
    while index < len(lines):
        line = lines[index]
        match = re.match(r"^(#{1,6})\s+(.*)$", line)
        if match:
            level = len(match.group(1))
            heading = heading[:level - 1] + [match.group(2).strip()]
            index += 1
            continue
        if line.startswith("|") and index + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|\s*$", lines[index + 1]):
            header = _cells(line)
            rows = []
            index += 2
            while index < len(lines) and lines[index].startswith("|"):
                rows.append(_cells(lines[index]))
                index += 1
            tables.append((" > ".join(heading), header, rows))
            continue
        index += 1
    return tables


def _cells(line: str) -> list[str]:
    body = line.strip()[1:]
    if body.endswith("|"):
        body = body[:-1]
    cells, current, code = [], "", False
    for char in body:
        if char == "`":
            code = not code
        if char == "|" and not code:
            cells.append(current.strip())
            current = ""
        else:
            current += char
    cells.append(current.strip())
    return cells


def _name(cell: str) -> str:
    match = re.match(r"^`([^`]+)`", cell.strip())
    return (match.group(1) if match else cell.strip()).strip()


def _short_type(cell: str) -> str:
    return re.sub(r"\s+", " ", cell.replace("`", "")).strip()


def dump_serve(root: Path) -> dict[str, dict[str, Any]]:
    path = root / "vecdsl-cli/PROTOCOL.md"
    if not path.is_file():
        raise Skip(f"{path} missing")
    out: dict[str, dict[str, Any]] = {}
    for heading, header, rows in markdown_tables(_read(path)):
        method = re.search(r"### `([^`]+)`", "### " + heading.split(" > ")[-1])
        where = method.group(1) if method else re.sub(r"^\d+\.\s*", "", heading.split(" > ")[-1]).strip()
        kind = header[0].strip().lower() if header else ""
        type_col = next((i for i, h in enumerate(header) if h.strip().lower() == "type"), None)
        if kind not in ("field", "parameter", "code", "error", "member", "key", "aspect"):
            continue
        role = "in" if kind == "parameter" else "out"
        if method:
            out.setdefault(f"method:{where}", element("method", f"method {where}", role="out"))
        for row in rows:
            if not row or not row[0]:
                continue
            names = re.findall(r"`([^`]+)`", row[0]) if re.fullmatch(r"(`[^`]+`\s*,\s*)*`[^`]+`", row[0].strip()) \
                else [_name(row[0])]
            for name in names:
                _serve_row(out, method, where, kind, role, type_col, row, name)
    match = re.search(r'`protocol`\s*\|\s*string\s*\|\s*the version of this protocol, `"(\d+)"`', _read(path))
    if not match:
        raise Skip("PROTOCOL.md: the protocol version row of initialize was not found")
    return out


def _serve_row(out: dict[str, dict[str, Any]], method: Any, where: str, kind: str, role: str, type_col: int | None,
               row: list[str], name: str) -> None:
    sig_type = _short_type(row[type_col]) if type_col is not None and type_col < len(row) else ""
    text = " ".join(row).lower()
    optional = "optional" in sig_type.lower() or (kind == "parameter" and "optional" in text
                                                  and "give exactly one" not in text)
    key = f"{'method:' if method else 'section:'}{where}.{kind}:{name}"
    out[key] = element("member" if kind in ("field", "parameter", "member", "key") else "entry",
                       f"{name}: {sig_type}" if sig_type else name, role=role, optional=optional)


def marker_serve(root: Path) -> str:
    match = re.search(r'the version of this protocol, `"(\d+)"`', _read(root / "vecdsl-cli/PROTOCOL.md"))
    return match.group(1) if match else "none"


def dump_adapter(root: Path) -> dict[str, dict[str, Any]]:
    path = root / "vdbc-tck/ADAPTER.md"
    if not path.is_file():
        raise Skip(f"{path} missing")
    out: dict[str, dict[str, Any]] = {}
    for heading, header, rows in markdown_tables(_read(path)):
        first = header[0].strip().lower() if header else ""
        if first == "message":
            for row in rows:
                message, direction, fields = _name(row[0]), row[1].strip(), row[2] if len(row) > 2 else ""
                to_adapter = direction.startswith("runner to adapter")
                key = f"message:{message}({'to adapter' if to_adapter else 'to runner'})"
                # a message the runner sends must be handled by every adapter; a field an adapter sends must be sent
                # by every adapter
                out[key] = element("message", f"{message} {direction}", role="in" if to_adapter else "out")
                for name in _field_names(fields):
                    out[f"{key}.{name}"] = element("member", name, role="out" if to_adapter else "in",
                                                   optional="optional" in fields.split(name, 1)[-1][:40].lower())
        elif first.startswith("step"):
            for row in rows:
                for op in re.findall(r"`([^`]+)`", row[0]):
                    key = f"step:{op}"
                    out[key] = element("op", f"step {op}", role="in")
                    for name in _field_names(row[1] if len(row) > 1 else ""):
                        out[f"{key}.{name}"] = element("member", name, role="out",
                                                       optional="optional" in row[1].lower())
        elif first == "field" and "input" in heading.lower():
            for row in rows:
                out[f"case-input:{_name(row[0])}"] = element("member", _name(row[0]), role="out")
    return out


def _field_names(cell: str) -> list[str]:
    names = []
    for part in re.split(r",\s*(?![^()]*\))", cell):
        match = re.match(r"\s*`([A-Za-z_][\w.-]*)`", part)
        if match:
            names.append(match.group(1))
    return names


def marker_adapter(root: Path) -> str:
    match = re.search(r"Protocol version:\s*(\d+)", _read(root / "vdbc-tck/ADAPTER.md"))
    return match.group(1) if match else "none"


# ------------------------------------------------------------------------------------------------ error codes

def dump_codes(root: Path) -> dict[str, dict[str, Any]]:
    text = _read(root / "vdbc/SPEC.md")
    out: dict[str, dict[str, Any]] = {}
    for heading, header, rows in markdown_tables(text):
        if header[:2] == ["code", "category"]:
            for row in rows:
                code, category, transient = row[0].strip("` "), row[1].strip(), row[-1].strip()
                out[f"code:{code}"] = element("code", f"{code} {category} transient={transient}")
    if not out:
        raise Skip("SPEC 8.2: the code table was not found")
    for code in npm_toolchain_codes(root):
        out[f"npm-toolchain-code:{code}"] = element("code", f"{code} (@vecdsl/toolchain, error.code)")
    for detail in sorted(set(re.findall(r"`(vecdsl\.[a-z]+(?:\.[a-z]+)+)`", text))):
        if detail.split(".")[1] in ("toolchain", "coverage", "core", "driver", "runtime"):
            out[f"detail:{detail}"] = element("detail", detail)
    return out


def npm_toolchain_codes(root: Path) -> list[str]:
    """The error codes of the npm package @vecdsl/toolchain, from the JSDoc of its error constructor."""
    path = root / "vdbc-typescript/toolchain/package/index.js"
    if not path.is_file():
        return []
    match = re.search(r"@param\s*\{([^}]*)\}\s*code", _read(path))
    return sorted(re.findall(r'"(VECDSL_[A-Z0-9_]+)"', match.group(1))) if match else []


def marker_spec(root: Path) -> str:
    match = re.search(r"^# VDBC (\d+\.\d+)", _read(root / "vdbc/SPEC.md"), re.M)
    return match.group(1) if match else "none"


# ------------------------------------------------------------------------------------------------ coverage index

def dump_coverage_index(root: Path) -> dict[str, dict[str, Any]]:
    folder = root / "org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/index"
    files = sorted(folder.glob("*.json"))
    if not files:
        raise Skip(f"{folder} has no index files")
    top: dict[str, set[str]] = {}
    row: dict[str, set[str]] = {}
    enums: dict[str, set[str]] = {"status": set(), "pending": set()}
    vendors = []
    for path in files:
        data = json.loads(_read(path))
        vendors.append(data.get("vendor", path.stem))
        for key, value in data.items():
            top.setdefault(key, set()).add(type(value).__name__)
        for construct in data.get("constructs", []):
            for key, value in construct.items():
                row.setdefault(key, set()).add(type(value).__name__)
                if key in enums and isinstance(value, str):
                    enums[key].add(value)
    out: dict[str, dict[str, Any]] = {"index": element("format", "index file", literals=sorted(vendors))}
    for key, types in top.items():
        out[f"index.{key}"] = element("member", f"{key}: {'|'.join(sorted(types))}")
    out["row"] = element("format", "constructs[]")
    for key, types in row.items():
        out[f"row.{key}"] = element("member", f"{key}: {'|'.join(sorted(types))}",
                                    literals=sorted(enums[key]) if key in enums else None)
    return out


# ------------------------------------------------------------------------------------------------ environment

ENV_PRODUCT = ("vdbc-python/core/src", "vdbc-python/drivers", "vdbc-python/toolchain", "vdbc-typescript/core/src",
               "vdbc-typescript/drivers", "vdbc-typescript/toolchain", "vdbc-typescript/tag", "vdbc-java/core/src/main",
               "vdbc-java/drivers", "vdbc-java/embedded/src/main", "vecdsl-cli/bin", "vecdsl-cli/src/main",
               "vecdsl-lsp/bin", "vecdsl-lsp/src/main", "vecdsl-mcp/src", "vscode-vecdsl/src")
ENV_EXCLUDE = re.compile(r"(^|/)(test|tests|tools|integration|node_modules|target|build|dist|work|_stage|\.venv[^/]*)/"
                         r"|(^|/)test_[^/]*$|\.test\.[a-z]+$|Test\.java$|\.md$")
ENV_READ = re.compile(r"""(?:["'%]|\$\{?|env\.|getenv\(\s*["']?)(VECDSL_[A-Z0-9_]*[A-Z0-9])\b""")


PRUNED = {"node_modules", "target", "build", "dist", "work", "_stage", "__pycache__", ".git", ".mypy_cache",
          ".pytest_cache", "test", "tests", "tools", "integration"}


def _walk_files(folder: Path) -> list[Path]:
    """The files under folder in a stable order, without descending into build, dependency or test folders."""
    found = []
    for current, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in PRUNED and not d.startswith(".venv"))
        found += [Path(current) / name for name in sorted(files)]
    return found


def dump_env(root: Path) -> dict[str, dict[str, Any]]:
    found: dict[str, set[str]] = {}
    toolchain_codes = set(npm_toolchain_codes(root))
    for base in ENV_PRODUCT:
        folder = root / base
        if not folder.exists():
            continue
        for path in _walk_files(folder):
            rel = path.relative_to(root).as_posix()
            if ENV_EXCLUDE.search(rel) or path.suffix in (".jar", ".png", ".class", ".lock", ".gz", ".zip"):
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            assigned = set(re.findall(r"\b(VECDSL_[A-Z0-9_]+)\s*=(?!=)", text))
            for name in ENV_READ.findall(text):
                if name in assigned or name in toolchain_codes:
                    continue
                found.setdefault(name, set()).add("/".join(rel.split("/")[:2]))
    if not found:
        raise Skip("no product sources found")
    return {f"env:{name}": element("variable", name, literals=sorted(where)) for name, where in sorted(found.items())}


# ------------------------------------------------------------------------------------------------ CLI usage

def cli_jar(root: Path, explicit: str | None) -> Path | None:
    for candidate in (explicit, os.environ.get("VECDSL_CLI_JAR"), str(root / "vecdsl-cli/target/vecdsl-cli.jar")):
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None


def dump_cli(root: Path, jar: str | None = None) -> dict[str, dict[str, Any]]:
    path = cli_jar(root, jar)
    java = shutil.which("java")
    if path is None or java is None:
        raise Skip("no vecdsl-cli jar (--jar or VECDSL_CLI_JAR) or no java")
    result = subprocess.run([java, "-jar", str(path), "--help"], capture_output=True, text=True, encoding="utf-8",
                            check=False)
    text = result.stdout + result.stderr
    return parse_cli_usage(text)


def parse_cli_usage(text: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("every command accepts"):
            for flag in re.findall(r"--[\w-]+", line.split(";")[0]):
                out[f"global:{flag}"] = element("flag", flag)
            for code, meaning in re.findall(r"(\d) ([a-z][a-z ]+?)(?:,|$)", line.split(";", 1)[-1]):
                out[f"exit:{code}"] = element("exit", f"{code} {meaning.strip()}")
            continue
        for usage in re.split(r" \| (?=vecdsl )", line):
            match = re.match(r"^vecdsl (\w+)(.*)$", usage.strip())
            if not match:
                continue
            command, rest = match.group(1), match.group(2)
            out.setdefault(f"command:{command}", element("command", f"vecdsl {command}"))
            for flag in re.finditer(r"(--[\w-]+|-o)(\s+<[^>]+>|\s+[A-Z]+(?:\|\w+)?|\s+out\.json)?", rest):
                optional = True
                out[f"command:{command}.{flag.group(1)}"] = element("flag", flag.group(0).strip(), optional=optional)
            for value in re.findall(r"\[--status ([\w|-]+)\]", rest):
                out[f"command:{command}.--status"]["literals"] = sorted(value.split("|"))
    if not out:
        raise Skip("the usage text has no commands")
    return out


def marker_cli(root: Path) -> str:
    match = re.search(r"<artifactId>vecdsl-cli</artifactId>\s*<version>([^<]+)</version>",
                      _read(root / "vecdsl-cli/pom.xml"))
    return match.group(1) if match else "none"


# ------------------------------------------------------------------------------------------------ MCP tools, editor

def dump_mcp(root: Path) -> dict[str, dict[str, Any]]:
    path = root / "vecdsl-mcp/src/vecdsl_mcp/server.py"
    if not path.is_file():
        raise Skip(f"{path} missing")
    tree = ast.parse(_read(path))
    out: dict[str, dict[str, Any]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for decorator in node.decorator_list:
            if isinstance(decorator, ast.Call) and ast.unparse(decorator.func).endswith(".tool"):
                name = next((ast.literal_eval(k.value) for k in decorator.keywords if k.arg == "name"), node.name)
                params = _py_params(node.args, False)
                out[f"tool:{name}"] = element("tool", f"tool {name}", params=params, returns="CallToolResult")
                for param in params:
                    # a client sends the arguments: a new required argument breaks every client
                    out[f"tool:{name}.{param['name']}"] = element("member", f"{param['name']}: {param['type']}",
                                                                  role="in", optional=param["optional"])
                out[f"tool:{name}"].pop("params")
    if not out:
        raise Skip("no MCP tools found")
    return out


def marker_mcp(root: Path) -> str:
    match = re.search(r'__version__\s*=\s*"([^"]+)"', _read(root / "vecdsl-mcp/src/vecdsl_mcp/__init__.py"))
    return match.group(1) if match else "none"


def dump_editor(root: Path) -> dict[str, dict[str, Any]]:
    path = root / "vscode-vecdsl/package.json"
    if not path.is_file():
        raise Skip(f"{path} missing")
    data = json.loads(_read(path))
    contributes = data.get("contributes", {})
    out: dict[str, dict[str, Any]] = {}
    configurations = contributes.get("configuration", [])
    if isinstance(configurations, dict):
        configurations = [configurations]
    for configuration in configurations:
        for name, spec in configuration.get("properties", {}).items():
            out[f"setting:{name}"] = element("setting", f"{name}: {spec.get('type')}",
                                             literals=[json.dumps(v) for v in spec["enum"]] if "enum" in spec else None)
    for command in contributes.get("commands", []):
        out[f"command:{command['command']}"] = element("command", command["command"])
    for language in contributes.get("languages", []):
        extensions = sorted(language.get("extensions", []))
        out[f"language:{language['id']}"] = element("language", f"{language['id']} {extensions}")
    return out


def marker_editor(root: Path) -> str:
    return str(json.loads(_read(root / "vscode-vecdsl/package.json")).get("version", "none"))


# ------------------------------------------------------------------------------------------------ the registry

@dataclass
class Contract:
    id: str
    title: str
    dump: Callable[..., dict[str, dict[str, Any]]]
    marker: Callable[[Path], str]
    sources: tuple[str, ...]
    compare: Callable[[str, dict[str, dict[str, Any]], dict[str, dict[str, Any]]], list[Change]] = compare
    needs: str = ""
    baseline: bool = True  # False: the sources are their own baseline (the versioned IR schema files)


def _ts(section: str) -> Callable[[Path], dict[str, dict[str, Any]]]:
    return lambda root: _split_section(dump_typescript(root), section)


def _java(section: str) -> Callable[[Path], dict[str, dict[str, Any]]]:
    return lambda root: _split_section(_java_roles(dump_java(root)), section)


CONTRACTS: list[Contract] = [
    Contract("api.python", "VDBC API, Python (vecdsl, vecdsl.vdbc, vecdsl.aio stubs)",
             lambda root: dump_python(root, ("__init__", "vdbc", "aio")), marker_python,
             ("vdbc/api/python/vecdsl/__init__.pyi", "vdbc/api/python/vecdsl/vdbc.pyi",
              "vdbc/api/python/vecdsl/aio.pyi")),
    Contract("spi.python", "Driver SPI, Python (vecdsl.spi stub)", lambda root: dump_python(root, ("spi",)),
             marker_python, ("vdbc/api/python/vecdsl/spi.pyi",)),
    Contract("api.typescript", "VDBC API, TypeScript (vdbc.d.ts before the SPI section)", _ts("api"),
             marker_typescript, ("vdbc/api/typescript/vdbc.d.ts",), needs="node, typescript"),
    Contract("spi.typescript", "Driver SPI, TypeScript (vdbc.d.ts, section Driver SPI)", _ts("spi"),
             marker_typescript, ("vdbc/api/typescript/vdbc.d.ts",), needs="node, typescript"),
    Contract("api.java", "VDBC API, Java (org.ftn.vecdsl.vdbc)", _java("api"), marker_java, ("vdbc/api/java",),
             needs="javac, javap"),
    Contract("spi.java", "Driver SPI, Java (org.ftn.vecdsl.vdbc.spi)", _java("spi"), marker_java, ("vdbc/api/java",),
             needs="javac, javap"),
    Contract("ir.schema", "vecDSL IR schema (spec/ir)", dump_ir, marker_ir, ("spec/ir",), compare=compare_ir,
             baseline=False),
    Contract("protocol.serve", "Toolchain protocol, vecdsl serve (vecdsl-cli/PROTOCOL.md)", dump_serve, marker_serve,
             ("vecdsl-cli/PROTOCOL.md",)),
    Contract("protocol.tck-adapter", "TCK runner-to-adapter protocol (vdbc-tck/ADAPTER.md)", dump_adapter,
             marker_adapter, ("vdbc-tck/ADAPTER.md",)),
    Contract("errors", "Error codes and diagnostic details (SPEC 8.2)", dump_codes, marker_spec, ("vdbc/SPEC.md",)),
    Contract("coverage-index", "Coverage index file format (index/<vendor>.json)", dump_coverage_index,
             lambda root: "none", ("org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/index",)),
    Contract("env", "Environment variables read by product code", dump_env, marker_spec, ENV_PRODUCT),
    Contract("cli", "vecdsl-cli commands, flags and exit codes", dump_cli, marker_cli, ("vecdsl-cli/src/main",),
             needs="java, a vecdsl-cli jar"),
    Contract("mcp", "vecdsl-mcp tools and arguments", dump_mcp, marker_mcp, ("vecdsl-mcp/src/vecdsl_mcp/server.py",)),
    Contract("editor", "VS Code extension settings, commands, languages", dump_editor, marker_editor,
             ("vscode-vecdsl/package.json",)),
]
BY_ID = {c.id: c for c in CONTRACTS}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def run_dump(contract: Contract, root: Path, jar: str | None = None) -> dict[str, Any]:
    try:
        elements = contract.dump(root, jar) if contract.id == "cli" else contract.dump(root)
        marker = contract.marker(root)
    except FileNotFoundError as missing:
        raise Skip(f"{missing.filename} missing") from missing
    return {"format": FORMAT, "contract": contract.id, "title": contract.title, "marker": marker,
            "elements": {k: elements[k] for k in sorted(elements)}}


def serialize(dump: dict[str, Any]) -> str:
    return json.dumps(dump, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


# ------------------------------------------------------------------------------------------------ announcements

def load_json(path: Path, default: Any) -> Any:
    return json.loads(_read(path)) if path.is_file() else default


def announced_for(change: Change, marker: str, announcements: list[dict[str, Any]]) -> str | None:
    for entry in announcements:
        if entry.get("contract") != change.contract:
            continue
        if str(entry.get("version")) != marker:
            continue
        for pattern in entry.get("elements", []):
            if fnmatch.fnmatchcase(change.key, pattern):
                return f"{entry.get('version')}, {entry.get('ref', 'no ref')}"
    return None


def semver_tuple(version: str) -> tuple[int, ...]:
    parts = re.findall(r"\d+", version)
    return tuple(int(p) for p in parts) if parts else (0,)


def version_moved_enough(released: str | None, marker: str) -> bool:
    """D36: before a contract's first publication any version may carry a breaking change; after it, 0.y moves y and
    x.y (x >= 1) moves x."""
    if not released:
        return True
    old, new = semver_tuple(released), semver_tuple(marker)
    if old[0] == 0:
        return new[:2] > old[:2]
    return new[0] > old[0]


# ------------------------------------------------------------------------------------------------ git helpers

def export_revision(repo: Path, rev: str, target: Path, paths: list[str]) -> None:
    """Write the files of rev under paths into target with git archive (no checkout, the working tree is untouched)."""
    existing = []
    for p in paths:
        listed = subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", "--name-only", rev, "--", p],
                                capture_output=True, text=True, check=False)
        if listed.returncode == 0 and listed.stdout.strip():
            existing.append(p)
    target.mkdir(parents=True, exist_ok=True)
    if not existing:
        return
    archive = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", rev, "--", *existing],
                             capture_output=True, check=False)
    if archive.returncode != 0:
        raise SystemExit(f"git archive {rev} failed: {archive.stderr.decode(errors='replace')[:300]}")
    import io
    import tarfile
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
        try:
            tar.extractall(target, filter="data")
        except TypeError:  # Python before 3.11.4 has no extraction filters; git archive writes no links out of tree
            tar.extractall(target)


def all_source_paths() -> list[str]:
    paths: set[str] = {str(BASELINE_DIR).replace(os.sep, "/")}
    for contract in CONTRACTS:
        paths.update(contract.sources)
    paths.update({"vecdsl-cli/pom.xml", "vecdsl-mcp/src/vecdsl_mcp/__init__.py", "vdbc/SPEC.md"})
    return sorted(paths)


# ------------------------------------------------------------------------------------------------ commands

def selected(ids: list[str] | None) -> list[Contract]:
    if not ids:
        return CONTRACTS
    unknown = [i for i in ids if i not in BY_ID]
    if unknown:
        raise SystemExit(f"unknown contract(s): {', '.join(unknown)}; known: {', '.join(BY_ID)}")
    return [BY_ID[i] for i in ids]


def baseline_path(root: Path, contract: Contract) -> Path:
    return root / BASELINE_DIR / f"{contract.id}.json"


def classify(contract: Contract, old: dict[str, Any], new: dict[str, Any], announcements: list[dict[str, Any]],
             released: dict[str, Any]) -> tuple[list[Change], list[str]]:
    changes = contract.compare(contract.id, old["elements"], new["elements"])
    problems = []
    for change in changes:
        if change.verdict == "breaking":
            change.announced = announced_for(change, new["marker"], announcements)
    unannounced = [c for c in changes if c.verdict == "breaking" and not c.announced]
    if unannounced:
        problems.append(f"{contract.id}: {len(unannounced)} unannounced breaking change(s)")
    if any(c.verdict == "breaking" for c in changes):
        rel = released.get(contract.id)
        if not version_moved_enough(rel, new["marker"]):
            problems.append(f"{contract.id}: a breaking change after release {rel} needs a version above it "
                            f"(D36), the marker is {new['marker']}")
    return changes, problems


def cmd_dump(args: argparse.Namespace) -> int:
    root = Path(args.root)
    status = 0
    for contract in selected(args.contract):
        try:
            dump = run_dump(contract, root, args.jar)
        except Skip as skip:
            print(f"skipped {contract.id}: {skip}", file=sys.stderr)
            status = 2 if args.strict else status
            continue
        if args.out:
            Path(args.out).mkdir(parents=True, exist_ok=True)
            (Path(args.out) / f"{contract.id}.json").write_text(serialize(dump), encoding="utf-8", newline="\n")
            print(f"{contract.id}: {len(dump['elements'])} elements, marker {dump['marker']}")
        else:
            sys.stdout.write(serialize(dump))
    return status


def cmd_update(args: argparse.Namespace) -> int:
    root = Path(args.root)
    (root / BASELINE_DIR).mkdir(parents=True, exist_ok=True)
    status = 0
    for contract in selected(args.contract):
        if not contract.baseline:
            continue
        try:
            dump = run_dump(contract, root, args.jar)
        except Skip as skip:
            print(f"skipped {contract.id}: {skip} (baseline left as it is)")
            status = 2 if args.strict else status
            continue
        path = baseline_path(root, contract)
        text = serialize(dump)
        if not path.is_file() or _read(path) != text:
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"wrote {path.relative_to(root).as_posix()} ({len(dump['elements'])} elements)")
        else:
            print(f"unchanged {path.relative_to(root).as_posix()}")
    return status


def cmd_check(args: argparse.Namespace) -> int:
    root = Path(args.root)
    announcements = load_json(root / ANNOUNCED, {"announcements": []}).get("announcements", [])
    released = load_json(root / RELEASED, {}).get("released", {})
    failures: list[str] = []
    report: list[str] = []
    base_root: Path | None = Path(args.base_root) if args.base_root else None
    tmp = None
    if args.base_rev:
        tmp = tempfile.TemporaryDirectory(prefix="api-base-")
        base_root = Path(tmp.name)
        export_revision(root, args.base_rev, base_root, all_source_paths())
    try:
        for contract in selected(args.contract):
            try:
                current = run_dump(contract, root, args.jar)
            except Skip as skip:
                line = f"skipped {contract.id}: {skip}"
                report.append(line)
                if args.strict:
                    failures.append(line)
                continue
            committed = baseline_path(root, contract)
            # 1. the committed baseline is the dump of this tree (the API diff is visible in the review)
            if args.skip_freshness:
                pass
            elif not contract.baseline:
                report.append(f"{contract.id}: the versioned source files are the baseline")
            elif committed.is_file():
                if _read(committed) != serialize(current):
                    stale = load_json(committed, {"elements": {}})
                    delta = contract.compare(contract.id, stale.get("elements", {}), current["elements"])
                    failures.append(f"{contract.id}: baseline {committed.relative_to(root).as_posix()} is stale "
                                    f"({len(delta)} difference(s)); run: python vdbc/api/check/api_check.py update "
                                    f"--contract {contract.id}")
                    for change in delta[:20]:
                        report.append("  stale: " + change.line())
            elif not args.no_baseline_required:
                failures.append(f"{contract.id}: no baseline {committed.relative_to(root).as_posix()}")
            # 2. against the base: breaking changes must be announced
            if base_root is not None:
                old = None
                base_baseline = base_root / BASELINE_DIR / f"{contract.id}.json"
                try:
                    old = run_dump(contract, base_root, args.base_jar)
                except Skip as skip:
                    if base_baseline.is_file():
                        old = load_json(base_baseline, None)
                    else:
                        report.append(f"{contract.id}: base not comparable ({skip})")
                if old is not None:
                    changes, problems = classify(contract, old, current, announcements, released)
                    for change in changes:
                        report.append(change.line())
                    failures += problems
                    report.append(f"{contract.id}: marker {old['marker']} -> {current['marker']}, "
                                  f"{sum(c.verdict == 'breaking' for c in changes)} breaking, "
                                  f"{sum(c.verdict == 'additive' for c in changes)} additive")
            else:
                report.append(f"{contract.id}: {len(current['elements'])} elements, marker {current['marker']}")
    finally:
        if tmp is not None:
            tmp.cleanup()
    for line in report:
        print(line)
    for line in failures:
        print("FAIL " + line)
    print(f"api check: {'FAIL' if failures else 'ok'} ({len(failures)} failure(s))")
    return 1 if failures else 0


def cmd_diff(args: argparse.Namespace) -> int:
    root, base = Path(args.root), Path(args.base_root)
    for contract in selected(args.contract):
        try:
            old, new = run_dump(contract, base, args.base_jar), run_dump(contract, root, args.jar)
        except Skip as skip:
            print(f"skipped {contract.id}: {skip}")
            continue
        for change in contract.compare(contract.id, old["elements"], new["elements"]):
            print(change.line())
    return 0


def cmd_announce(args: argparse.Namespace) -> int:
    """Append to announced.json one entry per contract for every breaking change between --base-rev (default: REV^)
    and --rev (default: the working tree), citing --ref. For a change that a decision record already explains: the
    entry is the machine-readable form of that record, and the check stays strict for everything else."""
    root = Path(args.root)
    path = root / ANNOUNCED
    data = load_json(path, {"announcements": []})
    with tempfile.TemporaryDirectory(prefix="api-announce-") as tmp:
        base_rev = args.base_rev or f"{args.rev}^"
        a = Path(tmp) / "a"
        export_revision(root, base_rev, a, all_source_paths())
        if args.rev:
            b = Path(tmp) / "b"
            export_revision(root, args.rev, b, all_source_paths())
        else:
            b = root
        added = 0
        for contract in selected(args.contract):
            try:
                old, new = run_dump(contract, a, args.base_jar), run_dump(contract, b, args.jar)
            except Skip as skip:
                print(f"skipped {contract.id}: {skip}")
                continue
            keys = [c.key for c in contract.compare(contract.id, old["elements"], new["elements"])
                    if c.verdict == "breaking"]
            if not keys:
                continue
            entry = {"contract": contract.id, "version": new["marker"], "ref": args.ref,
                     "elements": [k.replace("[", "[[]") for k in keys]}
            if args.note:
                entry["note"] = args.note
            if entry not in data["announcements"]:
                data["announcements"].append(entry)
                added += len(keys)
            print(f"{contract.id}: {len(keys)} breaking change(s) announced as {args.ref}")
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"announce: {added} element(s) added to {ANNOUNCED.as_posix()}")
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    """Compare each revision with its first parent; write a JSON report and print a summary."""
    root = Path(args.root)
    revisions = args.revs
    result = []
    for rev in revisions:
        parent = subprocess.run(["git", "-C", str(root), "rev-parse", f"{rev}^"], capture_output=True, text=True,
                                check=False).stdout.strip()
        subject = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%h %ad %s", "--date=short", rev],
                                 capture_output=True, text=True, check=False).stdout.strip()
        if not parent:
            continue
        touched = subprocess.run(["git", "-C", str(root), "diff", "--name-only", parent, rev], capture_output=True,
                                 text=True, check=False).stdout.split()
        with tempfile.TemporaryDirectory(prefix="api-audit-") as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            export_revision(root, parent, a, all_source_paths())
            export_revision(root, rev, b, all_source_paths())
            entry: dict[str, Any] = {"rev": rev, "subject": subject, "contracts": {}}
            for contract in CONTRACTS:
                if not any(t == s or t.startswith(s.rstrip("/") + "/") for t in touched for s in contract.sources):
                    continue
                try:
                    old, new = run_dump(contract, a, args.base_jar), run_dump(contract, b, args.jar)
                except Skip as skip:
                    entry["contracts"][contract.id] = {"skipped": str(skip)}
                    continue
                changes = contract.compare(contract.id, old["elements"], new["elements"])
                if changes:
                    entry["contracts"][contract.id] = {
                        "marker": [old["marker"], new["marker"]],
                        "changes": [c.__dict__ for c in changes],
                    }
            if entry["contracts"]:
                result.append(entry)
                breaking = sum(1 for c in entry["contracts"].values() for x in c.get("changes", [])
                               if x["verdict"] == "breaking")
                print(f"{subject[:100]}: {', '.join(entry['contracts'])}; breaking {breaking}")
    Path(args.out).write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


# ------------------------------------------------------------------------------------------------ the matrix

def cmd_matrix(args: argparse.Namespace) -> int:
    """The compatibility matrix of COMPATIBILITY.md, checked against the tree: the VDBC markers of the three hosts and
    the SPEC agree, every core declares the same vecDSL range, every driver declares a core range that contains its
    host's core version, every core's protocol version equals the toolchain document's, the recorder format agrees."""
    root = Path(args.root)
    problems: list[str] = []
    notes: list[str] = []
    markers = {"SPEC": marker_spec(root), "python": marker_python(root), "typescript": marker_typescript(root),
               "java": marker_java(root)}
    if len(set(markers.values())) != 1:
        problems.append(f"VDBC version markers differ: {markers}")
    notes.append(f"VDBC version: {markers}")
    core_sources = {
        "python": root / "vdbc-python/core/src/vecdsl/vdbc.py",
        "typescript": root / "vdbc-typescript/core/src/core.ts",
        "java": root / "vdbc-java/core/src/main/java/org/ftn/vecdsl/vdbc/core/Core.java",
    }
    ranges, vdbc = {}, {}
    for host, path in core_sources.items():
        if not path.is_file():
            problems.append(f"{host}: core source {path} missing")
            continue
        text = _read(path)
        match = re.search(r'VECDSL_RANGE\s*=\s*"([^"]+)"', text)
        ranges[host] = match.group(1) if match else None
        match = re.search(r'VDBC_VERSION\s*=\s*"([^"]+)"', text)
        vdbc[host] = match.group(1) if match else None
    if len(set(ranges.values())) != 1:
        problems.append(f"the cores declare different vecDSL ranges: {ranges}")
    if any(v != markers["SPEC"] for v in vdbc.values()):
        problems.append(f"a core's VDBC_VERSION differs from SPEC {markers['SPEC']}: {vdbc}")
    notes.append(f"core vecDSL range: {ranges}")
    serve = marker_serve(root)
    protocol_sources = {
        "python": (root / "vdbc-python/core/src/vecdsl/_toolchain.py", r'PROTOCOL_VERSION\s*=\s*"([^"]+)"'),
        "typescript": (root / "vdbc-typescript/core/src/toolchain.ts", r'PROTOCOL_VERSION\s*=\s*"([^"]+)"'),
        "java": (root / "vdbc-java/core/src/main/java/org/ftn/vecdsl/vdbc/core/ToolchainBridge.java",
                 r'PROTOCOL\s*=\s*"([^"]+)"'),
    }
    for host, (path, pattern) in protocol_sources.items():
        match = re.search(pattern, _read(path)) if path.is_file() else None
        if not match:
            problems.append(f"{host}: the core's serve protocol version was not found in {path.name}")
        elif match.group(1) != serve:
            problems.append(f"{host}: the core speaks serve protocol {match.group(1)}, PROTOCOL.md {serve}")
    notes.append(f"serve protocol: {serve}")
    recorder = {}
    for host, path, pattern in (
            ("python", root / "vdbc-python/core/src/vecdsl/vdbc.py", r"RECORDER_FORMAT\s*=\s*(\d+)"),
            ("typescript", root / "vdbc-typescript/core/src/events.ts", r"RECORDER_FORMAT\s*=\s*(\d+)"),
            ("java", root / "vdbc-java/core/src/main/java/org/ftn/vecdsl/vdbc/core/Events.java",
             r"RECORDER_FORMAT\s*=\s*(\d+)")):
        match = re.search(pattern, _read(path)) if path.is_file() else None
        recorder[host] = match.group(1) if match else None
    if len(set(recorder.values())) != 1:
        problems.append(f"recorder formats differ: {recorder}")
    notes.append(f"recorder format: {recorder}")
    adapter = marker_adapter(root)
    run_tck = root / "vdbc-tck/run_tck.py"
    match = re.search(r"^PROTOCOL\s*=\s*(\d+)", _read(run_tck), re.M) if run_tck.is_file() else None
    if not match or match.group(1) != adapter:
        problems.append(f"run_tck.py PROTOCOL {match.group(1) if match else None} differs from ADAPTER.md {adapter}")
    notes.append(f"TCK adapter protocol: {adapter}")
    problems += _matrix_packages(root, notes, args.strict)
    problems += driver_rows(root)[1]
    problems += _deprecations(root, notes)
    doc = root / "vdbc/COMPATIBILITY.md"
    if doc.is_file():
        text = _read(doc)
        if MATRIX_BEGIN in text and MATRIX_END in text:
            fresh = matrix_markdown(root)
            current = text[text.index(MATRIX_BEGIN):text.index(MATRIX_END) + len(MATRIX_END)]
            if current != fresh:
                if args.write:
                    doc.write_text(text.replace(current, fresh), encoding="utf-8", newline="\n")
                    notes.append("wrote the matrix of vdbc/COMPATIBILITY.md")
                else:
                    problems.append("vdbc/COMPATIBILITY.md: the matrix is stale; run: python vdbc/api/check/"
                                    "api_check.py matrix --write")
        else:
            problems.append("vdbc/COMPATIBILITY.md: the matrix markers are missing")
    for line in notes:
        print(line)
    for line in problems:
        print("FAIL " + line)
    print(f"matrix: {'FAIL' if problems else 'ok'} ({len(problems)} failure(s))")
    return 1 if problems else 0


def _in_range(version: str, spec: str) -> bool | None:
    """True or False for a PEP 440 style (">=0.2.0,<0.3"), npm style (">=0.1.0 <0.2.0") or Maven range ("[0.1,0.2)");
    None for a bare Maven version (a soft requirement, no range)."""
    v = semver_tuple(version)
    spec = spec.strip()
    maven = re.match(r"^([\[(])\s*([^,]*)\s*,\s*([^\])]*)\s*([\])])$", spec)
    if maven:
        lo, hi = maven.group(2), maven.group(3)
        ok = True
        if lo:
            ok &= v >= semver_tuple(lo) if maven.group(1) == "[" else v > semver_tuple(lo)
        if hi:
            ok &= v <= semver_tuple(hi) if maven.group(4) == "]" else v < semver_tuple(hi)
        return ok
    if re.match(r"^[\d.]+$", spec):
        return None
    ok = True
    for op, bound in re.findall(r"(>=|<=|==|>|<|\^|~)\s*([\d.]+)", spec):
        b = semver_tuple(bound)
        width = max(len(v), len(b))
        vv, bb = v + (0,) * (width - len(v)), b + (0,) * (width - len(b))
        ok &= {">=": vv >= bb, "<=": vv <= bb, ">": vv > bb, "<": vv < bb, "==": vv == bb}.get(op, True)
    return ok


def _const(text: str, name: str) -> str | None:
    match = re.search(rf'\b{name}\s*=\s*"((?:[^"\\]|\\.)*)"', text)
    return match.group(1) if match else None


def driver_rows(root: Path) -> tuple[list[dict[str, str]], list[str]]:
    """One row per (vendor, host) driver of the tree with what it declares, and the problems of SPEC 5, item 3 (the
    supported SDK range equals the range the package pins)."""
    import tomllib
    rows: list[dict[str, str]] = []
    problems: list[str] = []
    for path in sorted((root / "vdbc-python/drivers").glob("*/pyproject.toml")):
        vendor = path.parent.name
        project = tomllib.loads(_read(path))["project"]
        deps = project.get("dependencies", [])
        source = "\n".join(_read(p) for p in sorted((path.parent / "src").glob("vecdsl_driver_*/__init__.py")))
        supported = _const(source, "SUPPORTED") or "?"
        sdk = _const(source, "SDK_PACKAGE") or "?"
        vdbc_declared = re.search(r"\bvdbc_version\s*=\s*[\"']([^\"']+)", source)
        range_declared = re.search(r"\bvecdsl_range\s*=\s*[\"']([^\"']+)", source)
        core = next((d[len("vecdsl"):] for d in deps if re.match(r"^vecdsl[<>=!~ ]", d)), "none")
        if re.search(r"[<>=]", supported) and supported not in deps:
            problems.append(f"{vendor} (python): SUPPORTED {supported!r} is not a dependency of pyproject.toml "
                            f"({', '.join(deps)}) (SPEC 5, item 3)")
        rows.append({"vendor": vendor, "host": "python", "driver": project["version"], "core": core,
                     "vdbc": vdbc_declared.group(1) if vdbc_declared else "core's (inherited)",
                     "vecdsl": range_declared.group(1) if range_declared else "core's (inherited)",
                     "sdk": f"{sdk} {supported}"})
    for path in sorted((root / "vdbc-typescript/drivers").glob("*/package.json")):
        vendor = path.parent.name
        data = json.loads(_read(path))
        source = _read(path.parent / "src/index.ts") if (path.parent / "src/index.ts").is_file() else ""
        supported, sdk = _const(source, "SUPPORTED") or "?", _const(source, "SDK_PACKAGE") or "?"
        match = re.search(r'vdbcVersion:\s*"([^"]+)",\s*vecdslRange:\s*"([^"]+)"', source)
        pinned = {**data.get("dependencies", {}), **data.get("peerDependencies", {})}.get(sdk)
        if pinned is not None and pinned != supported:
            problems.append(f"{vendor} (typescript): SUPPORTED {supported!r}, package.json pins {sdk} {pinned!r} "
                            f"(SPEC 5, item 3)")
        rows.append({"vendor": vendor, "host": "typescript", "driver": data["version"],
                     "core": {**data.get("dependencies", {}), **data.get("peerDependencies", {})}.get("@vecdsl/driver",
                                                                                                       "none"),
                     "vdbc": match.group(1) if match else "?", "vecdsl": match.group(2) if match else "?",
                     "sdk": f"{sdk} {supported}"})
    for path in sorted((root / "vdbc-java/drivers").glob("*/pom.xml")):
        vendor = path.parent.name
        text = _read(path)
        version = re.search(rf"<artifactId>vecdsl-driver-{vendor}</artifactId>\s*<version>([^<]+)</version>", text)
        core = re.search(r"<artifactId>vecdsl-driver</artifactId>\s*<version>([^<]+)</version>", text)
        source = "\n".join(_read(p) for p in sorted((path.parent / "src/main/java").rglob("*Driver.java")))
        supported = _const(source, "SUPPORTED") or "?"
        sdk = _const(source, "ARTIFACT") or _const(source, "SDK_PACKAGE") or "?"
        match = re.search(r'new Descriptor\(\s*VENDOR,\s*VERSION,\s*"([^"]+)",\s*"([^"]+)"', source)
        if ":" in sdk:
            artifact = sdk.split(":")[1]
            pinned = re.search(rf"<artifactId>{re.escape(artifact)}</artifactId>\s*<version>([^<]+)</version>", text)
            if pinned is not None and pinned.group(1) != supported:
                problems.append(f"{vendor} (java): SUPPORTED {supported!r}, pom.xml pins {artifact} "
                                f"{pinned.group(1)!r} (SPEC 5, item 3)")
        rows.append({"vendor": vendor, "host": "java", "driver": version.group(1) if version else "?",
                     "core": "none" if not core else core.group(1) if core.group(1).strip().startswith(("[", "("))
                     else f"{core.group(1)} (soft)",
                     "vdbc": match.group(1) if match else "?", "vecdsl": match.group(2) if match else "?",
                     "sdk": f"{sdk} {supported}"})
    return rows, problems


MATRIX_BEGIN = "<!-- matrix:begin (generated by vdbc/api/check/api_check.py matrix --write; do not edit) -->"
MATRIX_END = "<!-- matrix:end -->"


def matrix_markdown(root: Path) -> str:
    import tomllib
    rows, _ = driver_rows(root)
    lines = [MATRIX_BEGIN, "", "| component | version | implements | requires |", "|---|---|---|---|"]
    py_core = tomllib.loads(_read(root / "vdbc-python/core/pyproject.toml"))["project"]["version"]
    ts = json.loads(_read(root / "vdbc-typescript/core/package.json"))
    ts_toolchain = ts.get("peerDependencies", {}).get("@vecdsl/toolchain", "none")
    java_core = re.search(r"<artifactId>vecdsl-driver</artifactId>\s*<version>([^<]+)</version>",
                          _read(root / "vdbc-java/core/pom.xml"))
    cli = marker_cli(root)
    spec, rng, serve = marker_spec(root), ">=1.0,<2.0", marker_serve(root)
    lines += [
        f"| VDBC (SPEC.md, vdbc/api) | {spec} | | |",
        f"| vecDSL language and IR (spec/) | {marker_ir(root)} | IR reads {', '.join(f'{a}.{b}' for a, b, _ in ir_versions(root))}"
        f" | |",
        f"| core, Python `vecdsl` | {py_core} | VDBC {spec}, vecDSL {rng}, serve protocol {serve} | Python 3.11; a "
        f"toolchain whose language and IR lie in {rng} and whose coverage index SHA-256 equal the core's |",
        f"| core, TypeScript `@vecdsl/driver` | {ts['version']} | VDBC {spec}, vecDSL {rng}, serve protocol {serve} | "
        f"Node 22, TypeScript 5.9; `@vecdsl/toolchain` {ts_toolchain} (peer) |",
        f"| core, Java `io.github.evolvec.vecdsl:vecdsl-driver` | {java_core.group(1) if java_core else '?'} | VDBC "
        f"{spec}, vecDSL {rng}, serve protocol {serve} | Java 21; vecdsl-cli jar (in-process) |",
        f"| toolchain `vecdsl-cli` (jar, `vecdsl-toolchain` wheels, `@vecdsl/toolchain`) | {cli} | specification "
        f"{marker_ir(root)}, writes IR {marker_ir(root)}, serve protocol {serve} | Java 21 (bundled in the wheels and "
        f"npm platform packages) |",
        f"| TCK kit `vdbc-tck` | 0.1 | VDBC {spec}, adapter protocol {marker_adapter(root)} | an adapter per host |",
        f"| `vecdsl-mcp` | {marker_mcp(root)} | MCP tools of baseline mcp.json | the Python core |",
        f"| VS Code extension `vscode-vecdsl` | {marker_editor(root)} | settings and commands of baseline editor.json | "
        f"a vecdsl-lsp jar (bundled or `vecdsl.lsp.jar`) |",
        "",
        "Vendor drivers (version, the core range the package declares, the VDBC version and vecDSL range the "
        "descriptor declares, the SDK and the range the driver supports):",
        "",
        "| vendor | host | driver | core range | VDBC | vecDSL | SDK |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in sorted(rows, key=lambda r: (r["vendor"], ["python", "typescript", "java"].index(r["host"]))):
        sdk = row["sdk"].replace("|", "\\|")
        lines.append(f"| {row['vendor']} | {row['host']} | {row['driver']} | {row['core']} | {row['vdbc']} | "
                     f"{row['vecdsl']} | {sdk} |")
    lines += ["", MATRIX_END]
    return "\n".join(lines)


def _deprecations(root: Path, notes: list[str]) -> list[str]:
    """D36, item 5: every deprecated element of the sketches names the version that deprecated it."""
    problems = []
    found = 0
    for path in sorted((root / "vdbc/api").rglob("*")):
        if path.suffix not in (".pyi", ".ts", ".java") or "check" in path.parts or "baseline" in path.parts:
            continue
        text = _read(path)
        rel = path.relative_to(root).as_posix()
        for match in re.finditer(r"@Deprecated(\([^)]*\))?|@deprecated\b[^\n]*|@deprecated\(([^)]*)\)", text):
            found += 1
            if "since" not in match.group(0).lower():
                line = text[:match.start()].count("\n") + 1
                problems.append(f"{rel}:{line}: a deprecation without the version that deprecated it (D36, item 5)")
    notes.append(f"deprecated elements in vdbc/api: {found}")
    return problems


def _matrix_packages(root: Path, notes: list[str], strict: bool) -> list[str]:
    import tomllib
    problems: list[str] = []
    py_core = tomllib.loads(_read(root / "vdbc-python/core/pyproject.toml"))["project"]["version"]
    ts_core = json.loads(_read(root / "vdbc-typescript/core/package.json"))["version"]
    java_core_match = re.search(r"<artifactId>vecdsl-driver</artifactId>\s*<version>([^<]+)</version>",
                                _read(root / "vdbc-java/core/pom.xml"))
    java_core = java_core_match.group(1) if java_core_match else "none"
    notes.append(f"core versions: python {py_core}, typescript {ts_core}, java {java_core}")
    soft = []
    for path in sorted((root / "vdbc-python/drivers").glob("*/pyproject.toml")):
        deps = tomllib.loads(_read(path))["project"].get("dependencies", [])
        spec = next((d[len("vecdsl"):] for d in deps if re.match(r"^vecdsl[<>=!~ ]", d)), None)
        if spec is None:
            problems.append(f"{path.parent.name} (python): no core requirement")
        elif not _in_range(py_core, spec):
            problems.append(f"{path.parent.name} (python): core {py_core} outside its range {spec}")
    for path in sorted((root / "vdbc-typescript/drivers").glob("*/package.json")):
        data = json.loads(_read(path))
        spec = {**data.get("dependencies", {}), **data.get("peerDependencies", {})}.get("@vecdsl/driver")
        if spec is None:
            problems.append(f"{path.parent.name} (typescript): no core requirement")
        elif not _in_range(ts_core, spec):
            problems.append(f"{path.parent.name} (typescript): core {ts_core} outside its range {spec}")
    for path in sorted((root / "vdbc-java/drivers").glob("*/pom.xml")):
        match = re.search(r"<artifactId>vecdsl-driver</artifactId>\s*<version>([^<]+)</version>", _read(path))
        if match is None:
            problems.append(f"{path.parent.name} (java): no core requirement")
            continue
        verdict = _in_range(java_core, match.group(1))
        if verdict is None:
            soft.append(path.parent.name)
            if match.group(1) != java_core:
                problems.append(f"{path.parent.name} (java): pins core {match.group(1)}, the core is {java_core}")
        elif not verdict:
            problems.append(f"{path.parent.name} (java): core {java_core} outside its range {match.group(1)}")
    for path in sorted((root / "vdbc-python/drivers").glob("*/pyproject.toml")):
        project = tomllib.loads(_read(path))["project"]
        vendor = path.parent.name
        if project["name"] != f"vecdsl-driver-{vendor}":
            problems.append(f"{vendor} (python): distribution {project['name']}, SPEC 6.1 item 2 names "
                            f"vecdsl-driver-{vendor}")
        if vendor not in project.get("entry-points", {}).get("vecdsl.drivers", {}):
            problems.append(f"{vendor} (python): no entry point {vendor} in the group vecdsl.drivers (SPEC 6.1 item 1)")
    for path in sorted((root / "vdbc-typescript/drivers").glob("*/package.json")):
        name = json.loads(_read(path))["name"]
        if name != f"@vecdsl/driver-{path.parent.name}":
            problems.append(f"{path.parent.name} (typescript): package {name}, SPEC 6.1 item 2 names "
                            f"@vecdsl/driver-{path.parent.name}")
    for path in sorted((root / "vdbc-java/drivers").glob("*/pom.xml")):
        vendor = path.parent.name
        text = _read(path)
        coordinates = (r"<groupId>io\.github\.evolvec\.vecdsl</groupId>\s*"
                       rf"<artifactId>vecdsl-driver-{vendor}</artifactId>")
        if not re.search(coordinates, text):
            problems.append(f"{vendor} (java): coordinates are not io.github.evolvec.vecdsl:vecdsl-driver-{vendor}")
        service = path.parent / "src/main/resources/META-INF/services/org.ftn.vecdsl.vdbc.spi.VendorDriver"
        if not service.is_file():
            problems.append(f"{vendor} (java): no ServiceLoader file {service.name} (SPEC 6.1 item 1)")
    if soft:
        line = (f"java drivers with a soft core requirement (a version, no range; Maven takes any core): "
                f"{len(soft)} ({', '.join(soft)})")
        notes.append(line)
        if strict:
            problems.append(line)
    return problems


# ------------------------------------------------------------------------------------------------ live drift

LIVE_PROGRAM = ("script tiny\ntargets [ lancedb, redis ]\n"
                "connectLocal: create connection local uri \"redis://127.0.0.1:6379\" "
                "password env(\"VECDSL_REDIS_PASSWORD\")\n"
                "createItems: create collection items { primary id field id type int vector-field embedding type "
                "float_vector dim 4 metric cosine } if-not-exists\n")


def serve_exchange(jar: Path, requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    java = shutil.which("java")
    if java is None:
        raise Skip("java not found")
    payload = "".join(json.dumps(r) + "\n" for r in requests)
    result = subprocess.run([java, "-jar", str(jar), "serve"], input=payload, capture_output=True, text=True,
                            encoding="utf-8", timeout=300, check=False)
    answers = [json.loads(line) for line in result.stdout.splitlines() if line.strip().startswith("{")]
    if len(answers) < len([r for r in requests if "id" in r]):
        raise Skip(f"vecdsl serve answered {len(answers)} of {len(requests)} requests: {result.stderr[-300:]}")
    return answers


def live_serve_problems(doc: dict[str, dict[str, Any]], answers: list[dict[str, Any]]) -> list[str]:
    """Every field the process sends is documented, and every documented field that is not conditional is sent."""
    problems = []
    by_method = {"initialize": answers[0].get("result", {}), "prepare": answers[1].get("result", {})}
    for method, result in by_method.items():
        live = set()
        for key, value in result.items():
            live.add(key)
            if isinstance(value, dict) and key in ("module",):
                live.update(f"{key}.{sub}" for sub in value)
        if method == "initialize":
            live.discard("ir")
            live.update(f"ir.{sub}" for sub in result.get("ir", {}))
        documented = {k.split(f"method:{method}.field:")[1]: v for k, v in doc.items()
                      if k.startswith(f"method:{method}.field:")}
        for name in sorted(live - set(documented)):
            problems.append(f"serve {method}: the process sends {name!r}, PROTOCOL.md does not document it")
        for name, value in sorted(documented.items()):
            conditional = "only" in value["sig"] or value.get("optional")
            if name not in live and not conditional:
                problems.append(f"serve {method}: PROTOCOL.md documents {name!r}, the process does not send it")
    manifest = by_method["prepare"].get("module", {}).get("manifest", {})
    in_doc = {k.split("section:The manifest.field:")[1] for k in doc if k.startswith("section:The manifest.field:")}
    for name in sorted(set(manifest) ^ in_doc):
        state = "sent but not documented" if name in manifest else "documented but not sent"
        problems.append(f"serve manifest: {name!r} is {state}")
    return problems


def adapter_hello_problems(root: Path, doc: dict[str, dict[str, Any]]) -> list[str]:
    """The fields run_tck.py sends in hello and case equal those ADAPTER.md lists for the messages."""
    problems = []
    text = _read(root / "vdbc-tck/run_tck.py")
    for message in ("hello", "case"):
        match = re.search(r'send\(\{"type": "' + message + r'",(.*?)\}\)', text, re.S)
        if not match:
            problems.append(f"run_tck.py: the {message} message was not found")
            continue
        sent = {"type"} | set(re.findall(r'"(\w+)":', match.group(1)))
        documented = {k.rsplit(".", 1)[1] for k in doc if k.startswith(f"message:{message}(to adapter).")}
        for name in sorted(sent - documented):
            problems.append(f"adapter {message}: run_tck.py sends {name!r}, ADAPTER.md does not list it")
        for name in sorted(documented - sent):
            problems.append(f"adapter {message}: ADAPTER.md lists {name!r}, run_tck.py does not send it")
    return problems


def cmd_live(args: argparse.Namespace) -> int:
    root = Path(args.root)
    problems = adapter_hello_problems(root, dump_adapter(root))
    print(f"adapter: {'ok' if not problems else len(problems)} (run_tck.py against ADAPTER.md)")
    jar = cli_jar(root, args.jar)
    if jar is None:
        print("skipped serve: no vecdsl-cli jar (--jar or VECDSL_CLI_JAR)")
        if args.strict:
            problems.append("serve: no jar")
    else:
        try:
            answers = serve_exchange(jar, [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
                {"jsonrpc": "2.0", "id": 2, "method": "prepare", "params": {
                    "text": LIVE_PROGRAM, "uri": "file:///work/tiny.vecDSL", "target": "lancedb", "host": "python",
                    "generate": True}},
                {"jsonrpc": "2.0", "id": 3, "method": "shutdown"}])
            serve = live_serve_problems(dump_serve(root), answers)
            # the IR hash of PROTOCOL.md's example program pins canonical JSON and the IR (section 5): a toolchain
            # that hashes the same program differently invalidates every module cache key and every manifest
            golden = re.findall(r'"irHash":"([0-9a-f]{64})"', _read(root / "vecdsl-cli/PROTOCOL.md"))
            live_hash = answers[1].get("result", {}).get("irHash")
            if not golden:
                serve.append("serve: PROTOCOL.md has no full irHash in its prepare example")
            elif live_hash != golden[0]:
                serve.append(f"serve: the IR hash of the example program is {live_hash}, PROTOCOL.md gives {golden[0]}"
                             " (canonical JSON or the IR changed: a breaking change of the protocol and the IR)")
            print(f"serve: {'ok' if not serve else len(serve)} ({jar.name} against PROTOCOL.md; protocol "
                  f"{answers[0]['result'].get('protocol')}, toolchain {answers[0]['result'].get('toolchain')})")
            problems += serve
        except Skip as skip:
            problems.append(f"serve: {skip}")
    for line in problems:
        print("FAIL " + line)
    print(f"live: {'FAIL' if problems else 'ok'} ({len(problems)} failure(s))")
    return 1 if problems else 0


# ------------------------------------------------------------------------------------------------ main

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", default=str(DEFAULT_ROOT))
    parser.add_argument("--jar", help="vecdsl-cli jar for the cli contract (default VECDSL_CLI_JAR)")
    parser.add_argument("--base-jar", help="vecdsl-cli jar of the base revision")
    parser.add_argument("--strict", action="store_true", help="a skipped contract is a failure")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("dump")
    p.add_argument("--contract", action="append")
    p.add_argument("--out")
    p = sub.add_parser("update")
    p.add_argument("--contract", action="append")
    p = sub.add_parser("check")
    p.add_argument("--contract", action="append")
    p.add_argument("--base-rev")
    p.add_argument("--base-root")
    p.add_argument("--no-baseline-required", action="store_true")
    p.add_argument("--skip-freshness", action="store_true", help="compare with the base only")
    p = sub.add_parser("diff")
    p.add_argument("--contract", action="append")
    p.add_argument("--base-root", required=True)
    p = sub.add_parser("matrix")
    p.add_argument("--write", action="store_true", help="rewrite the generated matrix of vdbc/COMPATIBILITY.md")
    sub.add_parser("live")
    p = sub.add_parser("announce")
    p.add_argument("--contract", action="append")
    p.add_argument("--rev", help="the revision that made the changes (default: the working tree)")
    p.add_argument("--base-rev", help="default: REV^")
    p.add_argument("--ref", required=True, help="the decision, RFC or SPEC Changes row that explains the changes")
    p.add_argument("--note")
    p = sub.add_parser("audit")
    p.add_argument("--revs", nargs="+", required=True)
    p.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    handlers = {"dump": cmd_dump, "update": cmd_update, "check": cmd_check, "diff": cmd_diff, "matrix": cmd_matrix,
                "live": cmd_live, "announce": cmd_announce,
                "audit": cmd_audit}
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
