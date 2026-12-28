"""Loading a generated module (SPEC 3.1, item 2; D1): the core imports the program file of a cached or ahead-of-time
module and binds each statement of the program to its generated method.

What the core reads from the generated module, and nothing else:

1. The manifest (`vecdsl-manifest.json`): the four key parts and the SHA-256 of every file. The files are verified
   again immediately before the import, so a module changed on disk after `prepare` is never imported.
2. The runtime library the program imports (`vecdsl_<vendor>_runtime.py`, written by the generator next to the
   program), and the shared result-shape module `vecdsl_shapes.py` where the target's runtime imports it. The core
   never imports the generated copy: the vendor driver ships the library (SPEC 9.1), and the core imports the program
   only when the installed library has the same bytes as the generated one, so the code a driver runs is exactly the
   code `vecdsl gen` writes (SPEC 3.1, item 5).
3. The program's `run` function, read with `ast` and never executed: its result dictionary lists one call per
   top-level statement in document order (`"<key>": program.<method>(<argument>=values["<name>"], ...)`), its `names`
   dictionary maps each vecDSL parameter to the Python name of the argument, and `program = <Class>(client)` names the
   class whose methods are the statements' generated methods.

The program file is imported under a private module name (`_vecdsl_generated_m<sha>`), so two programs whose files
share a name never collide, and a module already imported for the same file content is reused.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import re
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

from . import _cache

_RUNTIME = re.compile(r"^vecdsl_(?:[a-z0-9_]+_runtime|shapes)\.py$")
"""The support libraries a generated program imports: its vendor's runtime and, for targets wired to the shared
result-shape module (OpenSearch, MongoDB), `vecdsl_shapes`. Each is checked against the installed module of the same
name, which the vendor driver ships (SPEC 9.1); neither is a program file."""
_LOCK = threading.Lock()
_LOADED: dict[str, ModuleType] = {}


class LoadFailure(Exception):
    """The generated module cannot be loaded; `detail` is the diagnostic's detail code."""

    def __init__(self, message: str, detail: str = "vecdsl.core.load") -> None:
        super().__init__(message)
        self.detail = detail


@dataclass(frozen=True)
class Call:
    """One statement's call in the generated `run`: the method and its arguments (Python name -> vecDSL name)."""

    key: str
    method: str
    arguments: Mapping[str, str]


@dataclass
class Loaded:
    """A loaded generated module: the program class and one call per top-level statement."""

    module: ModuleType
    program_class: type
    calls: list[Call]
    program_file: str
    runtimes: dict[str, str] = field(default_factory=dict)
    """Runtime library module name -> SHA-256 of the file the core compared with the installed one."""


class Compiled:
    """The generated method of one statement (`StatementPlan.compiled`, SPEC 9.3).

    `compiled(client, bindings)` builds the generated program class over the runtime client the driver gives and calls
    the statement's method with the bound values, mapped from vecDSL parameter names to the method's argument names.
    `function` is the generated function itself (the unbound method of the generated class).
    """

    def __init__(self, loaded: Loaded, call: Call) -> None:
        self._loaded = loaded
        self.call = call
        self.function: Callable[..., Any] = getattr(loaded.program_class, call.method)
        self.__name__ = call.method
        self.__qualname__ = f"{loaded.program_class.__name__}.{call.method}"
        self.__doc__ = self.function.__doc__

    @property
    def module(self) -> ModuleType:
        return self._loaded.module

    def __call__(self, client: Any, bindings: Mapping[str, Any] | None = None) -> Any:
        program = self._loaded.program_class(client)
        values = bindings or {}
        arguments = {python: values[name] for python, name in self.call.arguments.items() if name in values}
        return getattr(program, self.call.method)(**arguments)

    def __repr__(self) -> str:
        return f"<compiled {self.__qualname__} of {self._loaded.program_file}>"


