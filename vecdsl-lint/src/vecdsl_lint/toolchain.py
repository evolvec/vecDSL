"""A client of `vecdsl serve` (vecdsl-cli PROTOCOL.md): one JVM for a whole lint run."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import IO, Any, cast

JsonObject = dict[str, Any]


class ToolchainError(Exception):
    """The toolchain cannot be started or failed during a request (exit status 2)."""


def java_executable() -> str:
    home = os.environ.get("JAVA_HOME")
    if home:
        for name in ("java.exe", "java"):
            candidate = Path(home) / "bin" / name
            if candidate.is_file():
                return str(candidate)
    found = shutil.which("java")
    if found is None:
        raise ToolchainError("java not found: set JAVA_HOME or put java (21 or later) on the PATH")
    return found


class Toolchain:
    """`java -jar vecdsl-cli.jar serve`, started on the first request, ended by `close()`."""

    def __init__(self, jar: str) -> None:
        if not Path(jar).is_file():
            raise ToolchainError(f"vecdsl-cli jar not found: {jar} (give --jar or set VECDSL_CLI_JAR)")
        self.jar = jar
        self._process: subprocess.Popen[bytes] | None = None
        self._log: IO[str] | None = None
        self._id = 0
        self.info: JsonObject = {}

    def _start(self) -> None:
        self._log = tempfile.TemporaryFile("w+", encoding="utf-8")
        try:
            self._process = subprocess.Popen(
                [java_executable(), "-jar", self.jar, "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=self._log)
        except OSError as error:
            raise ToolchainError(f"cannot start the toolchain: {error}") from error
        self.info = self._call("initialize", None)

    def _log_tail(self) -> str:
        if self._log is None:
            return ""
        self._log.seek(0)
        lines = [line for line in self._log.read().splitlines() if not line.startswith("Picked up ")]
        return "\n".join(lines[-10:])

    def _call(self, method: str, params: JsonObject | None) -> JsonObject:
        process = self._process
        assert process is not None and process.stdin is not None and process.stdout is not None
        self._id += 1
        message: JsonObject = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            message["params"] = params
        try:
            process.stdin.write((json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8"))
            process.stdin.flush()
            line = process.stdout.readline().decode("utf-8")
        except OSError as error:
            raise ToolchainError(f"the toolchain process ended: {error}\n{self._log_tail()}") from error
        if not line:
            raise ToolchainError(f"the toolchain process ended during {method}\n{self._log_tail()}")
        response = cast(JsonObject, json.loads(line))
        if "error" in response:
            raise ToolchainError(f"toolchain {method} failed: {response['error'].get('message')}")
        return cast(JsonObject, response.get("result") or {})

    def targets(self) -> list[str]:
        if self._process is None:
            self._start()
        return [str(t["id"]) for t in self.info.get("targets", [])]

    def prepare(self, text: str, target: str, host: str | None) -> JsonObject:
        if self._process is None:
            self._start()
        params: JsonObject = {"text": text, "target": target}
        if host is not None:
            params["host"] = host
        return self._call("prepare", params)

    def close(self) -> None:
        process = self._process
        self._process = None
        if process is not None:
            try:
                assert process.stdin is not None
                process.stdin.write(b'{"jsonrpc": "2.0", "id": null, "method": "shutdown"}\n')
                process.stdin.close()
                process.wait(timeout=20)
            except (OSError, subprocess.TimeoutExpired):
                process.kill()
                process.wait()
        if self._log is not None:
            self._log.close()
            self._log = None

    def __enter__(self) -> Toolchain:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
