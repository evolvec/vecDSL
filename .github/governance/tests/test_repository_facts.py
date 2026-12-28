"""Facts that several files state and that have to agree: the names packages are published under, counts that belong to
ci/expected.env only, and the list of target-defined points of the specification."""
import json
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
MAVEN_GROUP = "io.github.evolvec.vecdsl"
NPM_SCOPE = "@vecdsl/"
NS = {"m": "http://maven.apache.org/POM/4.0.0"}


def tracked(pattern: str) -> list[Path]:
    out = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z", "--", pattern], capture_output=True, check=True)
    return [REPO / p for p in out.stdout.decode("utf-8").split("\0") if p and (REPO / p).is_file()]


def test_every_java_package_has_one_maven_group():
    poms = [p for p in tracked("*pom.xml") if "generator" not in p.parts]  # those are templates
    assert len(poms) > 15
    for pom in poms:
        project = ET.parse(pom).getroot()
        assert project.findtext("m:groupId", namespaces=NS) == MAVEN_GROUP, pom
        for dependency in project.iterfind(".//m:dependency", NS):
            if (dependency.findtext("m:artifactId", namespaces=NS) or "").startswith("vecdsl-"):
                assert dependency.findtext("m:groupId", namespaces=NS) == MAVEN_GROUP, pom


def test_every_published_npm_package_has_the_scope_and_is_public():
    published = 0
    for path in tracked("*package.json"):
        package = json.loads(path.read_text(encoding="utf-8"))
        if package.get("private"):
            continue
        published += 1
        assert package["name"].startswith(NPM_SCOPE), path
        # without it npm publishes a scoped package as restricted
        assert package.get("publishConfig") == {"access": "public"}, path
    assert published > 15


def test_every_python_distribution_is_named_vecdsl():
    for path in tracked("*pyproject.toml"):
        name = re.search(r'^name = "([^"]+)"', path.read_text(encoding="utf-8"), re.M)
        assert name and re.fullmatch(r"vecdsl(-[a-z]+)*", name.group(1)), path


def test_the_build_guides_state_no_test_count():
    """A count written by hand goes stale; ci/expected.env holds the counts the scripts check."""
    for name in ("vecdsl-cli/BUILD.md", "vecdsl-cli/README.md", "vecdsl-lsp/BUILD.md", "vecdsl-lsp/README.md",
                 "vscode-vecdsl/BUILD.md", "vscode-vecdsl/README.md"):
        text = (REPO / name).read_text(encoding="utf-8")
        found = re.findall(r"\b\d+ JUnit tests|\bits \d+ tests|`\w+Test` \(?\d+|\d+ of \d+ checks|\d+ test\s+runs", text)
        assert not found, name


def test_every_target_defined_point_of_the_semantics_is_listed():
    """TARGET-DEFINED.md names the concept or the rule of each paragraph of SEMANTICS.md that uses the word."""
    semantics = (REPO / "spec/SEMANTICS.md").read_text(encoding="utf-8")
    listed = (REPO / "spec/TARGET-DEFINED.md").read_text(encoding="utf-8")
    points = 0
    for paragraph in re.split(r"\n\n|\n(?=\| N\d)", semantics):
        if "target-defined" not in paragraph or paragraph.startswith("**Unspecified"):
            continue
        rule = re.match(r"\| (N\d+) \|", paragraph)
        concepts = [rule.group(1)] if rule else re.split(r",\s*", re.match(r"\*\*(\w[\w, ]*)", paragraph).group(1))
        assert any(re.search(rf"\b{concept}\b", listed) for concept in concepts), concepts
        points += 1
    assert points >= 8
