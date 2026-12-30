# Releasing

How a release of this repository is made ([decision D37](../../vdbc/DECISIONS.md)). Version numbers of the components and what counts
as a breaking change follow D36 (`vdbc/COMPATIBILITY.md`); this page covers the steps, tags, release notes, signing
and artifacts.

## What a release contains

One repository release, tagged `v<major>.<minor>.<patch>`. The tag `v1.0`, the prototype of the 2025
journal paper, stays as it is. The release notes list the version of every component it ships:

| artifact | built by | published to |
|---|---|---|
| `vecdsl-cli.jar`, `vecdsl-lsp.jar` | `ci/build-cli.sh`, `ci/build-lsp.sh` | the GitHub release |
| the VS Code extension (`.vsix`) | `ci/build-extension.sh` | the GitHub release |
| the Python core, the drivers, `vecdsl-mcp`, `vecdsl-lint`, `vecdsl-builder` and `vecdsl-toolchain` for five platforms | `ci/packaging.sh` | the GitHub release, then PyPI |
| the TypeScript core (`@vecdsl/driver`), the drivers, `@vecdsl/tag`, `@vecdsl/builder` and `@vecdsl/toolchain` with a package for each of five platforms | `vdbc-typescript/tools/pack_all.mjs`, `ci/typescript-toolchain.sh` | the GitHub release, then npm |
| the public pages: the Capability Matrix and `packages.html`, from which pip installs | `ci/site.sh`, `ci/release_files.py page` | GitHub Pages |

`.github/workflows/release.yml` builds every file from the tag. `ci/release_files.py` knows their names, and the
workflow stops when one is missing. No file is built on a developer machine: a working folder can hold files that are not
in the repository, and they would get into a jar. The Java core and drivers are not among the files: users build them
from the repository.

## Preconditions

1. `main` is green on the release commit: every required check passed on it.
2. The Tier 2 runs against live servers (the release drivers of `ci/typescript-release-drivers.sh`, the server TCK
   runs of each host) passed for the release commit.
3. No open finding of severity blocker; open majors are listed in the release notes.

## Steps

1. **Release pull request** (`release/v<x.y.z>`): the version numbers, `spec/CHANGELOG.md`,
   `vscode-vecdsl/CHANGELOG.md` and the release notes draft (`docs/releases/v<x.y.z>.md`), and the matrix of the release for the
   Capability Matrix (`python coverage-site/tools/build_site.py --snapshot v<x.y.z>`). It passes the review gate.
   Merge with rebase.
2. **Tag** the merged commit with an annotated, signed tag (`v2.1.0` stands for the version of step 1):

   ```bash
   git fetch origin && git switch main && git pull --ff-only
   git tag -s v2.1.0 -m "vecDSL 2.1.0"
   git tag -v v2.1.0
   git push origin v2.1.0
   ```

   Tags are signed with the maintainer's SSH key (`git config gpg.format ssh`, `git config user.signingkey
   <path to the public key>`, the key registered on GitHub as a signing key). A published tag is never moved or
   deleted, and a version number is never reused: a broken release is followed by a new patch release.
3. **Files**: the tag starts `release.yml`. It builds the files on their own platforms, checks that none is missing and
   attaches them, with `SHA256SUMS`, to a draft of the GitHub release. The draft is visible to the maintainer only. For a
   tag that was pushed while the repository was private, start the workflow by hand and name the tag.
4. **GitHub release**: read the draft, put the text of `docs/releases/v<x.y.z>.md` into it and publish it. Publishing
   starts `pages.yml`, which builds the Capability Matrix and `packages.html` and puts them on GitHub Pages. The pip
   command of the README works from this moment on.
5. **Verify** on a clean machine: follow the README from its first line, then the TypeScript part of `docs/install.md`.
6. **Registries**, when the release goes to PyPI and npm: see below. The registries get the files of the GitHub release,
   byte for byte.

## PyPI and npm

The first version of a package is uploaded by the maintainer, because npm trusts a workflow only for a package that
exists, and PyPI accepts few new projects a day:

```bash
gh release download v2.1.0 --dir files
bash ci/publish_first.sh pypi files        # asks for a token of PyPI
npm login && bash ci/publish_first.sh npm files
```

Both commands leave out what the registry has already, so they can be repeated. PyPI accepts four new projects in 24 hours
from a personal account; the script stops at the limit and says so.

For later versions both registries trust `publish.yml` (repository `EvolVEC/vecDSL`, environments `pypi` and `npm`, with
the maintainer as the required reviewer of each). Set the trusted publisher of each package on its page of the registry,
then start `publish.yml` by hand with the tag and the registry. No token is stored in the repository.

## Commits and signatures

Commits on `main` are not required to be signed (one maintainer, every commit reaches `main` through a pull
request merged by GitHub); release tags are.
