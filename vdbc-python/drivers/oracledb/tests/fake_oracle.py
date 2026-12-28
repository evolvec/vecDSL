"""A small stand-in for python-oracledb's thin-mode connection, for the driver's tests without an Oracle server.

It records every statement and its binds, answers the dictionary queries the generated runtime sends with canned
values, raises `oracledb.DatabaseError` with real ORA- error objects for a table it does not hold, and models a break
(`cancel()`) of a running call with ORA-01013. It is not an SQL engine: anything it does not recognize returns no rows.
"""

from __future__ import annotations

import re
import threading
from typing import Any

import oracledb
from oracledb import errors

VERSION = "23.26.3.0.0"


def ora(number: int, text: str) -> oracledb.DatabaseError:
    """A DatabaseError as python-oracledb raises it for an ORA- code."""
    return oracledb.DatabaseError(errors._Error(f"ORA-{number:05d}: {text}", code=number))


class FakeLob:
    """A temporary LOB of `createlob`: its type and the text written into it."""

    def __init__(self, lob_type: Any, text: str) -> None:
        self.type = lob_type
        self.text = text


class FakeCursor:
    def __init__(self, connection: FakeConnection) -> None:
        self.connection = connection
        self.description: list[Any] | None = None
        self.rowcount = 0
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def setinputsizes(self, *sizes: Any) -> None:
        """python-oracledb 26 drops DB_TYPE_CLOB for a string value and binds a VARCHAR2, so nothing is kept here."""

    def callproc(self, name: str, params: list[Any]) -> None:
        self.connection.statements.append((f"CALL {name}", list(params)))

    def execute(self, sql: str, params: Any = None) -> None:
        connection = self.connection
        binds = list(params or [])
        connection.statements.append((sql, [bind.text if isinstance(bind, FakeLob) else bind for bind in binds]))
        connection.bind_types.append([bind.type if isinstance(bind, FakeLob) else type(bind) for bind in binds])
        if any(isinstance(bind, str) and len(bind.encode("utf-8")) > 32767 for bind in binds):
            raise ora(1460, "unimplemented or unreasonable conversion requested")
        connection.in_transaction = not sql.lstrip().upper().startswith(("CREATE", "DROP", "ALTER", "BEGIN"))
        if connection.sleep_on and connection.sleep_on in sql:
            connection.running.set()
            if connection.broken.wait(10):
                connection.broken.clear()
                raise ora(1013, "user requested cancel of current operation")
        upper = sql.upper()
        self.description = None
        self._rows = []
        match = re.match(r'\s*DROP TABLE IF EXISTS "([^"]+)"', sql)
        if match:
            connection.tables.discard(match.group(1))
            return
        match = re.match(r'\s*CREATE TABLE IF NOT EXISTS "([^"]+)"', sql)
        if match:
            connection.tables.add(match.group(1))
            return
        if upper.lstrip().startswith("SELECT"):
            self.description = [("JSON",)]
            if "FROM USER_INDEXES" in upper or "FROM CTX_USER_PREFERENCES" in upper or "FROM USER_TABLES" in upper:
                self._rows = [("0",)]
                return
            for name in re.findall(r'FROM "([^"]+)"', sql):
                if name not in connection.tables:
                    raise ora(942, "table or view does not exist")
            self._rows = list(connection.answers.pop(0)) if connection.answers else [("0",)]
            return
        self.rowcount = 1

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._rows


class FakeConnection:
    """Records `connect` arguments, statements and commits; `cancel()` breaks a call that waits on `sleep_on`."""

    def __init__(self, **arguments: Any) -> None:
        self.arguments = arguments
        self.username = arguments.get("user")
        self.dsn = arguments.get("dsn")
        self.version = VERSION
        self.call_timeout = 0
        self.statements: list[tuple[str, list[Any]]] = []
        self.bind_types: list[list[Any]] = []
        self.commits = 0
        self.rollbacks = 0
        self.cancels = 0
        self.closed = False
        self.in_transaction = False
        self.tables: set[str] = set()
        self.answers: list[list[tuple[Any, ...]]] = []
        self.sleep_on: str | None = None
        self.running = threading.Event()
        self.broken = threading.Event()

    @property
    def transaction_in_progress(self) -> bool:
        return self.in_transaction

    def cursor(self) -> FakeCursor:
        if self.closed:
            raise oracledb.InterfaceError(errors._create_err(errors.ERR_NOT_CONNECTED))
        return FakeCursor(self)

    def createlob(self, lob_type: Any, data: str | None = None) -> FakeLob:
        return FakeLob(lob_type, data or "")

    def commit(self) -> None:
        self.commits += 1
        self.in_transaction = False

    def rollback(self) -> None:
        self.rollbacks += 1
        self.in_transaction = False

    def cancel(self) -> None:
        self.cancels += 1
        self.broken.set()

    def is_healthy(self) -> bool:
        return not self.closed

    def ping(self) -> None:
        if self.closed:
            raise oracledb.InterfaceError(errors._create_err(errors.ERR_NOT_CONNECTED))

    def close(self) -> None:
        self.closed = True
