"""vecdsl-driver-vespa: the VDBC 0.1 vendor driver for Vespa, over its HTTP APIs with the Python standard library.

The driver implements the Driver SPI of `vecdsl.spi` (SPEC 9.1). It runs the generated statement methods the core hands
it in each plan; it holds no mapping from vecDSL to Vespa requests (the generator builds the application package files,
the YQL texts and the query bodies). The generated runtime library `vecdsl_vespa_runtime` ships in this distribution byte
for byte as `vecdsl gen --target vespa --lang python` writes it (the core refuses to load a program whose generated
runtime differs, SPEC 9.1).

The generated runtime uses the standard library only (urllib.request, zipfile, json): there is no vendor SDK, so `sdk()`
names none, the generated `requirements.txt` pins nothing, and an SDK outside the range (T-VER-2) cannot occur.

Two endpoints serve one application: the query and document API (the URL) and the config server's deploy API
(`configUrl`, by default the URL's scheme and host with port 19071). Every DDL statement of a program deploys the whole
application package it builds, which replaces the application the node runs. So the driver refuses, at `connect`, a node
whose active application is not a vecDSL package (no content cluster `vecdsl` in its services.xml) unless `allowReplace`
is true.

Where the driver adds code, and why (everything else is the generated code and its runtime):

| code | why |
|---|---|
| URL `vecdsl:vespa:http://<host>:<port>` and the options `configUrl`, `tokenEnv`, `timeoutSeconds`, `allowReplace` | the generated program reads `VECDSL_VESPA_URL`, `VECDSL_VESPA_CONFIG_URL` and the bearer token from `VECDSL_VESPA_TOKEN`; a VDBC connection takes the query endpoint from the URL, the config server from the option and the token from the variable the option names, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10) |
| checks at `connect` and in `isValid` | before the first deployment only the config server answers: both check its health (`/state/v1/health`), and the query endpoint (`/status.html`) only while an application is active; `connect` also reads the active application's services.xml (the foreign-application refusal above) |
| `wrap`: the runtime's own `Client` | the runtime speaks urllib, so an application that already holds a runtime `Client` (with its URLs, token and timeout) hands it over; anything else is VN004 |
| a `closed` mark on an owned client at `close` | the runtime's `Client` holds no connection and its `close()` changes nothing; the mark makes `isValid` false for a closed connection's client (SPEC 6.3, item 4) |
| hits: `id`, `score`, `highlight` and `explanation` taken out of each record | the runtime returns one record per hit with the key under `id`, `score` (canonical) and the output fields side by side; the SPI wants `{key, score, fields, highlight, explanation}` (SPEC 9.3) |
| `translate` | the runtime's `VespaError` (with the HTTP status) and `ConflictError` to VDBC codes; the message, `HTTP <status>` and the exception unchanged (SPEC 8.3); a wait of the runtime that passes its limit (a deployment that does not converge or serve, a reindexing run) is VT000 with the vendor code `vecdsl.visibility` (SPEC 6.4, "Execution", item 9; D26) |
| `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |

Not offered: cancellation (`features().cancel` false: urllib cannot stop its own request from another thread, and the
runtime holds no query id Vespa could cancel) and a vendor-enforced statement timeout (`features().timeout` is "core";
a search's own `timeout` clause is the query's, and `timeoutSeconds`, 30 s as in the generated programs, bounds each HTTP
request; deployments keep the runtime's limits of 600 s and 300 s). mTLS is not offered in 0.1 (the runtime sends a
bearer token or nothing).

Visibility (D26): Vespa acknowledges a write when it is searchable (vespa MAPPING.md note 15), and the runtime waits for
convergence and serving after a deployment and for the end of the reindexing run it triggered. The driver adds no wait
(SPEC 9.4, rule 6).
"""

from __future__ import annotations

import platform
import re
from collections.abc import Callable, Mapping
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

from vecdsl import _driver, spi, vdbc
from vecdsl._driver import Candidate, Descriptor, Session, VendorFailure

__version__ = "0.1.0"

VENDOR = "vespa"
SDK_PACKAGE = "python-stdlib"
"""No vendor SDK: `sdk()` names the Python standard library the generated runtime uses."""
SUPPORTED = "standard library only (urllib.request, zipfile, json); requirements.txt pins nothing"
DEFAULT_TOKEN_ENV = "VECDSL_VESPA_TOKEN"
"""The variable the generated programs read an optional bearer token from; unset: no token."""
DEFAULT_TIMEOUT_SECONDS = 30.0
"""The request timeout of the generated programs (`timeout` of their `connect`)."""
CONFIG_PORT = 19071
"""The config server's port (vespa.properties `config.port`)."""
CLUSTER = "vecdsl"
"""The content cluster of every application package the generated programs deploy."""
VISIBILITY = "vecdsl.visibility"
"""The vendor code of a runtime wait that passed its limit (SPEC 6.4, "Execution", item 9)."""
_PREFIX = "vecdsl:vespa:"
_OPTIONS = ("configUrl", "tokenEnv", "timeoutSeconds", "allowReplace")
_SERVICES = re.compile(r"<content\b[^>]*\bid\s*=\s*[\"']" + CLUSTER + r"[\"']")
_TRANSPORT = re.compile(r"^(GET|POST|PUT|DELETE) \S+ failed: ")
_MISSING = ("does not exist", "not found", "unknown document type", "could not find", "no such")


