"""The stub's index ports.

The Java Pinecone runtime lost one TCK case in two of three cloud runs to "HTTP/1.1 header parser received no bytes".
The stub gave every new index the next port after the control port; when that port was held by another socket (a
client's ephemeral port of one of its own connections), the bind failed inside the request that created the index, the
handler died and the connection closed without an answer. The stub now lets the system choose each index's port.
The stub's handlers also answered HTTP/1.0 without "Connection: close", and Java's HttpClient kept such connections in
its pool after the stub had closed them; every answer now says Connection: close. The test holds the port after the
control port, as a client's connection would, creates an index and writes to it: before the change the answer was a
closed connection, after it the index is created, answers on its own host, and both answers say Connection: close.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

STUB = Path(__file__).resolve().parent / "pinecone_stub.py"


def _request(url: str, method: str = "GET", body: dict[str, object] | None = None) -> tuple[int, dict[str, object], str]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method,
                                     headers={"Api-Key": "k", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as answer:
        text = answer.read().decode("utf-8")
        return answer.status, (json.loads(text) if text else {}), str(answer.headers.get("Connection"))


def test_an_index_never_takes_a_port_another_socket_holds_and_answers_close() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        control = int(probe.getsockname()[1])
    held = socket.socket()
    held.bind(("127.0.0.1", control + 1))  # the port that would follow the control port
    held.listen(1)
    process = subprocess.Popen([sys.executable, "-I", str(STUB), str(control)], env={**os.environ, "STUB_FILTER_LAG": "0"},
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    url = f"http://127.0.0.1:{control}"
    try:
        for _ in range(100):
            try:
                _request(url + "/indexes")
                break
            except OSError:
                time.sleep(0.1)
        fields = {"e": {"type": "dense_vector", "dimension": 2, "metric": "cosine"}}
        status, created, connection = _request(url + "/indexes", "POST", {"name": "held", "schema": {"fields": fields}})
        assert status == 201, created
        assert connection == "close", "an answer of the control plane says that the stub closes the connection"
        host = str(created["host"])
        assert host != f"http://127.0.0.1:{control + 1}"
        status, _, connection = _request(host + "/namespaces/__default__/documents/upsert", "POST",
                                         {"documents": [{"_id": "1", "e": [1.0, 0.0]}]})
        assert status == 202
        assert connection == "close", "an answer of an index says that the stub closes the connection"
    finally:
        process.terminate()
        process.communicate(timeout=10)
        held.close()
