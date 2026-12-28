"""vecdsl-driver-qdrant: the VDBC 0.1 vendor driver for Qdrant (a server over REST, or qdrant-client's local mode).

The driver implements the Driver SPI of `vecdsl.spi` (SPEC 9.1). It runs the generated statement methods the core hands
it in each plan; it holds no mapping from vecDSL to Qdrant requests. The generated runtime library
`vecdsl_qdrant_runtime` ships in this distribution byte for byte as `vecdsl gen --target qdrant --lang python` writes it
(the core refuses to load a program whose generated runtime differs, SPEC 9.1).

Where the driver adds code, and why (everything else is the generated code and its runtime):

| code | why |
|---|---|
| URL `vecdsl:qdrant:<http or https URL>`, `vecdsl:qdrant::memory:`, `vecdsl:qdrant:local:<folder>` and the options `apiKeyEnv`, `timeoutSeconds` | the generated program reads `VECDSL_QDRANT_URI` and `VECDSL_QDRANT_API_KEY` from the environment; a VDBC connection takes the endpoint from the URL and the key from the variable `apiKeyEnv` names, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10) |
| the two local-mode URLs | qdrant-client runs Qdrant's API in the Python process (`QdrantClient(location=":memory:")` or `path=`); the runtime's `connect` builds only the REST client, so the driver builds this one (the runtime's `Client` is `QdrantClient` either way) |
| `wrap`: the application's `QdrantClient` used as the runtime's client | the runtime's `Client` is `QdrantClient`; nothing is changed on it (no session settings) |
| hits: `id` and `score` taken out of each scored row; the key field out of each unscored row | the runtime returns `{"id": <key>, "score": ..., <output fields>}` per search hit and `{<key field>: <key>, <output fields>}` per record of `get`, `scroll` and `sample`; the SPI wants `{key, score, fields}` (SPEC 9.3) |
| `translate` | qdrant-client's exceptions to VDBC codes, the message, the HTTP status and the exception unchanged (SPEC 8.3) |
| `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |

Not offered: cancellation (`features().cancel` false: a Qdrant request cannot be stopped from the client, the server
has no cancel operation, and the synchronous qdrant-client call cannot be interrupted) and a vendor-enforced statement
timeout (`features().timeout` is "core": the core stops waiting at the deadline, raises VT000 and lets the call finish
in the background before the connection runs anything else). What Qdrant does offer is the client's per-request HTTP
timeout (`timeoutSeconds`, qdrant-client's `timeout`), which bounds each request of a statement, not the statement.
A request that gets no connection within it is a connect timeout, VT001; one that times out on its connection is
VT000; a refused connection is VN000 (SPEC 8.2).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import ModuleType
from typing import Any

from vecdsl import _driver, spi, vdbc
from vecdsl._driver import Candidate, Descriptor, Session, VendorFailure

__version__ = "0.1.0"

VENDOR = "qdrant"
SDK_PACKAGE = "qdrant-client"
SUPPORTED = "qdrant-client>=1.20.0,<1.21"
"""The range the generated Python code pins (requirements.txt and `vecdsl_qdrant_runtime.requirement()`)."""
DEFAULT_API_KEY_ENV = "VECDSL_QDRANT_API_KEY"
"""The variable the generated programs read the API key from; `apiKeyEnv` names another one."""
_PREFIX = "vecdsl:qdrant:"
_LOCAL = "local:"
_OPTIONS = ("apiKeyEnv", "timeoutSeconds")


def _runtime() -> ModuleType:
    """The runtime library; it checks the installed SDK when it is imported (`check_sdk`), which is VN003 here."""
    try:
        import vecdsl_qdrant_runtime as runtime
    except ImportError as error:
        if "is not supported" in str(error) or "is not installed" in str(error):
            raise _driver.error("VN003", f"{error} (the driver supports {SUPPORTED})", error) from error
        raise
    _driver.use_env(runtime)
    module: ModuleType = runtime
    return module


def _is_local(client: Any) -> bool:
    """True for qdrant-client's local mode (`QdrantLocal` behind the client), false for a server client."""
    return type(getattr(client, "_client", None)).__name__ == "QdrantLocal"


