"""vecdsl-driver-chroma: the VDBC 0.1 vendor driver for Chroma, a server over HTTP through chromadb-client.

The driver implements the Driver SPI of `vecdsl.spi` (SPEC 9.1). It runs the generated statement methods the core hands
it in each plan; it holds no mapping from vecDSL to Chroma requests. The generated runtime library
`vecdsl_chroma_runtime` ships in this distribution byte for byte as `vecdsl gen --target chroma --lang python` writes it
(the core refuses to load a program whose generated runtime differs, SPEC 9.1).

Where the driver adds code, and why (everything else is the generated code and its runtime):

| code | why |
|---|---|
| URL `vecdsl:chroma:<http or https URL>` and the options `tenant`, `database`, `tokenEnv`, `tokenHeader` | the generated program reads `VECDSL_CHROMA_URI` and `VECDSL_CHROMA_DATABASE` from the environment (tenant `default_tenant`); a VDBC connection takes the server from the URL, the tenant and database from the options, and a token from the variable `tokenEnv` names, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10) |
| `open` asks the server once for the tenant and database | the runtime's `connect` builds its SDK clients on first use; the driver builds the default database's client at once (chromadb-client checks the tenant and the database there), so an unreachable server or a missing database is a connection failure at `connect`, from one attempt |
| a subclass of the runtime's `Client` that sends headers | only when a token is set, or when a wrapped client has headers: the runtime's `Client` builds its `HttpClient` and `AdminClient` without headers (the open-source server has no authentication); the subclass builds the same clients with the header (`Authorization: Bearer <token>` or `X-Chroma-Token: <token>`), for a proxy or a server that checks a token |
| `wrap`: the runtime's `Client` over the application's `HttpClient` | the runtime's `Client` holds one SDK client per database; the application's client serves its own database and is never closed or changed; another database gets a client of the same server, tenant and headers |
| `close` of an owned connection closes the SDK clients | the runtime's `close` only forgets them; each chromadb-client client holds its own HTTP session until it is closed |
| hits: `id` and `score` taken out of each scored row; the key field out of each unscored row | the runtime returns `{"id": <key>, "score": ..., <output fields>}` per search hit and `{<key field>: <key>, <output fields>}` per record of `get`, `scroll` and `sample`; the SPI wants `{key, score, fields}` (SPEC 9.3) |
| `translate` | chromadb's `ChromaError` classes (by their status and name), httpx's transport errors and the runtime's own errors to VDBC codes, the message and the exception unchanged (SPEC 8.3) |
| `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |

Not offered: cancellation (`features().cancel` false: Chroma has no operation that stops a running request, and the
synchronous chromadb-client call cannot be interrupted from another thread) and a vendor-enforced statement timeout
(`features().timeout` is "core": the core stops waiting at the deadline, raises VT000 and lets the call finish in the
background before the connection runs anything else). chromadb-client 1.5 sets no HTTP timeout at all (its httpx
session has `timeout=None`), so Chroma offers nothing the driver could pass on; there is no `timeoutSeconds` option.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

from vecdsl import _driver, spi, vdbc
from vecdsl._driver import Candidate, Descriptor, Session, VendorFailure

__version__ = "0.1.0"

VENDOR = "chroma"
SDK_PACKAGE = "chromadb-client"
SUPPORTED = "chromadb-client>=1.5.9,<1.6"
"""The range the generated Python code pins (requirements.txt and `vecdsl_chroma_runtime.requirement()`)."""
DEFAULT_TENANT = "default_tenant"
DEFAULT_DATABASE = "default_database"
DEFAULT_TOKEN_ENV = "VECDSL_CHROMA_TOKEN"
"""The variable the driver reads a token from; `tokenEnv` names another one. The generated programs send no token."""
TOKEN_HEADERS = ("Authorization", "X-Chroma-Token")
"""The two headers Chroma's token authentication reads (`chroma_auth_token_transport_header`)."""
_PREFIX = "vecdsl:chroma:"
_OPTIONS = ("tenant", "database", "tokenEnv", "tokenHeader")
_SUBCLASSES: dict[int, type] = {}


def _runtime() -> ModuleType:
    """The runtime library; it checks the installed SDK when it is imported (`check_sdk`), which is VN003 here."""
    try:
        import vecdsl_chroma_runtime as runtime
    except ImportError as error:
        if "is not supported" in str(error) or "is not installed" in str(error):
            raise _driver.error("VN003", f"{error} (the driver supports {SUPPORTED})", error) from error
        raise
    _driver.use_env(runtime)
    module: ModuleType = runtime
    return module


