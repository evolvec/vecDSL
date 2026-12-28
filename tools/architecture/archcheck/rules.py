"""The rules of SPEC 3 and SPEC 9.4 that can be checked statically, as decided in D38.

| id | SPEC | what is checked |
|---|---|---|
| ARCH-IMPORT | 3, 9.4 rule 5 | a driver imports no toolchain, parser, validator or core-internal module (deny lists per host) |
| ARCH-PROCESS | 9.4 rule 5 | a driver starts no process (the toolchain is a process in Python and TypeScript) |
| ARCH-MANIFEST | 9.4 rule 5 | the build file declares no dependency on the toolchain |
| ARCH-PLAN | 3 | a driver reads only the fields of the SPI's StatementPlan (no program text, no core internals) |
| ARCH-COMPILED | 3.1 item 5, D1 | `execute` calls the plan's generated method (`plan.compiled`) |
| ARCH-RUNTIME-SYNC | 3.1 item 5, 9.1, D1 | every shipped runtime file is covered by the host's runtime identity check |
| ARCH-RETRY | 9.4 rule 3 | no retry construct (retry or backoff names, a loop that catches and continues) |
| ARCH-CACHE | 9.4 rule 3 | no memoization library or decorator, and no module-level or static mutable state without a register entry |
| ARCH-POOL | 9.4 rule 3 | no pool or executor the driver creates itself |
| ARCH-LOG | 9.4 rule 4 | no logging or printing call at all (instrumentation is the core's, SPEC 13) |
| ARCH-SECRET | 9.4 rule 4, 10 | no connection option that holds a secret (an option names an environment variable instead) |
| ARCH-SLEEP | 9.4 rule 6 | no sleep, timer or wait primitive without a register entry |
| ARCH-VISIBILITY | 9.4 rule 6 | no refresh, flush or wait-for call of the driver's own |
| ARCH-SPI | 9.1 | the driver's public surface is the SPI: the driver object or class, literal constants, nothing else |

A finding is matched against the register (`exceptions.json`) by rule, driver and symbol; a matched finding is reported
as allowed with the register's reason, an unmatched one fails the check.
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from . import functions, lex
from .model import Driver, read

RULES = ("ARCH-IMPORT", "ARCH-PROCESS", "ARCH-MANIFEST", "ARCH-PLAN", "ARCH-COMPILED", "ARCH-RUNTIME-SYNC",
         "ARCH-RETRY", "ARCH-CACHE", "ARCH-POOL", "ARCH-LOG", "ARCH-SECRET", "ARCH-SLEEP", "ARCH-VISIBILITY",
         "ARCH-SPI")

SECRET = re.compile(r"(?i)(api[_-]?key|password|passwd|passphrase|secret|token|credential|private[_-]?key)")
SECRET_OK = re.compile(r"(?i)(env|_env|Env|Variable|Var|Header|HeaderName)$")
RETRY_NAME = re.compile(r"(?i)^(?!.*no_?backoff).*(retry|retries|backoff|attempts?)(?![a-z])")
VISIBILITY_CALL = re.compile(r"^(refresh|flush|wait_?for\w*|wait_?until\w*|await_?index|forcemerge)$", re.I)

# the SPI as the API sketches define it; read from vdbc/api when present (spi_sets), these are the fallbacks
SPI_METHODS = {
    "python": {"descriptor", "features", "accepts", "open", "wrap", "execute", "translate", "is_valid",
               "server_version", "close"},
    "typescript": {"descriptor", "features", "accepts", "open", "wrap", "execute", "translate", "isValid",
                   "serverVersion", "close", "runtime"},
    "java": {"descriptor", "features", "accepts", "open", "wrap", "execute", "translate", "isValid", "serverVersion",
             "close"},
}
PLAN_FIELDS = {"index", "label", "construct", "kind", "ir", "collections", "parameters", "provenance", "compiled"}


@dataclass
class Finding:
    rule: str
    driver: str
    file: str
    line: int
    symbol: str
    message: str
    allowed: str | None = None
    """The register's reason when the finding is an allowed exception, else None."""

    def as_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- the SPI as the API sketches define it

def spi_sets(repo: Path) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """(methods per host, plan fields per host), read from vdbc/api; the fallbacks above when a file is missing."""
    methods = {host: set(names) for host, names in SPI_METHODS.items()}
    plan = {host: set(PLAN_FIELDS) for host in SPI_METHODS}
    pyi = repo / "vdbc" / "api" / "python" / "vecdsl" / "spi.pyi"
    if pyi.is_file():
        tree = ast.parse(read(pyi))
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == "VendorDriver":
                methods["python"] = {n.name for n in node.body if isinstance(n, ast.FunctionDef)}
            if isinstance(node, ast.ClassDef) and node.name == "StatementPlan":
                plan["python"] = {n.target.id for n in node.body
                                  if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)}
    dts = repo / "vdbc" / "api" / "typescript" / "vdbc.d.ts"
    if dts.is_file():
        text = lex.scan(read(dts), "ts").code
        for name, target in (("VendorDriver", "methods"), ("StatementPlan", "plan")):
            m = re.search(r"interface\s+" + name + r"\b[^{]*\{", text)
            if m:
                body = text[m.end():lex.matching_brace(text, m.end() - 1)]
                members = set(re.findall(r"^\s*(?:readonly\s+)?(\w+)\??\s*[(:]", body, re.M))
                if target == "methods":
                    methods["typescript"] = members
                else:
                    plan["typescript"] = members
    api = repo / "vdbc" / "api" / "java" / "org" / "ftn" / "vecdsl" / "vdbc" / "spi"
    for name, target in (("VendorDriver", "methods"), ("StatementPlan", "plan")):
        source = api / f"{name}.java"
        if source.is_file():
            text = lex.scan(read(source), "java").code
            names = set(re.findall(r"^\s*(?:default\s+|static\s+)?[\w<>\[\]?,.\s]+?\s(\w+)\s*\([^;{]*\)\s*[;{]",
                                   text, re.M)) - {"if", "for", "while", "switch", "return", "new"}
            if target == "methods":
                methods["java"] = names
            else:
                plan["java"] = names
    return methods, plan


