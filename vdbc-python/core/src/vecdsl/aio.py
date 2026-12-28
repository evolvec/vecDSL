"""VDBC 0.1 for Python: the asynchronous facade.

Every coroutine runs the synchronous call of vecdsl.vdbc in an executor (asyncio.to_thread). Results are the synchronous,
materialized objects of vecdsl.vdbc. An AsyncConnection is used from one task at a time.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from types import TracebackType
from typing import Any, Self, TypeVar, overload

from . import vdbc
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

_T = TypeVar("_T")


def _new(cls: type[_T]) -> _T:
    """An instance without running __init__: the API objects are built by the core, not by applications."""
    return cls.__new__(cls)


class AsyncPreparedStatement:
    """The coroutine view of a PreparedStatement; inspection methods are those of the wrapped statement."""

    def _init(self, statement: PreparedStatement) -> Self:
        self._statement = statement
        return self

    @property
    def statement(self) -> PreparedStatement:
        """The synchronous statement (inspection: diagnostics, ir, parameters, statements, columns, report)."""
        return self._statement

    def bind(self, name: str, value: Any) -> AsyncPreparedStatement:
        self._statement.bind(name, value)
        return self

    def bind_all(self, parameters: Mapping[str, Any]) -> AsyncPreparedStatement:
        self._statement.bind_all(parameters)
        return self

    def clear_bindings(self) -> None:
        self._statement.clear_bindings()

    def set_timeout(self, milliseconds: int | None) -> None:
        self._statement.set_timeout(milliseconds)

    def set_max_rows(self, rows: int | None) -> None:
        self._statement.set_max_rows(rows)

    def cancel(self) -> None:
        self._statement.cancel()

    @overload
    async def execute(self, statement: None = None, parameters: Mapping[str, Any] | None = None, *,
                      on_error: OnError = ...) -> ExecutionResult: ...

    @overload
    async def execute(self, statement: str | int, parameters: Mapping[str, Any] | None = None, *,
                      on_error: OnError = ...) -> StatementResult: ...

    async def execute(self, statement: str | int | None = None, parameters: Mapping[str, Any] | None = None, *,
                      on_error: OnError = OnError.STOP) -> ExecutionResult | StatementResult:
        if statement is None:
            return await asyncio.to_thread(self._statement.execute, None, parameters, on_error=on_error)
        return await asyncio.to_thread(self._statement.execute, statement, parameters, on_error=on_error)

    async def close(self) -> None:
        await asyncio.to_thread(self._statement.close)

    async def __aenter__(self) -> AsyncPreparedStatement:
        return self

    async def __aexit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                        tb: TracebackType | None) -> None:
        await self.close()


class AsyncConnection:
    def _init(self, connection: Connection) -> Self:
        self._connection = connection
        return self

    @property
    def connection(self) -> Connection:
        """The synchronous connection this facade runs."""
        return self._connection

    def target(self) -> str:
        return self._connection.target()

    def capabilities(self) -> Capabilities:
        return self._connection.capabilities()

    async def prepare(self, text: str, *, concealed: ConcealedPolicy = ConcealedPolicy.ALLOW,
                      native_score: bool = False) -> AsyncPreparedStatement:
        statement = await asyncio.to_thread(self._connection.prepare, text, concealed=concealed,
                                            native_score=native_score)
        return _new(AsyncPreparedStatement)._init(statement)

    async def execute(self, text: str, parameters: Mapping[str, Any] | None = None) -> ExecutionResult:
        return await asyncio.to_thread(self._connection.execute, text, parameters)

    async def is_valid(self, timeout_ms: int | None = None) -> bool:
        return await asyncio.to_thread(self._connection.is_valid, timeout_ms)

    def unwrap(self) -> Any:
        return self._connection.unwrap()

    def add_listener(self, listener: Listener) -> None:
        self._connection.add_listener(listener)

    async def close(self) -> None:
        await asyncio.to_thread(self._connection.close)

    @property
    def closed(self) -> bool:
        return self._connection.closed

    async def __aenter__(self) -> AsyncConnection:
        return self

    async def __aexit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                        tb: TracebackType | None) -> None:
        await self.close()


async def connect(url: str, *, options: Mapping[str, Any] | None = None, env: Callable[[str], str | None] | None = None,
                  toolchain: ToolchainOptions | None = None) -> AsyncConnection:
    """vecdsl.vdbc.connect in an executor."""
    connection = await asyncio.to_thread(vdbc.connect, url, options=options, env=env, toolchain=toolchain)
    return _new(AsyncConnection)._init(connection)


async def wrap(client: Any, target: str, *, options: Mapping[str, Any] | None = None,
               env: Callable[[str], str | None] | None = None,
               toolchain: ToolchainOptions | None = None) -> AsyncConnection:
    """vecdsl.vdbc.wrap in an executor."""
    connection = await asyncio.to_thread(vdbc.wrap, client, target, options=options, env=env, toolchain=toolchain)
    return _new(AsyncConnection)._init(connection)
