"""The drivers and cores of the repository, and which file of a driver is hand-written and which is the shipped
generated runtime.

A driver is a folder `vdbc-<host>/drivers/<vendor>/` with a build file (pyproject.toml, package.json, pom.xml). Its files
fall into four groups:

| group | Python | TypeScript | Java |
|---|---|---|---|
| hand-written driver code | `src/vecdsl_driver_<vendor>/*.py` | `src/*.ts` | `src/main/java/.../driver/<vendor>/*.java` |
| shipped generated runtime | `src/vecdsl_<vendor>_runtime.py`, `src/vecdsl_shapes.py` | `runtime/*.ts` | `src/main/java/.../driver/<vendor>/runtime/*.java` |
| tests | `tests/` | `test/` | `src/test/` |
| other | build files, README, licences | | |

Only the first group is checked by the rules and counted as hand-written; the second is counted as the generated runtime.
Extra roots (`--unplaced DIR`) hold driver trees that are not in the repository yet; a driver found only there is
marked unplaced.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

HOSTS = ("python", "typescript", "java")
VENDORS = ("chroma", "duckdb", "elasticsearch", "lancedb", "milvus", "mongodb", "opensearch", "oracledb", "pgvector",
           "pinecone", "qdrant", "redis", "vespa", "weaviate")
"""The fourteen targets of vecDSL (SPEC 1). A host without a driver for a vendor shows it as absent."""

BUILD_FILE = {"python": "pyproject.toml", "typescript": "package.json", "java": "pom.xml"}
SKIP_DIRS = {"node_modules", "target", "dist", "build", "__pycache__", ".pytest_cache", "work", "_stage"}


@dataclass
class Driver:
    host: str
    vendor: str
    root: Path
    placed: bool
    hand: list[Path] = field(default_factory=list)
    runtime: list[Path] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.host}/{self.vendor}"

    def rel(self, path: Path) -> str:
        return f"vdbc-{self.host}/drivers/{self.vendor}/" + path.relative_to(self.root).as_posix()


def read(path: Path) -> str:
    """The file as text with LF line ends (a Windows checkout may have CRLF; the measures must not depend on it)."""
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def _files(folder: Path, suffix: str) -> list[Path]:
    if not folder.is_dir():
        return []
    found = []
    for path in sorted(folder.rglob(f"*{suffix}")):
        if any(part in SKIP_DIRS or part.endswith(".egg-info") for part in path.relative_to(folder).parts):
            continue
        if path.is_file():
            found.append(path)
    return found


def classify(host: str, vendor: str, root: Path, placed: bool) -> Driver:
    driver = Driver(host, vendor, root, placed)
    if host == "python":
        driver.hand = _files(root / "src" / f"vecdsl_driver_{vendor}", ".py")
        driver.runtime = [p for p in sorted((root / "src").glob("*.py"))
                          if p.name == f"vecdsl_{vendor}_runtime.py" or p.name == "vecdsl_shapes.py"]
    elif host == "typescript":
        driver.hand = _files(root / "src", ".ts")
        driver.runtime = _files(root / "runtime", ".ts")
    else:
        package = root / "src" / "main" / "java" / "org" / "ftn" / "vecdsl" / "vdbc" / "driver" / vendor
        every = _files(package, ".java")
        driver.runtime = [p for p in every if "runtime" in p.relative_to(package).parts[:-1]]
        driver.hand = [p for p in every if p not in driver.runtime]
    return driver


def discover(repo: Path, unplaced: list[Path] | None = None) -> list[Driver]:
    """Every driver of the repository, then every driver found only under the unplaced roots."""
    found: dict[str, Driver] = {}
    roots = [(repo, True)] + [(Path(extra), False) for extra in (unplaced or [])]
    for base, placed in roots:
        for host in HOSTS:
            folder = base / f"vdbc-{host}" / "drivers"
            if not folder.is_dir():
                continue
            for child in sorted(folder.iterdir()):
                if not child.is_dir() or not (child / BUILD_FILE[host]).is_file():
                    continue
                key = f"{host}/{child.name}"
                if key in found:
                    continue
                found[key] = classify(host, child.name, child, placed)
    return sorted(found.values(), key=lambda d: (HOSTS.index(d.host), d.vendor))


@dataclass
class Core:
    host: str
    files: list[Path]
    base: Path


def cores(repo: Path) -> list[Core]:
    py = repo / "vdbc-python" / "core" / "src" / "vecdsl"
    ts = repo / "vdbc-typescript" / "core" / "src"
    java = repo / "vdbc-java" / "core" / "src" / "main" / "java"
    return [Core("python", _files(py, ".py"), py), Core("typescript", _files(ts, ".ts"), ts),
            Core("java", _files(java, ".java"), java)]