# ---------------------------------------------------------------- Python

PY_DENY = (re.compile(r"^vecdsl\._(?!driver$)\w+"), re.compile(r"^vecdsl_toolchain"), re.compile(r"^vecdsl\.toolchain"))
"""`vecdsl._driver` is the driver toolkit (D38: SPI until spi.pyi absorbs it); every other private core module is a core
internal (`_ir`, `_toolchain`, `_load`, `_cache`, `_coverage`)."""
PY_PROCESS = {"subprocess", "multiprocessing", "os.system", "os.popen", "os.execv", "os.execvp", "os.spawnv",
              "os.startfile", "pty"}
PY_LOG = {"logging", "print", "warnings.warn", "sys.stdout.write", "sys.stderr.write", "traceback.print_exc",
          "traceback.print_exception", "pprint.pprint", "pprint"}
PY_SLEEP = {"time.sleep", "asyncio.sleep", "sleep", "trio.sleep", "anyio.sleep"}
PY_CACHE_DECOR = {"lru_cache", "cache", "cached_property", "functools.lru_cache", "functools.cache",
                  "functools.cached_property", "cached", "memoize"}
PY_CACHE_MODULES = ("cachetools", "diskcache", "joblib", "functools.lru_cache")
PY_POOL = re.compile(r"(Pool|PoolExecutor|ThreadPool|Executor)$")
PY_MUTATORS = {"append", "add", "update", "setdefault", "extend", "insert", "__setitem__", "pop", "popitem", "clear",
               "remove", "discard"}


def _dotted(node: ast.AST) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    if isinstance(node, ast.Call):
        return _dotted(node.func) + "()"
    return ""


def _literal(node: ast.AST | None) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, (ast.Tuple, ast.List, ast.Set, ast.FrozenSet if hasattr(ast, "FrozenSet") else ast.Set)):
        return all(_literal(e) for e in node.elts)  # type: ignore[attr-defined]
    if isinstance(node, ast.Call) and _dotted(node.func) == "frozenset" and len(node.args) <= 1:
        return not node.args or _literal(node.args[0])
    return False


def check_python(driver: Driver, methods: set[str], plan_fields: set[str]) -> list[Finding]:
    found: list[Finding] = []
    for path in driver.hand:
        rel = driver.rel(path)
        text = read(path)
        tree = ast.parse(text, filename=rel)
        add = lambda rule, node, symbol, message: found.append(  # noqa: E731
            Finding(rule, driver.key, rel, getattr(node, "lineno", 0), symbol, message))
        aliases: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    aliases[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
                    _py_import(add, node, a.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                for a in node.names:
                    aliases[a.asname or a.name] = f"{node.module}.{a.name}"
                    _py_import(add, node, f"{node.module}.{a.name}" if node.module == "vecdsl" else node.module)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = _dotted(node.func)
                head, _, rest = name.partition(".")
                full = (aliases.get(head, head) + ("." + rest if rest else "")) if head else name
                if full in PY_PROCESS or full.split(".")[0] in PY_PROCESS:
                    add("ARCH-PROCESS", node, f"call {full}", f"{full}(): a driver starts no process")
                if full in PY_LOG or full.split(".")[0] == "logging" or name == "print":
                    add("ARCH-LOG", node, f"call {full}", f"{full}(): a driver does not log (SPEC 9.4 rule 4)")
                if full in PY_SLEEP:
                    add("ARCH-SLEEP", node, f"call {full}", f"{full}(): a driver waits by no code of its own")
                last = name.rsplit(".", 1)[-1]
                if PY_POOL.search(last):
                    add("ARCH-POOL", node, f"call {last}", f"{last}(): a driver creates no pool or executor")
                if VISIBILITY_CALL.match(last) and "." in name:
                    add("ARCH-VISIBILITY", node, f"call {last}", f".{last}(): visibility is the runtime's (rule 6)")
                for kw in node.keywords:
                    if kw.arg == "refresh":
                        add("ARCH-VISIBILITY", node, "argument refresh", "refresh=: visibility is the runtime's")
                _py_secret_access(add, node)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for d in node.decorator_list:
                    dn = _dotted(d.func if isinstance(d, ast.Call) else d)
                    if dn in PY_CACHE_DECOR or dn.rsplit(".", 1)[-1] in {"lru_cache", "cache", "cached_property"}:
                        add("ARCH-CACHE", d, f"decorator {dn} on {node.name}", f"@{dn}: a driver memoizes nothing")
                if RETRY_NAME.search(node.name):
                    add("ARCH-RETRY", node, f"name {node.name}", f"function {node.name}: a retry construct")
            elif isinstance(node, (ast.For, ast.While, ast.AsyncFor)):
                if _py_catch_continue(node):
                    add("ARCH-RETRY", node, f"loop in {_enclosing(tree, node)}",
                        "a loop that catches an exception and continues: a retry construct")
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and RETRY_NAME.search(node.id):
                add("ARCH-RETRY", node, f"name {node.id}", f"variable {node.id}: a retry construct")
            elif isinstance(node, ast.Global):
                for name in node.names:
                    add("ARCH-CACHE", node, f"global {name}", f"global {name}: module state written by a function")
        for name in ("time", "asyncio"):
            if aliases.get("sleep") == f"{name}.sleep":
                pass
        _py_module_state(add, tree)
        _py_options(add, tree)
        _py_plan(add, tree, plan_fields)
        if path.name == "__init__.py":
            _py_surface(add, tree, methods, rel)
            _py_compiled(add, tree, driver)
        elif not path.name.startswith("_"):
            add("ARCH-SPI", tree, f"module {path.stem}", f"public submodule {path.stem}: API beyond the SPI")
    return found


def _py_import(add, node, module: str) -> None:
    for deny in PY_DENY:
        if deny.match(module):
            add("ARCH-IMPORT", node, f"import {module}", f"import of {module}: a core internal or the toolchain")
    if module.split(".")[0] in {"subprocess", "multiprocessing", "pty"}:
        add("ARCH-PROCESS", node, f"import {module}", f"import of {module}: a driver starts no process")
    if module.split(".")[0] in {"logging", "loguru", "structlog"}:
        add("ARCH-LOG", node, f"import {module}", f"import of {module}: a driver does not log")
    if module.split(".")[0] in {m.split(".")[0] for m in PY_CACHE_MODULES} and module != "functools":
        add("ARCH-CACHE", node, f"import {module}", f"import of {module}: a driver memoizes nothing")
    if module in {"functools.lru_cache", "functools.cache"}:
        add("ARCH-CACHE", node, f"import {module}", f"import of {module}: a driver memoizes nothing")
    if module.split(".")[0] in {"concurrent", "psycopg_pool"} or module in {"multiprocessing.pool"}:
        add("ARCH-POOL", node, f"import {module}", f"import of {module}: a driver creates no pool or executor")


def _py_catch_continue(loop: ast.AST) -> bool:
    """A loop with a try whose handler continues, or whose body leaves the loop on success (return or break) while a
    handler falls through to the next iteration: the two shapes of a retry."""
    if isinstance(loop, (ast.For, ast.AsyncFor)) and not (
            isinstance(loop.iter, ast.Call) and _dotted(loop.iter.func) in ("range", "itertools.count", "count")):
        return False  # a for over distinct elements: alternatives, not a retry
    for node in ast.walk(loop):
        if isinstance(node, ast.Try):
            leaves = any(isinstance(n, (ast.Return, ast.Break)) for b in node.body for n in ast.walk(b))
            for handler in node.handlers:
                if any(isinstance(n, ast.Continue) for n in ast.walk(handler)):
                    return True
                last = handler.body[-1] if handler.body else None
                if leaves and not isinstance(last, (ast.Raise, ast.Return, ast.Break)):
                    return True
    return False


def _enclosing(tree: ast.AST, target: ast.AST) -> str:
    best = "<module>"
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if any(n is target for n in ast.walk(node)):
                best = node.name
    return best


def _py_secret_access(add, call: ast.Call) -> None:
    """options.get("password"), options["apiKey"] through a call, "token" in options."""
    name = _dotted(call.func)
    if re.search(r"(?i)options?\.(get|pop|setdefault|__getitem__)$", name) and call.args:
        key = call.args[0]
        if isinstance(key, ast.Constant) and isinstance(key.value, str) and SECRET.search(key.value) \
                and not SECRET_OK.search(key.value):
            add("ARCH-SECRET", call, f"option {key.value}", f"option {key.value!r} holds a secret (SPEC 10)")


def _py_options(add, tree: ast.AST) -> None:
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) and re.search(r"(?i)options?$", _dotted(node.value)):
            key = node.slice
            if isinstance(key, ast.Constant) and isinstance(key.value, str) and SECRET.search(key.value) \
                    and not SECRET_OK.search(key.value):
                add("ARCH-SECRET", node, f"option {key.value}", f"option {key.value!r} holds a secret (SPEC 10)")
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and re.fullmatch(r"_?OPTIONS", t.id)
                                                 for t in node.targets):
            for element in ast.walk(node.value):
                if isinstance(element, ast.Constant) and isinstance(element.value, str) \
                        and SECRET.search(element.value) and not SECRET_OK.search(element.value):
                    add("ARCH-SECRET", element, f"option {element.value}",
                        f"declared option {element.value!r} holds a secret (SPEC 10)")


