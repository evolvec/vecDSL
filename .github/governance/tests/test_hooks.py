"""The pre-push hook against a bare remote: a rewrite of main (the amend of a pushed commit), a merge
commit and a direct push are refused; another branch passes; an emergency push with a reason passes and is logged."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent / "hooks"
pytestmark = pytest.mark.skipif(shutil.which("git") is None or shutil.which("bash") is None,
                                reason="needs git and bash")


def git(cwd, *args, env=None, check=True):
    e = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
             GIT_COMMITTER_EMAIL="t@t", **(env or {}))
    return subprocess.run(["git", *args], cwd=cwd, env=e, check=check, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT)


@pytest.fixture
def clone(tmp_path):
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    work = tmp_path / "work dir"
    git(tmp_path, "init", "-q", "-b", "main", str(work))
    git(work, "remote", "add", "origin", str(remote))
    (work / "a.txt").write_text("1\n", encoding="utf-8", newline="\n")
    git(work, "add", "a.txt")
    git(work, "commit", "-q", "-m", "first")
    git(work, "push", "-q", "origin", "main")          # before the hook: the first push
    hooks = work / ".hooks"
    shutil.copytree(HOOKS, hooks)
    (hooks / "pre-push").chmod(0o755)
    git(work, "config", "core.hooksPath", ".hooks")
    return work


def commit(work, name, text):
    (work / name).write_text(text, encoding="utf-8", newline="\n")
    git(work, "add", name)
    git(work, "commit", "-q", "-m", f"change {name}")


def test_direct_push_to_main_refused_and_bypass_logged(clone):
    commit(clone, "b.txt", "2\n")
    r = git(clone, "push", "origin", "main", check=False)
    assert r.returncode != 0 and b"through a pull request" in r.stdout
    r = git(clone, "push", "origin", "main", env={"VECDSL_DIRECT_PUSH": "test emergency"}, check=False)
    assert r.returncode == 0, r.stdout
    assert "test emergency" in (clone / ".git" / "governance-bypass.log").read_text()


def test_amend_of_a_pushed_commit_refused_even_with_bypass(clone):
    commit(clone, "b.txt", "2\n")
    git(clone, "push", "origin", "main", env={"VECDSL_DIRECT_PUSH": "setup"})
    (clone / "b.txt").write_text("3\n", encoding="utf-8", newline="\n")
    git(clone, "commit", "-q", "-a", "--amend", "--no-edit")
    r = git(clone, "push", "--force", "origin", "main", env={"VECDSL_DIRECT_PUSH": "x"}, check=False)
    assert r.returncode != 0 and b"rewrites main" in r.stdout


def test_merge_commit_refused(clone):
    git(clone, "checkout", "-q", "-b", "side")
    commit(clone, "s.txt", "s\n")
    git(clone, "checkout", "-q", "main")
    commit(clone, "m.txt", "m\n")
    git(clone, "merge", "-q", "--no-ff", "-m", "merge", "side")
    r = git(clone, "push", "origin", "main", env={"VECDSL_DIRECT_PUSH": "x"}, check=False)
    assert r.returncode != 0 and b"merge commit" in r.stdout


def test_other_branch_passes(clone):
    commit(clone, "c.txt", "4\n")
    r = git(clone, "push", "origin", "HEAD:refs/heads/topic", check=False)
    assert r.returncode == 0, r.stdout
