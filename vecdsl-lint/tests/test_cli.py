"""The command: the examples' expected output (text, JSON, SARIF), SARIF schema validation, exit codes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = ROOT / "examples" / "expected"
SCHEMA = Path(__file__).resolve().parent / "data" / "sarif-schema-2.1.0.json"


def lint(*args: str, jar: Path | None = None, cwd: Path = ROOT, env_jar: bool = True) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    env.pop("VECDSL_CLI_JAR", None)
    if jar is not None and env_jar:
        env["VECDSL_CLI_JAR"] = str(jar)
    return subprocess.run([sys.executable, "-m", "vecdsl_lint", *args], cwd=cwd, env=env, capture_output=True,
                          text=True, encoding="utf-8", check=False)


def _normalized_sarif(document: dict[str, Any]) -> dict[str, Any]:
    document["runs"][0]["originalUriBaseIds"]["SRCROOT"]["uri"] = "file:///SRCROOT/"
    return document


def test_examples_text(jar: Path) -> None:
    run = lint("examples", jar=jar)
    assert run.returncode == 1, run.stderr
    assert run.stdout == (EXPECTED / "lint.txt").read_text(encoding="utf-8")


def test_examples_with_a_target(jar: Path) -> None:
    run = lint("examples", "--target", "pinecone", jar=jar)
    assert run.returncode == 1, run.stderr
    assert run.stdout == (EXPECTED / "lint-pinecone.txt").read_text(encoding="utf-8")


def test_examples_json_and_sarif(jar: Path, tmp_path: Path) -> None:
    run = lint("examples", "--quiet", "--json", str(tmp_path / "out.json"), "--sarif", str(tmp_path / "out.sarif"),
               jar=jar)
    assert run.returncode == 1, run.stderr
    assert run.stdout == ""
    produced = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert produced == json.loads((EXPECTED / "lint.json").read_text(encoding="utf-8"))
    sarif = _normalized_sarif(json.loads((tmp_path / "out.sarif").read_text(encoding="utf-8")))
    assert sarif == json.loads((EXPECTED / "lint.sarif").read_text(encoding="utf-8"))


@pytest.mark.parametrize("target", [None, "pinecone"])
def test_sarif_is_valid(jar: Path, target: str | None) -> None:
    args = ["examples", "../vecdsl-lint/fixtures", "--sarif", "-"]
    if target:
        args += ["--target", target]
    run = lint(*args, jar=jar)
    assert run.returncode == 1, run.stderr
    document = json.loads(run.stdout)
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.Draft4Validator(schema).validate(document)
    results = document["runs"][0]["results"]
    assert results and all(r["locations"][0]["physicalLocation"]["region"]["startLine"] >= 1 for r in results)
    rules = [rule["id"] for rule in document["runs"][0]["tool"]["driver"]["rules"]]
    assert all(rules[r["ruleIndex"]] == r["ruleId"] for r in results)


def _write(folder: Path, name: str, text: str) -> Path:
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def test_exit_status_clean_and_failing(jar: Path, tmp_path: Path) -> None:
    clean = _write(tmp_path, "clean.py", "# language=vecdsl\nP = 'script inventory\\nnames: list collections'\n")
    warning = _write(tmp_path, "warning.py", "x = 1  # language=vecdsl\n")
    broken = _write(tmp_path, "broken.ts", "// language=vecdsl\nconst p = 'script broken x';\n")
    assert lint(str(clean), jar=jar).returncode == 0
    assert lint(str(warning), jar=jar).returncode == 0
    assert lint(str(warning), "--fail-on", "warning", jar=jar).returncode == 1
    assert lint(str(broken), jar=jar).returncode == 1
    assert lint(str(broken), "--fail-on", "never", jar=jar).returncode == 0
    none = _write(tmp_path, "none.java", "class None { String s = \"script not detected\"; }\n")
    run = lint(str(none), jar=jar)
    assert run.returncode == 0 and run.stdout == "1 files, 0 fragments, 0 errors, 0 warnings\n"


def test_suppressed_fragments_are_not_checked(jar: Path, tmp_path: Path) -> None:
    body = "from vecdsl import vdbc\nc = vdbc.connect('vecdsl:duckdb::memory:')\nc.prepare('script broken\\nx: drop\\n')"
    broken = _write(tmp_path, "broken.py", body + "\n")
    ignored = _write(tmp_path, "ignored.py", body + "  # vecdsl-lint: ignore (a negative test)\n")
    run = lint(str(broken), jar=jar)
    assert run.returncode == 1 and run.stdout.endswith("1 files, 1 fragments, 1 errors, 0 warnings\n")
    run = lint(str(ignored), "--json", "-", jar=jar)
    assert run.returncode == 0, run.stdout
    document = json.loads(run.stdout)
    assert document["files"][0]["fragments"][0]["suppressed"] is True and document["files"][0]["findings"] == []
    assert document["summary"]["suppressed"] == 1
    run = lint(str(ignored), jar=jar)
    assert run.returncode == 0 and run.stdout == "1 files, 1 fragments, 0 errors, 0 warnings, 1 suppressed\n"
    listed = lint("--list", str(ignored))
    assert listed.stdout.rstrip().endswith("call (vecdsl-lint: ignore, not checked)")


def test_exit_status_usage_and_toolchain(jar: Path, tmp_path: Path) -> None:
    clean = _write(tmp_path, "clean.py", "# language=vecdsl\nP = 'script a'\n")
    assert lint(jar=jar).returncode == 2  # no path
    assert lint(str(tmp_path / "missing.py"), jar=jar).returncode == 2
    assert lint(str(_write(tmp_path, "notes.txt", "x")), jar=jar).returncode == 2
    assert lint(str(clean), "--target", "nosuchvendor", jar=jar).returncode == 2
    assert lint(str(clean), "--fail-on", "fatal", jar=jar).returncode == 2
    no_jar = lint(str(clean))
    assert no_jar.returncode == 2 and "VECDSL_CLI_JAR" in no_jar.stderr
    assert lint(str(clean), "--jar", str(tmp_path / "missing.jar")).returncode == 2
    not_a_jar = _write(tmp_path, "broken.jar", "not a jar")
    assert lint(str(clean), "--jar", str(not_a_jar)).returncode == 2
    assert lint("--version").returncode == 0


def test_list_needs_no_toolchain(tmp_path: Path) -> None:
    run = lint("--list", "examples")
    assert run.returncode == 0
    assert run.stdout.splitlines() == [
        "examples/Catalog.java:13:35: marker",
        "examples/Catalog.java:32:62: call",
        "examples/catalog.py:10:11: marker",
        "examples/catalog.py:30:40: call",
        "examples/catalog.ts:11:17: marker",
        "examples/catalog.ts:26:25: tag",
        "examples/catalog.ts:33:46: call",
    ]


def test_folders_skip_excluded_directories(tmp_path: Path) -> None:
    (tmp_path / "node_modules").mkdir()
    _write(tmp_path / "node_modules", "dep.js", "// language=vecdsl\nconst p = 'script x';\n")
    _write(tmp_path, "app.js", "// language=vecdsl\nconst p = 'script x';\n")
    _write(tmp_path, "skip.js", "// language=vecdsl\nconst p = 'script x';\n")
    run = lint("--list", str(tmp_path), "--exclude", "skip.*", cwd=tmp_path)
    assert run.stdout.splitlines() == ["app.js:2:11: marker"]