def _normalized(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def _runtime_check(folder: Path, files: Sequence[str]) -> dict[str, str]:
    """Compare every generated runtime library file with the installed module of the same name."""
    checked: dict[str, str] = {}
    for path in files:
        name = path.rsplit("/", 1)[-1]
        module_name = name[:-3]
        generated = _normalized((folder / path).read_bytes())
        spec = importlib.util.find_spec(module_name)
        if spec is None or spec.origin is None:
            raise LoadFailure(f"the runtime library {module_name} that the generated program imports is not installed; "
                              f"the vendor driver ships it (SPEC 9.1)", "vecdsl.core.runtime")
        try:
            installed = _normalized(Path(spec.origin).read_bytes())
        except OSError as error:
            raise LoadFailure(f"the installed runtime library {module_name} cannot be read: {error}",
                              "vecdsl.core.runtime") from error
        if installed != generated:
            raise LoadFailure(
                f"the installed runtime library {module_name} ({spec.origin}, SHA-256 "
                f"{hashlib.sha256(installed).hexdigest()[:16]}) differs from the one the toolchain generated (SHA-256 "
                f"{hashlib.sha256(generated).hexdigest()[:16]}): the driver and the toolchain do not belong together",
                "vecdsl.core.runtime")
        checked[module_name] = hashlib.sha256(generated).hexdigest()
    return checked


def _literal_string(node: ast.AST) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def read_run(source: str) -> tuple[str, list[Call]]:
    """The program class and the calls of the generated `run` function, in document order."""
    tree = ast.parse(source)
    run = next((node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "run"), None)
    if run is None:
        raise LoadFailure("the generated program has no run function")
    names: dict[str, str] = {}
    class_name: str | None = None
    result: ast.Dict | None = None
    for node in ast.walk(run):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target = node.targets[0].id
            if target == "names" and isinstance(node.value, ast.Dict):
                for key, value in zip(node.value.keys, node.value.values):
                    k, v = _literal_string(key) if key else None, _literal_string(value)
                    if k is not None and v is not None:
                        names[k] = v
            elif target == "program" and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name):
                class_name = node.value.func.id
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "names":
            if isinstance(node.value, ast.Dict):
                for key, value in zip(node.value.keys, node.value.values):
                    k, v = _literal_string(key) if key else None, _literal_string(value)
                    if k is not None and v is not None:
                        names[k] = v
        elif isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            result = node.value
    if class_name is None or result is None:
        raise LoadFailure("the generated run function has no program class or no result dictionary")
    python_to_vecdsl = {python: vecdsl for vecdsl, python in names.items()}
    calls: list[Call] = []
    for key, value in zip(result.keys, result.values):
        label = _literal_string(key) if key else None
        if label is None or not isinstance(value, ast.Call) or not isinstance(value.func, ast.Attribute):
            raise LoadFailure("an entry of the generated run function is not a call of a statement's method")
        arguments: dict[str, str] = {}
        for keyword in value.keywords:
            if keyword.arg is None:
                raise LoadFailure(f"the call of {label} in the generated run function passes **arguments")
            source_name = keyword.arg
            if isinstance(keyword.value, ast.Subscript) and isinstance(keyword.value.slice, ast.Constant):
                source_name = str(keyword.value.slice.value)
            arguments[keyword.arg] = python_to_vecdsl.get(source_name, source_name)
        calls.append(Call(label, value.func.attr, arguments))
    return class_name, calls


def load(module: _cache.Module, key: _cache.Key) -> Loaded:
    """Verify the module's files against its manifest, check the runtime library, import the program file."""
    manifest = _cache._verified(module.folder, key)
    if manifest is None:
        raise LoadFailure("the generated module no longer matches its manifest (a file changed or the key differs); "
                          "prepare the program again", "vecdsl.core.manifest")
    python = [str(entry.get("path")) for entry in manifest.get("files") or [] if str(entry.get("path")).endswith(".py")]
    runtimes = [p for p in python if _RUNTIME.match(p.rsplit("/", 1)[-1])]
    programs = [p for p in python if p not in runtimes]
    if len(programs) != 1:
        raise LoadFailure(f"the generated module has {len(programs)} program files, the core loads exactly one")
    program_path = module.folder / programs[0]
    data = program_path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    checked = _runtime_check(module.folder, runtimes)
    source = data.decode("utf-8")
    class_name, calls = read_run(source)
    with _LOCK:
        loaded_module = _LOADED.get(digest)
        if loaded_module is None:
            name = f"_vecdsl_generated_m{digest[:24]}"
            spec = importlib.util.spec_from_file_location(name, program_path)
            if spec is None or spec.loader is None:
                raise LoadFailure(f"the generated program {programs[0]} cannot be imported")
            loaded_module = importlib.util.module_from_spec(spec)
            sys.modules[name] = loaded_module
            try:
                spec.loader.exec_module(loaded_module)
            except ImportError as error:
                sys.modules.pop(name, None)
                raise LoadFailure(f"the generated program {programs[0]} could not be imported: {error}",
                                  "vecdsl.core.import") from error
            except Exception as error:
                sys.modules.pop(name, None)
                raise LoadFailure(f"the generated program {programs[0]} failed while it was imported: "
                                  f"{type(error).__name__}: {error}", "vecdsl.core.import") from error
            _LOADED[digest] = loaded_module
    program_class = getattr(loaded_module, class_name, None)
    if not isinstance(program_class, type):
        raise LoadFailure(f"the generated program has no class {class_name}")
    for call in calls:
        if not callable(getattr(program_class, call.method, None)):
            raise LoadFailure(f"the generated class {class_name} has no method {call.method}")
    return Loaded(loaded_module, program_class, calls, programs[0], checked)
