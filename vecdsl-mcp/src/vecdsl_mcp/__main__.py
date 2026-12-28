"""Entry point: `vecdsl-mcp` or `python -m vecdsl_mcp`."""

from __future__ import annotations

import argparse
import logging
import sys

from . import __version__
from .config import ConfigError, load


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vecdsl-mcp", description="The vecDSL MCP server (stdio by default). Connections for vecdsl_execute come "
        "from the configuration file (--config or VECDSL_MCP_CONFIG) or VECDSL_MCP_URL, never from tool arguments.")
    parser.add_argument("--config", help="TOML file with [connections.<name>] tables, row_limit and timeout_ms")
    parser.add_argument("--allow-write", action="store_true",
                        help="let vecdsl_execute run statements that write or create (default: read-only)")
    parser.add_argument("--row-limit", type=int, help="rows returned per result set (default 100)")
    parser.add_argument("--timeout-ms", type=int, help="time limit per vecdsl_execute call (default 30000)")
    parser.add_argument("--transport", choices=("stdio", "streamable-http"), default="stdio")
    parser.add_argument("--host", default="127.0.0.1", help="streamable-http only (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="streamable-http only (default 8765)")
    parser.add_argument("--check", action="store_true",
                        help="start the toolchain, print the configuration and the toolchain identity, and exit")
    parser.add_argument("--version", action="version", version=f"vecdsl-mcp {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="vecdsl-mcp: %(levelname)s %(message)s")
    try:
        config = load(args.config, allow_write=args.allow_write, row_limit=args.row_limit, timeout_ms=args.timeout_ms)
    except ConfigError as error:
        print(f"vecdsl-mcp: configuration error: {error}", file=sys.stderr)
        return 2
    from .server import build_server

    if args.check:
        from . import _bridge

        described = _bridge.initialize()
        print(f"vecdsl-mcp {__version__}; toolchain {described.get('toolchain')} ({described.get('build')}); "
              f"language {described.get('language')}; config: {config.source}; write: "
              f"{'allowed' if config.allow_write else 'refused'}; row limit {config.row_limit}; timeout "
              f"{config.timeout_ms} ms; connections: "
              + (", ".join(f"{c.name}={c.url}" for c in config.connections.values()) or "none"))
        return 0
    server, connections = build_server(config)
    logging.getLogger("vecdsl_mcp").info(
        "vecdsl-mcp %s on %s; write %s; connections: %s", __version__, args.transport,
        "allowed" if config.allow_write else "refused", ", ".join(config.connections) or "none")
    try:
        if args.transport == "stdio":
            server.run("stdio")
        else:
            server.run("streamable-http", host=args.host, port=args.port)
    finally:
        connections.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
