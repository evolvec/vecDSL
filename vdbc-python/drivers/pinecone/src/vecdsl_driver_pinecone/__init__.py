"""vecdsl-driver-pinecone: the VDBC 0.1 vendor driver for Pinecone serverless (API 2026-07), through the pinecone SDK.

The driver implements the Driver SPI of `vecdsl.spi` (SPEC 9.1). It runs the generated statement methods the core hands
it in each plan; it holds no mapping from vecDSL to Pinecone requests (the generator builds every index schema, filter,
scoring clause and write layout). The generated runtime library `vecdsl_pinecone_runtime` ships in this distribution byte
for byte as `vecdsl gen --target pinecone --lang python` writes it (the core refuses to load a program whose generated
runtime differs, SPEC 9.1).

The target is a Pinecone project: the URL is its control plane (`https://api.pinecone.io`), and the data-plane host of
each index comes from `describe_index`, as in the generated programs. Pinecone runs only as a managed service; Pinecone
Local reached end of life on 7 October 2026, and the generated compose file runs the Prism API mock, which checks
request shapes and stores nothing (pinecone MAPPING.md, note 21).

Where the driver adds code, and why (everything else is the generated code and its runtime):

| code | why |
|---|---|
| URL `vecdsl:pinecone:https://<control host>` and the options `apiKeyEnv`, `timeoutSeconds`, `indexHost` | the generated program reads `VECDSL_PINECONE_URI`, the API key from `VECDSL_PINECONE_API_KEY` and an optional index host from `VECDSL_PINECONE_INDEX_HOST`; a VDBC connection takes the control plane from the URL and the key from the variable the option names, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10). `indexHost` sends every data-plane request to one host, which only the API mock and test servers need |
| refusals of the URL: user information, a path, a query, `http://` to a host that is not the loopback | credentials never travel in a URL (SPEC 10; a key in the URL or in an option is VN002, the core's check); the API key goes in a header and must not cross a network in clear text, so plain HTTP is accepted only for a mock or test server on 127.0.0.1, ::1 or localhost |
| the runtime's `Client` built through the runtime's `connect`, and one listing of the project's indexes at `connect` | the SDK checks nothing until the first request; the control-plane listing (free of read units) makes a wrong key or an unreachable control plane a connect error (VN000, VT001 for a timeout) rather than the first statement's |
| `wrap`: the runtime's `Client` built over the application's `pinecone.Pinecone` | the runtime has no constructor that adopts a client; its REST helper needs the client's host and API key, which the SDK's configuration holds; nothing is changed on the application's client, and closing the connection closes only the data-plane handles the runtime opened |
| a `closed` mark on an owned client at `close` | `isValid` answers false for a closed connection's client without a request |
| hits: `id`, `score` taken out of each record | the runtime returns one record per hit with the key under `id`, `score` (canonical) and the output fields side by side; the SPI wants `{key, score, fields}` (SPEC 9.3) |
| `translate` | the SDK's `ApiError` (status and the error body's code) and the runtime's `PineconeError` (REST, with the status) to VDBC codes; the message, `HTTP <status> <code>` and the exception unchanged (SPEC 8.3); a wait of the runtime that passes its limit (an index that does not become ready or go away, a write the reads do not show yet) is VT000 with the vendor code `vecdsl.visibility` (SPEC 6.4, "Execution", item 9; D26) |
| `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |

Not offered: cancellation (`features().cancel` false: the SDK cannot stop its own HTTP request from another thread, and
Pinecone has no operation that stops a running request) and a vendor-enforced statement timeout (`features().timeout`
is "core"). `timeoutSeconds` (30 s, as in the generated programs) bounds each HTTP request, not a statement; the
runtime's own waits keep their limits (`VECDSL_PINECONE_WAIT_SECONDS`, 180 s, and `VECDSL_PINECONE_INDEX_TIMEOUT`, 300 s,
read from the process environment by the runtime).

Visibility (D26): Pinecone applies writes asynchronously; the generated runtime waits after every write until searches
reach the write's log position and filtered fetches show it (pinecone MAPPING.md, note 12), and waits until a created
index is ready and a dropped one is gone (note 22). Index statistics (`describe ... stats`) stay eventually consistent:
no signal says when they include a write (README, "Visibility"). The driver adds no wait (SPEC 9.4, rule 6).
"""

from __future__ import annotations

import ipaddress
from collections.abc import Callable, Mapping
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

from vecdsl import _driver, spi, vdbc
from vecdsl._driver import Candidate, Descriptor, Session, VendorFailure

__version__ = "0.1.0"

