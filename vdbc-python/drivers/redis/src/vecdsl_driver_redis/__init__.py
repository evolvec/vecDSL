"""vecdsl-driver-redis: the VDBC 0.1 vendor driver for Redis Open Source with the Query Engine, through `redis-py`.

The driver implements the Driver SPI of `vecdsl.spi` (SPEC 9.1). It runs the generated statement methods the core hands
it in each plan; it holds no mapping from vecDSL to Redis commands (the generator builds every command's arguments).
The generated runtime library `vecdsl_redis_runtime` ships in this distribution byte for byte as
`vecdsl gen --target redis --lang python` writes it (the core refuses to load a program whose generated runtime
differs, SPEC 9.1).

The runtime talks RESP2 over one connection (`redis.Connection`: `send_command` and `read_response`, without the
client's reply callbacks), reads and writes JSON documents (RedisJSON) and queries them with the Query Engine
(RediSearch). Both modules are part of Redis Open Source 8 (the compose file's `redis:8.10.3-trixie`).

Where the driver adds code, and why (everything else is the generated code and its runtime):

| code | why |
|---|---|
| URL `vecdsl:redis:redis://<host>:<port>` and `vecdsl:redis:rediss://...`, the options `username`, `passwordEnv`, `timeoutSeconds` | the generated program reads `VECDSL_REDIS_URL`, the user from `VECDSL_REDIS_USER` and the password from `VECDSL_REDIS_PASSWORD`; a VDBC connection takes the server from the URL and the credential from the variable the option names, through the connection's resolver (SPEC 6.1, item 4; 6.3, item 1; 10) |
| the runtime's `Client` built without its constructor | the runtime's constructor reads the user and password from `os.environ`; the driver reads them through the resolver and opens one `redis.Redis` with a single connection (RESP2, no retries: one connect attempt), whose connection the runtime's `Client` uses |
| logical databases | the Query Engine indexes database 0 only (FT.CREATE answers "Cannot create index on db != 0"), so a URL that names another numbered database is refused at `open` (VN000), as the runtime refuses it; the generator's logical databases are name prefixes in database 0 (redis MAPPING.md) |
| `wrap`: a connection of its own to the application's server | the runtime needs RESP2 replies on a connection nobody else reads from; the driver opens one more connection with the application's client's connection settings (server, user, password, TLS, timeouts) and protocol 2, leaves the application's client and its pool unchanged, and closes only its own connection |
| hits: the key field (`id` in the runtime's records), `score` taken out of each record | the runtime returns one record per hit with the key under `id`, `score` (canonical) and the returned fields side by side; the SPI wants `{key, score, fields}` (SPEC 9.3) |
| `translate` | redis-py's errors to VDBC codes by the error prefix of the reply (`ERR`, `WRONGTYPE`, `NOPERM`, ...) and the Query Engine's message; the message, the prefix and the exception unchanged (SPEC 8.3) |
| `env` through the connection's resolver | the runtime's `env(name)` reads the process environment (SPEC 6.4, Binding, item 6) |

Not offered: cancellation (`features().cancel` false: a command that runs on the server cannot be stopped from the
client; CLIENT KILL would close the connection the statement runs on) and a vendor-enforced statement timeout
(`features().timeout` is "core"). What redis-py offers is the socket timeout per reply (`timeoutSeconds`, 30 s as in
the generated runtime), which bounds each command of a statement, not the statement.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from types import ModuleType
from typing import Any
from urllib.parse import unquote, urlsplit

from vecdsl import _driver, spi, vdbc
from vecdsl._driver import Candidate, Descriptor, Session, VendorFailure

__version__ = "0.1.0"

VENDOR = "redis"
SDK_PACKAGE = "redis"
SUPPORTED = "redis>=8.1.0,<8.2"
"""The range the generated Python code pins (requirements.txt and `vecdsl_redis_runtime.requirement()`)."""
DEFAULT_USER_ENV = "VECDSL_REDIS_USER"
"""The variable the generated programs read the user from; unset (and no `username`): the default user."""
DEFAULT_PASSWORD_ENV = "VECDSL_REDIS_PASSWORD"
"""The variable the generated programs (and the compose file's `requirepass`) read the password from."""
DEFAULT_TIMEOUT_SECONDS = 30.0
"""The socket timeout per reply of the generated runtime (three times its connect timeout of 10 s)."""
CONNECT_TIMEOUT_SECONDS = 10.0
"""The connect timeout of the generated runtime."""
_PREFIX = "vecdsl:redis:"
_OPTIONS = ("username", "passwordEnv", "timeoutSeconds")
_MISSING = ("unknown index name", "no such index", "unknown index", "not found", "unknown alias", "alias does not exist",
            "no such user", "user does not exist")
_EXISTS = ("index already exists", "alias already exists", "already exists")
_TRANSIENT_PREFIXES = ("LOADING", "BUSY", "TRYAGAIN", "OOM", "MASTERDOWN", "CLUSTERDOWN")


def _runtime() -> ModuleType:
    """The runtime library; it checks the installed SDK when it is imported (`check_sdk`), which is VN003 here."""
    try:
        import vecdsl_redis_runtime as runtime
    except ImportError as error:
        if "is not supported" in str(error) or "is not installed" in str(error):
            raise _driver.error("VN003", f"{error} (the driver supports {SUPPORTED})", error) from error
        raise
    _driver.use_env(runtime)
    module: ModuleType = runtime
    return module


def _adopt(runtime: ModuleType, connection: Any) -> Any:
    """A runtime `Client` over a connection (the runtime's constructor would read the environment)."""
    client = runtime.Client.__new__(runtime.Client)
    client.connection = connection
    return client


def _endpoint(part: str) -> tuple[str, str, int]:
    """Scheme, host and port of a redis:// or rediss:// URL; refuses what the runtime refuses, and user information."""
    try:
        parsed = urlsplit(part)
        port = parsed.port
    except ValueError as error:
        raise _driver.error("VN000", f"not a Redis URL: {part!r} ({error})") from None
    if parsed.scheme not in ("redis", "rediss") or not parsed.hostname:
        raise _driver.error("VN000", f"not a Redis URL: {part!r} (vecdsl:redis:redis://<host>:6379 or "
                                     "vecdsl:redis:rediss://<host>:<port>)")
    if "@" in (parsed.netloc or ""):
        raise _driver.error("VN000", "the server URL must not contain user information; name the user in the option "
                                     "username and the password's variable in passwordEnv")
    if parsed.query or parsed.fragment:
        raise _driver.error("VN000", f"a Redis URL takes no query or fragment: {part!r}")
    database = unquote(parsed.path).lstrip("/")
    if database not in ("", "0"):
        raise _driver.error("VN000", f"the URL names database {database}: the Query Engine indexes only database 0 "
                                     "(FT.CREATE answers 'Cannot create index on db != 0'); a vecDSL logical database "
                                     "is a name prefix in database 0")
    return parsed.scheme, parsed.hostname, port or 6379


class RedisDriver:
    """The Redis driver. One instance per process, shared by every connection."""

    def descriptor(self) -> Descriptor:
        return Descriptor(VENDOR, __version__, _driver.sdk_info(SDK_PACKAGE, SUPPORTED),
                          vdbc_version="0.1", vecdsl_range=">=1.0,<2.0")

    def features(self) -> vdbc.DriverFeatures:
        return _driver.features(cancel=False, timeout="core", windowed_totals=False, session_settings=())

    def accepts(self, url: str) -> bool:
        part = url[len(_PREFIX):] if url.startswith(_PREFIX) else ""
        return part.startswith(("redis://", "rediss://")) and len(part.split("//", 1)[1]) > 0

    def open(self, url: str, options: Mapping[str, Any], env: Callable[[str], str | None]) -> Session:
        if not self.accepts(url):
            raise _driver.error("VN000", f"not a Redis URL: {url!r} (vecdsl:redis:redis://<host>:6379)")
        unknown = sorted(set(options) - set(_OPTIONS))
        if unknown:
            raise _driver.error("VN000", f"unknown Redis connection options {unknown}; known: {list(_OPTIONS)}")
        scheme, host, port = _endpoint(url[len(_PREFIX):])
        runtime = _runtime()
        import redis
        from redis.backoff import NoBackoff
        from redis.retry import Retry

        value = options.get("timeoutSeconds")
        timeout = DEFAULT_TIMEOUT_SECONDS if value is None else float(value)
        # The user from the option, else the variable the generated programs read, else the default user; the
        # password from the variable passwordEnv names. An unset variable means no credential.
        username = options.get("username") or env(DEFAULT_USER_ENV)
        password = env(str(options.get("passwordEnv") or DEFAULT_PASSWORD_ENV))
        client = redis.Redis(host=host, port=port, db=0, username=str(username) if username else None,
                             password=password, ssl=scheme == "rediss", protocol=2,
                             socket_connect_timeout=min(CONNECT_TIMEOUT_SECONDS, timeout), socket_timeout=timeout,
                             retry=Retry(NoBackoff(), 0), retry_on_timeout=False, health_check_interval=0,
                             single_connection_client=True)
        return Session(True, client, _adopt(runtime, client.connection))

    def wrap(self, client: Any, options: Mapping[str, Any]) -> Session:
        runtime = _runtime()
        import redis

        if not isinstance(client, redis.Redis):
            raise _driver.error("VN004", f"a Redis connection wraps a redis.Redis, not "
                                         f"{type(client).__module__}.{type(client).__qualname__}")
        if options:
            raise _driver.error("VN000", f"a wrapped Redis connection takes no options, got {sorted(options)}")
        pool = client.connection_pool
        settings = dict(pool.connection_kwargs)
        if int(settings.get("db") or 0) != 0:
            raise _driver.error("VN000", f"the wrapped client uses database {settings.get('db')}: the Query Engine "
                                         "indexes only database 0")
        settings["protocol"] = 2
        if "maint_notifications_config" in settings:
            settings["maint_notifications_config"] = None  # push notifications need RESP3; the runtime reads RESP2
        connection = pool.connection_class(**settings)
        connection.connect()
        return Session(False, client, _adopt(runtime, connection), [])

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
        names = [cls.__name__ for item in _causes(error) for cls in type(item).__mro__]
        redis_error = _redis_error(error)
        if redis_error is not None:
            kind = type(redis_error).__name__
            mro = [cls.__name__ for cls in type(redis_error).__mro__]
            prefix = _prefix(redis_error)
            code = prefix or kind
            lowered = str(redis_error).lower()  # the reply's own message, wherever it sits in the chain
            if kind in ("AuthenticationError", "NoPermissionError", "AuthenticationWrongNumberOfArgsError") or \
                    prefix in ("NOAUTH", "WRONGPASS", "NOPERM"):
                return VendorFailure("VN000", True, code, message)
            if prefix in _TRANSIENT_PREFIXES or kind in ("BusyLoadingError", "TryAgainError", "OutOfMemoryError"):
                return VendorFailure("VE001", True, code, message)
            if "ResponseError" in mro:
                if any(phrase in lowered for phrase in _EXISTS):
                    return VendorFailure("VE002", False, code, message)
                if any(phrase in lowered for phrase in _MISSING):
                    return VendorFailure("VE003", False, code, message)
                return VendorFailure("VE000", False, code, message)
            if "TimeoutError" in mro or "TimeoutError" in names:
                return VendorFailure("VT000", True, code, message)
            if "ConnectionError" in mro:
                return VendorFailure("VN001" if "closed" in lowered else "VN000", True, code, message)
            return VendorFailure("VE000", False, code, message)
        name = type(error).__name__
        if name == "ConflictError":
            # the runtime's WATCH conflict: another client changed a written key, nothing was written
            return VendorFailure("VE002", False, "WATCH", message)
        if isinstance(error, TimeoutError):
            return VendorFailure("VT000", True, name, message)
        if any(phrase in lowered for phrase in _EXISTS):
            return VendorFailure("VE002", False, name, message)
        if isinstance(error, KeyError) or "not found" in lowered or "no vector" in lowered:
            return VendorFailure("VE003", False, name, message)
        return VendorFailure("VE000", False, name, message)

    def server_version(self, session: Session) -> str | None:
        """The server's version (`INFO server`, `redis_version`), for example "8.10.3"."""
        info = session.client.info("server")
        version = info.get("redis_version") if isinstance(info, dict) else None
        return None if version is None else str(version)

    def is_valid(self, session: Session, timeout_ms: int | None = None) -> bool:
        """A positive check of the connection (SPEC 6.3, item 4): the server answers PING on the runtime's connection."""
        try:
            return bool(session.runtime_client.call("PING") in (b"PONG", "PONG", True))
        except Exception:  # noqa: BLE001 - any failure means not valid
            return False

    def close(self, session: Session) -> None:
        if session.owned:
            session.client.close()
        else:
            session.runtime_client.close()  # the driver's own connection; the application's client stays open


def _causes(error: BaseException) -> list[BaseException]:
    found: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and current not in found and len(found) < 8:
        found.append(current)
        current = current.__cause__ or current.__context__
    return found


def _redis_error(error: BaseException) -> Any:
    """The first error of redis-py (`redis.exceptions.RedisError`) in the chain, if any."""
    for item in _causes(error):
        if any(cls.__name__ == "RedisError" and cls.__module__.startswith("redis") for cls in type(item).__mro__):
            return item
    return None


def _prefix(error: Any) -> str | None:
    """The error prefix of the reply: redis-py strips a known one (ERR, NOPERM, ...) and keeps it as `status_code`; an
    unknown one (WRONGTYPE, or the Query Engine's own codes such as SEARCH_INDEX_NOT_FOUND) stays the first word of the
    message."""
    status = getattr(error, "status_code", None)
    if isinstance(status, str) and status:
        return status
    first = str(error).split(" ", 1)[0]
    return first if len(first) > 1 and re.fullmatch(r"[A-Z][A-Z_]+", first) else None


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
        vectors = None
        if with_vectors:
            vectors = {name: fields.pop(name) for name in list(fields) if name in vector_names}
        return Candidate(key, score, fields, vectors=vectors)

    if raw and all(isinstance(item, dict) and set(item) >= {"group", "hits"} for item in raw):
        return [{"group": item["group"], "hits": [candidate(hit) for hit in item["hits"]]} for item in raw]
    return [candidate(row) for row in raw]


driver = RedisDriver()
"""The entry point object (`vecdsl.drivers`: `redis = "vecdsl_driver_redis:driver"`)."""