def _with_headers(runtime: ModuleType) -> type:
    """The runtime's `Client` with headers on every SDK client it builds (one class per runtime module)."""
    known = _SUBCLASSES.get(id(runtime))
    if known is not None:
        return known
    import chromadb
    from chromadb.config import Settings

    base: type = runtime.Client

    class HeaderClient(base):  # type: ignore[misc]
        """`vecdsl_chroma_runtime.Client`, whose SDK clients send `headers` (the runtime's own send none)."""

        headers: dict[str, str]
        host: str
        port: int
        ssl: bool
        tenant: str
        database: str
        _clients: dict[str, Any]
        _admin: Any

        def db(self, database: str | None = None) -> Any:
            name = database or self.database
            if name not in self._clients:
                self._clients[name] = chromadb.HttpClient(host=self.host, port=self.port, ssl=self.ssl,
                                                          headers=dict(self.headers), tenant=self.tenant, database=name)
            return self._clients[name]

        def admin(self) -> Any:
            if self._admin is None:
                self._admin = chromadb.AdminClient(Settings(
                    chroma_api_impl="chromadb.api.fastapi.FastAPI", chroma_server_host=self.host,
                    chroma_server_http_port=self.port, chroma_server_ssl_enabled=self.ssl,
                    chroma_server_headers=dict(self.headers)))
            return self._admin

    _SUBCLASSES[id(runtime)] = HeaderClient
    return HeaderClient


def _client(runtime: ModuleType, uri: str, tenant: str, database: str, headers: Mapping[str, str]) -> Any:
    if not headers:
        return runtime.connect(uri, tenant=tenant, database=database)
    client = _with_headers(runtime)(uri, tenant, database)
    client.headers = dict(headers)
    return client


def _uri_of(settings: Any) -> str:
    scheme = "https" if getattr(settings, "chroma_server_ssl_enabled", False) else "http"
    return f"{scheme}://{settings.chroma_server_host}:{settings.chroma_server_http_port}"


