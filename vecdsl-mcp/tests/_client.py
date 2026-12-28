"""A real MCP client over stdio for the tests: the server runs as `python -m vecdsl_mcp` in a child process, exactly as
Claude Desktop or Claude Code start it, and the client is the official SDK's."""

from __future__ import annotations

import os
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import anyio
from mcp import Client
from mcp.client.stdio import StdioServerParameters

ROOT = Path(__file__).resolve().parents[2]
"""The repository root when the tests run from the repository; the packaged data does not need it."""
DEMO = (Path(__file__).resolve().parents[1] / "src" / "vecdsl_mcp" / "data" / "samples" / "duckdb_demo.vecDSL")
PASS_THROUGH = ("VECDSL_CLI_JAR", "JAVA_HOME", "VECDSL_TOOLCHAIN_LOG", "XDG_CACHE_HOME", "LOCALAPPDATA", "TMPDIR",
                "TEMP", "TMP", "SYSTEMROOT")


def demo() -> str:
    return DEMO.read_text(encoding="utf-8")


def server_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """The SDK starts the server with a small default environment; the toolchain variables are passed on."""
    env = {k: v for k, v in os.environ.items() if k in PASS_THROUGH}
    env.update(extra or {})
    return env


@asynccontextmanager
async def connect(*args: str, env: dict[str, str] | None = None, cwd: str | None = None) -> AsyncIterator[Client]:
    params = StdioServerParameters(command=sys.executable, args=["-m", "vecdsl_mcp", *args],
                                   env=server_env(env), cwd=cwd)
    async with Client(params, read_timeout_seconds=240) as client:
        yield client


def run(scenario: Callable[[], Awaitable[Any]]) -> Any:
    return anyio.run(scenario)


def structured(result: Any) -> dict[str, Any]:
    assert result.structured_content is not None, result
    return dict(result.structured_content)
