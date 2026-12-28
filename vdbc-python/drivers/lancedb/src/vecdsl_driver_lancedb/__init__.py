"""vecdsl-driver-lancedb: the VDBC 0.1 vendor driver for LanceDB OSS (embedded, a database folder or an object-store URI).

The driver implements the Driver SPI of `vecdsl.spi` (SPEC 9.1). It runs the generated statement methods the core hands
it in each plan; it holds no mapping from vecDSL to LanceDB calls. The generated runtime library
`vecdsl_lancedb_runtime` ships in this distribution byte for byte as `vecdsl gen --target lancedb --lang python` writes
it (the core refuses to load a program whose generated runtime differs, SPEC 9.1).

Where the driver adds code, and why (everything else is the generated code and its runtime):

| code | why |
|---|---|
| URL `vecdsl:lancedb:<folder or URI>` and the option `readConsistencySeconds` | the generated program reads `VECDSL_LANCEDB_URI` from the environment and passes `interval` 0; a VDBC connection takes both from the URL and the options (SPEC 6.1, item 4; 6.3) |
| `wrap`: the runtime's `Client` built over the application's `lancedb.DBConnection` | the runtime has no constructor that adopts a connection; the adopted connection serves the root database, and the runtime opens the logical databases (sub-folders) itself; no session setting is changed (SPEC 6.3, item 3) |
| hits: `id` and `score` taken out of each row | the runtime returns `{"id": <key>, "score": ..., <output fields>}` per hit (the key under `id` whatever the key field is called); the SPI wants `{key, score, fields}` (SPEC 9.3) |
| `translate` | LanceDB's exceptions to VDBC codes, the message and the exception unchanged (SPEC 8.3) |
| `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |

Not offered: cancellation (`features().cancel` false: the synchronous LanceDB API has no way to stop a running call)
and a vendor-enforced timeout (`features().timeout` is "core": the core stops waiting at the deadline, raises VT000 and
lets the call finish in the background before the connection runs anything else).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import ModuleType
from typing import Any

from vecdsl import _driver, spi, vdbc
from vecdsl._driver import Candidate, Descriptor, Session, VendorFailure

__version__ = "0.1.0"

VENDOR = "lancedb"
SDK_PACKAGE = "lancedb"
SUPPORTED = "lancedb>=0.41.0,<0.42"
"""The range the generated Python code pins (requirements.txt and `vecdsl_lancedb_runtime.requirement()`)."""
_PREFIX = "vecdsl:lancedb:"
_OPTIONS = ("readConsistencySeconds",)


def _runtime() -> ModuleType:
    """The runtime library; it checks the installed SDK when it is imported (`check_sdk`), which is VN003 here."""
    try:
        import vecdsl_lancedb_runtime as runtime
    except ImportError as error:
        if "is not supported" in str(error) or "is not installed" in str(error):
            raise _driver.error("VN003", f"{error} (the driver supports {SUPPORTED})", error) from error
        raise
    _driver.use_env(runtime)
    module: ModuleType = runtime
    return module


class LancedbDriver:
    """The LanceDB driver. One instance per process, shared by every connection."""

    def descriptor(self) -> Descriptor:
        return Descriptor(VENDOR, __version__, _driver.sdk_info(SDK_PACKAGE, SUPPORTED),
                          vdbc_version="0.1", vecdsl_range=">=1.0,<2.0")

    def features(self) -> vdbc.DriverFeatures:
        return _driver.features(cancel=False, timeout="core", windowed_totals=False, session_settings=())

    def accepts(self, url: str) -> bool:
        return url.startswith(_PREFIX) and len(url) > len(_PREFIX)

    def open(self, url: str, options: Mapping[str, Any], env: Callable[[str], str | None]) -> Session:
        if not self.accepts(url):
            raise _driver.error("VN000", f"not a LanceDB URL: {url!r} (vecdsl:lancedb:<folder or URI>)")
        unknown = sorted(set(options) - set(_OPTIONS))
        if unknown:
            raise _driver.error("VN000", f"unknown LanceDB connection options {unknown}; known: {list(_OPTIONS)}")
        runtime = _runtime()
        client = runtime.connect(url[len(_PREFIX):], float(options.get("readConsistencySeconds", 0)))
        return Session(True, client.db(), client)

    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        runtime = _runtime()
        from lancedb.db import DBConnection

        if not isinstance(client, DBConnection):
            raise _driver.error("VN004", f"a LanceDB connection wraps a lancedb.DBConnection, not "
                                         f"{type(client).__module__}.{type(client).__qualname__}")
        unknown = sorted(set(options) - set(_OPTIONS))
        if unknown:
            raise _driver.error("VN000", f"unknown LanceDB connection options {unknown}; known: {list(_OPTIONS)}")
        adopted = runtime.connect(str(client.uri), float(options.get("readConsistencySeconds", 0)))
        adopted._connections[""] = client
        return Session(False, client, adopted, [])

    def execute(self, session: Session, plan: Any, bindings: Mapping[str, Any], context: Any) -> Any:
        runtime = _runtime()
        with _driver.env_scope(context.env):
            try:
                raw = plan.compiled(session.runtime_client, bindings)
            except runtime.UnsupportedFeature as refusal:
                raise _driver.RuntimeRefusal(str(refusal)) from refusal
        return _adapt(plan, raw)

    def translate(self, error: BaseException) -> VendorFailure:
        name = type(error).__name__
        message = str(error)
        lowered = message.lower()
        if "already exists" in lowered or "duplicate" in lowered:
            return VendorFailure("VE002", False, name, message)
        if isinstance(error, (FileNotFoundError, KeyError)) or "not found" in lowered or "does not exist" in lowered:
            return VendorFailure("VE003", False, name, message)
        if "connection is closed" in lowered:
            return VendorFailure("VN001", True, name, message)
        return VendorFailure("VE000", False, name, message)

    def server_version(self, session: Session) -> str | None:
        """None: LanceDB OSS is embedded, the SDK is the database (SPEC 7.1)."""
        return None

    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        """A positive check of the client (SPEC 6.3, item 4): the database lists its tables."""
        try:
            session.client.list_tables()
            return True
        except Exception:  # noqa: BLE001 - any failure means not valid
            return False

    def close(self, session: Session) -> None:
        runtime_client = session.runtime_client
        if session.owned:
            runtime_client.close()
            return
        for name in [n for n in list(runtime_client._connections) if n != ""]:
            runtime_client.forget(name)


def _adapt(plan: Any, raw: Any) -> Any:
    """The runtime's return value in the shapes of SPEC 9.3. Only hits change (each row holds the key under `id`,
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
    vector_names = set(collection.vector_fields) if collection is not None else set()
    norm = node.get("$norm") or {}
    scored = isinstance(norm, dict) and "score" in norm
    with_vectors = node.get("withVectors")

    def candidate(row: Any) -> Candidate:
        fields = dict(row)
        key = fields.pop("id", None)
        score = fields.pop("score", None) if scored else None
        vectors = None
        if with_vectors:
            vectors = {name: fields.pop(name) for name in list(fields) if name in vector_names}
        return Candidate(key, score, fields, vectors=vectors)

    if raw and all(isinstance(item, dict) and set(item) >= {"group", "hits"} for item in raw):
        return [{"group": item["group"], "hits": [candidate(hit) for hit in item["hits"]]} for item in raw]
    return [candidate(row) for row in raw]


driver = LancedbDriver()
"""The entry point object (`vecdsl.drivers`: `lancedb = "vecdsl_driver_lancedb:driver"`)."""