class ChromaDriver:
    """The Chroma driver. One instance per process, shared by every connection."""

    def descriptor(self) -> Descriptor:
        return Descriptor(VENDOR, __version__, _driver.sdk_info(SDK_PACKAGE, SUPPORTED),
                          vdbc_version="0.1", vecdsl_range=">=1.0,<2.0")

    def features(self) -> vdbc.DriverFeatures:
        return _driver.features(cancel=False, timeout="core", windowed_totals=False, session_settings=())

    def accepts(self, url: str) -> bool:
        part = url[len(_PREFIX):] if url.startswith(_PREFIX) else ""
        return part.startswith(("http://", "https://")) and len(part.split("//", 1)[1]) > 0

    def open(self, url: str, options: Mapping[str, Any], env: Callable[[str], str | None]) -> Session:
        if not self.accepts(url):
            raise _driver.error("VN000", f"not a Chroma URL: {url!r} (vecdsl:chroma:http://<host>:8000)")
        unknown = sorted(set(options) - set(_OPTIONS))
        if unknown:
            raise _driver.error("VN000", f"unknown Chroma connection options {unknown}; known: {list(_OPTIONS)}")
        part = url[len(_PREFIX):]
        if "@" in (urlsplit(part).netloc or ""):
            raise _driver.error("VN000", "the server URL must not contain user information; name the token's "
                                         "variable in the option tokenEnv")
        header = str(options.get("tokenHeader") or TOKEN_HEADERS[0])
        if header not in TOKEN_HEADERS:
            raise _driver.error("VN000", f"tokenHeader must be one of {list(TOKEN_HEADERS)}, got {header!r}")
        runtime = _runtime()
        # An unset variable means no token, as for the other drivers; the generated programs send none.
        token = env(str(options.get("tokenEnv") or DEFAULT_TOKEN_ENV))
        headers = {} if not token else {header: f"Bearer {token}" if header == "Authorization" else token}
        client = _client(runtime, part, str(options.get("tenant") or DEFAULT_TENANT),
                         str(options.get("database") or DEFAULT_DATABASE), headers)
        # One request (chromadb-client checks the tenant and the database when it builds the client): a refused or
        # unreachable server, or a missing tenant or database, fails here and is translated by the core. That SDK
        # client is the connection's vendor client (`unwrap()`).
        return Session(True, client.db(), client)

    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        runtime = _runtime()
        from chromadb.api import ClientAPI

        if not isinstance(client, ClientAPI) or not str(getattr(client.get_settings(), "chroma_api_impl", "")).endswith(
                "FastAPI"):
            raise _driver.error("VN004", f"a Chroma connection wraps a chromadb HttpClient (chromadb.api.ClientAPI "
                                         f"over HTTP), not {type(client).__module__}.{type(client).__qualname__}")
        if options:
            raise _driver.error("VN000", f"a wrapped Chroma connection takes no options, got {sorted(options)}")
        settings = client.get_settings()
        adopted = _client(runtime, _uri_of(settings), client.tenant, client.database,
                          dict(getattr(settings, "chroma_server_headers", None) or {}))
        adopted._clients[client.database] = client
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
        message = str(error)
        lowered = message.lower()
        name = type(error).__name__
        chroma = _chroma_error(error)
        if chroma is not None:
            status = _status(chroma)
            kind = _kind(chroma)
            code = f"HTTP {status} {kind}" if status is not None else kind
            if kind == "NotFoundError" or status == 404:
                return VendorFailure("VE003", False, code, message)
            if kind in ("UniqueConstraintError", "IDAlreadyExists") or status == 409:
                return VendorFailure("VE002", False, code, message)
            if kind == "RateLimitError" or status in (429, 502, 503, 504):
                return VendorFailure("VE001", True, code, message)
            if kind in ("AuthorizationError", "AuthError") or status in (401, 403):
                return VendorFailure("VN000", True, code, message)
            if "does not exist" in lowered or "not found" in lowered:
                return VendorFailure("VE003", False, code, message)
            if "already exists" in lowered:
                return VendorFailure("VE002", False, code, message)
            return VendorFailure("VE000", False, code, message)
        transport = _transport(error)
        if transport is not None:
            kind_name = type(transport).__name__
            names = {klass.__name__ for klass in type(transport).__mro__}
            text = message or str(transport)
            if "ConnectTimeout" in names:
                # no connection within the time the OS allowed: a connect timeout (SPEC 8.2), whatever the OS did
                # with the attempt (Windows lets a closed local port time out after about 2 s, Linux refuses at once)
                return VendorFailure("VT001", True, kind_name, text)
            if names & {"ReadTimeout", "WriteTimeout", "PoolTimeout"}:
                return VendorFailure("VT000", True, kind_name, text)
            return VendorFailure("VN000", True, kind_name, text)
        if "already exists" in lowered:
            return VendorFailure("VE002", False, name, message)
        if isinstance(error, KeyError) or "does not exist" in lowered or "not found" in lowered:
            return VendorFailure("VE003", False, name, message)
        return VendorFailure("VE000", False, name, message)

    def server_version(self, session: Session) -> str | None:
        """The server's version (`GET /api/v2/version`), for example "1.5.9"."""
        version = session.runtime_client.db().get_version()
        return None if version is None else str(version)

    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        """A positive check of the client (SPEC 6.3, item 4): the connection's SDK client is not closed (chromadb-client
        marks a closed client but keeps answering on it) and the server answers its heartbeat."""
        try:
            if getattr(session.client, "_closed", False):
                return False
            session.client.heartbeat()
            return True
        except Exception:  # noqa: BLE001 - any failure means not valid
            return False

    def close(self, session: Session) -> None:
        """Closes every SDK client the connection's runtime client built (each holds its own HTTP session); the
        application's client of a wrapped connection is left open."""
        clients = [client for client in session.runtime_client._clients.values()
                   if session.owned or client is not session.client]
        session.runtime_client.close()
        for client in clients:
            client.close()


def _causes(error: BaseException) -> list[BaseException]:
    found: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and all(current is not seen for seen in found) and len(found) < 8:
        found.append(current)
        current = current.__cause__ or current.__context__
    return found


def _chroma_error(error: BaseException) -> BaseException | None:
    """chromadb's `ChromaError` behind the error (by class name, so that a test can use a stand-in)."""
    for item in _causes(error):
        if any(klass.__name__ == "ChromaError" for klass in type(item).__mro__):
            return item
    return None


def _status(error: Any) -> int | None:
    try:
        status = error.code()
    except Exception:  # noqa: BLE001 - a ChromaError without a usable code
        return None
    return status if isinstance(status, int) else None


def _kind(error: Any) -> str:
    try:
        return str(type(error).name())
    except Exception:  # noqa: BLE001 - the base class's name() is abstract
        return type(error).__name__


def _transport(error: BaseException) -> BaseException | None:
    """httpx's transport error behind the error (`ConnectError`, `ConnectTimeout`, `ReadTimeout`, ...), by class name, so
    that the driver does not import httpx itself."""
    for item in _causes(error):
        if any(klass.__name__ == "TransportError" for klass in type(item).__mro__):
            return item
    return None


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
        # A search hit carries the key under "id" (runtime `_hits`), a record of get/scroll/sample under the key field.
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


driver = ChromaDriver()
"""The entry point object (`vecdsl.drivers`: `chroma = "vecdsl_driver_chroma:driver"`)."""
