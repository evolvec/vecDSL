"""vecdsl-driver-oracledb: the VDBC 0.1 vendor driver for Oracle AI Database 26ai, through python-oracledb in thin mode.

The driver implements the Driver SPI of `vecdsl.spi` (SPEC 9.1). It runs the generated statement methods the core hands
it in each plan; it holds no mapping from vecDSL to SQL (the generator writes every statement, PL/SQL block and bind
list). The generated runtime library `vecdsl_oracledb_runtime` ships in this distribution byte for byte as
`vecdsl gen --target oracledb --lang python` writes it (the core refuses to load a program whose generated runtime
differs, SPEC 9.1). Thin mode needs no Oracle Client libraries.

The target is the pluggable database of the generated compose file (`container-registry.oracle.com/database/free`,
service FREEPDB1 on port 1521) and the schema of one user, `VECDSL` by default. A vecDSL logical database is a
table-name prefix in that schema (oracledb MAPPING.md, O6): `d__c` is collection `c` of database `d`.

Where the driver adds code, and why (everything else is the generated code and its runtime):

| code | why |
|---|---|
| URL `vecdsl:oracledb:<host>:<port>/<service>` and the options `user`, `passwordEnv`, `timeoutSeconds` | the generated program reads `VECDSL_ORACLEDB_DSN`, the user from `VECDSL_ORACLEDB_USER` (default VECDSL) and the password from `VECDSL_ORACLEDB_PASSWORD`; a VDBC connection takes the Easy Connect string from the URL and the user and password through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10) |
| refusals of the URL: user information (VN000), a password in it (`user/password@`, `user:password@`: VN002) | credentials never travel in a URL (SPEC 10); the core's check covers only `scheme://user:password@`, which is not the Easy Connect form |
| the runtime's `Client` built without its constructor, and the connection opened at `connect` | the runtime's constructor reads the password from `os.environ` and connects lazily; the driver reads it through the resolver and connects at once, so an unreachable listener or a wrong password is a connect error (VN000, VT001 for a connect timeout) rather than the first statement's |
| `wrap`: the runtime's `Client` built over the application's `oracledb.Connection` | the runtime has no constructor that adopts a connection; a connection inside a transaction is refused (VN000), because the runtime commits after every call; nothing is changed on the connection (its `call_timeout` is kept) |
| cancellation and the statement timeout (a watch thread calling `Connection.cancel()`) | Oracle stops a running call on a break (ORA-01013); the runtime then rolls the call's transaction back, so a cancelled import leaves nothing; the driver rolls back once more after the call if a transaction is still open |
| hits: the key column, `score`, `highlight` taken out of each JSON row | the runtime returns one JSON object per hit with the key, `score` (canonical) and the fields side by side (`highlight` for a keyword search with highlighting); the SPI wants `{key, score, fields, highlight}` (SPEC 9.3) |
| `translate` | python-oracledb's errors to VDBC codes by the ORA- (or DPY-) code; the message, the full code and the exception unchanged (SPEC 8.3) |
| `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |

Visibility (D26): the runtime commits every call (DDL commits by itself), Oracle Text indexes are created with `SYNC (ON
COMMIT)`, and `CREATE VECTOR INDEX` returns when the index is built, so the next statement on the connection sees every
effect of the one before; there is no background effect to wait for. The driver adds no wait (SPEC 9.4, rule 6).

Not offered: VDBC transactions (`features().transactions` none, D6; the program's `transaction` statement is one
Oracle transaction of the runtime). `timeoutSeconds` (default 60 s, the runtime's `call_timeout`) bounds each round
trip to the server; the statement timeout of `setTimeout` is the watch's break.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Mapping
from types import ModuleType
from typing import Any

from vecdsl import _driver, spi, vdbc
from vecdsl._driver import Candidate, Descriptor, Session, VendorFailure

__version__ = "0.1.0"

VENDOR = "oracledb"
SDK_PACKAGE = "oracledb"
SUPPORTED = "oracledb>=26.1.0,<27"
"""The range the generated Python code pins (requirements.txt and `vecdsl_oracledb_runtime.requirement()`)."""
DEFAULT_USER = "VECDSL"
"""The user of the generated programs and of the compose file's setup script."""
DEFAULT_USER_ENV = "VECDSL_ORACLEDB_USER"
"""The variable the generated programs read the user from (default VECDSL)."""
DEFAULT_PASSWORD_ENV = "VECDSL_ORACLEDB_PASSWORD"
"""The variable the generated programs (and the compose file's setup script) read the password from."""
DEFAULT_TIMEOUT_SECONDS = 60.0
"""The runtime's call timeout (`_CALL_TIMEOUT_MS`), per round trip."""
SESSION_SETTINGS: tuple[str, ...] = ()
"""Nothing is changed on a wrapped connection (SPEC 6.3, item 3)."""
_PREFIX = "vecdsl:oracledb:"
_OPTIONS = ("user", "passwordEnv", "timeoutSeconds")
_EASY_CONNECT = re.compile(r"^(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9_.-]+):\d{1,5}/[A-Za-z0-9_.$#-]+$")
_EXISTS = {1, 955, 1430, 2260, 2261, 1408, 1920, 1921, 2275, 29879, 1452}
"""Unique constraint, name already used, column exists, primary key exists, unique key exists, column list already
indexed, user and role name conflicts, constraint exists, a CONTEXT index exists, unique index on duplicates."""
_MISSING = {942, 4043, 1418, 904, 2289, 1918, 1919, 4080, 2443, 1434, 31603}
"""Table or view, object, index, identifier (column), sequence, user, role, trigger, constraint, synonym, metadata
object does not exist."""
_TRANSIENT = {60, 54, 8177, 30006, 4021, 18, 20, 12516, 12519, 12520, 12528, 12521, 25408, 4068}
"""Deadlock, resource busy, cannot serialize, resource busy (DDL), lock wait timeout, sessions and processes exceeded,
the listener has no handler or no instance, the existing state of packages was discarded."""
_AUTH = {1017, 28000, 28001, 1045, 1031, 12514, 12505, 12541, 12543, 12545, 12154}
"""Invalid credentials, account locked or expired, no CREATE SESSION, insufficient privileges, unknown service or SID,
no listener, destination host unreachable, unknown host, unresolved name."""
_LOST = {3113, 3114, 3135, 1012, 28, 1092}
"""End of file on the communication channel, not connected, lost contact, not logged on, session killed, instance
terminated."""
_DPY_TIMEOUT = {"DPY-4024"}
_DPY_LOST = {"DPY-1001", "DPY-4011"}


