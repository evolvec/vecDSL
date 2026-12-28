"""vecdsl-driver-milvus: the VDBC 0.1 vendor driver for Milvus (a server over gRPC, or Milvus Lite in a local file).

The driver implements the Driver SPI of `vecdsl.spi` (SPEC 9.1). It runs the generated statement methods the core hands
it in each plan; it holds no mapping from vecDSL to Milvus requests. The generated runtime library
`vecdsl_milvus_runtime` ships in this distribution byte for byte as `vecdsl gen --target milvus --lang python` writes it
(the core refuses to load a program whose generated runtime differs, SPEC 9.1).

Where the driver adds code, and why (everything else is the generated code and its runtime):

| code | why |
|---|---|
| URL `vecdsl:milvus:<http or https URL>`, `vecdsl:milvus:lite:<file.db>` and the options `tokenEnv`, `database`, `timeoutSeconds` | the generated program reads `VECDSL_MILVUS_URI` from the environment; a VDBC connection takes the endpoint from the URL, the token from the variable `tokenEnv` names (through the connection's resolver) and the logical database from `database` (SPEC 6.1, item 4; 6.3, item 1; 10) |
| the client is opened through the runtime's `connect`, with one attempt | the runtime records the endpoint, token and database there for its REST calls (server-side bulk import); its wait for a server that is still starting (120 s by default) is not a connection's behaviour, so the driver makes one attempt and reports the failure (VN000) |
| Milvus Lite: `milvus-lite` must be installed in the range the generated `requirements-lite.txt` pins | pymilvus starts Milvus Lite for a `.db` URI; another version is VN003, as an SDK outside the range |
| `wrap`: the application's `MilvusClient` used as the runtime's client | the runtime's client is `MilvusClient`; nothing is changed on it (no session settings). A wrapped client was not opened through the runtime's `connect`, so a server-side bulk import (REST) on it raises the runtime's own error |
| hits: `id` and `score` taken out of each scored row; the key field out of each unscored row | the runtime returns `{"id": <key>, "score": ..., <output fields>}` per search hit and `{<key field>: <key>, <output fields>}` per record of `get`, `query` and `sample`; the SPI wants `{key, score, fields}` (SPEC 9.3) |
| `translate` | pymilvus's `MilvusException` to VDBC codes, the message, the Milvus error code and the exception unchanged (SPEC 8.3); a gRPC error pymilvus lets through (Milvus Lite's UNIMPLEMENTED) by its status |
| `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
| `close` forgets the client in the runtime's tables | the runtime keys its endpoint and server-version caches by `id(client)`; a later client that reuses the id must not inherit them |

Not offered: cancellation (`features().cancel` false: Milvus has no operation that stops a running request, and a
synchronous pymilvus call cannot be interrupted from another thread) and a vendor-enforced statement timeout
(`features().timeout` is "core": the core stops waiting at the deadline, raises VT000 and lets the call finish in the
background before the connection runs anything else). What Milvus offers is pymilvus's gRPC deadline per call
(`timeoutSeconds`, `MilvusClient(timeout=...)`), which bounds each call of a statement, not the statement.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import ModuleType
from typing import Any

from vecdsl import _driver, spi, vdbc
from vecdsl._driver import Candidate, Descriptor, Session, VendorFailure

__version__ = "0.1.0"

VENDOR = "milvus"
SDK_PACKAGE = "pymilvus"
SUPPORTED = "pymilvus>=3.0.2,<3.1"
"""The range the generated Python code pins (requirements.txt and `vecdsl_milvus_runtime.requirement()`)."""
LITE_PACKAGE = "milvus-lite"
LITE_SUPPORTED = "milvus-lite>=3.2.2,<3.3"
"""The range the generated `requirements-lite.txt` pins; needed only for `vecdsl:milvus:lite:<file.db>`."""
DEFAULT_TOKEN_ENV = "VECDSL_MILVUS_TOKEN"
"""The variable the driver reads the token from (`user:password` or an API key); `tokenEnv` names another one. The
generated programs of the repository connect without a token (the docker-compose server has no authentication)."""
_PREFIX = "vecdsl:milvus:"
_LITE = "lite:"
_OPTIONS = ("tokenEnv", "database", "timeoutSeconds")
_MISSING_CODES = (100, 200, 700, 800)
"""Milvus error codes (merr): collection, partition, index and database not found."""
_TRANSIENT_CODES = (3, 4, 8, 9)
"""Milvus error codes (merr): memory limit, request limit, rate limit and quota exceeded."""


def _runtime() -> ModuleType:
    """The runtime library; it checks the installed SDK when it is imported (`check_sdk`), which is VN003 here."""
    try:
        import vecdsl_milvus_runtime as runtime
    except ImportError as error:
        if "is not supported" in str(error) or "is not installed" in str(error):
            raise _driver.error("VN003", f"{error} (the driver supports {SUPPORTED})", error) from error
        raise
    _driver.use_env(runtime)
    module: ModuleType = runtime
    return module


def _version(text: str) -> tuple[int, ...]:
    parts = []
    for token in text.split("."):
        if not token.isdigit():
            break
        parts.append(int(token))
    return tuple(parts)


def _check_lite() -> None:
    """Milvus Lite in the range of the generated `requirements-lite.txt`, or VN003."""
    installed = _driver.installed_version(LITE_PACKAGE)
    if installed is None:
        raise _driver.error("VN003", f"{LITE_PACKAGE} is not installed; install '{LITE_SUPPORTED}' for a "
                                     "vecdsl:milvus:lite:<file.db> URL (pip install 'vecdsl-driver-milvus[lite]')")
    if not (3, 2, 2) <= _version(installed) < (3, 3):
        raise _driver.error("VN003", f"{LITE_PACKAGE} {installed} is not supported; install '{LITE_SUPPORTED}'")


def _is_lite(client: Any) -> bool:
    """True for Milvus Lite (its server version starts with `milvus_lite`), false for a server."""
    try:
        return str(client.get_server_version()).startswith("milvus_lite")
    except Exception:  # noqa: BLE001 - a client that cannot answer is not known to be Lite
        return False


class MilvusDriver:
    """The Milvus driver. One instance per process, shared by every connection."""

    def descriptor(self) -> Descriptor:
        return Descriptor(VENDOR, __version__, _driver.sdk_info(SDK_PACKAGE, SUPPORTED),
                          vdbc_version="0.1", vecdsl_range=">=1.0,<2.0")

    def features(self) -> vdbc.DriverFeatures:
        return _driver.features(cancel=False, timeout="core", windowed_totals=False, session_settings=())

    def accepts(self, url: str) -> bool:
        part = url[len(_PREFIX):] if url.startswith(_PREFIX) else ""
        if part.startswith(_LITE):
            return part.endswith(".db") and len(part) > len(_LITE) + len(".db")
        return part.startswith(("http://", "https://")) and len(part.split("//", 1)[1]) > 0

    def open(self, url: str, options: Mapping[str, Any], env: Callable[[str], str | None]) -> Session:
        if not self.accepts(url):
            raise _driver.error("VN000", f"not a Milvus URL: {url!r} (vecdsl:milvus:http://<host>:19530 or "
                                         "vecdsl:milvus:lite:<file.db>)")
        unknown = sorted(set(options) - set(_OPTIONS))
        if unknown:
            raise _driver.error("VN000", f"unknown Milvus connection options {unknown}; known: {list(_OPTIONS)}")
        runtime = _runtime()
        from pymilvus import MilvusClient

        part = url[len(_PREFIX):]
        settings: dict[str, Any] = {}
        if options.get("database"):
            settings["db_name"] = str(options["database"])
        timeout = options.get("timeoutSeconds")
        if part.startswith(_LITE):
            if options.get("tokenEnv"):
                raise _driver.error("VN000", "Milvus Lite has no authentication; tokenEnv applies to a server URL")
            _check_lite()
            settings["uri"] = part[len(_LITE):]
        else:
            settings["uri"] = part
            # An unset variable means no token, as for the other drivers.
            token = env(str(options.get("tokenEnv") or DEFAULT_TOKEN_ENV))
            if token:
                settings["token"] = token

        def factory(**given: Any) -> Any:
            return MilvusClient(**given, timeout=None if timeout is None else float(timeout))

        # One attempt: the runtime's wait for a starting server is the generated program's behaviour, not connect's.
        client = runtime.connect(factory, timeout=0, **settings)
        return Session(True, client, client)

    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        _runtime()
        from pymilvus import MilvusClient

        if not isinstance(client, MilvusClient):
            raise _driver.error("VN004", f"a Milvus connection wraps a pymilvus.MilvusClient, not "
                                         f"{type(client).__module__}.{type(client).__qualname__}")
        if options:
            raise _driver.error("VN000", f"a wrapped Milvus connection takes no options, got {sorted(options)}")
        return Session(False, client, client, [])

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
        code = getattr(error, "code", None)
        message = str(error)  # kept verbatim: pymilvus's text carries the Milvus code and message
        lowered = message.lower()
        if isinstance(code, int) and _is_milvus_exception(error):
            vendor = str(int(code))
            if "should create connection first" in lowered or "closed channel" in lowered:
                return VendorFailure("VN001", True, vendor, message)
            if int(code) == 2 or "fail connecting" in lowered or "unavailable" in lowered:
                return VendorFailure("VN000", True, vendor, message)
            if "deadline exceeded" in lowered or "timed out" in lowered:
                return VendorFailure("VT000", True, vendor, message)
            if int(code) in _MISSING_CODES or _says_missing(lowered):
                return VendorFailure("VE003", False, vendor, message)
            if "already exist" in lowered or "duplicate" in lowered:
                return VendorFailure("VE002", False, vendor, message)
            if int(code) in _TRANSIENT_CODES or bool(getattr(error, "retriable", False)):
                return VendorFailure("VE001", True, vendor, message)
            return VendorFailure("VE000", False, vendor, message)
        status = _grpc_status(error)
        if status is not None:
            # pymilvus lets some gRPC errors through unwrapped (Milvus Lite answers UNIMPLEMENTED for the APIs it lacks)
            vendor = f"gRPC {status}"
            if status in ("UNAVAILABLE", "CANCELLED"):
                return VendorFailure("VN000", True, vendor, message)
            if status == "DEADLINE_EXCEEDED":
                return VendorFailure("VT000", True, vendor, message)
            if status == "NOT_FOUND":
                return VendorFailure("VE003", False, vendor, message)
            if status == "ALREADY_EXISTS":
                return VendorFailure("VE002", False, vendor, message)
            if status in ("RESOURCE_EXHAUSTED", "ABORTED"):
                return VendorFailure("VE001", True, vendor, message)
            return VendorFailure("VE000", False, vendor, message)
        if "already exist" in lowered:
            return VendorFailure("VE002", False, name, message)
        if isinstance(error, KeyError) or _says_missing(lowered):
            return VendorFailure("VE003", False, name, message)
        if isinstance(error, TimeoutError):
            return VendorFailure("VT000", True, name, message)
        return VendorFailure("VE000", False, name, message)

    def server_version(self, session: Session) -> str | None:
        """The version the instance reports: `get_server_version()` of a server (for example "v3.0.4"), and Milvus
        Lite's own ("milvus_lite-3.2.2"), which names the engine rather than a server (SPEC 7.1)."""
        version = session.client.get_server_version()
        return None if version is None else str(version)

    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        """A positive check of the client (SPEC 6.3, item 4): the instance lists its collections."""
        try:
            session.client.list_collections()
            return True
        except Exception:  # noqa: BLE001 - any failure means not valid
            return False

    def close(self, session: Session) -> None:
        runtime = _runtime()
        key = id(session.runtime_client)
        try:
            if session.owned:
                session.client.close()
        finally:
            runtime._endpoints.pop(key, None)
            runtime._server_versions.pop(key, None)