def _py_module_state(add, tree: ast.Module) -> None:
    """A module-level mutable container (dict, list, set, WeakKeyDictionary, ...) that some function mutates."""
    containers: dict[str, ast.AST] = {}
    for node in tree.body:
        targets, value = [], None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        for target in targets:
            if isinstance(target, ast.Name) and value is not None and (
                    isinstance(value, (ast.Dict, ast.List, ast.Set, ast.DictComp, ast.ListComp, ast.SetComp))
                    or (isinstance(value, ast.Call) and _dotted(value.func).rsplit(".", 1)[-1] in {
                        "dict", "list", "set", "defaultdict", "OrderedDict", "WeakKeyDictionary",
                        "WeakValueDictionary", "WeakSet", "deque", "Counter"})):
                containers[target.id] = node
    if not containers:
        return
    for func in ast.walk(tree):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in ast.walk(func):
            name = None
            if isinstance(node, ast.Subscript) and isinstance(node.ctx, (ast.Store, ast.Del)) \
                    and isinstance(node.value, ast.Name):
                name = node.value.id
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and isinstance(node.func.value, ast.Name) and node.func.attr in PY_MUTATORS:
                name = node.func.value.id
            if name in containers:
                add("ARCH-CACHE", node, f"module state {name}",
                    f"module-level {name} is mutated in {func.name}: state that outlives a statement")
                containers.pop(name)


def _py_plan(add, tree: ast.AST, plan_fields: set[str]) -> None:
    for func in ast.walk(tree):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if "plan" not in {a.arg for a in func.args.args + func.args.kwonlyargs}:
            continue
        for node in ast.walk(func):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "plan" \
                    and node.attr not in plan_fields:
                add("ARCH-PLAN", node, f"plan.{node.attr}", f"plan.{node.attr}: not a field of the SPI's StatementPlan")


def _py_surface(add, tree: ast.Module, methods: set[str], rel: str) -> None:
    exported = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
            exported = {e.value for e in getattr(node.value, "elts", []) if isinstance(e, ast.Constant)}
    driver_classes: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "driver" for t in node.targets) \
                and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name):
            driver_classes.add(node.value.func.id)
    for node in tree.body:
        names: list[tuple[str, ast.AST, bool]] = []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.append((node.name, node, False))
        elif isinstance(node, ast.ClassDef):
            if node.name in driver_classes:
                for member in node.body:
                    if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                            and not member.name.startswith("_") and member.name not in methods:
                        add("ARCH-SPI", member, f"method {node.name}.{member.name}",
                            f"public method {member.name} of the driver class: not an SPI method")
                continue
            names.append((node.name, node, False))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name) and t.id not in ("driver", "__all__"):
                    names.append((t.id, node, _literal(node.value)))
        for name, where, literal in names:
            if name.startswith("_") and not (exported and name in exported):
                continue
            if exported is not None and name not in exported:
                continue
            if literal:
                continue
            add("ARCH-SPI", where, f"public {name}", f"public name {name}: API beyond the SPI (driver, class, literal "
                                                      "constants)")


