"""govlib: git's ignore rules without git (compared with git itself), line endings, attributes."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from govlib import GitIgnore, eol_kind, lf_required, parse_ignore  # noqa: E402

REPO = HERE.parent.parent.parent


def gi_from(files: dict, exclude: str = "") -> GitIgnore:
    return GitIgnore(lambda rel: files.get(rel), exclude)


def test_allowlist_layout():
    gi = gi_from({".gitignore": "/*\n!/.gitignore\n!/ci/\n!/README.md\nnode_modules/\nci/.work/\n"})
    assert not gi.ignored("README.md")
    assert not gi.ignored("ci/run_all.sh")
    assert gi.ignored("CONTRIBUTING.md"), "a new top-level file needs its own !/ line"
    assert gi.ignored("docs/internals/process.md")
    assert gi.ignored("ci/.work/x.log")
    assert gi.ignored("ci/a/node_modules/b.js")


def test_parent_excluded_cannot_be_reincluded():
    gi = gi_from({".gitignore": "build/\n!build/keep.txt\n"})
    assert gi.ignored("build/keep.txt")


def test_nested_gitignore_and_exclude_precedence():
    files = {".gitignore": "*.log\n", "sub/.gitignore": "!keep.log\n"}
    gi = gi_from(files, exclude="sub/*.md\n")
    assert gi.ignored("a.log")
    assert not gi.ignored("sub/keep.log")
    assert gi.ignored("sub/notes.md"), ".git/info/exclude applies when no .gitignore pattern matches"


def test_double_star_and_anchoring():
    gi = gi_from({".gitignore": "/vdbc-java/*/target/\nvdbc-typescript/**/node_modules/\n**/out\na/**/b.txt\n"})
    assert gi.ignored("vdbc-java/core/target/x.class")
    assert not gi.ignored("vdbc-java/core/src/target.java")
    assert gi.ignored("vdbc-typescript/drivers/x/node_modules/y.js")
    assert gi.ignored("p/q/out")
    assert gi.ignored("a/b.txt") and gi.ignored("a/x/y/b.txt")


def test_parse_ignore_comments_negation_and_escape():
    pats = parse_ignore("# c\n\n!keep\n\\#hash\ntrail   \n")
    assert [p.raw for p in pats] == ["!keep", "#hash", "trail"]


@pytest.mark.skipif(shutil.which("git") is None or not (REPO / ".git").exists(), reason="needs git and a clone")
def test_same_decision_as_git_on_the_whole_tree(tmp_path):
    # tracked files only (an untracked tree with venvs and node_modules would make this slow), plus probes
    files = subprocess.run(["git", "ls-files", "-z", "--cached"], cwd=REPO, check=True,
                           stdout=subprocess.PIPE).stdout.decode().split("\0")
    extra = ["node_modules/a/i.js", "org.ftn.vecDSL.tests/generated/milvus/java/pom.xml", "ci/.work/x.log",
             "vdbc-java/drivers/milvus/target/classes/A.class", "local notes/a.md", "CONTRIBUTING.md",
             "docs/internals/process.md", "vecdsl-cli/bin/vecdsl.sh", "vecdsl-cli/target/vecdsl-cli.jar", "a.iml",
             "llm-study/results/r/a.json", "builders/typescript/dist/a.js"]
    paths = sorted({p for p in files + extra if p})
    r = subprocess.run(["git", "-c", "core.ignorecase=false", "-c", "core.quotepath=false", "check-ignore",
                        "--no-index", "--stdin"], cwd=REPO, input="\n".join(paths).encode("utf-8"),
                       stdout=subprocess.PIPE)
    git_ignored = set(r.stdout.decode("utf-8").splitlines())
    gi = GitIgnore.for_tree(REPO)
    mine = {p for p in paths if gi.ignored(p)}
    assert mine == git_ignored, (sorted(mine - git_ignored)[:10], sorted(git_ignored - mine)[:10])


def test_eol_kinds():
    assert eol_kind(b"a\nb\n") == "lf"
    assert eol_kind(b"a\r\nb\r\n") == "crlf"
    assert eol_kind(b"a\r\nb\n") == "mixed"
    assert eol_kind(b"abc") == "none"


def test_lf_required_follows_gitattributes():
    attrs = "* -text\n*.sh text eol=lf\n*.env text eol=lf\n"
    assert lf_required("ci/run_all.sh", attrs)
    assert lf_required("ci/expected.env", attrs)
    assert not lf_required("README.md", attrs)