def _is_milvus_exception(error: BaseException) -> bool:
    return any(cls.__name__ == "MilvusException" and cls.__module__.startswith("pymilvus")
               for cls in type(error).__mro__)


def _grpc_status(error: BaseException) -> str | None:
    """The status name of a gRPC error (`grpc.RpcError` with `code()`), for example "UNIMPLEMENTED"."""
    if not any(cls.__name__ == "RpcError" and cls.__module__.startswith("grpc") for cls in type(error).__mro__):
        return None
    try:
        code = error.code()  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - an RpcError without a status
        return None
    return str(getattr(code, "name", code))


def _says_missing(lowered: str) -> bool:
    return any(words in lowered for words in ("not found", "does not exist", "doesn't exist", "not exist"))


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
    highlighted = bool(node.get("highlighted"))

    def candidate(row: Any) -> Candidate:
        fields = dict(row)
        # A search hit carries the key under "id" (runtime `hits`), a record of get/query/sample under the key field.
        first, second = ("id", key_field) if scored else (key_field, "id")
        key = fields.pop(first) if first in fields else fields.pop(second, None)
        score = fields.pop("score", None) if scored else None
        vectors = None
        if with_vectors:
            vectors = {name: fields.pop(name) for name in list(fields) if name in vector_names}
        # the runtime puts a highlighting statement's fragments under "highlight" (MAPPING.md note 12)
        highlight = fields.pop("highlight", None) if highlighted else None
        return Candidate(key, score, fields, vectors=vectors, highlight=highlight)

    if raw and all(isinstance(item, dict) and set(item) >= {"group", "hits"} for item in raw):
        return [{"group": item["group"], "hits": [candidate(hit) for hit in item["hits"]]} for item in raw]
    return [candidate(row) for row in raw]


driver = MilvusDriver()
"""The entry point object (`vecdsl.drivers`: `milvus = "vecdsl_driver_milvus:driver"`)."""