def _py_compiled(add, tree: ast.Module, driver: Driver) -> None:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "execute":
            if any(isinstance(n, ast.Attribute) and n.attr == "compiled" for n in ast.walk(node)):
                return
            add("ARCH-COMPILED", node, "execute", "execute does not call plan.compiled (D1)")
            return
    add("ARCH-COMPILED", tree, "execute", "no execute method found")


# ---------------------------------------------------------------- TypeScript and Java on masked code

TS_DENY = (re.compile(r"^@vecdsl/driver/internal"), re.compile(r"^@vecdsl/toolchain"), re.compile(r"^@vecdsl/cli"),
           re.compile(r"(^|/)core/(src|dist)/"), re.compile(r"^\.\./\.\./"))
TS_PROCESS = re.compile(r"^(node:)?(child_process|worker_threads|cluster)$")
JAVA_DENY = (re.compile(r"^org\.ftn\.vecdsl\.vdbc\.core(\.|$)"), re.compile(r"^org\.ftn\.vecDSL(\.|$)"),
             re.compile(r"^org\.eclipse\.(xtext|emf)(\.|$)"), re.compile(r"^org\.ftn\.vecdsl\.(cli|embedded|lsp)(\.|$)"))
LOOP = re.compile(r"\b(for|while|do)\b")


def _line(masked: lex.Masked, offset: int) -> int:
    return masked.line_of(offset)


def _depth_map(code: str) -> list[int]:
    depths = [0] * (len(code) + 1)
    d = 0
    for k, ch in enumerate(code):
        if ch == "{":
            d += 1
        depths[k] = d
        if ch == "}":
            d -= 1
    return depths


def _function_bodies(code: str, lang: str, name: str) -> list[tuple[int, int]]:
    """(open, close) of each body of a method or function called name."""
    spans = []
    for m in re.finditer(r"\b" + name + r"\s*(?:<[^>]*>)?\s*\(", code):
        start = m.end() - 1
        close = lex.matching_brace(code, start)
        rest = code[close + 1:close + 400]
        b = re.match(r"\s*(?::\s*[^{;=]*?)?\s*(?:throws\s+[\w.,\s]+)?\{", rest)
        if not b:
            continue
        before = code[max(0, m.start() - 40):m.start()]
        if re.search(r"\.\s*$", before) or re.search(r"\bnew\s+$", before):
            continue
        open_at = close + 1 + b.end() - 1
        spans.append((open_at, lex.matching_brace(code, open_at)))
    return spans


def _catch_continue(code: str) -> list[int]:
    """Loops with a try whose catch continues, or whose try block leaves the loop on success (return or break) while a
    catch falls through to the next iteration: the two shapes of a retry."""
    hits = []
    for m in LOOP.finditer(code):
        rest = code[m.end():]
        if m.group(1) == "do":
            open_at = m.end() + rest.find("{")
        else:
            if rest.find("(") < 0 or rest[:rest.find("(")].strip():
                continue
            p = m.end() + rest.find("(")
            after = lex.matching_brace(code, p)
            nxt = re.match(r"\s*\{", code[after + 1:])
            if not nxt:
                continue
            open_at = after + nxt.end()
        if open_at < 0 or code[open_at] != "{":
            continue
        body = code[open_at:lex.matching_brace(code, open_at) + 1]
        header = code[m.end():open_at]
        if m.group(1) == "for" and ";" not in header:
            continue  # a for-each visits distinct elements: alternatives, not a retry
        if m.group(1) == "for":
            parts = header.strip()[1:].split(";")
            update = parts[2] if len(parts) > 2 else ""
            if update.strip() and not re.search(r"(\+\+|--|\+=|-=)", update):
                continue  # a walk (c = c.getSuperclass()): distinct elements, not a retry
        if _retry_body(body):
            hits.append(m.start())
    return hits


def _retry_body(body: str) -> bool:
    for t in re.finditer(r"\btry\b\s*", body):
        k = t.end()
        if k < len(body) and body[k] == "(":
            k = lex.matching_brace(body, k) + 1
            while k < len(body) and body[k].isspace():
                k += 1
        if k >= len(body) or body[k] != "{":
            continue
        close = lex.matching_brace(body, k)
        leaves = re.search(r"\b(return|break)\b", body[t.end():close]) is not None
        while True:
            c = re.match(r"\s*catch\b\s*\([^{]*?\)\s*\{|\s*catch\s*\{", body[close + 1:])
            if not c:
                break
            copen = close + c.end()
            cclose = lex.matching_brace(body, copen)
            block = body[copen + 1:cclose]
            text = block.strip()
            cut = max(text.rfind(";", 0, len(text) - 1), text.rfind("{"), text.rfind("}")) + 1
            ends = re.match(r"(throw|return|break)\b", text[cut:].strip()) is not None
            if re.search(r"\bcontinue\b", block) or (leaves and not ends):
                return True
            close = cclose
    return False