def _runtime() -> ModuleType:
    import vecdsl_vespa_runtime as runtime

    _driver.use_env(runtime)
    module: ModuleType = runtime
    return module


def _base(text: str, what: str) -> tuple[str, str, int]:
    """Scheme, host and port of an http(s) URL without user information, path, query or fragment."""
    try:
        parsed = urlsplit(text)
        port = parsed.port
    except ValueError as error:
        raise _driver.error("VN000", f"not a Vespa {what}: {text!r} ({error})") from None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise _driver.error("VN000", f"not a Vespa {what}: {text!r} (vecdsl:vespa:http://<host>:8080)")
    if "@" in (parsed.netloc or ""):
        raise _driver.error("VN000", f"the {what} must not contain user information; name the token's variable in "
                                     "the option tokenEnv")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise _driver.error("VN000", f"a Vespa {what} takes no path, query or fragment: {text!r}")
    return parsed.scheme, parsed.hostname, port or (443 if parsed.scheme == "https" else 8080)


def _host(host: str) -> str:
    return f"[{host}]" if ":" in host else host


def _flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    raise _driver.error("VN000", f"the option allowReplace takes true or false, not {value!r}")


def _health(runtime: ModuleType, client: Any) -> str | None:
    """None when the config server reports itself up, else what it answered."""
    try:
        status, answer = client.request("GET", client.config_url, "/state/v1/health")
    except runtime.VespaError as error:
        return str(error)
    code = answer.get("status", {}).get("code") if isinstance(answer, dict) else None
    return None if status == 200 and code == "up" else f"HTTP {status}: {str(answer)[:200]}"


def _serving(runtime: ModuleType, client: Any) -> str | None:
    """None when the query endpoint answers /status.html, else what it answered."""
    try:
        status, answer = client.request("GET", client.url, "/status.html")
    except runtime.VespaError as error:
        return str(error)
    return None if status == 200 else f"HTTP {status}: {str(answer)[:200]}"


def _vecdsl_application(runtime: ModuleType, client: Any) -> bool | None:
    """None without an active application; whether the active one is a vecDSL package (content cluster vecdsl)."""
    if runtime._deployed(client) is None:
        return None
    status, answer = client.request("GET", client.config_url, runtime._INSTANCE + "/content/services.xml")
    return status == 200 and isinstance(answer, str) and _SERVICES.search(answer) is not None


