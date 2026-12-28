"""required_checks.py: the required checks are the pull_request jobs of the workflows; the payload validates against
GitHub's own request schema (fixtures/update-branch-protection.schema.json, from the OpenAPI description)."""
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import required_checks  # noqa: E402

REPO = HERE.parent.parent.parent
SCHEMA = json.loads((HERE / "fixtures" / "update-branch-protection.schema.json").read_text())

WF = """name: X
on:
  push:
    branches: [main]
  pull_request:
jobs:
  build:
    runs-on: ubuntu-latest
  lint:
    strategy:
      matrix:
        python: ["3.11", "3.12"]
    runs-on: ubuntu-latest
  pushonly:
    if: github.event_name == 'push'
    runs-on: ubuntu-latest
  named:
    name: Named job
    runs-on: ubuntu-latest
"""


def test_check_names_of_a_workflow(tmp_path):
    p = tmp_path / "x.yml"
    p.write_text(WF, encoding="utf-8", newline="\n")
    assert required_checks.workflow_checks(p) == ["build", "lint (3.11)", "lint (3.12)", "Named job"]


def test_include_only_matrix_names(tmp_path):
    pytest.importorskip("yaml")
    p = tmp_path / "x.yml"
    text = ("on:\n  pull_request:\njobs:\n  platform:\n    strategy:\n      matrix:\n        include:\n"
            "          - { key: linux-x64, runner: ubuntu-24.04 }\n          - { key: win32-x64, runner: windows-2022 }\n")
    p.write_text(text, encoding="utf-8", newline="\n")
    assert required_checks.workflow_checks(p) == ["platform (linux-x64, ubuntu-24.04)", "platform (win32-x64, windows-2022)"]


def test_dispatch_only_workflow_requires_nothing(tmp_path):
    p = tmp_path / "x.yml"
    p.write_text("on:\n  workflow_dispatch:\njobs:\n  a:\n    runs-on: x\n", encoding="utf-8", newline="\n")
    assert required_checks.workflow_checks(p) == []


def test_mini_yaml_equals_pyyaml_on_the_repository_workflows():
    yaml = pytest.importorskip("yaml")
    for wf in sorted((REPO / ".github" / "workflows").glob("*.yml")):
        text = wf.read_text()
        full = yaml.safe_load(text)
        mini = required_checks._mini_yaml(text)
        on_full = full.get("on", full.get(True))
        assert set(on_full) == set(mini["on"]), wf.name
        assert list(full["jobs"]) == list(mini["jobs"]), wf.name
        for jid, j in full["jobs"].items():
            m = (j.get("strategy") or {}).get("matrix") or {}
            lists = {k: [str(x) for x in v] for k, v in m.items()
                     if isinstance(v, list) and k not in ("include", "exclude")}
            got = (mini["jobs"][jid].get("strategy") or {}).get("matrix") or {}
            assert lists == got, (wf.name, jid)


def test_repository_requires_governance_and_ci_jobs():
    checks = required_checks.required(REPO)
    assert "governance" in checks and "review-gate" in checks
    assert "main-guard" not in checks, "main-guard runs on pushes only; requiring it would block every pull request"
    assert len(checks) == len(set(checks))


def validate(body):
    jsonschema = pytest.importorskip("jsonschema")
    return [e.message for e in jsonschema.Draft7Validator(SCHEMA).iter_errors(body)]


def test_payload_validates_against_githubs_schema():
    body = required_checks.payload(["build", "lint (3.11)"])
    assert validate(body) == []
    assert body["required_status_checks"] == {"strict": True, "checks": [{"context": "build"}, {"context": "lint (3.11)"}]}
    assert body["enforce_admins"] is True and body["allow_force_pushes"] is False
    assert body["required_linear_history"] is True
    assert body["required_pull_request_reviews"]["required_approving_review_count"] == 0


def test_schema_catches_a_broken_payload():
    body = required_checks.payload(["build"])
    del body["required_status_checks"]["strict"]
    assert validate(body)
    body = required_checks.payload(["build"])
    body["allow_force_push"] = False                      # misspelled key
    assert validate(body)


def test_check_mode(tmp_path, capsys):
    p = tmp_path / "p.json"
    p.write_text(json.dumps(required_checks.payload(required_checks.required(REPO))), encoding="utf-8", newline="\n")
    assert required_checks.main(["--check", str(p)]) == 0
    p.write_text(json.dumps(required_checks.payload(["only-one"])), encoding="utf-8", newline="\n")
    assert required_checks.main(["--check", str(p)]) == 1


def test_duplicate_check_names_across_workflows_are_an_error(tmp_path):
    wf = tmp_path / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "a.yml").write_text("on:\n  pull_request:\njobs:\n  build:\n    runs-on: x\n", encoding="utf-8", newline="\n")
    (wf / "b.yml").write_text("on:\n  pull_request:\njobs:\n  build:\n    runs-on: y\n", encoding="utf-8", newline="\n")
    with pytest.raises(ValueError):
        required_checks.required(tmp_path)


def test_mini_yaml_agrees_with_pyyaml(monkeypatch):
    import importlib
    import sys
    with_yaml = required_checks.required(REPO)
    monkeypatch.setitem(sys.modules, "yaml", None)
    module = importlib.reload(required_checks)
    try:
        assert module.required(REPO) == with_yaml
    finally:
        monkeypatch.delitem(sys.modules, "yaml")
        importlib.reload(required_checks)
