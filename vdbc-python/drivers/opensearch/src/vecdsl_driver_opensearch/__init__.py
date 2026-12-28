"""vecdsl-driver-opensearch: the VDBC 0.1 vendor driver for OpenSearch, through the official `opensearch-py` client.

The driver implements the Driver SPI of `vecdsl.spi` (SPEC 9.1). It runs the generated statement methods the core hands
it in each plan; it holds no mapping from vecDSL to OpenSearch requests (the generator builds every request body). The
generated runtime library `vecdsl_opensearch_runtime` and the shared result-shape module `vecdsl_shapes` it imports ship
in this distribution byte for byte as `vecdsl gen --target opensearch --lang python` writes them (the core refuses to
load a program whose generated runtime differs, SPEC 9.1).

OpenSearch is a fork of Elasticsearch 7.10; the driver follows the design of vecdsl-driver-elasticsearch
and shares no code with it.

Where the driver adds code, and why (everything else is the generated code and its runtime):

| code | why |
|---|---|
| URL `vecdsl:opensearch:<http or https URL>` and the options `user`, `passwordEnv`, `timeoutSeconds` | the generated program reads `VECDSL_OPENSEARCH_URL`, the user from `VECDSL_OPENSEARCH_USER` (default `admin`) and the password from `VECDSL_OPENSEARCH_PASSWORD`; a VDBC connection takes the server from the URL and the credential from the variable the option names, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10) |
| the runtime's `Client` built without its constructor | the runtime's constructor reads the password from `os.environ` itself and refuses an unset variable; the driver reads the credential through the resolver, connects without one when the variable is unset, and builds the `OpenSearch` client with the runtime's own settings (`timeout`, no retries) |
| `wrap`: the runtime's `Client` built over the application's `OpenSearch` client | the runtime has no constructor that adopts a client; nothing is changed on the application's client (no session settings) |
| hits: the key field, `score`, `highlight` and `explanation` taken out of each record | the runtime returns one record per hit with the key, `score` (canonical) and the source fields side by side, and a search's highlight and explanation as members (also after the shared result-shape module, which projects the same record); the SPI wants `{key, score, fields, highlight, explanation}` (SPEC 9.3) |
| `translate` | the runtime's `OpenSearchFailure` (and the client's `TransportError` behind it) to VDBC codes by HTTP status and error type; the message, `HTTP <status> <error type>` and the exception unchanged (SPEC 8.3) |
| `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |
| `isValid` reads the client's closed mark | opensearch-py's `close()` drops the connection pools and the next request builds them again, so a closed client would still answer; a client whose every connection has no pool was closed (SPEC 6.3, item 4) |

Not offered: cancellation (`features().cancel` false: the synchronous client cannot stop its own request from another
thread, and the generated runtime does not run its requests as tasks, which is what OpenSearch's task cancellation API
stops) and a vendor-enforced statement timeout (`features().timeout` is "core"). What OpenSearch offers is the client's
`timeout` per request (`timeoutSeconds`, 30 s as in the generated programs), which bounds each request of a statement,
not the statement.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

from vecdsl import _driver, spi, vdbc
from vecdsl._driver import Candidate, Descriptor, Session, VendorFailure

__version__ = "0.1.0"

VENDOR = "opensearch"
SDK_PACKAGE = "opensearch-py"
SUPPORTED = "opensearch-py>=3.2.0,<3.3"
"""The range the generated Python code pins (requirements.txt and `vecdsl_opensearch_runtime.requirement()`)."""
DEFAULT_USER = "admin"
"""The user of the generated programs (the security plugin's demo configuration)."""
DEFAULT_USER_ENV = "VECDSL_OPENSEARCH_USER"
"""The variable the generated programs read a user name from before they fall back to `admin`."""
DEFAULT_PASSWORD_ENV = "VECDSL_OPENSEARCH_PASSWORD"
"""The variable the generated programs (and the compose file) read the password of the user from."""
DEFAULT_TIMEOUT_SECONDS = 30.0
"""The request timeout the generated programs use (`timeout_seconds` of their `connect`)."""
_PREFIX = "vecdsl:opensearch:"
_OPTIONS = ("user", "passwordEnv", "timeoutSeconds")
_CONFLICT_TYPES = ("resource_already_exists_exception", "version_conflict_engine_exception")
_MISSING_TYPES = ("index_not_found_exception", "resource_not_found_exception", "alias_not_found_exception")


def _runtime() -> ModuleType:
    """The runtime library; it checks the installed SDK when it is imported (`check_sdk`), which is VN003 here."""
    try:
        import vecdsl_opensearch_runtime as runtime
    except ImportError as error:
        if "is not supported" in str(error) or "is not installed" in str(error):
            raise _driver.error("VN003", f"{error} (the driver supports {SUPPORTED})", error) from error
        raise
    _driver.use_env(runtime)
    module: ModuleType = runtime
    return module


def _adopt(runtime: ModuleType, client: Any, url: str, timeout: float) -> Any:
    """A runtime `Client` over an `OpenSearch` client (the runtime's constructor would read the environment)."""
    adopted = runtime.Client.__new__(runtime.Client)
    adopted.url = url
    adopted.timeout = timeout
    adopted.os = client
    return adopted


def _url_of(client: Any) -> str:
    try:
        connection = client.transport.connection_pool.connections[0]
        return str(connection.host)
    except Exception:  # noqa: BLE001 - only used in the runtime's messages
        return "the application's OpenSearch client"


class OpenSearchDriver:
    """The OpenSearch driver. One instance per process, shared by every connection."""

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
            raise _driver.error("VN000", f"not an OpenSearch URL: {url!r} (vecdsl:opensearch:http://<host>:9200)")
        unknown = sorted(set(options) - set(_OPTIONS))
        if unknown:
            raise _driver.error("VN000", f"unknown OpenSearch connection options {unknown}; known: {list(_OPTIONS)}")
        part = url[len(_PREFIX):]
        if "@" in (urlsplit(part).netloc or ""):
            raise _driver.error("VN000", "the server URL must not contain user information; name the user in the "
                                         "option user and the password's variable in passwordEnv")
        runtime = _runtime()
        from opensearchpy import OpenSearch

        value = options.get("timeoutSeconds")
        timeout = DEFAULT_TIMEOUT_SECONDS if value is None else float(value)
        settings: dict[str, Any] = {"timeout": timeout, "max_retries": 0, "retry_on_timeout": False}
        # The user from the option, else the variable the generated programs read, else admin; the password from the
        # variable passwordEnv names. An unset password variable means no credential, where the runtime would
        # refuse to start.
        password = env(str(options.get("passwordEnv") or DEFAULT_PASSWORD_ENV))
        if password is not None:
            user = options.get("user") or env(DEFAULT_USER_ENV) or DEFAULT_USER
            settings["http_auth"] = (str(user), password)
        client = OpenSearch(hosts=[part], **settings)
        return Session(True, client, _adopt(runtime, client, part, timeout))

    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        runtime = _runtime()
        from opensearchpy import OpenSearch

        if not isinstance(client, OpenSearch):
            raise _driver.error("VN004", f"an OpenSearch connection wraps an opensearchpy.OpenSearch, not "
                                         f"{type(client).__module__}.{type(client).__qualname__}")
        if options:
            raise _driver.error("VN000", f"a wrapped OpenSearch connection takes no options, got {sorted(options)}")
        return Session(False, client, _adopt(runtime, client, _url_of(client), DEFAULT_TIMEOUT_SECONDS), [])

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
        transport = _transport_error(error)
        if transport is not None:
            name = type(transport).__name__
            if name == "ConnectionTimeout":
                return VendorFailure("VT000", True, "ConnectionTimeout", message)
            if any(cls.__name__ == "ConnectionError" for cls in type(transport).__mro__):
                if "closed" in message.lower():
                    return VendorFailure("VN001", True, name, message)
                return VendorFailure("VN000", True, name, message)
            status = transport.status_code if isinstance(transport.status_code, int) else None
            kind = _error_type(transport)
            code = f"HTTP {status}" + (f" {kind}" if kind else "") if status is not None else name
            if status == 404 or kind in _MISSING_TYPES:
                return VendorFailure("VE003", False, code, message)
            if status == 409 or kind in _CONFLICT_TYPES:
                return VendorFailure("VE002", False, code, message)
            if status in (429, 502, 503, 504):
                return VendorFailure("VE001", True, code, message)
            if status == 408:
                return VendorFailure("VT000", True, code, message)
            if status in (401, 403):
                return VendorFailure("VN000", True, code, message)
            return VendorFailure("VE000", False, code, message)
        name = type(error).__name__
        lowered = message.lower()
        if isinstance(error, TimeoutError):
            return VendorFailure("VT000", True, name, message)
        if "already exist" in lowered:
            return VendorFailure("VE002", False, name, message)
        if isinstance(error, KeyError) or "not found" in lowered or "no such index" in lowered:
            return VendorFailure("VE003", False, name, message)
        return VendorFailure("VE000", False, name, message)

    def server_version(self, session: Session) -> str | None:
        """The server's version (`GET /`, `version.number`), for example "3.9.0"."""
        info = session.client.info()
        version = info.get("version", {}).get("number") if isinstance(info, dict) else None
        return None if version is None else str(version)

    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        """A positive check of the client (SPEC 6.3, item 4): the client is not closed, and the server answers `GET /`.

        opensearch-py's `close()` is not terminal: it drops the connection pools, and the next request builds them again.
        So a client the application closed would answer `GET /` here; its own mark (every connection without a pool)
        decides first."""
        if _closed(session.client):
            return False
        try:
            session.client.info()
            return True
        except Exception:  # noqa: BLE001 - any failure means not valid
            return False

    def close(self, session: Session) -> None:
        if session.owned:
            session.client.close()


def _closed(client: Any) -> bool:
    """Whether `close()` ran on the client: opensearch-py's urllib3 connections set their pool to None (and build a new
    one on the next request)."""
    try:
        connections = list(client.transport.connection_pool.connections)
    except Exception:  # noqa: BLE001 - a client without the usual transport has no mark to read
        return False
    return bool(connections) and all(hasattr(c, "pool") and c.pool is None for c in connections)


def _causes(error: BaseException) -> list[BaseException]:
    found: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and current not in found and len(found) < 8:
        found.append(current)
        current = current.__cause__ or current.__context__
    return found


def _transport_error(error: BaseException) -> Any:
    """The client's `TransportError` behind the error (the runtime raises `OpenSearchFailure` from it), if any."""
    for item in _causes(error):
        if any(cls.__name__ == "TransportError" for cls in type(item).__mro__):
            return item
    return None


def _error_type(transport: Any) -> str | None:
    """OpenSearch's error type: the first root cause's `type` in the answer, else the client's `error` text."""
    body = getattr(transport, "info", None)
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        error = body["error"]
        causes = error.get("root_cause") or []
        first = causes[0] if causes and isinstance(causes[0], dict) else error
        kind = first.get("type") or error.get("type")
        return str(kind) if kind else None
    text = getattr(transport, "error", None)
    return text if isinstance(text, str) and text and " " not in text else None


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
        # The IR's `highlighted` (fields to highlight) and `explain` (a boolean) ask for the two members.
        highlight = fields.pop("highlight", None) if node.get("highlighted") else None
        explanation = fields.pop("explanation", None) if node.get("explain") else None
        vectors = None
        if with_vectors:
            vectors = {name: fields.pop(name) for name in list(fields) if name in vector_names}
        return Candidate(key, score, fields, vectors=vectors, highlight=highlight, explanation=explanation)

    if raw and all(isinstance(item, dict) and set(item) >= {"group", "hits"} for item in raw):
        return [{"group": item["group"], "hits": [candidate(hit) for hit in item["hits"]]} for item in raw]
    return [candidate(row) for row in raw]


driver = OpenSearchDriver()
"""The entry point object (`vecdsl.drivers`: `opensearch = "vecdsl_driver_opensearch:driver"`)."""
