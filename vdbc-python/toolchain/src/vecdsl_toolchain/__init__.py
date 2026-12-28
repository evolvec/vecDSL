"""vecdsl-toolchain: the vecDSL toolchain (vecdsl-cli.jar) with a Java runtime of its own (VDBC D19).

The vecdsl core imports this package when it is installed and starts `serve_command()` as its toolchain process
(vdbc-python/core/README.md, "The toolchain", step 2), so no JDK is needed. A platform wheel holds:

- `runtime/`: a jlink image of the six modules vecdsl-cli needs (java.base, java.desktop, java.management, java.naming,
  java.sql, jdk.unsupported) with its default CDS archive;
- `lib/vecdsl-cli.jar`: the toolchain;
- `legal/`: the notices of the image and of the jar's components (THIRD-PARTY.md lists them).

The application class-data archive (AppCDS) is created on the first start, in the user's cache folder, by the bundled
runtime itself (`-XX:+AutoCreateSharedArchive`, Java 19 and later): a dynamic archive records the absolute path of the
jar it was dumped with, so an archive built into the wheel would be refused wherever the wheel is installed. A changed
jar or runtime makes the runtime recreate it, and so does the same jar installed again (a new venv at the same path):
the runtime's warning about it goes to standard error, never to the protocol's standard output.
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

__all__ = ["VERSION", "archive_path", "jar_path", "java_path", "serve_command"]

VERSION = "0.1.0"
"""The version of vecdsl-cli in this package (the toolchain's `initialize` answer reports the same)."""

_HERE = Path(__file__).resolve().parent


def java_path() -> Path:
    """The bundled `java` executable."""
    name = "java.exe" if sys.platform == "win32" else "java"
    return _HERE / "runtime" / "bin" / name


def jar_path() -> Path:
    """The bundled vecdsl-cli.jar."""
    return _HERE / "lib" / "vecdsl-cli.jar"


def _cache_root() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "vecdsl" / "Cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "vecdsl"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "vecdsl"


def archive_path() -> Path:
    """Where the runtime keeps the AppCDS archive of this jar: one file per jar build in the user's cache folder."""
    jar = jar_path()
    digest = hashlib.sha256(jar.read_bytes()).hexdigest()[:16] if jar.is_file() else "missing"
    return _cache_root() / "cds" / f"vecdsl-cli-{VERSION}-{digest}.jsa"


def serve_command() -> list[str]:
    """The command of the toolchain process (`vecdsl serve`, vecdsl-cli/PROTOCOL.md) on the bundled runtime."""
    java, jar = java_path(), jar_path()
    if not java.is_file() or not jar.is_file():
        raise FileNotFoundError(f"the bundled runtime is incomplete: {java} or {jar} is missing; this source checkout "
                                "has no runtime, only the wheels built by tools/build_wheel.py do")
    archive = archive_path()
    try:
        archive.parent.mkdir(parents=True, exist_ok=True)
        cds = ["-XX:+AutoCreateSharedArchive", f"-XX:SharedArchiveFile={archive}"]
    except OSError:
        cds = []  # an unwritable cache folder costs the start-up gain only
    # standard output is the protocol channel of `vecdsl serve`: the runtime's own messages go to standard error. Without
    # this, the warning a reinstalled jar causes ("This file is not the one used while building the shared archive
    # file") reaches standard output, where the core expects JSON; the runtime then recreates the archive at exit.
    logging = ["-Xlog:disable", "-Xlog:all=warning:stderr"]
    return [str(java), *logging, *cds, "-jar", str(jar), "serve"]