class VespaDriver:
    """The Vespa driver. One instance per process, shared by every connection."""

    def descriptor(self) -> Descriptor:
        sdk = vdbc._new(vdbc.SdkInfo)._init(SDK_PACKAGE, platform.python_version(), SUPPORTED)
        return Descriptor(VENDOR, __version__, sdk,
                          vdbc_version="0.1", vecdsl_range=">=1.0,<2.0")

    def features(self) -> vdbc.DriverFeatures:
        # windowedTotals false: with-total is the totalCount of a query of the filter, every match (MAPPING.md note 23)
        return _driver.features(cancel=False, timeout="core", windowed_totals=False, session_settings=())

    def accepts(self, url: str) -> bool:
        part = url[len(_PREFIX):] if url.startswith(_PREFIX) else ""
        return part.startswith(("http://", "https://")) and len(part.split("//", 1)[1]) > 0

    def open(self, url: str, options: Mapping[str, Any], env: Callable[[str], str | None]) -> Session:
        if not self.accepts(url):
            raise _driver.error("VN000", f"not a Vespa URL: {url!r} (vecdsl:vespa:http://<host>:8080)")
        unknown = sorted(set(options) - set(_OPTIONS))
        if unknown:
            raise _driver.error("VN000", f"unknown Vespa connection options {unknown}; known: {list(_OPTIONS)}")
        scheme, host, port = _base(url[len(_PREFIX):], "URL")
        query = f"{scheme}://{_host(host)}:{port}"
        configured = options.get("configUrl")
        if configured is not None:
            c_scheme, c_host, c_port = _base(str(configured), "config server URL")
            config = f"{c_scheme}://{_host(c_host)}:{c_port}"
        else:
            config = f"{scheme}://{_host(host)}:{CONFIG_PORT}"
        replace = _flag(options.get("allowReplace", False))
        value = options.get("timeoutSeconds")
        timeout = DEFAULT_TIMEOUT_SECONDS if value is None else float(value)
        token = env(str(options.get("tokenEnv") or DEFAULT_TOKEN_ENV)) or None
        runtime = _runtime()
        client = runtime.Client(query, config, token, timeout)
        problem = _health(runtime, client)
        if problem is not None:
            raise _driver.error("VN000", f"the Vespa config server at {config} is not up: {problem}")
        try:
            ours = _vecdsl_application(runtime, client)
        except runtime.VespaError as error:
            raise _driver.error("VN000", f"cannot read the active application from {config}: {error}", error) from error
        if ours is False and not replace:
            raise _driver.error("VN000", "the Vespa node runs an application that is not a vecDSL package (no content "
                                         "cluster vecdsl in its services.xml); every DDL statement deploys the whole "
                                         "package and would replace it; connect with the option allowReplace true to "
                                         "allow that")
        if ours is not None:
            problem = _serving(runtime, client)
            if problem is not None:
                raise _driver.error("VN000", f"the Vespa query endpoint {query} does not answer: {problem}")
        return Session(True, client, client)

    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        runtime = _runtime()
        if not isinstance(client, runtime.Client):
            raise _driver.error("VN004", f"a Vespa connection wraps a vecdsl_vespa_runtime.Client, not "
                                         f"{type(client).__module__}.{type(client).__qualname__}")
        if options:
            raise _driver.error("VN000", f"a wrapped Vespa connection takes no options, got {sorted(options)}")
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
        name = type(error).__name__
        lowered = message.lower()
        if name == "ConflictError":
            return VendorFailure("VE002", False, name, message)
        status = getattr(error, "status", None) if name == "VespaError" else None
        if name == "VespaError" and not isinstance(status, int) and _TRANSPORT.match(message):
            # urllib could not reach the endpoint (refused, reset, DNS, socket timeout): "<METHOD> <url> failed: ..."
            if "timed out" in lowered:
                return VendorFailure("VT000", True, name, message)
            return VendorFailure("VN000", True, name, message)
        if name == "VespaError" and isinstance(status, int):
            code = f"HTTP {status}"
            if status == 404 or any(phrase in lowered for phrase in _MISSING):
                return VendorFailure("VE003", False, code, message)
            if status in (409, 412):
                return VendorFailure("VE002", False, code, message)
            if status in (429, 502, 503, 504, 507):
                return VendorFailure("VE001", True, code, message)
            if status == 408:
                return VendorFailure("VT000", True, code, message)
            if status in (401, 403):
                return VendorFailure("VN000", True, code, message)
            return VendorFailure("VE000", False, code, message)
        if isinstance(error, TimeoutError):
            # the runtime's bounded waits: convergence and serving after a deployment, a reindexing run (D26)
            return VendorFailure("VT000", True, VISIBILITY, message)
        if any(phrase in lowered for phrase in _MISSING) or isinstance(error, KeyError):
            return VendorFailure("VE003", False, name, message)
        return VendorFailure("VE000", False, name, message)

    def server_version(self, session: Session) -> str | None:
        """Vespa's version from `/ApplicationStatus` (config server, else the query endpoint), for example "8.781.11"."""
        runtime = _runtime()
        client = session.client
        for base in (client.config_url, client.url):
            try:
                status, answer = client.request("GET", base, "/ApplicationStatus")
            except runtime.VespaError:
                continue
            version = answer.get("application", {}).get("vespa", {}).get("version") if isinstance(answer, dict) else None
            if status == 200 and version:
                return str(version)
        return None

    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        """A positive check (SPEC 6.3, item 4): the config server is up, and the query endpoint answers while an
        application is active."""
        runtime = _runtime()
        client = session.client
        if getattr(client, "closed", False):
            return False
        try:
            if _health(runtime, client) is not None:
                return False
            return runtime._deployed(client) is None or _serving(runtime, client) is None
        except Exception:  # noqa: BLE001 - any failure means not valid
            return False

    def close(self, session: Session) -> None:
        if session.owned:
            session.client.close()
            # the runtime's Client holds no connection (urllib per request), so its close() changes nothing; the mark
            # makes an owned client that was closed invalid
            session.client.closed = True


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
        # The runtime's records carry the key under "id" (its _project), whatever the key field is called.
        key = fields.pop("id") if "id" in fields else fields.pop(key_field, None)
        if key_field != "id" and key_field in fields and fields[key_field] == key:
            fields.pop(key_field)
        score = fields.pop("score", None) if scored else None
        highlight = fields.pop("highlight", None) if node.get("highlighted") else None
        explanation = fields.pop("explanation", None) if node.get("explain") else None
        vectors = None
        if with_vectors:
            vectors = {name: fields.pop(name) for name in list(fields) if name in vector_names}
        return Candidate(key, score, fields, vectors=vectors, highlight=highlight, explanation=explanation)

    if raw and all(isinstance(item, dict) and set(item) >= {"group", "hits"} for item in raw):
        return [{"group": item["group"], "hits": [candidate(hit) for hit in item["hits"]]} for item in raw]
    return [candidate(row) for row in raw]


driver = VespaDriver()
"""The entry point object (`vecdsl.drivers`: `vespa = "vecdsl_driver_vespa:driver"`)."""
