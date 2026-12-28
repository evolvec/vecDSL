"""The toolchain process: one `vecdsl serve` per host process, reached over JSON-RPC on standard streams.

The process is started on the first request, reused by every connection of the host process, and started again on the
next request after it exited. Requests are served one at a time (the server's generation lock), so the bridge holds a
lock for the whole exchange of one request. A request in flight when the process exits fails with ToolchainFailure,
which the core reports as VI000.

The command is resolved in this order:
1. the core option `toolchain.command`, when set;
2. the bundled runtime package `vecdsl_toolchain`, when it is importable (its `serve_command()` gives the command);
3. `java` from JAVA_HOME, then from the PATH, each accepted only for Java 21 or later, running
   `-jar <vecdsl-cli jar> serve`, where the jar is the core option `toolchain.jar` or the environment variable
   VECDSL_CLI_JAR;
4. otherwise ToolchainFailure, whose message names the `vecdsl-toolchain` package and the options.
"""

from __future__ import annotations

import collections
import importlib
import importlib.util
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import IO, Any

MIN_JAVA = 21
DEFAULT_START_TIMEOUT_MS = 60_000
DEADLINE_DETAIL = "vecdsl.deadline"
"""The detail of a request stopped at the deadline of its caller (D33)."""
PROTOCOL_VERSION = "1"
LOG_ENV = "VECDSL_TOOLCHAIN_LOG"
JAR_ENV = "VECDSL_CLI_JAR"
BUNDLED_PACKAGE = "vecdsl_toolchain"

_JAVA_VERSION = re.compile(r'version "(\d+)(?:\.(\d+))?')


class ToolchainFailure(Exception):
    """The toolchain could not be found, started or reached, or it failed a request. The core raises VI000."""

    def __init__(self, message: str, detail: str = "vecdsl.toolchain", rpc_code: int | None = None) -> None:
        super().__init__(message)
        self.detail = detail
        self.rpc_code = rpc_code
        """The JSON-RPC error code when the process answered with an error (-32000: a step of the toolchain failed)."""


@dataclass(frozen=True)
class Settings:
    """The resolved core options that concern the toolchain process."""

    command: tuple[str, ...] | None = None
    jar: str | None = None
    start_timeout_ms: int = DEFAULT_START_TIMEOUT_MS


@dataclass
class Served:
    """One request as the bridge served it: monotonic start and end, and the process that served it."""

    method: str
    pid: int
    begin_ns: int
    end_ns: int
    ok: bool


@dataclass
class _Process:
    popen: subprocess.Popen[bytes]
    lines: queue.Queue[bytes | None]
    stderr: collections.deque[str]
    initialize: dict[str, Any] = field(default_factory=dict)
    next_id: int = 0


