"""vecdsl-driver-weaviate: the VDBC 0.1 vendor driver for Weaviate, through weaviate-client 4 (HTTP and gRPC).

The driver implements the Driver SPI of `vecdsl.spi` (SPEC 9.1). It runs the generated statement methods the core hands
it in each plan; it holds no mapping from vecDSL to Weaviate requests. The generated runtime library
`vecdsl_weaviate_runtime` ships in this distribution byte for byte as `vecdsl gen --target weaviate --lang python`
writes it (the core refuses to load a program whose generated runtime differs, SPEC 9.1).

Where the driver adds code, and why (everything else is the generated code and its runtime):

| code | why |
|---|---|
| URL `vecdsl:weaviate:<http or https URL>` and the options `grpcPort`, `apiKeyEnv`, `timeoutSeconds` | the generated program reads `VECDSL_WEAVIATE_URI` and `VECDSL_WEAVIATE_GRPC_PORT` from the environment; a VDBC connection takes the HTTP endpoint from the URL, the gRPC port from `grpcPort` (default 50051, on the URL's host) and an API key from the variable `apiKeyEnv` names, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10) |
| `connect` with one attempt | the runtime's `connect` retries for up to 120 s (`VECDSL_CONNECT_TIMEOUT`) to wait for a server that is still starting, which is not a connection's behaviour; the driver makes the same `connect_to_custom` call once and records the endpoint in the runtime's table for its REST calls, as the runtime's `connect` does |
| `wrap`: the application's `WeaviateClient` used as the runtime's client | the runtime's client type is `WeaviateClient`; nothing is changed on it (no session settings). Its HTTP endpoint (and API key, if it authenticates with one) is recorded in the runtime's table unless the runtime opened it, so the operations the runtime sends over REST work on it too |
| hits: `id` and `score` taken out of each scored row; the key field out of each unscored row | the runtime returns `{"id": <key>, "score": ..., <output fields>}` per search hit and `{<key field>: <key>, <output fields>}` per object of `get`, `scroll` and `sample`; the SPI wants `{key, score, fields}` (SPEC 9.3) |
| `translate` | weaviate-client's exceptions (HTTP status, gRPC query errors, connection, timeout, closed client), the runtime's REST failures (`<method> <path> failed with <status>`) and httpx's transport errors to VDBC codes, the message and the exception unchanged (SPEC 8.3) |
| `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |

Not offered: cancellation (`features().cancel` false: Weaviate has no operation that stops a running query or batch,
and a synchronous weaviate-client call cannot be interrupted from another thread) and a vendor-enforced statement
timeout (`features().timeout` is "core": the core stops waiting at the deadline, raises VT000 and lets the call finish
in the background before the connection runs anything else). What Weaviate offers is the client's per-request timeout
(`timeoutSeconds`, weaviate-client's `Timeout(query=..., insert=...)` as the runtime sets it), which bounds each request
of a statement, not the statement.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

from vecdsl import _driver, spi, vdbc
from vecdsl._driver import Candidate, Descriptor, Session, VendorFailure

__version__ = "0.1.0"

VENDOR = "weaviate"
SDK_PACKAGE = "weaviate-client"
SUPPORTED = "weaviate-client>=4.24.1,<4.25"
"""The range the generated Python code pins (requirements.txt and `vecdsl_weaviate_runtime.requirement()`)."""
DEFAULT_GRPC_PORT = 50051
"""The gRPC port of the generated programs (`VECDSL_WEAVIATE_GRPC_PORT`) and of the docker-compose file."""
DEFAULT_API_KEY_ENV = "VECDSL_WEAVIATE_API_KEY"
"""The variable the driver reads an API key from; `apiKeyEnv` names another one. An unset variable means no key."""
_PREFIX = "vecdsl:weaviate:"
_OPTIONS = ("grpcPort", "apiKeyEnv", "timeoutSeconds")
_REST_FAILURE = re.compile(r"^[A-Z]+ \S+ failed with (\d{3}):")


def _runtime() -> ModuleType:
    """The runtime library; it checks the installed SDK when it is imported (`check_sdk`), which is VN003 here."""
    try:
        import vecdsl_weaviate_runtime as runtime
    except ImportError as error:
        if "is not supported" in str(error) or "is not installed" in str(error):
            raise _driver.error("VN003", f"{error} (the driver supports {SUPPORTED})", error) from error
        raise
    _driver.use_env(runtime)
    module: ModuleType = runtime
    return module


def _port(value: Any, name: str) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError):
        port = -1
    if not 0 < port < 65536:
        raise _driver.error("VN000", f"{name} must be a TCP port, got {value!r}")
    return port


def _api_key_of(client: Any) -> str | None:
    """The API key a wrapped client authenticates with, for the runtime's REST calls (None for other credentials)."""
    auth = getattr(getattr(client, "_connection", None), "_auth", None)
    key = getattr(auth, "api_key", None)
    return key if isinstance(key, str) else None