VENDOR = "pinecone"
SDK_PACKAGE = "pinecone"
SUPPORTED = "pinecone>=10.3.0,<11"
"""The range the generated Python code pins (requirements.txt and `vecdsl_pinecone_runtime.requirement()`)."""
DEFAULT_API_KEY_ENV = "VECDSL_PINECONE_API_KEY"
"""The variable the generated programs read the API key from (`api-key env(...)` in a program names another one)."""
DEFAULT_TIMEOUT_SECONDS = 30.0
"""The request timeout of the generated programs (the runtime's `Client.timeout`)."""
VISIBILITY = "vecdsl.visibility"
"""The vendor code of a runtime wait that passed its limit (SPEC 6.4, "Execution", item 9)."""
_PREFIX = "vecdsl:pinecone:"
_OPTIONS = ("apiKeyEnv", "timeoutSeconds", "indexHost")
_LOOPBACK_NAMES = ("localhost",)
_SOCKET_TIMEOUTS = ("timed out", "the read operation timed out", "the write operation timed out")


def _runtime() -> ModuleType:
    """The runtime library; it checks the installed SDK when it is imported (`check_sdk`), which is VN003 here."""
    try:
        import vecdsl_pinecone_runtime as runtime
    except ImportError as error:
        if "is not supported" in str(error) or "is not installed" in str(error):
            raise _driver.error("VN003", f"{error} (the driver supports {SUPPORTED})", error) from error
        raise
    _driver.use_env(runtime)
    module: ModuleType = runtime
    return module


def _loopback(host: str) -> bool:
    if host.lower() in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _base(text: str, what: str) -> str:
    """An https URL without user information, path, query or fragment (http only to the loopback)."""
    try:
        parsed = urlsplit(text)
        parsed.port  # noqa: B018 - raises ValueError on a port that is not a number
    except ValueError as error:
        raise _driver.error("VN000", f"not a Pinecone {what}: {text!r} ({error})") from None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise _driver.error("VN000", f"not a Pinecone {what}: {text!r} (vecdsl:pinecone:https://api.pinecone.io)")
    if "@" in (parsed.netloc or ""):
        raise _driver.error("VN000", f"the {what} must not contain user information; name the API key's variable in "
                                     "the option apiKeyEnv")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise _driver.error("VN000", f"a Pinecone {what} takes no path, query or fragment: {text!r}")
    if parsed.scheme == "http" and not _loopback(parsed.hostname):
        raise _driver.error("VN000", f"the {what} {text!r} is plain http to a host that is not the loopback; the API key "
                                     "travels in a header, so use https (http is for a mock or test server on this "
                                     "machine)")
    return text.rstrip("/")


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