def check_clike(driver: Driver, lang: str, methods: set[str], plan_fields: set[str]) -> list[Finding]:
    found: list[Finding] = []
    for path in driver.hand:
        rel = driver.rel(path)
        text = read(path)
        masked = lex.scan(text, lang)
        code = masked.code

        seen: set[tuple[str, int, str]] = set()

        def add(rule: str, offset: int, symbol: str, message: str) -> None:
            key = (rule, _line(masked, offset), symbol)
            if key not in seen:
                seen.add(key)
                found.append(Finding(rule, driver.key, rel, key[1], symbol, message))

        # imports and references
        if lang == "ts":
            for m in re.finditer(r"\b(?:import|export)\b[^;]*?\bfrom\s*(?=['\"])|\bimport\s*(?=['\"])|"
                                 r"\b(?:import|require)\s*\(\s*(?=['\"`])", code):
                spec = masked.string_at(m.end())
                if spec is None:
                    continue
                for deny in TS_DENY:
                    if deny.search(spec):
                        add("ARCH-IMPORT", m.start(), f"import {spec}", f"import of {spec}: a core internal or the "
                                                                          "toolchain")
                if TS_PROCESS.match(spec):
                    add("ARCH-PROCESS", m.start(), f"import {spec}", f"import of {spec}: a driver starts no process")
                if spec in {"debug", "winston", "pino", "loglevel"}:
                    add("ARCH-LOG", m.start(), f"import {spec}", f"import of {spec}: a driver does not log")
                if spec in {"lru-cache", "node-cache", "memoizee", "quick-lru"}:
                    add("ARCH-CACHE", m.start(), f"import {spec}", f"import of {spec}: a driver memoizes nothing")
                if spec in {"node:timers/promises", "timers/promises"}:
                    add("ARCH-SLEEP", m.start(), f"import {spec}", f"import of {spec}: a timer of the driver's own")
        else:
            for m in re.finditer(r"\bimport\s+(?:static\s+)?([\w.]+)(\.\*)?\s*;", code):
                for deny in JAVA_DENY:
                    if deny.match(m.group(1)):
                        add("ARCH-IMPORT", m.start(), f"import {m.group(1)}",
                            f"import of {m.group(1)}: a core internal or the toolchain")
            body_start = code.find("{")
            for m in re.finditer(r"\b((?:org|com|io)\.[\w.]+)", code[max(body_start, 0):]):
                offset = max(body_start, 0) + m.start()
                for deny in JAVA_DENY:
                    if deny.match(m.group(1)):
                        add("ARCH-IMPORT", offset, f"reference {m.group(1)}",
                            f"reference to {m.group(1)}: a core internal or the toolchain")
            for m in re.finditer(r"\b(?:forName|loadClass)\s*\(\s*(?=\")", code):
                spec = masked.string_at(m.end()) or ""
                for deny in JAVA_DENY:
                    if deny.match(spec):
                        add("ARCH-IMPORT", m.start(), f"reflection {spec}", f"reflective load of {spec}")
            for m in re.finditer(r"\bimport\s+(java\.util\.logging|org\.slf4j|org\.apache\.logging|org\.apache\.commons"
                                 r"\.logging|ch\.qos\.logback)[\w.]*", code):
                add("ARCH-LOG", m.start(), f"import {m.group(1)}", f"import of {m.group(1)}: a driver does not log")
            for m in re.finditer(r"\bimport\s+(com\.github\.benmanes\.caffeine|com\.google\.common\.cache|javax\.cache)"
                                 r"[\w.]*", code):
                add("ARCH-CACHE", m.start(), f"import {m.group(1)}", f"import of {m.group(1)}: a driver memoizes "
                                                                       "nothing")

        # processes, logging, sleeps, pools, visibility
        patterns = {
            "ts": [
                ("ARCH-LOG", r"\bconsole\s*\.\s*(\w+)", "console.{0}"),
                ("ARCH-LOG", r"\bprocess\s*\.\s*(stdout|stderr)\s*\.\s*write\b", "process.{0}.write"),
                ("ARCH-SLEEP", r"\b(setTimeout|setInterval|setImmediate)\s*\(", "{0}"),
                ("ARCH-SLEEP", r"\bAtomics\s*\.\s*(wait|waitAsync)\b", "Atomics.{0}"),
                ("ARCH-SLEEP", r"(?<![.\w])(sleep|delay)\s*\(", "{0}"),
                ("ARCH-POOL", r"\bnew\s+(?:[\w$]+\s*\.\s*)*([\w$]*(?:Pool|Agent|Worker))\s*[(<]", "new {0}"),
                ("ARCH-PROCESS", r"\b(spawn|execFile|execSync|fork)\s*\(", "{0}"),
                ("ARCH-VISIBILITY", r"\.\s*(refresh|flush|waitFor\w*|waitUntil\w*|awaitIndex|forcemerge)\s*\(",
                 "call {0}"),
                ("ARCH-VISIBILITY", r"[{,]\s*(refresh)\s*:", "property {0}"),
            ],
            "java": [
                ("ARCH-LOG", r"\bSystem\s*\.\s*(out|err)\b", "System.{0}"),
                ("ARCH-LOG", r"\.\s*(printStackTrace)\s*\(", "{0}"),
                ("ARCH-LOG", r"\bSystem\s*\.\s*(getLogger)\s*\(", "System.{0}"),
                ("ARCH-SLEEP", r"\b(Thread\s*\.\s*sleep|Thread\s*\.\s*onSpinWait|LockSupport\s*\.\s*park\w*)\s*\(",
                 "{0}"),
                ("ARCH-SLEEP", r"\bTimeUnit\s*\.\s*\w+\s*\.\s*(sleep)\s*\(", "TimeUnit.{0}"),
                ("ARCH-SLEEP", r"(?<![\w.])(wait)\s*\(\s*\d", "Object.{0}"),
                ("ARCH-POOL", r"\b(Executors\s*\.\s*new\w+|ForkJoinPool|ThreadPoolExecutor|"
                              r"PoolingHttpClientConnectionManager\w*|PoolingAsyncClientConnectionManager\w*)\b", "{0}"),
                ("ARCH-POOL", r"\bnew\s+([\w.]*Pool\w*)\s*[(<]", "new {0}"),
                ("ARCH-PROCESS", r"\b(ProcessBuilder|Runtime\s*\.\s*getRuntime\s*\(\s*\)\s*\.\s*exec)\b", "{0}"),
                ("ARCH-VISIBILITY", r"\.\s*(refresh|flush|waitFor\w*|waitUntil\w*|awaitIndex|forcemerge)\s*\(",
                 "call {0}"),
                ("ARCH-CACHE", r"\.\s*(computeIfAbsent)\s*\(", "{0}"),
            ],
        }
        for rule, pattern, symbol in patterns[lang]:
            for m in re.finditer(pattern, code):
                sym = symbol.format(re.sub(r"\s+", "", m.group(1)))
                add(rule, m.start(), sym, f"{sym}: forbidden by {rule} (D38)")
        for m in re.finditer(r"\b([A-Za-z_$][\w$]*)\b", code):
            word = m.group(1)
            if RETRY_NAME.search(word) and not re.match(r"(?i)^(maxRetries|max_retries|retryOnTimeout|retry_on_"
                                                        r"timeout|NoBackoff)$", word):
                add("ARCH-RETRY", m.start(), f"name {word}", f"{word}: a retry construct")
        names: dict = {}
        for offset in _catch_continue(code):
            add("ARCH-RETRY", offset, f"loop in {functions.enclosing(code, lang, offset, names)}",
                "a loop that catches an exception and continues: a retry construct")

        # module-level or static mutable state
        depths = _depth_map(code)
        if lang == "ts":
            for m in re.finditer(r"(?m)^(?:export\s+)?let\s+([\w$]+)", code):
                if depths[m.start()] == 0:
                    add("ARCH-CACHE", m.start(), f"module let {m.group(1)}",
                        f"module-level let {m.group(1)}: state that outlives a statement")
            for m in re.finditer(r"(?m)^(?:export\s+)?const\s+([\w$]+)\s*(?::[^=]+)?=\s*new\s+(Map|WeakMap|Set|WeakSet)"
                                 r"\b", code):
                mutated = re.search(r"\b" + re.escape(m.group(1)) + r"\s*\.\s*(set|add|delete|clear)\s*\(", code)
                if depths[m.start()] == 0 and mutated:
                    add("ARCH-CACHE", m.start(), f"module {m.group(2)} {m.group(1)}",
                        f"module-level {m.group(2)} {m.group(1)}: state that outlives a statement")
        else:
            for m in re.finditer(r"\bstatic\s+(?!final\b)(?:volatile\s+|transient\s+)*[\w<>\[\],.?\s]+?\s(\w+)\s*[=;]",
                                 code):
                if "(" in m.group(0):
                    continue
                add("ARCH-CACHE", m.start(), f"static field {m.group(1)}",
                    f"static non-final field {m.group(1)}: state that outlives a statement")
            for m in re.finditer(r"\bstatic\s+final\s+[^;=(){}]+?\s(\w+)\s*=\s*(?:[\w.]+\s*\(\s*)?new\s+(?:[\w]+\.)*(HashMap|"
                                 r"ConcurrentHashMap|WeakHashMap|LinkedHashMap|IdentityHashMap|ArrayList|LinkedList|"
                                 r"HashSet|LinkedHashSet|CopyOnWriteArrayList|ConcurrentLinkedQueue|ArrayDeque|"
                                 r"AtomicReference|AtomicInteger|AtomicLong|AtomicBoolean)\b", code):
                add("ARCH-CACHE", m.start(), f"static {m.group(2)} {m.group(1)}",
                    f"static mutable {m.group(2)} {m.group(1)}: state that outlives a statement")

        # secrets in options
        if lang == "ts":
            option_reads = r"\boptions\s*(?:\?\.|\.)\s*([\w$]+)|\boptions\s*\[\s*(?=['\"])"
        else:
            option_reads = r"\boptions\s*\.\s*(?:get|getOrDefault|containsKey|remove)\s*\(\s*(?=\")"
        for m in re.finditer(option_reads, code):
            key = m.group(1) if (m.lastindex and m.group(1)) else masked.string_at(m.end())
            if key and SECRET.search(key) and not SECRET_OK.search(key) and key not in {"keys", "entries"}:
                add("ARCH-SECRET", m.start(), f"option {key}", f"option {key!r} holds a secret (SPEC 10)")
        for m in re.finditer(r"\b(?:const|static\s+final\s+[\w<>\[\]]+)\s+_?OPTIONS\b[^;]*;", code):
            for key in masked.strings_between(m.start(), m.end()):
                if SECRET.search(key) and not SECRET_OK.search(key):
                    add("ARCH-SECRET", m.start(), f"option {key}", f"declared option {key!r} holds a secret (SPEC 10)")
        for m in re.finditer(r"\bplan\s*(?:\?\.|\.)\s*([\w$]+)", code):
            if m.group(1) not in plan_fields:
                add("ARCH-PLAN", m.start(), f"plan.{m.group(1)}", f"plan.{m.group(1)}: not a field of the SPI's "
                                                                    "StatementPlan")

        # compiled and surface
        if lang == "ts":
            if path.name == "index.ts":
                _ts_surface(add, masked, methods)
                bodies = _function_bodies(code, lang, "execute")
                if not bodies:
                    add("ARCH-COMPILED", 0, "execute", "no execute method found")
                elif not any(re.search(r"\.\s*compiled\b", code[a:b]) for a, b in bodies):
                    add("ARCH-COMPILED", bodies[0][0], "execute", "execute does not call plan.compiled (D1)")
        else:
            implements = re.search(r"\bclass\s+(\w+)[^{]*\bimplements\b[^{]*\bVendorDriver\b", code)
            _java_surface(add, masked, methods, depths, implements.group(1) if implements else None)
            if implements:
                bodies = _function_bodies(code, lang, "execute")
                if not bodies:
                    add("ARCH-COMPILED", implements.start(), "execute", "no execute method found")
                elif not any(re.search(r"\.\s*compiled\s*\(", code[a:b]) for a, b in bodies):
                    add("ARCH-COMPILED", bodies[0][0], "execute", "execute does not call plan.compiled() (D1)")
    if lang == "java" and not any(re.search(r"\bimplements\b[^{]*\bVendorDriver\b", lex.scan(
            read(p), "java").code) for p in driver.hand):
        found.append(Finding("ARCH-SPI", driver.key, driver.rel(driver.root), 0, "VendorDriver",
                             "no class implements VendorDriver"))
    return found


