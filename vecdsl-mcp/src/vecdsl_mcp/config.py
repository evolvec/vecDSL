"""Server-side configuration: the connections vecdsl_execute may use, the write switch, the row limit and the timeout.

Connections come only from here (a TOML file or environment variables), never from tool arguments, so a model that
calls the server can reach exactly the databases its operator listed and nothing else (README, "Safety model").

Sources, later ones overriding earlier ones:

1. the TOML file named by ``--config`` or by the environment variable ``VECDSL_MCP_CONFIG``;
2. ``VECDSL_MCP_URL``: one VDBC URL, registered as the connection ``default`` (when the file has no ``default``);
3. ``VECDSL_MCP_ROW_LIMIT`` and ``VECDSL_MCP_TIMEOUT_MS``;
4. the command-line options ``--row-limit``, ``--timeout-ms`` and ``--allow-write``.

Writes are allowed only by the command-line flag ``--allow-write``; no file key and no environment variable turns them
on, so allowing writes is always visible in the client's server definition. A connection with ``read_only = true``
stays read-only even then.

File format::

    row_limit = 100          # rows returned per result set (default 100, at most 10000)
    timeout_ms = 30000       # per call (default 30000, at most 600000)

    [connections.catalog]
    url = "vecdsl:duckdb:./catalog.duckdb"
    description = "Product catalogue (DuckDB file)"
    read_only = true         # optional
    [connections.catalog.options]   # optional: the driver's connect options, never secrets
    readOnly = true
"""

from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CONFIG_ENV = "VECDSL_MCP_CONFIG"
URL_ENV = "VECDSL_MCP_URL"
ROW_LIMIT_ENV = "VECDSL_MCP_ROW_LIMIT"
TIMEOUT_ENV = "VECDSL_MCP_TIMEOUT_MS"

DEFAULT_ROW_LIMIT = 100
MAX_ROW_LIMIT = 10_000
DEFAULT_TIMEOUT_MS = 30_000
MAX_TIMEOUT_MS = 600_000

_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")
_KNOWN_TOP = {"row_limit", "timeout_ms", "connections"}
_KNOWN_CONNECTION = {"url", "description", "read_only", "options"}


class ConfigError(ValueError):
    """The configuration cannot be used; the server does not start."""


@dataclass(frozen=True)
class ConnectionConfig:
    name: str
    url: str
    description: str = ""
    read_only: bool = False
    options: Mapping[str, Any] = field(default_factory=dict)

    @property
    def vendor(self) -> str:
        return self.url.split(":", 2)[1] if self.url.count(":") >= 2 else ""


@dataclass(frozen=True)
class ServerConfig:
    connections: Mapping[str, ConnectionConfig] = field(default_factory=dict)
    allow_write: bool = False
    row_limit: int = DEFAULT_ROW_LIMIT
    timeout_ms: int = DEFAULT_TIMEOUT_MS
    source: str = "defaults"

    def writable(self, connection: ConnectionConfig) -> bool:
        return self.allow_write and not connection.read_only


def _int(value: Any, what: str, low: int, high: int) -> int:
    if isinstance(value, bool):
        raise ConfigError(f"{what} must be an integer, not a boolean")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ConfigError(f"{what} must be an integer, got {value!r}") from None
    if not low <= number <= high:
        raise ConfigError(f"{what} must be between {low} and {high}, got {number}")
    return number


def _connection(name: str, entry: Any) -> ConnectionConfig:
    if not _NAME.match(name):
        raise ConfigError(f"connection name {name!r}: letters, digits, '_', '.', '-', starting with a letter")
    if not isinstance(entry, Mapping):
        raise ConfigError(f"[connections.{name}] must be a table")
    unknown = set(entry) - _KNOWN_CONNECTION
    if unknown:
        raise ConfigError(f"[connections.{name}]: unknown key(s) {', '.join(sorted(unknown))}")
    url = entry.get("url")
    if not isinstance(url, str) or not url.startswith("vecdsl:") or url.count(":") < 2:
        raise ConfigError(f"[connections.{name}] url must be a VDBC URL vecdsl:<vendor>:<vendor part>, got {url!r}")
    options = entry.get("options", {})
    if not isinstance(options, Mapping):
        raise ConfigError(f"[connections.{name}.options] must be a table")
    read_only = entry.get("read_only", False)
    if not isinstance(read_only, bool):
        raise ConfigError(f"[connections.{name}] read_only must be true or false")
    return ConnectionConfig(name, url, str(entry.get("description", "")), read_only, dict(options))


def load(path: str | os.PathLike[str] | None = None, *, allow_write: bool = False, row_limit: int | None = None,
         timeout_ms: int | None = None, environ: Mapping[str, str] | None = None) -> ServerConfig:
    env = os.environ if environ is None else environ
    connections: dict[str, ConnectionConfig] = {}
    limit, timeout = DEFAULT_ROW_LIMIT, DEFAULT_TIMEOUT_MS
    sources: list[str] = []
    file_path = path if path is not None else env.get(CONFIG_ENV) or None
    if file_path is not None:
        file = Path(file_path)
        try:
            document = tomllib.loads(file.read_text(encoding="utf-8"))
        except OSError as error:
            raise ConfigError(f"cannot read the configuration file {file}: {error}") from None
        except tomllib.TOMLDecodeError as error:
            raise ConfigError(f"the configuration file {file} is not valid TOML: {error}") from None
        unknown = set(document) - _KNOWN_TOP
        if unknown:
            hint = " (writes are allowed only by the command-line flag --allow-write)" if "allow_write" in unknown else ""
            raise ConfigError(f"{file}: unknown key(s) {', '.join(sorted(unknown))}{hint}")
        if "row_limit" in document:
            limit = _int(document["row_limit"], "row_limit", 1, MAX_ROW_LIMIT)
        if "timeout_ms" in document:
            timeout = _int(document["timeout_ms"], "timeout_ms", 1, MAX_TIMEOUT_MS)
        tables = document.get("connections", {})
        if not isinstance(tables, Mapping):
            raise ConfigError(f"{file}: connections must be a table of tables")
        for name, entry in tables.items():
            connections[name] = _connection(name, entry)
        sources.append(str(file))
    url = env.get(URL_ENV)
    if url and "default" not in connections:
        connections["default"] = _connection("default", {"url": url, "description": f"from {URL_ENV}"})
        sources.append(URL_ENV)
    if env.get(ROW_LIMIT_ENV):
        limit = _int(env[ROW_LIMIT_ENV], ROW_LIMIT_ENV, 1, MAX_ROW_LIMIT)
        sources.append(ROW_LIMIT_ENV)
    if env.get(TIMEOUT_ENV):
        timeout = _int(env[TIMEOUT_ENV], TIMEOUT_ENV, 1, MAX_TIMEOUT_MS)
        sources.append(TIMEOUT_ENV)
    if row_limit is not None:
        limit = _int(row_limit, "--row-limit", 1, MAX_ROW_LIMIT)
    if timeout_ms is not None:
        timeout = _int(timeout_ms, "--timeout-ms", 1, MAX_TIMEOUT_MS)
    return ServerConfig(connections, allow_write, limit, timeout, ", ".join(sources) or "defaults")