def _runtime() -> ModuleType:
    """The runtime library; it checks the installed SDK when it is imported (`check_sdk`), which is VN003 here."""
    try:
        import vecdsl_oracledb_runtime as runtime
    except ImportError as error:
        if "is not supported" in str(error) or "is not installed" in str(error):
            raise _driver.error("VN003", f"{error} (the driver supports {SUPPORTED})", error) from error
        raise
    _driver.use_env(runtime)
    module: ModuleType = runtime
    return module


def _endpoint(part: str) -> str:
    """The Easy Connect string of a VDBC URL; refuses credentials and anything but `host:port/service`."""
    if "@" in part:
        userinfo = part.split("@", 1)[0]
        if "/" in userinfo or ":" in userinfo:
            raise _driver.error("VN002", "the URL carries a password in its user information; name the variable that "
                                         "holds it in the option passwordEnv")
        raise _driver.error("VN000", "the URL must not contain user information; name the user in the option user")
    if not _EASY_CONNECT.match(part):
        raise _driver.error("VN000", f"not an Oracle URL: {part!r} (vecdsl:oracledb:<host>:<port>/<service>, for "
                                     "example vecdsl:oracledb:127.0.0.1:1521/FREEPDB1)")
    return part


def _timeout(value: Any) -> float:
    if value is None:
        return DEFAULT_TIMEOUT_SECONDS
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        raise _driver.error("VN000", f"the option timeoutSeconds takes a number of seconds, not {value!r}") from None
    if seconds <= 0:
        raise _driver.error("VN000", f"the option timeoutSeconds must be positive, not {value!r}")
    return seconds


def _adopt(runtime: ModuleType, connection: Any, dsn: str, user: str, password: str | None, call_timeout: int) -> Any:
    """A runtime `Client` over an open connection (the runtime's constructor would read the environment)."""
    adopted = runtime.Client.__new__(runtime.Client)
    adopted.dsn = dsn
    adopted.user = user
    adopted.password = password
    adopted.call_timeout = call_timeout
    adopted._connection = connection
    return adopted