def _ts_literal(masked: lex.Masked, start: int, end: int) -> bool:
    value = masked.code[start:end].strip().rstrip(";").strip()
    value = re.sub(r"\s+as\s+const$", "", value)
    if re.fullmatch(r"-?\d[\d_.eE]*|true|false|null", value):
        return True
    if value and value[0] in "\"'`" and value[-1] == value[0] and "${" not in masked.text[start:end]:
        return True
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1]
        return all(re.fullmatch(r"\s*([\"'`]_*[\"'`]|-?\d[\d.]*)\s*", part) for part in inner.split(",") if part.strip())
    return False


def _ts_surface(add, masked: lex.Masked, methods: set[str]) -> None:
    code = masked.code
    depths = _depth_map(code)
    for m in re.finditer(r"\bexport\s+(default\s+)?(?:declare\s+)?(async\s+)?(function\*?|class|const|let|var|interface|"
                         r"type|enum|abstract\s+class)\s+([\w$]+)", code):
        if depths[m.start()] != 0:
            continue
        kind, name = m.group(3), m.group(4)
        if kind == "const" and name == "driver":
            eq = code.find("=", m.end())
            brace = code.find("{", eq)
            if eq >= 0 and brace >= 0 and code[eq + 1:brace].strip() == "":
                body = code[brace + 1:lex.matching_brace(code, brace)]
                inner = _depth_map(body)
                for k in re.finditer(r"(?m)^\s*(?:async\s+)?\*?\s*([\w$]+)\s*(?:\(|:)", body):
                    if inner[k.start(1)] == 0 and k.group(1) not in methods:
                        add("ARCH-SPI", brace + 1 + k.start(1), f"method driver.{k.group(1)}",
                            f"driver.{k.group(1)}: not an SPI method")
            continue
        if kind in ("const", "let", "var"):
            eq = code.find("=", m.end())
            first = re.match(r"\s*", code[eq + 1:]).end() + eq + 1 if eq >= 0 else -1
            if first >= 0 and code[first:first + 1] in "[{(":
                end = lex.matching_brace(code, first) + 1
                tail = re.match(r"\s*as\s+const", code[end:])
                end += tail.end() if tail else 0
            else:
                end = code.find(";", eq)
                nl = code.find("\n", eq)
                end = min(e for e in (end, nl, len(code)) if e >= 0)
            if kind == "const" and eq >= 0 and _ts_literal(masked, eq + 1, end):
                continue
        add("ARCH-SPI", m.start(), f"export {name}", f"export {kind.split()[-1]} {name}: API beyond the SPI (driver, "
                                                     "literal constants)")
    for m in re.finditer(r"\bexport\s*(\*|\{)", code):
        if depths[m.start()] == 0:
            add("ARCH-SPI", m.start(), "export list", "re-export: API beyond the SPI")


