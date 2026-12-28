"""vecdsl-driver-pgvector: the VDBC 0.1 vendor driver for PostgreSQL with pgvector, through psycopg 3.

The driver implements the Driver SPI of `vecdsl.spi` (SPEC 9.1). It runs the generated statement methods the core hands
it in each plan; it holds no mapping from vecDSL to SQL. The generated runtime library `vecdsl_pgvector_runtime` ships
in this distribution byte for byte as `vecdsl gen --target pgvector --lang python` writes it (the core refuses to load a
program whose generated runtime differs, SPEC 9.1).

Where the driver adds code, and why (everything else is the generated code and its runtime):

| code | why |
|---|---|
| URL `vecdsl:pgvector:postgresql://<user>@<host>:<port>/<database>[?<libpq options>]` and the option `passwordEnv` | the generated program reads `VECDSL_PGVECTOR_URL` and `VECDSL_PGVECTOR_PASSWORD` from the environment; a VDBC connection takes the URI from the URL and the password from the variable `passwordEnv` names, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10). The runtime's `Client` reads the password from `os.environ` itself, so the driver sets it from the resolver |
| `wrap`: the runtime's `Client` built over the application's `psycopg.Connection` | the runtime has no constructor that adopts a connection; the driver seats the connection in the runtime's connection table for its database, switches it to autocommit (the runtime opens and ends a transaction per statement) and runs the runtime's own `CREATE EXTENSION IF NOT EXISTS vector`, and reports what it changed (SPEC 6.3, item 3) |
| hits: the key field and `score` taken out of each row's JSON object | the runtime returns one JSON object per hit with the key, `score` and the output fields side by side; the SPI wants `{key, score, fields}` (SPEC 9.3) |
| `Watch` with `psycopg.Connection.cancel_safe` | timeout and cancellation (SPEC 6.4, Execution, item 6): PostgreSQL cancels a running query on request; the runtime then rolls the statement's transaction back |
| `translate` | psycopg's exceptions to VDBC codes by SQLSTATE, the message, the SQLSTATE and the exception unchanged (SPEC 8.3) |
| `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import ModuleType
from typing import Any

from vecdsl import _driver, spi, vdbc
from vecdsl._driver import Candidate, Descriptor, Session, VendorFailure

__version__ = "0.1.0"

VENDOR = "pgvector"
SDK_PACKAGE = "psycopg"
SUPPORTED = "psycopg[binary]>=3.3.8,<3.4"
"""The range the generated Python code pins (requirements.txt and `vecdsl_pgvector_runtime.requirement()`)."""
DEFAULT_PASSWORD_ENV = "VECDSL_PGVECTOR_PASSWORD"
"""The variable the generated programs read the password from; `passwordEnv` names another one."""
SESSION_SETTINGS = ("autocommit", "extension vector")
"""What `wrap` may change on the application's connection (SPEC 6.3, item 3): autocommit on (the runtime runs every
statement in its own `BEGIN ... COMMIT`), and the runtime's `CREATE EXTENSION IF NOT EXISTS vector` (a change to the
database, listed because the runtime makes it on every connection it opens)."""
_PREFIX = "vecdsl:pgvector:"
_OPTIONS = ("passwordEnv",)
_SQLSTATE_CONFLICT = ("23505", "42P07", "42710", "42P04", "42723")
_SQLSTATE_MISSING = ("42P01", "42704", "3D000", "42883", "3F000")
_SQLSTATE_TRANSIENT = ("40001", "40P01", "53300", "55P03")


def _runtime() -> ModuleType:
    """The runtime library; it checks the installed SDK when it is imported (`check_sdk`), which is VN003 here."""
    try:
        import vecdsl_pgvector_runtime as runtime
    except ImportError as error:
        if "is not supported" in str(error) or "is not installed" in str(error):
            raise _driver.error("VN003", f"{error} (the driver supports {SUPPORTED})", error) from error
        raise
    _driver.use_env(runtime)
    module: ModuleType = runtime
    return module


class PgvectorDriver:
    """The pgvector driver. One instance per process, shared by every connection."""

    def descriptor(self) -> Descriptor:
        return Descriptor(VENDOR, __version__, _driver.sdk_info(SDK_PACKAGE, SUPPORTED),
                          vdbc_version="0.1", vecdsl_range=">=1.0,<2.0")

    def features(self) -> vdbc.DriverFeatures:
        return _driver.features(cancel=True, timeout="vendor", windowed_totals=False,
                                session_settings=SESSION_SETTINGS)

    def accepts(self, url: str) -> bool:
        part = url[len(_PREFIX):] if url.startswith(_PREFIX) else ""
        return part.startswith(("postgresql://", "postgres://"))

    def open(self, url: str, options: Mapping[str, Any], env: Callable[[str], str | None]) -> Session:
        if not self.accepts(url):
            raise _driver.error("VN000", f"not a pgvector URL: {url!r} "
                                         "(vecdsl:pgvector:postgresql://<user>@<host>:<port>/<database>)")
        unknown = sorted(set(options) - set(_OPTIONS))
        if unknown:
            raise _driver.error("VN000", f"unknown pgvector connection options {unknown}; known: {list(_OPTIONS)}")
        runtime = _runtime()
        # An unset variable means no password, as in the generated programs (`os.environ.get`).
        variable = str(options.get("passwordEnv") or DEFAULT_PASSWORD_ENV)
        password = env(variable)
        try:
            client = runtime.connect(url[len(_PREFIX):], variable)
        except ValueError as error:  # the runtime's own URI checks (scheme, no password in the URI)
            raise _driver.error("VN000", str(error), error) from error
        client.password = password
        primary = client.connection()
        return Session(True, primary, client)

    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        runtime = _runtime()
        import psycopg

        if not isinstance(client, psycopg.Connection):
            raise _driver.error("VN004", f"a pgvector connection wraps a psycopg.Connection, not "
                                         f"{type(client).__module__}.{type(client).__qualname__}")
        if options:
            raise _driver.error("VN000", f"a wrapped pgvector connection takes no options, got {sorted(options)}")
        if client.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            raise _driver.error("VN000", "the application's connection is inside a transaction; every generated "
                                         "statement runs in its own BEGIN ... COMMIT, so wrap an idle connection")
        changed: list[str] = []
        if not client.autocommit:
            client.autocommit = True
            changed.append("autocommit")
        installed = client.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'").fetchone() is not None
        if not installed:
            client.execute("CREATE EXTENSION IF NOT EXISTS vector")
            changed.append("extension vector")
        adopted = runtime.Client.__new__(runtime.Client)
        info = client.info
        adopted.host = info.host
        adopted.port = info.port
        adopted.user = info.user
        adopted.database = info.dbname
        adopted.options = {"connect_timeout": "10"}
        adopted.password = info.password or None
        adopted._connections = {info.dbname: client}
        return Session(False, client, adopted, changed)

    def execute(self, session: Session, plan: Any, bindings: Mapping[str, Any], context: Any) -> Any:
        runtime = _runtime()
        import psycopg

        def interrupt() -> None:
            for connection in list(session.runtime_client._connections.values()):
                if not connection.closed:
                    connection.cancel_safe(timeout=2.0)

        with _driver.env_scope(context.env), _driver.Watch(context.timeout_ms, context.cancelled,
                                                           interrupt) as watch:
            try:
                raw = plan.compiled(session.runtime_client, bindings)
            except runtime.UnsupportedFeature as refusal:
                raise _driver.RuntimeRefusal(str(refusal)) from refusal
            except psycopg.errors.QueryCanceled as failure:
                if watch.reason == "timeout":
                    raise _driver.error("VT000", f"the statement exceeded its timeout of {context.timeout_ms} ms "
                                                 f"(PostgreSQL: {failure})", failure) from failure
                raise
        return _adapt(plan, raw)

    def translate(self, error: BaseException) -> VendorFailure:
        name = type(error).__name__
        message = str(error)
        state = getattr(error, "sqlstate", None)
        code = state or name
        if isinstance(state, str):
            if state in _SQLSTATE_CONFLICT:
                return VendorFailure("VE002", False, code, message)
            if state in _SQLSTATE_MISSING:
                return VendorFailure("VE003", False, code, message)
            if state in _SQLSTATE_TRANSIENT:
                return VendorFailure("VE001", True, code, message)
            if state.startswith("08") or state in ("57P01", "57P02", "57P03"):
                return VendorFailure("VN001", True, code, message)
            return VendorFailure("VE000", False, code, message)
        import psycopg

        if isinstance(error, psycopg.OperationalError):
            lowered = message.lower()
            if "timeout expired" in lowered:
                return VendorFailure("VT001", True, code, message)
            if "closed" in lowered:
                return VendorFailure("VN001", True, code, message)
            return VendorFailure("VN000", True, code, message)
        return VendorFailure("VE000", False, code, message)

    def server_version(self, session: Session) -> str | None:
        """PostgreSQL's `server_version` and the installed pgvector version, for example "18.1; pgvector 0.8.7"."""
        row = session.client.execute(
            "SELECT current_setting('server_version'), (SELECT extversion FROM pg_extension WHERE extname = "
            "'vector')").fetchone()
        if row is None:
            return None
        return f"{row[0]}; pgvector {row[1]}" if row[1] else str(row[0])

    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        """A positive check of the client (SPEC 6.3, item 4): the connection answers a trivial query."""
        try:
            if session.client.closed:
                return False
            session.client.execute("SELECT 1").fetchone()
            return True
        except Exception:  # noqa: BLE001 - any failure means not valid
            return False

    def close(self, session: Session) -> None:
        runtime_client = session.runtime_client
        if session.owned:
            runtime_client.close()
            return
        for name in [n for n in list(runtime_client._connections) if runtime_client._connections[n] is not
                     session.client]:
            runtime_client.forget(name)


def _adapt(plan: Any, raw: Any) -> Any:
    """The runtime's return value in the shapes of SPEC 9.3. Only hits change (each JSON object holds the key, `score`
    for statements with a score, and the output fields), at the top level of a ROWS statement and in the ROWS items of
    a BATCH statement."""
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
        vectors = None
        if with_vectors:
            vectors = {name: fields.pop(name) for name in list(fields) if name in vector_names}
        return Candidate(key, score, fields, vectors=vectors)

    if raw and all(isinstance(item, dict) and set(item) >= {"group", "hits"} for item in raw):
        return [{"group": item["group"], "hits": [candidate(hit) for hit in item["hits"]]} for item in raw]
    return [candidate(row) for row in raw]


driver = PgvectorDriver()
"""The entry point object (`vecdsl.drivers`: `pgvector = "vecdsl_driver_pgvector:driver"`)."""