class QdrantDriver:
    """The Qdrant driver. One instance per process, shared by every connection."""

    def descriptor(self) -> Descriptor:
        return Descriptor(VENDOR, __version__, _driver.sdk_info(SDK_PACKAGE, SUPPORTED),
                          vdbc_version="0.1", vecdsl_range=">=1.0,<2.0")

    def features(self) -> vdbc.DriverFeatures:
        return _driver.features(cancel=False, timeout="core", windowed_totals=False, session_settings=())

    def accepts(self, url: str) -> bool:
        part = url[len(_PREFIX):] if url.startswith(_PREFIX) else ""
        return part == ":memory:" or part.startswith(("http://", "https://")) or (
            part.startswith(_LOCAL) and len(part) > len(_LOCAL))

    def open(self, url: str, options: Mapping[str, Any], env: Callable[[str], str | None]) -> Session:
        if not self.accepts(url):
            raise _driver.error("VN000", f"not a Qdrant URL: {url!r} (vecdsl:qdrant:http://<host>:6333, "
                                         "vecdsl:qdrant::memory: or vecdsl:qdrant:local:<folder>)")
        unknown = sorted(set(options) - set(_OPTIONS))
        if unknown:
            raise _driver.error("VN000", f"unknown Qdrant connection options {unknown}; known: {list(_OPTIONS)}")
        runtime = _runtime()
        part = url[len(_PREFIX):]
        timeout = options.get("timeoutSeconds")
        if part == ":memory:" or part.startswith(_LOCAL):
            from qdrant_client import QdrantClient

            if options.get("apiKeyEnv"):
                raise _driver.error("VN000", "qdrant-client's local mode has no API key; apiKeyEnv applies to a "
                                             "server URL")
            client = QdrantClient(location=":memory:") if part == ":memory:" else QdrantClient(
                path=part[len(_LOCAL):])
        else:
            # An unset variable means no key, as in the generated programs (`os.environ.get`).
            api_key = env(str(options.get("apiKeyEnv") or DEFAULT_API_KEY_ENV))
            client = runtime.connect(part, api_key=api_key, timeout=None if timeout is None else float(timeout))
        return Session(True, client, client)

    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        _runtime()
        from qdrant_client import QdrantClient

        if not isinstance(client, QdrantClient):
            raise _driver.error("VN004", f"a Qdrant connection wraps a qdrant_client.QdrantClient, not "
                                         f"{type(client).__module__}.{type(client).__qualname__}")
        if options:
            raise _driver.error("VN000", f"a wrapped Qdrant connection takes no options, got {sorted(options)}")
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
        message = str(error)
        lowered = message.lower()
        status = getattr(error, "status_code", None)
        if isinstance(status, int):
            code = f"HTTP {status}"
            if status == 404:
                return VendorFailure("VE003", False, code, message)
            if status == 409 or (status == 400 and "already exists" in lowered):
                return VendorFailure("VE002", False, code, message)
            if status in (429, 502, 503, 504):
                return VendorFailure("VE001", True, code, message)
            if status in (408,):
                return VendorFailure("VT000", True, code, message)
            return VendorFailure("VE000", False, code, message)
        timeout = _timeout_kind(error)
        if timeout == "connect":
            # no connection within qdrant-client's timeout: a connect timeout (SPEC 8.2), whatever the OS did with
            # the connection attempt (Windows lets a connection to a closed port time out, Linux refuses it at once)
            return VendorFailure("VT001", True, _source_name(error), message or str(_source(error)))
        if timeout == "statement":
            return VendorFailure("VT000", True, _source_name(error), message or str(_source(error)))
        if name == "ResponseHandlingException":
            if "client has been closed" in lowered:
                return VendorFailure("VN001", True, name, message)
            if "timed out" in lowered or "timeout" in lowered:
                return VendorFailure("VT000", True, name, message)
            return VendorFailure("VN000", True, name, message)
        if "already exists" in lowered:
            return VendorFailure("VE002", False, name, message)
        if isinstance(error, KeyError) or "not found" in lowered or "does not exist" in lowered:
            return VendorFailure("VE003", False, name, message)
        if "instance is closed" in lowered:
            return VendorFailure("VN001", True, name, message)
        return VendorFailure("VE000", False, name, message)

    def server_version(self, session: Session) -> str | None:
        """The server's version (`GET /`); None in local mode, where the SDK is the database (SPEC 7.1)."""
        if _is_local(session.client):
            return None
        version = session.client.info().version
        return None if version is None else str(version)

    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        """A positive check of the client (SPEC 6.3, item 4): the server (or the local instance) lists collections."""
        try:
            session.client.get_collections()
            return True
        except Exception:  # noqa: BLE001 - any failure means not valid
            return False

    def close(self, session: Session) -> None:
        if session.owned:
            session.client.close()


_CONNECT_TIMEOUTS = frozenset({"ConnectTimeout"})
_REQUEST_TIMEOUTS = frozenset({"ReadTimeout", "WriteTimeout", "PoolTimeout", "TimeoutException"})


def _chain(error: BaseException) -> list[BaseException]:
    """The error, the exception qdrant-client wrapped (`ResponseHandlingException.source`) and their causes."""
    seen: list[BaseException] = []
    pending: list[BaseException | None] = [error]
    while pending and len(seen) < 8:
        current = pending.pop(0)
        if current is None or any(current is s for s in seen):
            continue
        seen.append(current)
        source = getattr(current, "source", None)
        pending += [source if isinstance(source, BaseException) else None, current.__cause__, current.__context__]
    return seen


def _timeout_kind(error: BaseException) -> str | None:
    """"connect" when no connection was made within the client's timeout (httpx `ConnectTimeout`), "statement" when a
    request on a connection timed out (`ReadTimeout`, `WriteTimeout`, `PoolTimeout`), else None. By class name, so
    that the driver does not import httpx itself."""
    for item in _chain(error):
        names = {klass.__name__ for klass in type(item).__mro__}
        if names & _CONNECT_TIMEOUTS:
            return "connect"
        if names & _REQUEST_TIMEOUTS:
            return "statement"
    return None


def _source(error: BaseException) -> BaseException:
    source = getattr(error, "source", None)
    return source if isinstance(source, BaseException) else error


def _source_name(error: BaseException) -> str:
    """The vendor code of a timeout: qdrant-client's exception with the httpx exception it wraps."""
    source = _source(error)
    return type(error).__name__ if source is error else f"{type(error).__name__} ({type(source).__name__})"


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
        # A search hit carries the key under "id" (runtime `_hit`), a record of get/scroll/sample under the key field.
        first, second = ("id", key_field) if scored else (key_field, "id")
        key = fields.pop(first) if first in fields else fields.pop(second, None)
        score = fields.pop("score", None) if scored else None
        vectors = None
        if with_vectors:
            vectors = {name: fields.pop(name) for name in list(fields) if name in vector_names}
        return Candidate(key, score, fields, vectors=vectors)

    if raw and all(isinstance(item, dict) and set(item) >= {"group", "hits"} for item in raw):
        return [{"group": item["group"], "hits": [candidate(hit) for hit in item["hits"]]} for item in raw]
    return [candidate(row) for row in raw]


driver = QdrantDriver()
"""The entry point object (`vecdsl.drivers`: `qdrant = "vecdsl_driver_qdrant:driver"`)."""
