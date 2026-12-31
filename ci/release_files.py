#!/usr/bin/env python3
"""The files of a release: what the package pages need, the check of the files, and the page that pip reads.

    python ci/release_files.py metadata TAG       in the checkout of the release workflow, before anything is built: the
                                                  address of the repository in every pyproject.toml and package.json,
                                                  and absolute links in the READMEs that become package pages
    python ci/release_files.py check DIR          every expected file is in DIR; writes DIR/SHA256SUMS. A missing file of
                                                  a platform is a warning, any other missing file an error
    python ci/release_files.py order pypi|npm DIR the files to upload, one per line, in the order of the first upload
    python ci/release_files.py page SUMS OUT      SUMS/<tag>/SHA256SUMS of each release to the page OUT for
                                                  `pip install --find-links`

Standard library only, Python 3.11 or later."""
from __future__ import annotations

import hashlib
import html
import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = "https://github.com/EvolVEC/vecDSL"
SITE = "https://evolvec.github.io/vecDSL/"
# What a first program needs comes first: an account can create only a few new projects on PyPI a day.
FIRST = ["vecdsl", "vecdsl-toolchain", "vecdsl-driver-duckdb", "vecdsl-mcp", "vecdsl-driver-qdrant", "vecdsl-driver-pgvector",
         "vecdsl-driver-chroma", "vecdsl-driver-milvus"]
WHEEL_PLATFORMS = ["manylinux_2_28_x86_64", "manylinux_2_28_aarch64", "macosx_11_0_x86_64", "macosx_11_0_arm64", "win_amd64"]


def python_projects() -> list[Path]:
    """The folders of the Python distributions, the toolchain included."""
    folders = [ROOT / "vdbc-python/core", ROOT / "vdbc-python/toolchain", ROOT / "vecdsl-mcp", ROOT / "vecdsl-lint",
               ROOT / "builders/python"]
    return folders + sorted(p.parent for p in (ROOT / "vdbc-python/drivers").glob("*/pyproject.toml"))


def npm_packages() -> list[Path]:
    """The folders of the npm packages in the order in which they are published: a package after those it needs. The
    platform packages of the toolchain have no folder; their build writes them."""
    drivers = sorted(p.parent for p in (ROOT / "vdbc-typescript/drivers").glob("*/package.json"))
    return [ROOT / "vdbc-typescript/core", *drivers, ROOT / "vdbc-typescript/tag", ROOT / "builders/typescript"]


def project(folder: Path) -> tuple[str, str]:
    data = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    return data["name"], data["version"]


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


# --- metadata --------------------------------------------------------------------------------------------------------

def absolute_links(text: str, folder: str, tag: str) -> str:
    """Relative links of a README in `folder` as links into the repository at the tag; code blocks stay as they are."""
    def link(match: re.Match[str]) -> str:
        target, mark, anchor = match[1].partition("#")
        if not target or re.match(r"[a-z]+:", target):
            return match[0]
        parts: list[str] = []
        for part in f"{folder}/{target}".split("/"):
            if part == "..":
                parts.pop()
            elif part not in ("", "."):
                parts.append(part)
        return f"]({REPOSITORY}/blob/{tag}/{'/'.join(parts)}{mark}{anchor})"

    pieces = re.split(r"(^```.*?^```$)", text, flags=re.S | re.M)
    return "".join(piece if index % 2 else re.sub(r"\]\(([^)\s]+)\)", link, piece) for index, piece in enumerate(pieces))


def metadata(tag: str) -> int:
    for folder in python_projects():
        path = folder / "pyproject.toml"
        text = path.read_text(encoding="utf-8")
        if "[project.urls]" not in text:
            relative = folder.relative_to(ROOT).as_posix()
            urls = (f'[project.urls]\nHomepage = "{REPOSITORY}"\nDocumentation = "{REPOSITORY}/blob/{tag}/{relative}/README.md"\n'
                    f'"Capability Matrix" = "{SITE}"\nIssues = "{REPOSITORY}/issues"\n\n')
            table = re.search(r"(?m)^\[(?!build-system\]|project\])", text)  # the first table after [project]
            if table is None:
                raise SystemExit(f"{path}: no place for [project.urls]")
            write(path, text[:table.start()] + urls + text[table.start():])
    meta = ROOT / "vdbc-typescript/toolchain/package"
    for folder in [*npm_packages(), meta]:
        path = folder / "package.json"
        package = json.loads(path.read_text(encoding="utf-8"))
        # npm refuses provenance for a package whose repository is not the one the workflow runs in
        package.setdefault("repository", {"type": "git", "url": f"git+{REPOSITORY}.git",
                                          "directory": folder.relative_to(ROOT).as_posix()})
        package.setdefault("homepage", REPOSITORY)
        package.setdefault("bugs", f"{REPOSITORY}/issues")
        write(path, json.dumps(package, indent=2, ensure_ascii=False) + "\n")
    for folder in [*python_projects(), *npm_packages(), meta]:
        path = folder / "README.md"
        write(path, absolute_links(path.read_text(encoding="utf-8"), folder.relative_to(ROOT).as_posix(), tag))
    print(f"metadata: {len(python_projects())} Python and {len(npm_packages()) + 1} npm packages name {REPOSITORY} at {tag}")
    return 0