class OracledbDriver:
    """The Oracle driver. One instance per process, shared by every connection."""

    def descriptor(self) -> Descriptor:
        return Descriptor(VENDOR, __version__, _driver.sdk_info(SDK_PACKAGE, SUPPORTED),
                          vdbc_version="0.1", vecdsl_range=">=1.0,<2.0")

    def features(self) -> vdbc.DriverFeatures:
        # windowedTotals false: with-total and aggregations rank every match, not a candidate window (MAPPING O24)
        return _driver.features(cancel=True, timeout="vendor", windowed_totals=False, session_settings=SESSION_SETTINGS)

    def accepts(self, url: str) -> bool:
        part = url[len(_PREFIX):] if url.startswith(_PREFIX) else ""
        return bool(part) and "://" not in part

    def open(self, url: str, options: Mapping[str, Any], env: Callable[[str], str | None]) -> Session:
        if not self.accepts(url):
            raise _driver.error("VN000", f"not an Oracle URL: {url!r} (vecdsl:oracledb:<host>:<port>/<service>)")
        unknown = sorted(set(options) - set(_OPTIONS))
        if unknown:
            raise _driver.error("VN000", f"unknown Oracle connection options {unknown}; known: {list(_OPTIONS)}")
        dsn = _endpoint(url[len(_PREFIX):])
        timeout = _timeout(options.get("timeoutSeconds"))
        runtime = _runtime()
        import oracledb

        user = str(options.get("user") or env(DEFAULT_USER_ENV) or DEFAULT_USER)
        variable = str(options.get("passwordEnv") or DEFAULT_PASSWORD_ENV)
        password = env(variable)
        if password is None:
            raise _driver.error("VN000", f"the environment variable {variable} is not set (the password of the Oracle "
                                         f"user {user})")
        call_timeout = int(timeout * 1000)
        try:
            connection = oracledb.connect(user=user, password=password, dsn=dsn,
                                          tcp_connect_timeout=min(float(runtime._CONNECT_TIMEOUT), timeout))
        except Exception as error:
            failure = self.translate(error)
            code = "VT001" if failure.code in ("VT000", "VT001") else "VN000"
            raise _driver.error(code, f"cannot connect to Oracle at {dsn} as {user}: {failure.vendor_code}: "
                                      f"{failure.vendor_message}", error) from error
        connection.call_timeout = call_timeout
        return Session(True, connection, _adopt(runtime, connection, dsn, user, password, call_timeout))

    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        runtime = _runtime()
        import oracledb

        if not isinstance(client, oracledb.Connection):
            raise _driver.error("VN004", f"an Oracle connection wraps an oracledb.Connection, not "
                                         f"{type(client).__module__}.{type(client).__qualname__}")
        if options:
            raise _driver.error("VN000", f"a wrapped Oracle connection takes no options, got {sorted(options)}")
        if client.transaction_in_progress:
            raise _driver.error("VN000", "the application's connection is inside a transaction; the generated runtime "
                                         "commits after every statement, so wrap a connection without pending work")
        adopted = _adopt(runtime, client, str(client.dsn), str(client.username), None, int(client.call_timeout or 0))
        return Session(False, client, adopted, list(SESSION_SETTINGS))

    def execute(self, session: Session, plan: Any, bindings: Mapping[str, Any], context: Any) -> Any:
        runtime = _runtime()
        import oracledb

        runtime_client = session.runtime_client
        last = [0.0]
        lock = threading.Lock()

        def interrupt() -> None:
            # a break per second at most: the runtime's rollback after the first break must not be broken again
            with lock:
                now = time.monotonic()
                if now - last[0] < 1.0:
                    return
                last[0] = now
            connection = getattr(runtime_client, "_connection", None)
            if connection is not None:
                connection.cancel()

        with _driver.env_scope(context.env), _driver.Watch(context.timeout_ms, context.cancelled,
                                                           interrupt) as watch:
            try:
                raw = plan.compiled(runtime_client, bindings)
            except runtime.UnsupportedFeature as refusal:
                raise _driver.RuntimeRefusal(str(refusal)) from refusal
            except oracledb.Error as failure:
                if watch.reason is not None:
                    _settle(runtime_client)
                if watch.reason == "timeout":
                    raise _driver.error("VT000", f"the statement exceeded its timeout of {context.timeout_ms} ms "
                                                 f"(Oracle: {_full_code(failure)})", failure) from failure
                raise
        return _adapt(plan, raw)

    def translate(self, error: BaseException) -> VendorFailure:
        oracle = _oracle_error(error)
        if oracle is None:
            name = type(error).__name__
            if isinstance(error, TimeoutError):
                return VendorFailure("VT000", True, name, str(error))
            return VendorFailure("VE000", False, name, str(error))
        detail = oracle.args[0] if oracle.args else None
        full = str(getattr(detail, "full_code", "") or "")
        number = getattr(detail, "code", 0) if full.startswith("ORA-") else 0
        message = str(getattr(detail, "message", None) or oracle)
        code = full or type(oracle).__name__
        recoverable = bool(getattr(detail, "isrecoverable", False))
        if full in _DPY_TIMEOUT:
            return VendorFailure("VT000", True, code, message)
        if full in _DPY_LOST:
            return VendorFailure("VN001", True, code, message)
        if full.startswith("DPY-6"):
            lowered = message.lower()
            if "timed out" in lowered or "timeout" in lowered:
                return VendorFailure("VT001", True, code, message)
            return VendorFailure("VN000", True, code, message)
        if number == 1013:
            # a break stopped the call: the core reports VT002 when cancel() asked for it, the driver VT000 at its deadline
            return VendorFailure("VT000", True, code, message)
        if number in _EXISTS:
            return VendorFailure("VE002", False, code, message)
        if number in _MISSING:
            return VendorFailure("VE003", False, code, message)
        if number in _LOST:
            return VendorFailure("VN001", True, code, message)
        if number in _AUTH:
            return VendorFailure("VN000", True, code, message)
        if number in _TRANSIENT or recoverable:
            return VendorFailure("VE001", True, code, message)
        return VendorFailure("VE000", False, code, message)

    def server_version(self, session: Session) -> str | None:
        """The server's version as the connection reports it, for example "23.26.3.0.0"."""
        version = getattr(session.client, "version", None)
        return None if version is None else str(version)

    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        """A positive check of the client (SPEC 6.3, item 4): the connection is healthy and answers a ping."""
        try:
            if not session.client.is_healthy():
                return False
            session.client.ping()
            return True
        except Exception:  # noqa: BLE001 - any failure means not valid
            return False

    def close(self, session: Session) -> None:
        if session.owned:
            session.runtime_client.close()


