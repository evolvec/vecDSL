# Development process

How changes reach `main` in this repository, what is checked before a merge, and what `main` promises. The rules are
explained in [decision D37](../../vdbc/DECISIONS.md); [CONTRIBUTING.md](../../CONTRIBUTING.md) is the guide for a
contributor, and [docs/internals/releasing.md](releasing.md) covers tags and artifacts.

## 1. Roles

- **Maintainer**: the code owner of every path ([.github/CODEOWNERS](../../.github/CODEOWNERS)). Only the maintainer merges
  pull requests and publishes releases.
- **Contributor**: anyone else, through a pull request ([CONTRIBUTING.md](../../CONTRIBUTING.md)).

## 2. The review gate (gated paths)

A pull request that changes a gated path needs the maintainer's line-by-line review, recorded in the `## Review gate`
section of the pull request (six boxes and a `Reviewed-by:` line; the template has them). The `review-gate` check of
[governance.yml](../../.github/workflows/governance.yml) fails until they are filled in. Gated paths (the list of
`.github/governance/repo_check.py`): `vdbc/SPEC.md`, `vdbc/DECISIONS.md`, `vdbc/api/` (the SPI), `vdbc/COMPATIBILITY.md`,
`spec/` (language specification and IR schema), the grammar, `ir/`, `validation/` and `generator/` of
`org.ftn.vecDSL`, `vdbc-tck/ADAPTER.md` (adapter protocol), `vdbc-tck/tcklib/compare.py`, `vdbc-tck/expected/`,
`vecdsl-cli/PROTOCOL.md` and the CLI sources (toolchain protocol), `ci/expected.env`, `.github/` and these governance
documents.

## 3. Pull requests

1. Start from an up-to-date `main` on a branch of its own.
2. Commit messages are one line. A pushed commit of `main` is never amended, reset or rebased; the fix is a new commit.
   Reset, rebase and force push of `main` are refused by branch protection and by the pre-push hook
   (`bash .github/governance/install_hooks.sh`).
3. Push the branch, open the pull request and fill in the template (evidence, checklist, review gate).
4. A CI job never reads a path that a fresh checkout does not have; generated inputs are produced by a step of the same
   job.
5. The pull request is merged with a rebase when every required check is green, so `main` keeps a linear history.
6. An emergency push names its reason (`VECDSL_DIRECT_PUSH="<reason>" git push origin main`) and is logged by the hook.

## 4. Main is green

- Every job of the workflows that runs on pull requests is a required check (`.github/governance/required_checks.py`
  lists them; `required-checks-exclude.txt` holds exceptions with a reason, a gated change).
- After a pull request adds a CI job, `bash .github/governance/protect_main.sh --apply` makes it required.
- A red `main` is fixed by the next pull request, the only one merged until `main` is green again, or reverted with
  `git revert` (never `git reset`).
- `main-guard` reports a forced push, a merge commit or a direct push on `main` after the fact. A commit counts as
  merged when GitHub associates it with a merged pull request (a rebase merge rewrites the commits with the merging
  user as committer) or when GitHub itself is the committer (a squash merge).

## 5. Records

Design decisions are in `vdbc/DECISIONS.md`; changes of the language are in `spec/CHANGELOG.md`.