def java_major(java: str) -> int | None:
    """The major version of a `java` executable, or None when it cannot be run."""
    try:
        completed = subprocess.run([java, "-version"], capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    match = _JAVA_VERSION.search(completed.stderr + completed.stdout)
    if not match:
        return None
    major = int(match.group(1))
    if major == 1 and match.group(2):
        major = int(match.group(2))
    return major


_JAVA_HOME_PROPERTY = re.compile(r"^\s*java\.home\s*=\s*(.+?)\s*$", re.M)


def java_executable(java: str) -> str:
    """The JVM's own executable behind `java`: `<java.home>/bin/java[.exe]`.

    On Windows the `java` on the PATH is often a launcher (Oracle's `javapath\\java.exe`) that starts the JVM as a
    child process; killing or waiting for the launcher would then leave the JVM running. Falls back to `java`.
    """
    try:
        completed = subprocess.run([java, "-XshowSettings:properties", "-version"], capture_output=True, text=True,
                                   timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return java
    match = _JAVA_HOME_PROPERTY.search(completed.stderr + completed.stdout)
    if not match:
        return java
    for name in ("java.exe", "java"):
        candidate = os.path.join(match.group(1), "bin", name)
        if os.path.isfile(candidate):
            return candidate
    return java


def _java_candidates() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    home = os.environ.get("JAVA_HOME")
    if home:
        for name in ("java.exe", "java"):
            path = os.path.join(home, "bin", name)
            if os.path.isfile(path):
                found.append(("JAVA_HOME", path))
                break
    on_path = shutil.which("java")
    if on_path:
        found.append(("PATH", on_path))
    return found


def _bundled_command() -> list[str] | None:
    if importlib.util.find_spec(BUNDLED_PACKAGE) is None:
        return None
    module = importlib.import_module(BUNDLED_PACKAGE)
    serve_command: Callable[[], Sequence[str]] | None = getattr(module, "serve_command", None)
    if serve_command is None:
        raise ToolchainFailure(f"the package {BUNDLED_PACKAGE} has no serve_command()")
    return [str(word) for word in serve_command()]


def resolve_command(settings: Settings) -> tuple[list[str], str]:
    """The command that starts `vecdsl serve`, and how it was found."""
    if settings.command:
        return list(settings.command), "option toolchain.command"
    bundled = _bundled_command()
    if bundled:
        return bundled, f"package {BUNDLED_PACKAGE}"
    jar = settings.jar or os.environ.get(JAR_ENV)
    rejected: list[str] = []
    for origin, java in _java_candidates():
        major = java_major(java)
        if major is None or major < MIN_JAVA:
            rejected.append(f"{java} from {origin} is Java {major if major is not None else 'unknown'}")
            continue
        if not jar:
            rejected.append(f"{java} from {origin} is usable, but no vecdsl-cli jar is named")
            break
        if not os.path.isfile(jar):
            raise ToolchainFailure(f"the vecdsl-cli jar {jar} does not exist")
        command = [java_executable(java)]
        if major >= 24:
            command.append("--sun-misc-unsafe-memory-access=allow")
        command += ["-jar", os.path.abspath(jar), "serve"]
        return command, f"java from {origin} (Java {major}) with {jar}"
    tried = "; ".join(rejected) if rejected else "no java in JAVA_HOME or on the PATH"
    raise ToolchainFailure(
        "the vecDSL toolchain was not found: install the vecdsl-toolchain package, or set the core option "
        f"toolchain.command, or provide Java {MIN_JAVA} or later (JAVA_HOME or the PATH) and name the vecdsl-cli jar "
        f"with the option toolchain.jar or the environment variable {JAR_ENV} ({tried})",
        "vecdsl.toolchain.not-found",
    )


class Toolchain:
    """The bridge to the toolchain process. One instance per host process (`BRIDGE`)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._process: _Process | None = None
        self._settings = Settings()
        self._listeners: list[Callable[[str, dict[str, Any]], None]] = []
        self._validate: Callable[[dict[str, Any]], None] | None = None
        self.starts = 0
        self.served: list[Served] = []
        self.after_send: Callable[[subprocess.Popen[bytes]], None] | None = None
        """A hook called after a request line is written; tests use it to stop the process mid-request."""

    def configure(self, settings: Settings) -> None:
        self._settings = settings

    @property
    def settings(self) -> Settings:
        return self._settings

    def on_event(self, listener: Callable[[str, dict[str, Any]], None]) -> None:
        self._listeners.append(listener)

    def set_validator(self, validate: Callable[[dict[str, Any]], None]) -> None:
        """A check of the `initialize` answer; it raises ToolchainFailure to refuse the toolchain."""
        self._validate = validate

    def _emit(self, name: str, data: dict[str, Any]) -> None:
        for listener in list(self._listeners):
            listener(name, data)

    @property
    def pid(self) -> int | None:
        process = self._process
        if process is None or process.popen.poll() is not None:
            return None
        return process.popen.pid

    def stderr_lines(self) -> list[str]:
        process = self._process
        return list(process.stderr) if process else []

    # ------------------------------------------------------------------------------------------- process lifecycle

    def _start(self, end: float | None = None) -> _Process:
        command, origin = resolve_command(self._settings)
        try:
            popen = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as error:
            raise ToolchainFailure(f"the toolchain process could not be started ({origin}: {error})",
                                   "vecdsl.toolchain.start") from error
        process = _Process(popen, queue.Queue(), collections.deque(maxlen=400))
        stdout: IO[bytes] | None = popen.stdout
        stderr: IO[bytes] | None = popen.stderr
        threading.Thread(target=_read_lines, args=(stdout, process.lines), daemon=True).start()
        threading.Thread(target=_drain, args=(stderr, process.stderr), daemon=True).start()
        self.starts += 1
        self._emit("toolchain.start", {"pid": popen.pid, "origin": origin})
        timeout = self._settings.start_timeout_ms / 1000.0
        by_deadline = end is not None and end - time.monotonic() < timeout
        if by_deadline:
            assert end is not None
            timeout = max(0.0, end - time.monotonic())
        try:
            answer = self._exchange(process, "initialize", None, timeout)
        except ToolchainFailure as failure:
            if by_deadline and failure.detail == "vecdsl.toolchain.timeout":
                popen.kill()
                popen.wait()
                self._emit("toolchain.exit", {"pid": popen.pid, "status": popen.poll()})
                raise ToolchainFailure("the toolchain did not start before the deadline of the request",
                                       DEADLINE_DETAIL) from failure
            _stop(popen)
            self._emit("toolchain.exit", {"pid": popen.pid, "status": popen.poll()})
            raise
        if answer.get("protocol") != PROTOCOL_VERSION:
            _stop(popen)
            raise ToolchainFailure(f"the toolchain speaks protocol {answer.get('protocol')!r}, the core speaks "
                                   f"{PROTOCOL_VERSION!r}", "vecdsl.toolchain.protocol")
        if self._validate is not None:
            try:
                self._validate(answer)
            except ToolchainFailure:
                _stop(popen)
                self._emit("toolchain.exit", {"pid": popen.pid, "status": popen.poll()})
                raise
        process.initialize = answer
        return process

    def _ensure(self, end: float | None = None) -> _Process:
        process = self._process
        if process is not None and process.popen.poll() is not None:
            self._emit("toolchain.exit", {"pid": process.popen.pid, "status": process.popen.returncode})
            self._process = process = None
        if process is None:
            process = self._start(end)
            self._process = process
        return process

    def _acquire(self, end: float | None, method: str) -> None:
        """The bridge's lock, waited for until `end` at most (D33: a request another thread left hanging never holds a
        later prepare beyond its own deadline)."""
        if end is None:
            self._lock.acquire()
            return
        if not self._lock.acquire(timeout=max(0.0, end - time.monotonic())):
            raise ToolchainFailure(f"the toolchain was busy with another request until the deadline of {method}",
                                   DEADLINE_DETAIL)

    def initialize(self, end: float | None = None) -> dict[str, Any]:
        """The `initialize` answer of the running process, starting it when needed."""
        self._acquire(end, "initialize")
        try:
            return dict(self._ensure(end).initialize)
        finally:
            self._lock.release()

    def request(self, method: str, params: dict[str, Any] | None = None, end: float | None = None) -> dict[str, Any]:
        """Send one request and return its result. Raises ToolchainFailure for an error answer or a lost process. With
        `end` (a time.monotonic() value), a request still unanswered then raises ToolchainFailure with detail
        `vecdsl.deadline` and the process is stopped, so that the next request starts a fresh one (D33)."""
        self._acquire(end, method)
        try:
            process = self._ensure(end)
            begin = time.monotonic_ns()
            ok = False
            try:
                timeout = None if end is None else max(0.0, end - time.monotonic())
                try:
                    result = self._exchange(process, method, params, timeout)
                except ToolchainFailure as failure:
                    if failure.detail == "vecdsl.toolchain.timeout" and end is not None:
                        self._kill(process)
                        raise ToolchainFailure(f"the toolchain did not answer {method} before the deadline; the "
                                               "process was stopped and the next request starts a new one",
                                               DEADLINE_DETAIL) from failure
                    raise
                ok = True
                return result
            finally:
                self.served.append(Served(method, process.popen.pid, begin, time.monotonic_ns(), ok))
                if process.popen.poll() is not None:
                    self._emit("toolchain.exit", {"pid": process.popen.pid, "status": process.popen.returncode})
                    self._process = None
        finally:
            self._lock.release()

    def _kill(self, process: _Process) -> None:
        try:
            process.popen.kill()
            process.popen.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if self._process is process:
            self._process = None

    def shutdown(self) -> None:
        """Stop the process cleanly, if one runs."""
        with self._lock:
            process = self._process
            self._process = None
            if process is None:
                return
            try:
                self._exchange(process, "shutdown", None, 30.0)
            except ToolchainFailure:
                pass
            _stop(process.popen)
            self._emit("toolchain.exit", {"pid": process.popen.pid, "status": process.popen.returncode})

    def _exchange(self, process: _Process, method: str, params: dict[str, Any] | None,
                  timeout: float | None) -> dict[str, Any]:
        process.next_id += 1
        request_id = process.next_id
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        line = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
        stdin = process.popen.stdin
        if stdin is None:
            raise ToolchainFailure("the toolchain process has no standard input", "vecdsl.toolchain.exited")
        try:
            stdin.write(line)
            stdin.flush()
        except OSError as error:
            raise ToolchainFailure(f"the toolchain process exited before the request {method} was sent",
                                   "vecdsl.toolchain.exited") from error
        if self.after_send is not None:
            self.after_send(process.popen)
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            try:
                raw = process.lines.get(timeout=remaining)
            except queue.Empty as error:
                raise ToolchainFailure(f"the toolchain process did not answer {method} within {timeout:.0f} s",
                                       "vecdsl.toolchain.timeout") from error
            if raw is None:
                process.popen.wait()
                tail = " | ".join(list(process.stderr)[-3:])
                raise ToolchainFailure(
                    f"the toolchain process exited (status {process.popen.returncode}) during the request {method}"
                    + (f": {tail}" if tail else ""), "vecdsl.toolchain.exited")
            try:
                answer = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise ToolchainFailure(f"the toolchain process wrote a line that is not JSON: {raw[:120]!r}",
                                       "vecdsl.toolchain.protocol") from error
            if not isinstance(answer, dict) or answer.get("id") != request_id:
                continue
            if "error" in answer:
                error_value = answer["error"] or {}
                code = error_value.get("code")
                raise ToolchainFailure(f"{method}: {error_value.get('message')} (JSON-RPC {code})",
                                       "vecdsl.toolchain.error", code if isinstance(code, int) else None)
            result = answer.get("result")
            return result if isinstance(result, dict) else {}


def _read_lines(stream: IO[bytes] | None, lines: queue.Queue[bytes | None]) -> None:
    if stream is not None:
        for raw in iter(stream.readline, b""):
            lines.put(raw)
    lines.put(None)


def _drain(stream: IO[bytes] | None, keep: collections.deque[str]) -> None:
    if stream is None:
        return
    path = os.environ.get(LOG_ENV)
    log = open(path, "a", encoding="utf-8") if path else None
    try:
        for raw in iter(stream.readline, b""):
            text = raw.decode("utf-8", "replace").rstrip("\r\n")
            keep.append(text)
            if log is not None:
                log.write(text + "\n")
                log.flush()
    finally:
        if log is not None:
            log.close()


def _stop(popen: subprocess.Popen[bytes]) -> None:
    if popen.stdin is not None:
        try:
            popen.stdin.close()
        except OSError:
            pass
    try:
        popen.wait(timeout=10)
    except subprocess.TimeoutExpired:
        popen.kill()
        popen.wait()


BRIDGE = Toolchain()
