"""vecdsl-driver-duckdb: the VDBC 0.1 vendor driver for DuckDB (embedded, with the vss and fts extensions).

The driver implements the Driver SPI of `vecdsl.spi` (SPEC 9.1). It runs the generated statement methods the core hands
it in each plan; it holds no mapping from vecDSL to SQL. The generated runtime library `vecdsl_duckdb_runtime` ships in
this distribution byte for byte as `vecdsl gen --target duckdb --lang python` writes it (the core refuses to load a
program whose generated runtime differs, SPEC 9.1).

Where the driver adds code, and why (everything else is the generated code and its runtime):

| code | why |
|---|---|
| URL `vecdsl:duckdb:<path>` and the options `readOnly`, `extensionDirectory`, `extensionDirectoryEnv` | the generated program reads `VECDSL_DUCKDB_PATH` and its siblings from the environment; a VDBC connection takes them from the URL and the options (SPEC 6.1, item 4; 6.3) |
| `wrap`: the runtime's `Client` built over the application's `DuckDBPyConnection` | the runtime has no constructor that adopts a connection; the driver replays the session steps of `Client.__init__` (load vss and fts, the two HNSW settings) on it and reports them (SPEC 6.3, item 3) |
| hits: the key field and `score` taken out of each row's JSON object | the runtime returns one JSON object per hit with the key, `score` and the output fields side by side; the SPI wants `{key, score, fields}` (SPEC 9.3) |
| `Watch` with `DuckDBPyConnection.interrupt` | timeout and cancellation (SPEC 6.4, Execution, item 6): DuckDB stops a running query on `interrupt()` |
| `translate` | DuckDB's exception classes to VDBC codes, the message and the exception unchanged (SPEC 8.3) |
| `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
"""

from __future__ import annotations

import glob
import os
from collections.abc import Callable, Mapping
from types import ModuleType
from typing import Any

from vecdsl import _driver, spi, vdbc
from vecdsl._driver import Candidate, Descriptor, Session, VendorFailure

__version__ = "0.1.0"

VENDOR = "duckdb"
SDK_PACKAGE = "duckdb"
SUPPORTED = "duckdb>=2.0.0,<2.1"
"""The range the generated Python code pins (requirements.txt and `vecdsl_duckdb_runtime.requirement()`)."""
EXTENSIONS = ("vss", "fts")
SESSION_SETTINGS = ("extension vss loaded", "extension fts loaded", "hnsw_enable_experimental_persistence",
                    "hnsw_prefilter")
"""What `wrap` changes on the application's connection (SPEC 6.3, item 3): it loads the two extensions when they are not
loaded yet, and sets the two settings the runtime sets on its own connections (`true` both, as `Client.__init__`)."""
_SETTINGS = ("hnsw_enable_experimental_persistence", "hnsw_prefilter")
_PREFIX = "vecdsl:duckdb:"
_OPTIONS = ("readOnly", "extensionDirectory", "extensionDirectoryEnv")


def _runtime() -> ModuleType:
    """The runtime library; it checks the installed SDK when it is imported (`check_sdk`), which is VN003 here."""
    try:
        import vecdsl_duckdb_runtime as runtime
    except ImportError as error:
        if "is not supported" in str(error) or "is not installed" in str(error):
            raise _driver.error("VN003", f"{error} (the driver supports {SUPPORTED})", error) from error
        raise
    _driver.use_env(runtime)
    module: ModuleType = runtime
    return module


