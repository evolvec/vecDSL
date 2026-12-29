"""repo_check.py: the review gate's parsing and paths, the main guard's decisions, the workflow job reader."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import repo_check  # noqa: E402

REPO = HERE.parent.parent.parent
TEMPLATE = (REPO / ".github" / "pull_request_template.md").read_text()


def test_template_gate_has_six_boxes_and_a_reviewer_line():
    unticked, ticked, reviewer = repo_check.gate_section(TEMPLATE)
    assert len(unticked) == 6 and not ticked and reviewer == ""


def test_ticked_gate_passes_parsing():
    body = TEMPLATE.replace("- [ ] Decision", "- [x] Decision").replace("- [ ] Consumers", "- [x] Consumers") \
        .replace("- [ ] Test:", "- [x] Test:").replace("- [ ] Compatibility", "- [x] Compatibility") \
        .replace("- [ ] Evidence:", "- [x] Evidence:").replace("- [ ] Read:", "- [x] Read:") \
        .replace("Reviewed-by: ", "Reviewed-by: Elena Akik, 1 Dec 2026")
    unticked, ticked, reviewer = repo_check.gate_section(body)
    assert not unticked and len(ticked) == 6 and reviewer.startswith("Elena Akik")


def test_gated_paths():
    g = repo_check.gated(["vdbc/SPEC.md", "vdbc/api/python/vecdsl/vdbc.pyi", "README.md",
                          "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/milvus/MilvusGenerator.xtend",
                          "vdbc-python/drivers/duckdb/src/x.py", ".github/workflows/ci.yml", "ci/expected.env"])
    assert g == [".github/workflows/ci.yml", "ci/expected.env",
                 "org.ftn.vecDSL/src/org/ftn/vecDSL/generator/milvus/MilvusGenerator.xtend",
                 "vdbc/SPEC.md", "vdbc/api/python/vecdsl/vdbc.pyi"]


def test_main_guard_force_push_and_direct_push():
    gh = {"email": repo_check.GITHUB_COMMITTER}
    ok = {"forced": False, "commits": [{"id": "a" * 40, "committer": gh}]}
    assert repo_check.main_guard(ok, {"a" * 40: 1}) == 0
    forced = dict(ok, forced=True, before="b" * 40, after="a" * 40)
    assert repo_check.main_guard(forced, {"a" * 40: 1}) == 1
    direct = {"forced": False, "commits": [{"id": "c" * 40, "committer": {"email": "maintainer@example.org"}}]}
    assert repo_check.main_guard(direct, {"c" * 40: 1}) == 1
    merge = {"forced": False, "commits": [{"id": "d" * 40, "committer": gh}]}
    assert repo_check.main_guard(merge, {"d" * 40: 2}) == 1
    # a rebase merge: the merging user is the committer, and GitHub knows the merged pull request
    rebased = {"forced": False, "commits": [{"id": "e" * 40, "committer": {"email": "1+user@users.noreply.github.com"}}]}
    assert repo_check.main_guard(rebased, {"e" * 40: 1}, {"e" * 40: 1}) == 0
    assert repo_check.main_guard(rebased, {"e" * 40: 1}, {"e" * 40: 0}) == 1
    assert repo_check.main_guard(rebased, {"e" * 40: 1}, {"e" * 40: None}) == 1


def test_workflow_jobs_reader():
    jobs = repo_check.workflow_jobs("name: x\non:\n  push:\njobs:\n  a:\n    steps:\n      - run: bash ci/a.sh\n"
                                    "  b-c:\n    steps:\n      - run: bash ci/b.sh\n")
    assert list(jobs) == ["a", "b-c"]
    assert any("ci/b.sh" in line for line in jobs["b-c"])


def test_governance_documents_exist():
    for doc in ("CONTRIBUTING.md", "SECURITY.md", "docs/internals/releasing.md", "docs/internals/process.md", ".github/CODEOWNERS",
                ".github/pull_request_template.md", ".github/workflows/governance.yml"):
        assert (REPO / doc).is_file(), doc
