"""vecdsl-driver-mongodb: the VDBC 0.1 vendor driver for MongoDB with MongoDB Search and Vector Search, through PyMongo.

The driver implements the Driver SPI of `vecdsl.spi` (SPEC 9.1). It runs the generated statement methods the core hands
it in each plan; it holds no mapping from vecDSL to MongoDB commands (the generator builds every command document, index
definition and pipeline). The generated runtime library `vecdsl_mongodb_runtime` and the shared result-shape module
`vecdsl_shapes` it imports ship in this distribution byte for byte as `vecdsl gen --target mongodb --lang python` writes
them (the core refuses to load a program whose generated runtime differs, SPEC 9.1). `vecdsl_shapes` is the same file
the OpenSearch driver ships (generator/common/shapes; README, "The shared result-shape module").

The target is one mongod with mongot as a single-node replica set, as the image `mongodb/mongodb-atlas-local:9.0.4` of the
generated compose file runs them; an Atlas cluster (`mongodb+srv://`) is not a target.

Where the driver adds code, and why (everything else is the generated code and its runtime):

| code | why |
|---|---|
| URL `vecdsl:mongodb:mongodb://<host>:<port>/[?<options>]` and the options `user`, `passwordEnv`, `timeoutSeconds` | the generated program reads `VECDSL_MONGODB_URI`, the user from `VECDSL_MONGODB_USER` and the password from `VECDSL_MONGODB_PASSWORD`; a VDBC connection takes the server from the URL and the credential from the variables the options name, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10) |
| refusals of the URL: user information, `mongodb+srv://`, a database in the path | credentials never travel in a URL (SPEC 10); an Atlas cluster is not a target; the path of a MongoDB URI names the authentication database, which the generated runtime fixes to `admin` (a user of another database connects through `wrap`) |
| the runtime's `Client` built without its constructor, and one `ping` at `connect` | the runtime's constructor reads the user and the password from `os.environ`; the driver reads them through the resolver and builds the `MongoClient` with the runtime's own settings (the three timeouts, `appname` vecdsl, `authSource` admin); PyMongo connects lazily, so the driver asks the server once at `connect`, which makes an unreachable server or a wrong password a connect error (VN000) rather than the first statement's |
| `wrap`: the runtime's `Client` built over the application's `MongoClient` | the runtime has no constructor that adopts a client; nothing is changed on the application's client (no session settings) |
| hits: the key field, `score`, `highlights` (or the module's `highlight`) and `explanation` taken out of each record | the runtime returns one record per hit with the key, `score` (canonical) and the fields side by side, a keyword search's highlights and score details as members; the SPI wants `{key, score, fields, highlight, explanation}` (SPEC 9.3) |
| `translate` | PyMongo's errors (behind the runtime's `MongodbFailure`) to VDBC codes by the server's error code and code name; the message, `<code> <codeName>` and the exception unchanged (SPEC 8.3); a wait of the runtime that passes its limit (an index build, a write mongot does not show yet) is VT000 with the vendor code `vecdsl.visibility` (SPEC 6.4, "Execution", item 9; D26) |
| `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |

Not offered: cancellation (`features().cancel` false: the generated runtime runs commands and aggregations without an
operation id the driver could pass to `killOp`, and PyMongo cannot interrupt its own call from another thread) and a
vendor-enforced statement timeout (`features().timeout` is "core"). `timeoutSeconds` (30 s, as in the generated
programs) is PyMongo's server selection, connect and socket timeout, which bounds each command of a statement, not the
statement. Transactions are the program's `transaction` statement, not a VDBC transaction (`features().transactions`
none, D6).

Visibility (D26): the waits are the generated runtime's (every write into a collection with search indexes polls mongot
until it shows the write; created and updated search indexes are awaited until READY and queryable on their new
definition). The driver adds none (SPEC 9.4, rule 6).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

from vecdsl import _driver, spi, vdbc
from vecdsl._driver import Candidate, Descriptor, Session, VendorFailure

__version__ = "0.1.0"

VENDOR = "mongodb"
SDK_PACKAGE = "pymongo"
SUPPORTED = "pymongo>=4.20.0,<4.21"
"""The range the generated Python code pins (requirements.txt and `vecdsl_mongodb_runtime.requirement()`)."""
DEFAULT_USER_ENV = "VECDSL_MONGODB_USER"
"""The variable the generated programs (and the compose file's root user) read the user from; unset: no authentication."""
DEFAULT_PASSWORD_ENV = "VECDSL_MONGODB_PASSWORD"
"""The variable the generated programs (and the compose file) read the password from."""
DEFAULT_TIMEOUT_SECONDS = 30.0
"""The timeout of the generated programs (`timeout_seconds` of their `connect`)."""
AUTH_SOURCE = "admin"
"""The authentication database of the generated runtime."""
VISIBILITY = "vecdsl.visibility"
"""The vendor code of a runtime wait that passed its limit (SPEC 6.4, "Execution", item 9)."""
_PREFIX = "vecdsl:mongodb:"
_OPTIONS = ("user", "passwordEnv", "timeoutSeconds")
_EXISTS_CODES = {11000, 11001, 12582, 48, 68, 85, 86, 112}
"""DuplicateKey (and its legacy forms), NamespaceExists, IndexAlreadyExists, IndexOptionsConflict, IndexKeySpecsConflict,
WriteConflict."""
_MISSING_CODES = {26, 27, 11, 31}
"""NamespaceNotFound, IndexNotFound, UserNotFound, RoleNotFound."""
_AUTH_CODES = {13, 18, 8000}
"""Unauthorized, AuthenticationFailed, AtlasError (authentication)."""
_TRANSIENT_CODES = {6, 7, 89, 91, 189, 262, 9001, 10107, 11600, 11602, 13435, 13436, 64}
"""HostUnreachable, HostNotFound, NetworkTimeout (timeout below), ShutdownInProgress, PrimarySteppedDown,
ExceededTimeLimit (timeout below), SocketException, NotWritablePrimary, InterruptedAtShutdown,
InterruptedDueToReplStateChange, NotPrimaryNoSecondaryOk, NotPrimaryOrSecondary, WriteConcernFailed."""
_TIMEOUT_CODES = {50, 89, 262}
"""MaxTimeMSExpired, NetworkTimeout, ExceededTimeLimit."""


def _runtime() -> ModuleType:
    """The runtime library; it checks the installed SDK when it is imported (`check_sdk`), which is VN003 here."""
    try:
        import vecdsl_mongodb_runtime as runtime
    except ImportError as error:
        if "is not supported" in str(error) or "is not installed" in str(error):
            raise _driver.error("VN003", f"{error} (the driver supports {SUPPORTED})", error) from error
        raise
    _driver.use_env(runtime)
    module: ModuleType = runtime
    return module


def _adopt(runtime: ModuleType, client: Any, url: str, timeout: float) -> Any:
    """A runtime `Client` over a `MongoClient` (the runtime's constructor would read the environment)."""
    adopted = runtime.Client.__new__(runtime.Client)
    adopted.url = url
    adopted.timeout_seconds = timeout
    adopted.mongo = client
    return adopted


def _endpoint(part: str) -> str:
    """The MongoDB URI of a VDBC URL; refuses what the driver does not connect to."""
    if part.startswith("mongodb+srv://"):
        raise _driver.error("VN000", "mongodb+srv:// names an Atlas cluster, which is not a target of the generated "
                                     "programs; connect to the Atlas Local deployment with mongodb://<host>:<port>")
    if not part.startswith("mongodb://"):
        raise _driver.error("VN000", f"not a MongoDB URL: {part!r} (vecdsl:mongodb:mongodb://<host>:27017/)")
    authority = part[len("mongodb://"):].split("/", 1)[0].split("?", 1)[0]
    if "@" in authority:
        raise _driver.error("VN000", "the server URL must not contain user information; name the user in the option user "
                                     "and the password's variable in passwordEnv")
    if not authority:
        raise _driver.error("VN000", f"not a MongoDB URL: {part!r} (no host)")
    try:
        parsed = urlsplit("mongodb://" + authority.split(",", 1)[0])
        parsed.port  # noqa: B018 - raises ValueError on a port that is not a number
    except ValueError as error:
        raise _driver.error("VN000", f"not a MongoDB URL: {part!r} ({error})") from None
    rest = part[len("mongodb://") + len(authority):]
    path = rest.split("?", 1)[0]
    if path not in ("", "/"):
        raise _driver.error("VN000", f"the URL names the database {path.lstrip('/')!r}: the path of a MongoDB URI is its "
                                     "authentication database, which the generated programs fix to admin, and a vecDSL "
                                     "logical database is a MongoDB database the program names; a user of another "
                                     "database connects through wrap")
    return part


class MongodbDriver:
    """The MongoDB driver. One instance per process, shared by every connection."""

    def descriptor(self) -> Descriptor:
        return Descriptor(VENDOR, __version__, _driver.sdk_info(SDK_PACKAGE, SUPPORTED),
                          vdbc_version="0.1", vecdsl_range=">=1.0,<2.0")

    def features(self) -> vdbc.DriverFeatures:
        # windowedTotals: a vector search's with-total and aggregate run in $facet after $vectorSearch, whose limit is
        # the window, and the shared result-shape module counts its candidate window (MAPPING.md note 20)
        return _driver.features(cancel=False, timeout="core", windowed_totals=True, session_settings=())

    def accepts(self, url: str) -> bool:
        part = url[len(_PREFIX):] if url.startswith(_PREFIX) else ""
        return part.startswith(("mongodb://", "mongodb+srv://")) and len(part.split("//", 1)[1]) > 0

    def open(self, url: str, options: Mapping[str, Any], env: Callable[[str], str | None]) -> Session:
        if not self.accepts(url):
            raise _driver.error("VN000", f"not a MongoDB URL: {url!r} (vecdsl:mongodb:mongodb://<host>:27017/)")
        unknown = sorted(set(options) - set(_OPTIONS))
        if unknown:
            raise _driver.error("VN000", f"unknown MongoDB connection options {unknown}; known: {list(_OPTIONS)}")
        part = _endpoint(url[len(_PREFIX):])
        runtime = _runtime()
        from pymongo import MongoClient

        value = options.get("timeoutSeconds")
        timeout = DEFAULT_TIMEOUT_SECONDS if value is None else float(value)
        millis = int(timeout * 1000)
        settings: dict[str, Any] = {"serverSelectionTimeoutMS": millis, "connectTimeoutMS": millis,
                                    "socketTimeoutMS": millis, "appname": "vecdsl"}
        # The user from the option, else the variable the generated programs read; unset: no authentication. The
        # password from the variable passwordEnv names; a user without a password is refused, as the runtime refuses it.
        user = options.get("user") or env(DEFAULT_USER_ENV)
        if user:
            variable = str(options.get("passwordEnv") or DEFAULT_PASSWORD_ENV)
            password = env(variable)
            if password is None:
                raise _driver.error("VN000", f"the environment variable {variable} is not set (the password of the "
                                             "MongoDB user)")
            settings.update(username=str(user), password=password, authSource=AUTH_SOURCE)
        client = MongoClient(part, **settings)
        try:
            client.admin.command("ping")
        except Exception as error:
            client.close()
            failure = self.translate(error)
            raise _driver.error("VT000" if failure.code == "VT000" else "VN000",
                                f"cannot connect to MongoDB: {failure.vendor_code}: {failure.vendor_message}",
                                error) from error
        return Session(True, client, _adopt(runtime, client, part, timeout))

    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        runtime = _runtime()
        from pymongo import MongoClient

        if not isinstance(client, MongoClient):
            raise _driver.error("VN004", f"a MongoDB connection wraps a pymongo.MongoClient, not "
                                         f"{type(client).__module__}.{type(client).__qualname__}")
        if options:
            raise _driver.error("VN000", f"a wrapped MongoDB connection takes no options, got {sorted(options)}")
        return Session(False, client, _adopt(runtime, client, "the application's MongoClient", DEFAULT_TIMEOUT_SECONDS),
                       [])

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
        mongo = _pymongo_error(error)
        if mongo is not None:
            kind = type(mongo).__name__
            mro = [cls.__name__ for cls in type(mongo).__mro__]
            number = getattr(mongo, "code", None)
            details = getattr(mongo, "details", None)
            name = details.get("codeName") if isinstance(details, dict) else None
            code = f"{number} {name}" if isinstance(number, int) and name else (str(number) if isinstance(number, int)
                                                                                 else kind)
            labels = (details or {}).get("errorLabels", []) if isinstance(details, dict) else []
            if kind == "InvalidOperation" and "after close" in str(mongo).lower():
                return VendorFailure("VN001", True, kind, message)
            if kind in ("ExecutionTimeout", "NetworkTimeout", "WTimeoutError") or number in _TIMEOUT_CODES:
                return VendorFailure("VT000", True, code, message)
            if "OperationFailure" not in mro and ("ConnectionFailure" in mro or "ServerSelectionTimeoutError" in mro
                                                  or "AutoReconnect" in mro):
                return VendorFailure("VN000", True, code, message)
            if "OperationFailure" in mro and number in _AUTH_CODES:
                return VendorFailure("VN000", True, code, message)
            if number in _EXISTS_CODES or kind == "DuplicateKeyError":
                return VendorFailure("VE002", False, code, message)
            if number in _MISSING_CODES:
                return VendorFailure("VE003", False, code, message)
            if number in _TRANSIENT_CODES or "TransientTransactionError" in labels or \
                    "RetryableWriteError" in labels:
                return VendorFailure("VE001", True, code, message)
            return VendorFailure("VE000", False, code, message)
        name = type(error).__name__
        if isinstance(error, TimeoutError):
            # the runtime's bounded waits: await_index, the probes after a write, update_search_index (D26)
            return VendorFailure("VT000", True, VISIBILITY, message)
        if "already exist" in lowered:
            return VendorFailure("VE002", False, name, message)
        if isinstance(error, KeyError) or "not found" in lowered or "does not exist" in lowered:
            return VendorFailure("VE003", False, name, message)
        return VendorFailure("VE000", False, name, message)

    def server_version(self, session: Session) -> str | None:
        """The server's version (`buildInfo`, `version`), for example "9.0.4"."""
        info = session.client.admin.command("buildInfo")
        version = info.get("version") if isinstance(info, Mapping) else None
        return None if version is None else str(version)

    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        """A positive check of the client (SPEC 6.3, item 4): the server answers `ping` (a closed MongoClient raises)."""
        try:
            answer = session.client.admin.command("ping")
            return bool(isinstance(answer, Mapping) and float(answer.get("ok", 0)) == 1.0)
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


def _pymongo_error(error: BaseException) -> Any:
    """The first error of PyMongo (`pymongo.errors.PyMongoError`) in the chain, if any."""
    for item in _causes(error):
        if any(cls.__name__ == "PyMongoError" and cls.__module__.startswith("pymongo") for cls in type(item).__mro__):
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
        key = fields.pop(key_field) if key_field in fields else fields.pop("_id", fields.pop("id", None))
        score = fields.pop("score", None) if scored else None
        # mongot's highlights ($meta searchHighlights) as the target gives them; the shared module names them highlight
        highlight = None
        explanation = None
        if node.get("highlighted"):
            highlight = fields.pop("highlights", None)
            if highlight is None:
                highlight = fields.pop("highlight", None)
        if node.get("explain"):
            explanation = fields.pop("explanation", None)
        vectors = None
        if with_vectors:
            vectors = {name: fields.pop(name) for name in list(fields) if name in vector_names}
        return Candidate(key, score, fields, vectors=vectors, highlight=highlight, explanation=explanation)

    if raw and all(isinstance(item, dict) and set(item) >= {"group", "hits"} for item in raw):
        return [{"group": item["group"], "hits": [candidate(hit) for hit in item["hits"]]} for item in raw]
    return [candidate(row) for row in raw]


driver = MongodbDriver()
"""The entry point object (`vecdsl.drivers`: `mongodb = "vecdsl_driver_mongodb:driver"`)."""