# --- the files -------------------------------------------------------------------------------------------------------

def python_files(folder: Path) -> list[str]:
    name, version = project(folder)
    base = f"{name.replace('-', '_')}-{version}"
    if name == "vecdsl-toolchain":
        return [f"{base}-py3-none-{platform}.whl" for platform in WHEEL_PLATFORMS]
    return [f"{base}-py3-none-any.whl", f"{base}.tar.gz"]


def tarball(folder: Path) -> str:
    package = json.loads((folder / "package.json").read_text(encoding="utf-8"))
    return f"{package['name'].replace('@', '').replace('/', '-')}-{package['version']}.tgz"


def npm_platform_files() -> list[str]:
    package = json.loads((ROOT / "vdbc-typescript/toolchain/package/package.json").read_text(encoding="utf-8"))
    return [f"{name.replace('@', '').replace('/', '-')}-{version}.tgz" for name, version in package["optionalDependencies"].items()]


def pypi_order() -> list[str]:
    folders = {project(folder)[0]: folder for folder in python_projects()}
    names = FIRST + sorted(name for name in folders if name not in FIRST)
    return [file for name in names for file in python_files(folders[name])]


def npm_order() -> list[str]:
    """The platform packages before the meta package that lists them, and the core before its drivers."""
    return [*npm_platform_files(), tarball(ROOT / "vdbc-typescript/toolchain/package"), *(tarball(f) for f in npm_packages())]


def expected() -> dict[str, bool]:
    """Every file of a release; True when the release is complete without it (a package of one platform)."""
    extension = json.loads((ROOT / "vscode-vecdsl/package.json").read_text(encoding="utf-8"))["version"]
    platform = {file for file in [*npm_platform_files(), *pypi_order()] if "toolchain" in file and file != tarball(
        ROOT / "vdbc-typescript/toolchain/package")}
    names = ["vecdsl-cli.jar", "vecdsl-lsp.jar", f"vscode-vecdsl-{extension}.vsix", *pypi_order(), *npm_order()]
    return {name: name in platform for name in names}


def check(folder: Path) -> int:
    names = expected()
    have = {p.name for p in folder.iterdir() if p.is_file() and p.name != "SHA256SUMS"}
    missing = [name for name in names if name not in have]
    unknown = sorted(have - set(names))
    for name in missing:
        print(f"{'WARN ' if names[name] else 'FAIL '} missing: {name}")
    for name in unknown:
        print(f"FAIL  not a file of the release: {name}")
    lines = [f"{hashlib.sha256((folder / name).read_bytes()).hexdigest()}  {name}" for name in sorted(have & set(names))]
    write(folder / "SHA256SUMS", "\n".join(lines) + "\n")
    print(f"release files: {len(lines)} of {len(names)}")
    return 1 if unknown or any(not names[name] for name in missing) else 0


def order(registry: str, folder: Path) -> int:
    for name in pypi_order() if registry == "pypi" else npm_order():
        if (folder / name).is_file():
            print((folder / name).as_posix())
    return 0


def page(sums: Path, out: Path) -> int:
    links = []
    for file in sorted(sums.glob("*/SHA256SUMS"), reverse=True):
        for line in file.read_text(encoding="utf-8").splitlines():
            digest, _, name = line.partition("  ")
            if re.fullmatch(r"vecdsl[\w.]*-[\w.-]+(\.whl|\.tar\.gz)", name):
                url = html.escape(f"{REPOSITORY}/releases/download/{file.parent.name}/{name}#sha256={digest}")
                links.append(f'<li><a href="{url}">{html.escape(name)}</a></li>')
    write(out, '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
          '<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>Python packages of vecDSL</title>\n'
          '<link rel="stylesheet" href="site.css">\n</head>\n<body>\n'
          '<header class="top"><a class="brand" href="index.html">vecDSL<span>Python packages</span></a><nav>'
          f'<a href="index.html">Capability Matrix</a><a href="{REPOSITORY}#readme">Documentation</a><a href="{REPOSITORY}">GitHub</a>'
          '</nav></header>\n<main class="page">\n'
          "<h1>Python packages of vecDSL</h1>\n<p>Files of the <a href=\"" + REPOSITORY + "/releases\">releases</a>, in the form that "
          "<code>pip install --find-links</code> reads.</p>\n<ul>\n" + "\n".join(links) + "\n</ul>\n</main>\n</body>\n</html>\n")
    print(f"packages page: {len(links)} files")
    return 0 if links else 1


def main(arguments: list[str]) -> int:
    match arguments:
        case ["metadata", tag] if re.fullmatch(r"[\w.-]+", tag):
            return metadata(tag)
        case ["check", folder]:
            return check(Path(folder))
        case ["order", ("pypi" | "npm") as registry, folder]:
            return order(registry, Path(folder))
        case ["page", sums, out]:
            return page(Path(sums), Path(out))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