class PineconeDriver:
    """The Pinecone driver. One instance per process, shared by every connection."""

    def descriptor(self) -> Descriptor:
        return Descriptor(VENDOR, __version__, _driver.sdk_info(SDK_PACKAGE, SUPPORTED),
                          vdbc_version="0.1", vecdsl_range=">=1.0,<2.0")

    def features(self) -> vdbc.DriverFeatures:
        # windowedTotals false: with-total and aggregate are unsupported on Pinecone (MAPPING.md row 92)
        return _driver.features(cancel=False, timeout="core", windowed_totals=False, session_settings=())

    def accepts(self, url: str) -> bool:
        part = url[len(_PREFIX):] if url.startswith(_PREFIX) else ""
        return part.startswith(("https://", "http://")) and len(part.split("//", 1)[1]) > 0

    def open(self, url: str, options: Mapping[str, Any], env: Callable[[str], str | None]) -> Session:
        if not self.accepts(url):
            raise _driver.error("VN000", f"not a Pinecone URL: {url!r} (vecdsl:pinecone:https://api.pinecone.io)")
        unknown = sorted(set(options) - set(_OPTIONS))
        if unknown:
            raise _driver.error("VN000", f"unknown Pinecone connection options {unknown}; known: {list(_OPTIONS)}")
        uri = _base(url[len(_PREFIX):], "URL")
        index_host = options.get("indexHost")
        host = _base(str(index_host), "index host (option indexHost)") if index_host else None
        timeout = _timeout(options.get("timeoutSeconds"))
        runtime = _runtime()
        variable = str(options.get("apiKeyEnv") or DEFAULT_API_KEY_ENV)
        api_key = env(variable)
        if not api_key:
            raise _driver.error("VN000", f"the environment variable {variable} is not set (the Pinecone API key)")
        client = runtime.connect(uri, api_key, index_host=host, timeout=timeout)
        try:
            runtime._control(client, "GET", "/indexes")
        except Exception as error:
            failure = self.translate(error)
            client.close()
            code = "VT001" if failure.code in ("VT000", "VT001") else "VN000"
            raise _driver.error(code, f"cannot reach the Pinecone control plane at {uri}: {failure.vendor_code}: "
                                      f"{failure.vendor_message}", error) from error
        return Session(True, client.pinecone, client)

    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        runtime = _runtime()
        from pinecone import Pinecone

        if not isinstance(client, Pinecone):
            raise _driver.error("VN004", f"a Pinecone connection wraps a pinecone.Pinecone, not "
                                         f"{type(client).__module__}.{type(client).__qualname__}")
        if options:
            raise _driver.error("VN000", f"a wrapped Pinecone connection takes no options, got {sorted(options)}")
        config = client.config
        host = str(config.host or "https://api.pinecone.io")
        timeout = float(config.timeout) if config.timeout else DEFAULT_TIMEOUT_SECONDS
        adopted = runtime.Client(client, None, host, str(config.api_key), timeout)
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
        status = _status(error)
        if status is not None:
            body_code = _body_code(error)
            code = f"HTTP {status}" + (f" {body_code}" if body_code else "")
            if status in (401, 403):
                return VendorFailure("VN000", True, code, message)
            if status == 404:
                return VendorFailure("VE003", False, code, message)
            if status == 409:
                return VendorFailure("VE002", False, code, message)
            if status == 408:
                return VendorFailure("VT000", True, code, message)
            if status == 429 or status >= 500:
                return VendorFailure("VE001", True, code, message)
            return VendorFailure("VE000", False, code, message)
        name = type(error).__name__
        for item in _causes(error):
            kind = type(item).__name__
            if kind == "PineconeTimeoutError" or (isinstance(item, TimeoutError) and
                                                  str(item).strip().lower() in _SOCKET_TIMEOUTS):
                return VendorFailure("VT000", True, kind, message)
            if kind in ("PineconeConnectionError", "URLError", "RemoteDisconnected") or \
                    isinstance(item, ConnectionError):
                return VendorFailure("VN000", True, kind, message)
        if isinstance(error, TimeoutError):
            # the runtime's bounded waits: an index that is not ready or not gone, a write reads do not show yet (D26)
            return VendorFailure("VT000", True, VISIBILITY, message)
        lowered = message.lower()
        if "client has been closed" in lowered:
            return VendorFailure("VN001", True, name, message)
        if "already exist" in lowered:
            return VendorFailure("VE002", False, name, message)
        if isinstance(error, KeyError) or "not found" in lowered or "does not exist" in lowered:
            return VendorFailure("VE003", False, name, message)
        return VendorFailure("VE000", False, name, message)

    def server_version(self, session: Session) -> str | None:
        """Pinecone serverless reports no server version; the API version the runtime speaks, for example "API 2026-07"."""
        runtime = _runtime()
        return f"API {runtime.API_VERSION}"

    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        """A positive check of the client (SPEC 6.3, item 4): the SDK's client lists the project's indexes."""
        if getattr(session.runtime_client, "closed", False):
            return False
        try:
            list(session.client.indexes.list())  # the SDK's client: a client the application closed raises here
            return True
        except Exception:  # noqa: BLE001 - any failure means not valid
            return False

    def close(self, session: Session) -> None:
        runtime_client = session.runtime_client
        if session.owned:
            runtime_client.close()
            runtime_client.closed = True
            return
        for name in list(runtime_client._indexes):
            runtime_client.forget(name)


def _causes(error: BaseException) -> list[BaseException]:
    found: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and current not in found and len(found) < 8:
        found.append(current)
        current = current.__cause__ or current.__context__
    return found


def _status(error: BaseException) -> int | None:
    """The HTTP status of the first SDK `ApiError` or runtime `PineconeError` in the chain."""
    for item in _causes(error):
        names = [cls.__name__ for cls in type(item).__mro__]
        status_code = getattr(item, "status_code", None)
        status = getattr(item, "status", None)
        if "ApiError" in names and isinstance(status_code, int):
            return status_code
        if "PineconeError" in names and isinstance(status, int):
            return status
    return None


def _body_code(error: BaseException) -> str | None:
    for item in _causes(error):
        body = getattr(item, "body", None)
        if isinstance(body, Mapping):
            inner = body.get("error")
            code = inner.get("code") if isinstance(inner, Mapping) else body.get("code")
            if isinstance(code, str) and code:
                return code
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
        # search hits carry the key under id; scroll and get rows under the key field
        if scored or key_field not in fields:
            key = fields.pop("id", None) if "id" in fields else fields.pop(key_field, None)
        else:
            key = fields.pop(key_field)
        score = fields.pop("score", None) if scored else None
        vectors = None
        if with_vectors:
            vectors = {name: fields.pop(name) for name in list(fields) if name in vector_names}
        return Candidate(key, score, fields, vectors=vectors)

    if raw and all(isinstance(item, dict) and set(item) >= {"group", "hits"} for item in raw):
        return [{"group": item["group"], "hits": [candidate(hit) for hit in item["hits"]]} for item in raw]
    return [candidate(row) for row in raw]


driver = PineconeDriver()
"""The entry point object (`vecdsl.drivers`: `pinecone = "vecdsl_driver_pinecone:driver"`)."""