def _java_surface(add, masked: lex.Masked, methods: set[str], depths: list[int], driver_class: str | None) -> None:
    code = masked.code
    for m in re.finditer(r"\bpublic\s+((?:static|final|abstract|sealed|non-sealed|strictfp|synchronized|default|\s)*)"
                         r"(class|interface|enum|record|@interface)\s+(\w+)", code):
        depth = depths[m.start()]
        if depth == 0 and m.group(3) == driver_class:
            continue
        if depth == 0:
            add("ARCH-SPI", m.start(), f"public type {m.group(3)}", f"public {m.group(2)} {m.group(3)}: API beyond the "
                                                                    "SPI")
        elif depth == 1 and driver_class:
            add("ARCH-SPI", m.start(), f"public nested type {m.group(3)}",
                f"public nested {m.group(2)} {m.group(3)}: API beyond the SPI")
    if not driver_class:
        return
    cls = re.search(r"\bclass\s+" + driver_class + r"\b[^{]*\{", code)
    if not cls:
        return
    for m in re.finditer(r"\bpublic\s+((?:static|final|synchronized|abstract|default|native|\s)*)"
                         r"(?:<[^>]*>\s*)?([\w.<>\[\],?\s]+?)\s+(\w+)\s*(\(|=|;)", code[cls.end():]):
        offset = cls.end() + m.start()
        if depths[offset] != 1:
            continue
        modifiers, name, tail = m.group(1), m.group(3), m.group(4)
        if m.group(2).strip() in ("class", "interface", "enum", "record"):
            continue
        if tail == "(":
            if name in methods:
                continue
            add("ARCH-SPI", offset, f"method {driver_class}.{name}",
                f"public method {name}: not a method of VendorDriver")
        else:
            end = code.find(";", offset)
            init = code[code.find("=", offset) + 1:end] if tail == "=" else ""
            literal = "static" in modifiers and "final" in modifiers and re.fullmatch(
                r"\s*(\"_*\"(\s*\+\s*\"_*\")*|-?\d[\d_.]*[LlFfDd]?|true|false|'_*')\s*", init or "x") is not None
            if not literal:
                add("ARCH-SPI", offset, f"field {driver_class}.{name}", f"public field {name}: not a literal constant")
    for m in re.finditer(r"\bpublic\s+" + driver_class + r"\s*\(([^)]*)\)", code):
        if m.group(1).strip():
            add("ARCH-SPI", m.start(), f"constructor {driver_class}({m.group(1).strip()})",
                "a public constructor with arguments: the ServiceLoader needs only the no-argument one")


# ---------------------------------------------------------------- manifests and runtime identity coverage