class WeaviateDriver:
    """The Weaviate driver. One instance per process, shared by every connection."""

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
            raise _driver.error("VN000", f"not a Weaviate URL: {url!r} (vecdsl:weaviate:http://<host>:8080, gRPC port "
                                         f"in the option grpcPort, default {DEFAULT_GRPC_PORT})")
        unknown = sorted(set(options) - set(_OPTIONS))
        if unknown:
            raise _driver.error("VN000", f"unknown Weaviate connection options {unknown}; known: {list(_OPTIONS)}")
        part = url[len(_PREFIX):]
        endpoint = urlsplit(part)
        if "@" in (endpoint.netloc or ""):
            raise _driver.error("VN000", "the server URL must not contain user information; name the API key's "
                                         "variable in the option apiKeyEnv")
        grpc_port = _port(options.get("grpcPort", DEFAULT_GRPC_PORT), "grpcPort")
        timeout = options.get("timeoutSeconds")
        runtime = _runtime()
        import weaviate
        from weaviate.classes.init import AdditionalConfig, Auth, Timeout

        secure = endpoint.scheme == "https"
        host = endpoint.hostname or "localhost"
        settings: dict[str, Any] = {}
        # An unset variable means no key, as for the other drivers.
        api_key = env(str(options.get("apiKeyEnv") or DEFAULT_API_KEY_ENV))
        if api_key:
            settings["auth_credentials"] = Auth.api_key(api_key)
        if timeout is not None:
            settings["additional_config"] = AdditionalConfig(timeout=Timeout(query=float(timeout),
                                                                             insert=float(timeout)))
        # The runtime's `connect` without its wait loop: one attempt (weaviate-client checks the HTTP and gRPC
        # endpoints here), then the endpoint the runtime's REST calls need.
        client = weaviate.connect_to_custom(http_host=host, http_port=endpoint.port or (443 if secure else 80),
                                            http_secure=secure, grpc_host=host, grpc_port=grpc_port,
                                            grpc_secure=secure, **settings)
        runtime._ENDPOINTS[client] = (part.rstrip("/"), api_key or None)
        return Session(True, client, client)

    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        runtime = _runtime()
        from weaviate import WeaviateClient

        if not isinstance(client, WeaviateClient):
            raise _driver.error("VN004", f"a Weaviate connection wraps a weaviate.WeaviateClient, not "
                                         f"{type(client).__module__}.{type(client).__qualname__}")
        if options:
            raise _driver.error("VN000", f"a wrapped Weaviate connection takes no options, got {sorted(options)}")
        if client not in runtime._ENDPOINTS:
            url = getattr(getattr(client, "_connection", None), "url", None)
            if isinstance(url, str):
                runtime._ENDPOINTS[client] = (url.rstrip("/"), _api_key_of(client))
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
        message = str(error)
        lowered = message.lower()
        name = type(error).__name__
        chain = _causes(error)
        status = _http_status(chain)
        if status is not None:
            code = f"HTTP {status}"
            if status == 404 or (status == 422 and "not found" in lowered):
                return VendorFailure("VE003", False, code, message)
            if status == 409 or (status == 422 and "already exists" in lowered):
                return VendorFailure("VE002", False, code, message)
            if status in (429, 502, 503, 504):
                return VendorFailure("VE001", True, code, message)
            if status == 408:
                return VendorFailure("VT000", True, code, message)
            if status in (401, 403):
                return VendorFailure("VN000", True, code, message)
            return VendorFailure("VE000", False, code, message)
        names = {klass.__name__ for item in chain for klass in type(item).__mro__}
        if "ConnectTimeout" in names:
            # no connection within the time the OS allowed: a connect timeout (SPEC 8.2), whatever the OS did with the
            # attempt (Windows lets a closed local port time out after about 2 s, Linux refuses at once)
            return VendorFailure("VT001", True, "ConnectTimeout", message)
        if names & {"WeaviateTimeoutError", "ReadTimeout", "WriteTimeout", "PoolTimeout"} or (
                "deadline exceeded" in lowered or "deadline_exceeded" in lowered):
            return VendorFailure("VT000", True, name, message)
        if "WeaviateClosedClientError" in names:
            return VendorFailure("VN001", True, name, message)
        if names & {"WeaviateConnectionError", "WeaviateStartUpError", "WeaviateGRPCUnavailableError",
                    "ConnectError", "TransportError"} or ("unavailable" in lowered and "WeaviateQueryError" in names):
            return VendorFailure("VN000", True, name, message)
        if "ObjectAlreadyExistsError" in names or "already exists" in lowered:
            return VendorFailure("VE002", False, name, message)
        if isinstance(error, KeyError) or "not found" in lowered or "does not exist" in lowered or (
                "could not find class" in lowered):
            return VendorFailure("VE003", False, name, message)
        return VendorFailure("VE000", False, name, message)

    def server_version(self, session: Session) -> str | None:
        """The server's version (`GET /v1/meta`), for example "1.40.4"."""
        version = session.client.get_meta().get("version")
        return None if version is None else str(version)

    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        """A positive check of the client (SPEC 6.3, item 4): the client is connected and the server answers its meta
        endpoint. Not `is_ready()`: weaviate-client prints its exception to standard output there (a closed client,
        a server that is gone), which a program's output must not get."""
        try:
            if not session.client.is_connected():
                return False
            session.client.get_meta()
            return True
        except Exception:  # noqa: BLE001 - any failure means not valid
            return False

    def close(self, session: Session) -> None:
        if session.owned:
            session.client.close()