def _settle(runtime_client: Any) -> None:
    """After a break: roll back what the runtime could not (its own rollback may have met the break)."""
    connection = getattr(runtime_client, "_connection", None)
    if connection is None:
        return
    try:
        if connection.transaction_in_progress:
            connection.rollback()
    except Exception:  # noqa: BLE001 - a connection that fails here reports it on its next call
        pass


def _causes(error: BaseException) -> list[BaseException]:
    found: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and current not in found and len(found) < 8:
        found.append(current)
        current = current.__cause__ or current.__context__
    return found


def _oracle_error(error: BaseException) -> Any:
    """The first error of python-oracledb (`oracledb.Error`) in the chain, if any."""
    for item in _causes(error):
        if any(cls.__name__ == "Error" and cls.__module__.startswith("oracledb") for cls in type(item).__mro__):
            return item
    return None


def _full_code(error: BaseException) -> str:
    detail = error.args[0] if error.args else None
    return str(getattr(detail, "full_code", "") or type(error).__name__)


def _adapt(plan: Any, raw: Any) -> Any:
    """The runtime's return value in the shapes of SPEC 9.3. Only hits change, at the top level of a ROWS statement
    and in the ROWS items of a BATCH statement."""
    if plan.kind is vdbc.ResultKind.ROWS:
        return _hits(plan.ir, plan.collections, raw)
    if plan.kind is vdbc.ResultKind.BATCH and isinstance(raw, list):
        children = plan.ir.get("queries") if plan.ir.get("$type") == "BatchQuery" else plan.ir.get("methods")
        return [_hits(child, plan.collections, item) if isinstance(child, dict) and spi.kind_of(child) is vdbc.ResultKind.ROWS else item
                for child, item in zip(children or [], raw)] + raw[len(children or []):]
    return raw


def _hits(node: Mapping[str, Any], collections: Mapping[str, Any], raw: Any) -> Any:
    if isinstance(raw, dict) and ("hits" in raw or "groups" in raw):
        adapted = dict(raw)
        for member in ("hits", "groups"):
            if isinstance(raw.get(member), list):
                adapted[member] = _hits(node, collections, raw[member])
        return adapted
    if not isinstance(raw, list):
        return raw
    own = node.get("collection")
    collection = collections.get(own) if isinstance(own, str) else None
    if collection is None and collections:
        collection = next(iter(collections.values()))
    key_field = collection.key_field if collection is not None else "id"
    vector_names = set(collection.vector_fields) if collection is not None else set()
    norm = node.get("$norm") or {}
    scored = isinstance(norm, dict) and "score" in norm
    with_vectors = node.get("withVectors")

    def candidate(row: Any) -> Candidate:
        fields = dict(row)
        key = fields.pop(key_field) if key_field in fields else fields.pop("id", None)
        score = fields.pop("score", None) if scored else None
        highlight = fields.pop("highlight", None) if node.get("highlighted") else None
        vectors = None
        if with_vectors:
            vectors = {name: fields.pop(name) for name in list(fields) if name in vector_names}
        return Candidate(key, score, fields, vectors=vectors, highlight=highlight)

    if raw and all(isinstance(item, dict) and set(item) >= {"group", "hits"} for item in raw):
        return [{"group": item["group"], "hits": [candidate(hit) for hit in item["hits"]]} for item in raw]
    return [candidate(row) for row in raw]


driver = OracledbDriver()
"""The entry point object (`vecdsl.drivers`: `oracledb = "vecdsl_driver_oracledb:driver"`)."""