class DuckdbDriver:
    """The DuckDB driver. One instance per process, shared by every connection."""

    def descriptor(self) -> Descriptor:
        return Descriptor(VENDOR, __version__, _driver.sdk_info(SDK_PACKAGE, SUPPORTED),
                          vdbc_version="0.1", vecdsl_range=">=1.0,<2.0")

    def features(self) -> vdbc.DriverFeatures:
        return _driver.features(cancel=True, timeout="vendor", windowed_totals=False, session_settings=SESSION_SETTINGS)

    def accepts(self, url: str) -> bool:
        return url.startswith(_PREFIX) and len(url) > len(_PREFIX)

    def open(self, url: str, options: Mapping[str, Any], env: Callable[[str], str | None]) -> Session:
        if not self.accepts(url):
            raise _driver.error("VN000", f"not a DuckDB URL: {url!r} (vecdsl:duckdb::memory: or vecdsl:duckdb:<path>)")
        unknown = sorted(set(options) - set(_OPTIONS))
        if unknown:
            raise _driver.error("VN000", f"unknown DuckDB connection options {unknown}; known: {list(_OPTIONS)}")
        directory = options.get("extensionDirectory")
        if options.get("extensionDirectoryEnv"):
            directory = env(str(options["extensionDirectoryEnv"])) or directory
        runtime = _runtime()
        client = runtime.connect(url[len(_PREFIX):], read_only=bool(options.get("readOnly", False)),
                                 extension_directory=directory)
        return Session(True, client.connection, client)

    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        runtime = _runtime()
        import duckdb

        if not isinstance(client, duckdb.DuckDBPyConnection):
            raise _driver.error("VN004", f"a DuckDB connection wraps a duckdb.DuckDBPyConnection, not "
                                         f"{type(client).__module__}.{type(client).__qualname__}")
        if options:
            raise _driver.error("VN000", f"a wrapped DuckDB connection takes no options, got {sorted(options)}")
        changed = _adopt(runtime, client)
        adopted = runtime.Client.__new__(runtime.Client)
        adopted.path = None
        adopted.read_only = False
        adopted.connection = client
        return Session(False, client, adopted, changed)

    def execute(self, session: Session, plan: Any, bindings: Mapping[str, Any], context: Any) -> Any:
        runtime = _runtime()
        import duckdb

        with _driver.env_scope(context.env), _driver.Watch(context.timeout_ms, context.cancelled,
                                                           session.client.interrupt) as watch:
            try:
                raw = plan.compiled(session.runtime_client, bindings)
            except runtime.UnsupportedFeature as refusal:
                raise _driver.RuntimeRefusal(str(refusal)) from refusal
            except duckdb.Error as failure:
                if watch.reason == "timeout":
                    raise _driver.error("VT000", f"the statement exceeded its timeout of {context.timeout_ms} ms "
                                                 f"(DuckDB: {failure})", failure) from failure
                raise
            finally:
                # After a call stopped at its deadline or by cancel, roll back the transaction the
                # stopped runtime call may have left open; the interrupt can reach the runtime's own ROLLBACK and
                # leave the connection aborted for the next statement ("Current transaction is aborted",
                # the race with the interrupt; endAborted in the Java driver). The watch is stopped first (its
                # __exit__ joins the thread, a second __exit__ at the end of the with is a no-op), so no interrupt
                # reaches this ROLLBACK.
                if watch.reason is not None:
                    watch.__exit__(None, None, None)
                    _end_aborted(session.client)
        return _adapt(plan, raw)

    def translate(self, error: BaseException) -> VendorFailure:
        import duckdb

        name = type(error).__name__
        message = str(error)
        lowered = message.lower()
        if isinstance(error, duckdb.ConstraintException) or "already exists" in lowered or "duplicate key" in lowered:
            return VendorFailure("VE002", False, name, message)
        if isinstance(error, duckdb.CatalogException) and ("does not exist" in lowered or "not found" in lowered):
            return VendorFailure("VE003", False, name, message)
        if isinstance(error, duckdb.ConnectionException):
            return VendorFailure("VN001", True, name, message)
        return VendorFailure("VE000", False, name, message)

    def server_version(self, session: Session) -> str | None:
        """None: DuckDB is embedded, the SDK is the database (SPEC 7.1)."""
        return None

    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        """A positive check of the client (SPEC 6.3, item 4): a trivial query answers."""
        try:
            session.client.execute("SELECT 1").fetchall()
            return True
        except Exception:  # noqa: BLE001 - any failure means not valid
            return False

    def close(self, session: Session) -> None:
        if session.owned:
            session.runtime_client.close()


def _end_aborted(connection: Any) -> None:
    """ROLLBACK after a stopped call. "no transaction is active" is the expected answer when the
    runtime ended its transaction; an interrupt still pending on the connection fails the ROLLBACK itself, which is
    tried again, three times at most (as DuckdbDriver.endAborted of the Java driver)."""
    for _ in range(3):
        try:
            connection.execute("ROLLBACK")
            return
        except Exception as error:  # noqa: BLE001 - the message decides
            lowered = str(error).lower()
            if "no transaction" in lowered or "not active" in lowered or "closed" in lowered:
                return



def _adopt(runtime: ModuleType, connection: Any) -> list[str]:
    """The session steps of the runtime's `Client.__init__` on an adopted connection, and what they changed."""
    import duckdb

    changed: list[str] = []
    loaded = {row[0] for row in connection.execute(
        "SELECT extension_name FROM duckdb_extensions() WHERE loaded").fetchall()}
    for name in EXTENSIONS:
        if name in loaded:
            continue
        try:
            connection.execute(f"LOAD {name}")
        except duckdb.Error:
            packaged = runtime._packaged_extensions()
            found = sorted(glob.glob(os.path.join(packaged, f"v{duckdb.__version__}", "*",
                                                  f"{name}.duckdb_extension"))) if packaged else []
            if found:
                connection.execute("LOAD " + runtime._literal(found[0]))
            else:
                probe = runtime.Client.__new__(runtime.Client)
                probe.connection = connection
                probe._load(name)
        changed.append(f"extension {name} loaded")
    for setting in _SETTINGS:
        connection.execute(f"SET {setting} = true")
        changed.append(setting)
    return changed


def _adapt(plan: Any, raw: Any) -> Any:
    """The runtime's return value in the shapes of SPEC 9.3. Only hits change (each JSON object holds the key,
    `score` (statements with a score) and the output fields; the vector fields are vectors when the statement asks for
    them), at the top level of a ROWS statement and in the ROWS items of a BATCH statement."""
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
        # a search hit carries the key under "id", a record of get, scroll and sample under the key field
        key = fields.pop("id" if scored else key_field, None)
        score = fields.pop("score", None) if scored else None
        vectors = None
        if with_vectors:
            vectors = {name: fields.pop(name) for name in list(fields) if name in vector_names}
        return Candidate(key, score, fields, vectors=vectors)

    if raw and all(isinstance(item, dict) and set(item) >= {"group", "hits"} for item in raw):
        return [{"group": item["group"], "hits": [candidate(hit) for hit in item["hits"]]} for item in raw]
    return [candidate(row) for row in raw]


driver = DuckdbDriver()
"""The entry point object (`vecdsl.drivers`: `duckdb = "vecdsl_driver_duckdb:driver"`)."""
