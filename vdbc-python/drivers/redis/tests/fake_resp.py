"""A fake RESP2 server for the driver's tests: TCP on 127.0.0.1, a few commands only.

It is not Redis. It answers HELLO with an error (as a RESP2-only server would not; redis-py sends no HELLO for
protocol 2), AUTH (kept in `auths`, so a test can see which user the client sent; the password is never kept), PING,
INFO server, SELECT and CLIENT SETINFO, and any other command with `-ERR unknown command`. `close()` stops it.
"""

from __future__ import annotations

import socket
import socketserver
import threading
from typing import Any

VERSION = "8.10.3"


def _read_command(stream: Any) -> list[str] | None:
    header = stream.readline()
    if not header:
        return None
    if not header.startswith(b"*"):
        return header.decode().split()
    parts = []
    for _ in range(int(header[1:].strip())):
        size = int(stream.readline()[1:].strip())
        parts.append(stream.read(size + 2)[:-2].decode("utf-8", errors="replace"))
    return parts


class FakeRedis:
    """The server and what it saw; `port` is its port."""

    def __init__(self, password: str | None = None) -> None:
        self.password = password
        self.auths: list[tuple[str | None, bool]] = []
        self.commands: list[str] = []
        fake = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                authenticated = fake.password is None
                while True:
                    command = _read_command(self.rfile)
                    if command is None:
                        return
                    name = command[0].upper()
                    fake.commands.append(name)
                    if name == "AUTH":
                        user = command[1] if len(command) == 3 else None
                        ok = command[-1] == fake.password
                        fake.auths.append((user, ok))
                        authenticated = ok
                        reply = b"+OK\r\n" if ok else b"-WRONGPASS invalid username-password pair or user is disabled.\r\n"
                    elif not authenticated:
                        reply = b"-NOAUTH Authentication required.\r\n"
                    elif name == "PING":
                        reply = b"+PONG\r\n"
                    elif name == "INFO":
                        body = f"# Server\r\nredis_version:{VERSION}\r\nredis_mode:standalone\r\n".encode()
                        reply = b"$" + str(len(body)).encode() + b"\r\n" + body + b"\r\n"
                    elif name in ("SELECT", "CLIENT"):
                        reply = b"+OK\r\n"
                    else:
                        reply = f"-ERR unknown command '{command[0]}', with args beginning with: \r\n".encode()
                    self.wfile.write(reply)

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self._server = Server(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def closed_port() -> int:
    """A local port nothing listens on (bound and released at once)."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
    return port
