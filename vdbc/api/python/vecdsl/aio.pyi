"""VDBC 0.1 for Python: the asynchronous facade (SPEC 11, D4). No implementation.

Every coroutine runs the synchronous call of vecdsl.vdbc in an executor (asyncio.to_thread). Results are the
synchronous, materialized objects of vecdsl.vdbc (D7). features().async_style is "executor". An AsyncConnection is
used from one task at a time (SPEC 6.3, item 12).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import TracebackType
from typing import Any, overload

from .vdbc import (
    Capabilities,
    ConcealedPolicy,
    Connection,
    ExecutionResult,
    Listener,
    OnError,
    PreparedStatement,
    StatementResult,
    ToolchainOptions,
)


class AsyncPreparedStatement:
    """The coroutine view of a PreparedStatement; inspection methods are those of the wrapped statement."""

    @property
    def statement(self) -> PreparedStatement:
        """The synchronous statement (inspection: diagnostics, ir, parameters, statements, columns, report)."""
    def bind(self, name: str, value: Any) -> AsyncPreparedStatement: ...
    def bind_all(self, parameters: Mapping[str, Any]) -> AsyncPreparedStatement: ...
    def clear_bindings(self) -> None: ...
    def set_timeout(self, milliseconds: int | None) -> None: ...
    def set_max_rows(self, rows: int | None) -> None: ...
    def cancel(self) -> None: ...
    @overload
    async def execute(self, statement: None = None, parameters: Mapping[str, Any] | None = None, *, on_error: OnError = ...) -> ExecutionResult: ...
    @overload
    async def execute(self, statement: str | int, parameters: Mapping[str, Any] | None = None, *, on_error: OnError = ...) -> StatementResult: ...
    async def close(self) -> None: ...
    async def __aenter__(self) -> AsyncPreparedStatement: ...
    async def __aexit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None) -> None: ...


class AsyncConnection:
    @property
    def connection(self) -> Connection:
        """The synchronous connection this facade runs."""
    def target(self) -> str: ...
    def capabilities(self) -> Capabilities: ...
    async def prepare(self, text: str, *, concealed: ConcealedPolicy = ..., native_score: bool = False) -> AsyncPreparedStatement: ...
    async def execute(self, text: str, parameters: Mapping[str, Any] | None = None) -> ExecutionResult: ...
    async def is_valid(self, timeout_ms: int | None = None) -> bool: ...
    def unwrap(self) -> Any: ...
    def add_listener(self, listener: Listener) -> None: ...
    async def close(self) -> None: ...
    @property
    def closed(self) -> bool: ...
    async def __aenter__(self) -> AsyncConnection: ...
    async def __aexit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None) -> None: ...


async def connect(
    url: str,
    *,
    options: Mapping[str, Any] | None = None,
    env: Callable[[str], str | None] | None = None,
    toolchain: ToolchainOptions | None = None,
) -> AsyncConnection:
    """vecdsl.vdbc.connect in an executor."""


async def wrap(
    client: Any,
    target: str,
    *,
    options: Mapping[str, Any] | None = None,
    env: Callable[[str], str | None] | None = None,
    toolchain: ToolchainOptions | None = None,
) -> AsyncConnection:
    """vecdsl.vdbc.wrap in an executor."""
