#!/usr/bin/env python3
"""A TCP proxy that can stop answering, for T-EXEC-8 and T-CONN-6 (D33), shared by the three adapters.

Usage:
  python vdbc-tck/tools/stall_proxy.py --url vecdsl:<vendor>:<part> --mode forward|blackhole [--also <port>]...

The proxy listens on 127.0.0.1 (a free port) and prints one JSON line on standard output:
  {"url": <the VDBC URL with its first host:port replaced by the proxy's>, "port": <port>, "upstream": "<host>:<port>"}
or {"error": <reason>} with exit status 3 when the URL names no host and port (an embedded target). Each `--also` port
of the same host (a gRPC port a driver takes from its options, such as Qdrant's 6334 or Weaviate's 50051) gets a proxy
of its own, listed as "also": {"<port>": <proxy port>}, and freezes with the first.

`forward` passes bytes both ways until the line `freeze` arrives on standard input; from then on it reads and writes
nothing, and keeps every socket open: the vendor's request is in flight and its answer never comes, which is what a
machine that sleeps with a request in flight, or a network that drops without a reset, looks like to the SDK.
`blackhole` accepts connections and never reads or writes. End of standard input closes every socket and exits.
"""

from __future__ import annotations

import argparse
import json
import re
import socket
import sys
import threading
import time

ADDRESS = re.compile(r"^(?P<prefix>(?:[a-z][a-z0-9+.-]*://)?(?:[^/@]*@)?)"
                     r"(?P<host>\[[^\]]+\]|[^/:@?#,\[\]]+):(?P<port>\d+)", re.IGNORECASE)


def rewrite(url: str, port: int) -> tuple[str, str, int]:
    """The URL with its first host:port replaced by 127.0.0.1:<port>, and the upstream host and port."""
    match = re.match(r"^(vecdsl:[a-z][a-z0-9_-]*:)(.*)$", url, re.DOTALL)
    if match is None:
        raise ValueError(f"not a VDBC URL: {url!r}")
    head, part = match.groups()
    found = ADDRESS.match(part)
    if found is None:
        raise ValueError(f"the URL names no host:port (an embedded target or a default port): {url!r}")
    host = found.group("host").strip("[]")
    rewritten = head + found.group("prefix") + f"127.0.0.1:{port}" + part[found.end():]
    return rewritten, host, int(found.group("port"))


class Proxy:
    def __init__(self, upstream: tuple[str, int], mode: str) -> None:
        self.upstream = upstream
        self.mode = mode
        self.frozen = threading.Event()
        self.sockets: list[socket.socket] = []
        self.lock = threading.Lock()
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(64)
        self.port = self.server.getsockname()[1]

    def keep(self, sock: socket.socket) -> None:
        with self.lock:
            self.sockets.append(sock)

    def serve(self) -> None:
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            self.keep(client)
            if self.mode == "blackhole":
                continue
            threading.Thread(target=self.connect, args=(client,), daemon=True).start()

    def connect(self, client: socket.socket) -> None:
        try:
            upstream = socket.create_connection(self.upstream, timeout=30)
            upstream.settimeout(None)
        except OSError:
            return  # the client's own deadline decides
        self.keep(upstream)
        threading.Thread(target=self.pump, args=(client, upstream), daemon=True).start()
        threading.Thread(target=self.pump, args=(upstream, client), daemon=True).start()

    def pump(self, source: socket.socket, sink: socket.socket) -> None:
        source.settimeout(0.1)
        while True:
            if self.frozen.is_set():
                time.sleep(0.1)  # stalled: nothing is read, nothing written, nothing closed
                continue
            try:
                data = source.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                return
            if not data:
                if not self.frozen.is_set():
                    try:
                        sink.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass
                return
            if self.frozen.is_set():
                time.sleep(3600)  # the bytes read in the instant of the freeze are never delivered
            try:
                sink.sendall(data)
            except OSError:
                return

    def close(self) -> None:
        try:
            self.server.close()
        except OSError:
            pass
        with self.lock:
            for sock in self.sockets:
                try:
                    sock.close()
                except OSError:
                    pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", required=True)
    parser.add_argument("--mode", choices=("forward", "blackhole"), default="forward")
    parser.add_argument("--also", type=int, action="append", default=[])
    args = parser.parse_args(argv)
    try:
        _, host, port = rewrite(args.url, 1)
    except ValueError as error:
        print(json.dumps({"error": str(error)}), flush=True)
        return 3
    proxy = Proxy((host, port), args.mode)
    others = {extra: Proxy((host, extra), args.mode) for extra in args.also}
    url, _, _ = rewrite(args.url, proxy.port)
    for each in [proxy, *others.values()]:
        threading.Thread(target=each.serve, daemon=True).start()
    print(json.dumps({"url": url, "port": proxy.port, "upstream": f"{host}:{port}",
                      "also": {str(k): v.port for k, v in others.items()}}), flush=True)
    for line in sys.stdin:
        if line.strip() == "freeze":
            for each in [proxy, *others.values()]:
                each.frozen.set()
            print(json.dumps({"frozen": True}), flush=True)
    for each in [proxy, *others.values()]:
        each.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
