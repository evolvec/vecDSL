"""vecdsl-driver-elasticsearch: the VDBC 0.1 vendor driver for Elasticsearch, through the official `elasticsearch` client.

The driver implements the Driver SPI of `vecdsl.spi` (SPEC 9.1). It runs the generated statement methods the core hands
it in each plan; it holds no mapping from vecDSL to Elasticsearch requests (the generator builds every request body).
The generated runtime library `vecdsl_elasticsearch_runtime` ships in this distribution byte for byte as
`vecdsl gen --target elasticsearch --lang python` writes it (the core refuses to load a program whose generated runtime
differs, SPEC 9.1).

Where the driver adds code, and why (everything else is the generated code and its runtime):

| code | why |
|---|---|
| URL `vecdsl:elasticsearch:<http or https URL>` and the options `user`, `passwordEnv`, `apiKeyEnv`, `timeoutSeconds` | the generated program reads `VECDSL_ELASTICSEARCH_URL` and the password of user `elastic` from `VECDSL_ELASTICSEARCH_PASSWORD`; a VDBC connection takes the server from the URL and the credential from the variables the options name, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10) |
| the runtime's `Client` built without its constructor | the runtime's constructor reads the password from `os.environ` itself and refuses an unset variable; the driver reads the credential through the resolver, connects without one when the variable is unset (as the other drivers), and builds the `Elasticsearch` client with the runtime's own settings (`request_timeout`, no retries) |
| `wrap`: the runtime's `Client` built over the application's `Elasticsearch` client | the runtime has no constructor that adopts a client; nothing is changed on the application's client (no session settings) |
| hits: the key field, `score`, `highlight` and `explanation` taken out of each record | the runtime returns one record per hit with the key, `score` (canonical) and the source fields side by side, and a search's highlight and explanation as members; the SPI wants `{key, score, fields, highlight, explanation}` (SPEC 9.3) |
| `translate` | the runtime's `ElasticsearchFailure` (and the client's `ApiError` behind it) to VDBC codes by HTTP status and error type; the message, the status with the error type and the exception unchanged (SPEC 8.3) |
| `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |

Not offered: cancellation (`features().cancel` false: the synchronous client cannot stop its own request from another
thread, and the generated runtime does not run its requests as tasks, which is what Elasticsearch's task cancellation
API stops) and a vendor-enforced statement timeout (`features().timeout` is "core": the core stops waiting at the
deadline, raises VT000 and lets the call finish in the background before the connection runs anything else). What
Elasticsearch offers is the client's `request_timeout` per request (`timeoutSeconds`, 30 s as in the generated
programs), which bounds each request of a statement, not the statement.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

from vecdsl import _driver, spi, vdbc
from vecdsl._driver import Candidate, Descriptor, Session, VendorFailure

__version__ = "0.1.0"

VENDOR = "elasticsearch"
SDK_PACKAGE = "elasticsearch"
SUPPORTED = "elasticsearch>=9.5.1,<9.6"
"""The range the generated Python code pins (requirements.txt and `vecdsl_elasticsearch_runtime.requirement()`)."""
DEFAULT_USER = "elastic"
DEFAULT_PASSWORD_ENV = "VECDSL_ELASTICSEARCH_PASSWORD"
"""The variable the generated programs read the password of user `elastic` from; `passwordEnv` names another one."""
DEFAULT_API_KEY_ENV = "VECDSL_ELASTICSEARCH_API_KEY"
"""The variable the driver reads an API key from; when it is set, the key is used instead of user and password (as the
runtime does with its `api_key_variable`)."""
DEFAULT_TIMEOUT_SECONDS = 30.0
"""The request timeout the generated programs use (`timeout_seconds` of their `connect`)."""
_PREFIX = "vecdsl:elasticsearch:"
_OPTIONS = ("user", "passwordEnv", "apiKeyEnv", "timeoutSeconds")
_CONFLICT_TYPES = ("resource_already_exists_exception", "version_conflict_engine_exception")
_MISSING_TYPES = ("index_not_found_exception", "resource_not_found_exception", "alias_not_found_exception")


def _runtime() -> ModuleType:
    """The runtime library; it checks the installed SDK when it is imported (`check_sdk`), which is VN003 here."""
    try:
        import vecdsl_elasticsearch_runtime as runtime
    except ImportError as error:
        if "is not supported" in str(error) or "is not installed" in str(error):
            raise _driver.error("VN003", f"{error} (the driver supports {SUPPORTED})", error) from error
        raise
    _driver.use_env(runtime)
    module: ModuleType = runtime
    return module


def _adopt(runtime: ModuleType, es: Any, url: str) -> Any:
    """A runtime `Client` over an `Elasticsearch` client (the runtime's constructor would read the environment)."""
    client = runtime.Client.__new__(runtime.Client)
    client.url = url
    client.es = es
    return client


def _url_of(es: Any) -> str:
    try:
        return str(next(iter(es.transport.node_pool.all())).base_url)
    except Exception:  # noqa: BLE001 - only used in the runtime's messages
        return "the application's Elasticsearch client"


class ElasticsearchDriver:
    """The Elasticsearch driver. One instance per process, shared by every connection."""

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
            raise _driver.error("VN000", f"not an Elasticsearch URL: {url!r} (vecdsl:elasticsearch:http://<host>:9200)")
        unknown = sorted(set(options) - set(_OPTIONS))
        if unknown:
            raise _driver.error("VN000", f"unknown Elasticsearch connection options {unknown}; known: {list(_OPTIONS)}")
        part = url[len(_PREFIX):]
        if "@" in (urlsplit(part).netloc or ""):
            raise _driver.error("VN000", "the server URL must not contain user information; name the user in the "
                                         "option user and the password's variable in passwordEnv")
        runtime = _runtime()
        from elasticsearch import Elasticsearch

        timeout = options.get("timeoutSeconds")
        settings: dict[str, Any] = {"request_timeout": DEFAULT_TIMEOUT_SECONDS if timeout is None else float(timeout),
                                    "max_retries": 0, "retry_on_timeout": False}
        # The API key first, then user and password, as the runtime's Client does; an unset variable means no
        # credential, where the runtime would refuse to start.
        api_key = env(str(options.get("apiKeyEnv") or DEFAULT_API_KEY_ENV))
        if api_key:
            settings["api_key"] = api_key
        else:
            password = env(str(options.get("passwordEnv") or DEFAULT_PASSWORD_ENV))
            if password is not None:
                settings["basic_auth"] = (str(options.get("user") or DEFAULT_USER), password)
        es = Elasticsearch(part, **settings)
        client = _adopt(runtime, es, part)
        return Session(True, es, client)

    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        runtime = _runtime()
        from elasticsearch import Elasticsearch

        if not isinstance(client, Elasticsearch):
            raise _driver.error("VN004", f"an Elasticsearch connection wraps an elasticsearch.Elasticsearch, not "
                                         f"{type(client).__module__}.{type(client).__qualname__}")
        if options:
            raise _driver.error("VN000", f"a wrapped Elasticsearch connection takes no options, got {sorted(options)}")
        return Session(False, client, _adopt(runtime, client, _url_of(client)), [])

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
        api = _api_error(error)
        if api is not None:
            status = _status(api)
            kind = _error_type(getattr(api, "body", None))
            code = f"HTTP {status}" + (f" {kind}" if kind else "")
            if status == 404 or kind in _MISSING_TYPES:
                return VendorFailure("VE003", False, code, message)
            if status == 409 or kind in _CONFLICT_TYPES:
                return VendorFailure("VE002", False, code, message)
            if status in (429, 502, 503, 504):
                return VendorFailure("VE001", True, code, message)
            if status == 408:
                return VendorFailure("VT000", True, code, message)
            if status in (401, 403) or type(api).__name__ == "UnsupportedProductError":
                return VendorFailure("VN000", True, code, message)
            return VendorFailure("VE000", False, code, message)
        chain = [type(e).__name__ for e in _causes(error)]
        name = type(error).__name__
        if "ConnectionTimeout" in chain:
            return VendorFailure("VT000", True, "ConnectionTimeout", message)
        if "ConnectionError" in chain or "TlsError" in chain:
            lowered = message.lower()
            if "closed" in lowered:
                return VendorFailure("VN001", True, "ConnectionError", message)
            return VendorFailure("VN000", True, "ConnectionError", message)
        lowered = message.lower()
        if "already exist" in lowered:
            return VendorFailure("VE002", False, name, message)
        if isinstance(error, KeyError) or "not found" in lowered or "no such index" in lowered:
            return VendorFailure("VE003", False, name, message)
        return VendorFailure("VE000", False, name, message)

    def server_version(self, session: Session) -> str | None:
        """The server's version (`GET /`, `version.number`), for example "9.5.6"."""
        info = session.client.info()
        version = (info.body if hasattr(info, "body") else info).get("version", {}).get("number")
        return None if version is None else str(version)

    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        """A positive check of the client (SPEC 6.3, item 4): the server answers `GET /`."""
        try:
            session.client.info()
            return True
        except Exception:  # noqa: BLE001 - any failure means not valid
            return False

    def close(self, session: Session) -> None:
        if session.owned:
            session.client.close()


def _causes(error: BaseException) -> list[BaseException]:
    found: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and current not in found and len(found) < 8:
        found.append(current)
        current = current.__cause__ or current.__context__
    return found


def _api_error(error: BaseException) -> Any:
    """The client's `ApiError` behind the error (the runtime raises `ElasticsearchFailure` from it), if any."""
    for item in _causes(error):
        if any(cls.__name__ == "ApiError" for cls in type(item).__mro__) and _status(item) is not None:
            return item
    return None


def _status(api: Any) -> int | None:
    meta = getattr(api, "meta", None)
    status = getattr(meta, "status", None)
    return status if isinstance(status, int) else None


def _error_type(body: Any) -> str | None:
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        error = body["error"]
        causes = error.get("root_cause") or []
        first = causes[0] if causes and isinstance(causes[0], dict) else error
        kind = first.get("type") or error.get("type")
        return str(kind) if kind else None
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


driver = ElasticsearchDriver()
"""The entry point object (`vecdsl.drivers`: `elasticsearch = "vecdsl_driver_elasticsearch:driver"`)."""