def check_manifest(driver: Driver) -> list[Finding]:
    found = []
    if driver.host == "python":
        path = driver.root / "pyproject.toml"
        text = read(path)
        for m in re.finditer(r"[\"'](vecdsl[-_]toolchain|vecdsl[-_]cli)[^\"']*[\"']", text):
            found.append(Finding("ARCH-MANIFEST", driver.key, driver.rel(path), text.count("\n", 0, m.start()) + 1,
                                 f"dependency {m.group(1)}", f"dependency on {m.group(1)}: the toolchain"))
    elif driver.host == "typescript":
        path = driver.root / "package.json"
        data = json.loads(read(path))
        for section in ("dependencies", "peerDependencies", "optionalDependencies"):
            for name in (data.get(section) or {}):
                if re.match(r"^@vecdsl/(toolchain|cli)", name):
                    found.append(Finding("ARCH-MANIFEST", driver.key, driver.rel(path), 0, f"dependency {name}",
                                         f"{section} {name}: the toolchain"))
    else:
        path = driver.root / "pom.xml"
        text = read(path)
        for m in re.finditer(r"<dependency>(.*?)</dependency>", text, re.S):
            block = m.group(1)
            artifact = re.search(r"<artifactId>\s*([^<]+?)\s*</artifactId>", block)
            scope = re.search(r"<scope>\s*([^<]+?)\s*</scope>", block)
            name = artifact.group(1) if artifact else ""
            if re.search(r"(vecdsl-cli|vecdsl-toolchain|org\.ftn\.vecDSL|xtext)", name + block) and not (
                    scope and scope.group(1) == "test"):
                found.append(Finding("ARCH-MANIFEST", driver.key, driver.rel(path),
                                     text.count("\n", 0, m.start()) + 1, f"dependency {name}",
                                     f"dependency on {name}: the toolchain"))
    return found


def check_runtime_sync(driver: Driver, repo: Path) -> list[Finding]:
    """Every shipped runtime file is one the host's identity check compares with the generator's output (D1)."""
    if not driver.placed:
        return []
    found = []
    shapes: set[str] = set()
    covered: set[str] | None = None
    if driver.host == "python":
        tool = repo / "vdbc-python" / "drivers" / "tools" / "sync_runtime.py"
        text = read(tool) if tool.is_file() else ""
        m = re.search(r"^SHAPES\s*=\s*\(([^)]*)\)", text, re.M)
        shapes = set(re.findall(r"\"(\w+)\"", m.group(1))) if m else set()
        expected = {f"vecdsl_{driver.vendor}_runtime.py"} | ({"vecdsl_shapes.py"} if driver.vendor in shapes else set())
        covered = expected if text else set()
    elif driver.host == "typescript":
        tool = repo / "vdbc-typescript" / "drivers" / "tools" / "sync_runtime.mjs"
        text = read(tool) if tool.is_file() else ""
        m = re.search(r"const\s+SHAPES\s*=\s*\[([^\]]*)\]", text)
        shapes = set(re.findall(r"\"(\w+)\"", m.group(1))) if m else set()
        runtime = [p.name for p in driver.runtime if p.name != "vecdslShapes.ts"]
        covered = (set(runtime[:1]) | ({"vecdslShapes.ts"} if driver.vendor in shapes else set())) if text else set()
    else:
        tool = repo / "vdbc-java" / "drivers" / "tools" / "sync_runtime.py"
        text = read(tool) if tool.is_file() else ""
        vendors = dict(re.findall(r"\"(\w+)\":\s*\"(\w+)\"", (re.search(r"^VENDORS\s*=\s*\{([^}]*)\}", text, re.M)
                                                              or re.match("", "")).group(1) or ""))
        vendors.update(dict(re.findall(r"^VENDORS\[\"(\w+)\"\]\s*=\s*\"(\w+)\"", text, re.M)))
        covered = set()
        if driver.vendor in vendors:
            covered.add(f"{vendors[driver.vendor]}Runtime.java")
            if "Shapes.java" in text:
                covered.add("Shapes.java")
    for path in driver.runtime:
        if path.name not in covered:
            found.append(Finding("ARCH-RUNTIME-SYNC", driver.key, driver.rel(path), 0, f"runtime {path.name}",
                                 f"{path.name} is shipped but not compared with the generator's output by the host's "
                                 "sync tool (D1)"))
    if not driver.runtime:
        found.append(Finding("ARCH-RUNTIME-SYNC", driver.key, driver.rel(driver.root), 0, "runtime",
                             "the driver ships no generated runtime"))
    return found


# ---------------------------------------------------------------- the register

def load_register(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return json.loads(read(path))["exceptions"]


def apply_register(findings: list[Finding], register: list[dict], present: set[str] | None = None) -> list[dict]:
    """Marks allowed findings. Returns what is stale: an entry no finding uses, and a driver an entry lists that is
    present but has no finding the entry matches (a fixed item must leave the register). A listed driver that is not
    present (an unplaced driver before its merge) is not stale."""
    used: dict[int, set[str]] = {k: set() for k in range(len(register))}
    for f in findings:
        for k, entry in enumerate(register):
            drivers = entry["drivers"]
            if entry["rule"] != f.rule:
                continue
            if drivers != "*" and f.driver not in drivers:
                continue
            if not re.fullmatch(entry["symbol"], f.symbol):
                continue
            f.allowed = entry["reason"]
            used[k].add(f.driver)
            break
    stale = []
    for k, entry in enumerate(register):
        if not used[k]:
            stale.append(dict(entry, stale="no finding uses the entry"))
            continue
        if entry["drivers"] != "*" and present is not None:
            idle = sorted(d for d in entry["drivers"] if d in present and d not in used[k])
            if idle:
                stale.append(dict(entry, stale=f"no finding for {', '.join(idle)}"))
    return stale


def check_all(repo: Path, drivers: list[Driver]) -> list[Finding]:
    methods, plan = spi_sets(repo)
    findings: list[Finding] = []
    for d in drivers:
        if d.host == "python":
            findings += check_python(d, methods["python"], plan["python"])
        elif d.host == "typescript":
            findings += check_clike(d, "ts", methods["typescript"], plan["typescript"])
        else:
            findings += check_clike(d, "java", methods["java"], plan["java"])
        findings += check_manifest(d)
        findings += check_runtime_sync(d, repo)
    return findings
