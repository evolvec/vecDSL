"""vecdsl_builder: typed Python builders for vecDSL programs, generated from the IR 1.1 schema.

A builder program is an IR document: `Script(...).to_ir()` (or `program(...).to_ir()`) returns the dict that
`vecdsl ir` prints for the same program, without spans and without `$norm`, and the toolchain checks it exactly as it
checks parsed text (vdbc/BUILDERS.md). The builder adds no semantics of its own.

- Node layer, generated: every IR node class (`VectorSearch`, `Create`, ...), every union (`QueryMethodAny`, ...),
  every enumeration (`EMetric`, `VendorId`, ...).
- Ergonomic layer, hand-written over the node layer: `program`, `lit`, `vector`, `param`, `env`, `ref`, `where`,
  `eq` ... `and_`, `query_vector`, `query_text`, `output`, `records`, `label`.
- `prepare(program, target)`: hands the IR document to the VDBC core (extra `vdbc`, package `vecdsl`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, cast

from ._enums import *  # noqa: F401,F403
from ._enums import __all__ as _enum_names
from ._ergonomic import (LiteralValue, ProgramBuilder, Ref, and_, contains, env, eq, field_path, gt, gte, in_,
                         label, lit, lt, lte, neq, not_, or_, output, param, program, query_text, query_vector,
                         records, ref, sparse, vector, where)
from ._nodes import *  # noqa: F401,F403
from ._nodes import __all__ as _node_names
from ._runtime import BuilderError, JsonValue, Node, ProgramNode, QualifiedName, validate_document

if TYPE_CHECKING:
    from vecdsl.vdbc import PreparedProgram

__version__ = "0.1.0"
IR_VERSION = "1.1"

__all__ = [
    "BuilderError", "IR_VERSION", "JsonValue", "LiteralValue", "Node", "ProgramBuilder", "ProgramNode",
    "QualifiedName", "Ref", "and_", "contains", "env", "eq", "field_path", "gt", "gte", "in_", "label", "lit",
    "lt", "lte", "neq", "not_", "or_", "output", "param", "prepare", "program", "query_text", "query_vector",
    "records", "ref", "sparse", "validate_document", "vector", "where",
    *_enum_names, *_node_names,
]


def prepare(source: ProgramNode | ProgramBuilder | Mapping[str, Any], target: str) -> "PreparedProgram":
    """Prepare a builder program for `target` with the VDBC core, detached (no connection, no execution).

    The document goes through the toolchain's `prepare` with an IR document (SPEC 6.4, "Preparing IR"), which
    validates it as text and gives the same diagnostics, IR hash and generated module as `vecdsl.vdbc.prepare(text)`.
    Needs the extra `vdbc` (`pip install vecdsl-builder[vdbc]`)."""
    try:
        from vecdsl import vdbc
    except ImportError as error:  # pragma: no cover - depends on the extra
        raise BuilderError("prepare needs the VDBC core: pip install vecdsl-builder[vdbc]") from error
    document = source.to_ir() if isinstance(source, (ProgramNode, ProgramBuilder)) else dict(source)
    detached = getattr(vdbc, "prepare_ir", None)
    if detached is not None:  # the public detached form
        return cast("PreparedProgram", detached(document, target))
    # A core without it: the core's own Core-level connection, the one its TCK adapter uses.
    connection = vdbc._core_connection(target)
    return cast("PreparedProgram", connection.prepare_ir(document))
