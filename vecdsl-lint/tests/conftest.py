from __future__ import annotations

import os
import sys
import warnings
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
warnings.filterwarnings("ignore", category=SyntaxWarning)


def cli_jar() -> Path | None:
    configured = os.environ.get("VECDSL_CLI_JAR")
    candidate = Path(configured) if configured else REPO / "vecdsl-cli" / "target" / "vecdsl-cli.jar"
    return candidate if candidate.is_file() else None


@pytest.fixture(scope="session")
def jar() -> Path:
    found = cli_jar()
    if found is None:
        pytest.skip("vecdsl-cli.jar not found: set VECDSL_CLI_JAR or build vecdsl-cli")
    return found


@pytest.fixture(scope="session")
def toolchain(jar: Path) -> Iterator[object]:
    from vecdsl_lint.toolchain import Toolchain

    with Toolchain(str(jar)) as running:
        yield running