def _causes(error: BaseException) -> list[BaseException]:
    found: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and all(current is not seen for seen in found) and len(found) < 8:
        found.append(current)
        current = current.__cause__ or current.__context__
    return found


def _http_status(chain: list[BaseException]) -> int | None:
    """The HTTP status behind the error: weaviate-client's `UnexpectedStatusCodeError.status_code`, or the status in
    the runtime's REST failure ("PUT /schema/... failed with 404: ...")."""
    for item in chain:
        if any(klass.__name__ == "UnexpectedStatusCodeError" for klass in type(item).__mro__):
            try:
                status = item.status_code  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001 - a gRPC response carries no HTTP status
                status = None
            if isinstance(status, int):
                return status
        match = _REST_FAILURE.match(str(item)) if isinstance(item, RuntimeError) else None
        if match:
            return int(match.group(1))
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
        # A search hit carries the key under "id" (runtime `_hits`), an object of get/scroll/sample under the key field.
        first, second = ("id", key_field) if scored else (key_field, "id")
        key = fields.pop(first) if first in fields else fields.pop(second, None)
        score = fields.pop("score", None) if scored else None
        vectors = None
        if with_vectors:
            vectors = {name: fields.pop(name) for name in list(fields) if name in vector_names}
        # A keyword or hybrid search with explain carries the server's explanation (MAPPING.md note 27)
        explanation = fields.pop("explanation", None) if node.get("explain") else None
        return Candidate(key, score, fields, vectors=vectors, explanation=explanation)

    if raw and all(isinstance(item, dict) and set(item) >= {"group", "hits"} for item in raw):
        return [{"group": item["group"], "hits": [candidate(hit) for hit in item["hits"]]} for item in raw]
    return [candidate(row) for row in raw]


driver = WeaviateDriver()
"""The entry point object (`vecdsl.drivers`: `weaviate = "vecdsl_driver_weaviate:driver"`)."""
