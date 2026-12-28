## What and why

<!-- One paragraph: the problem, and what this change does about it. -->

## Evidence

<!-- The commands you ran and their result. -->

- Tests: the test that fails before this change and passes after it:
- Platforms run: Linux / Windows / macOS / not run on: <list, with the reason>

## Checklist (every pull request)

- [ ] One-line commit messages; no merge commit in the branch
- [ ] No commit of this branch rewrites a commit that is already on origin/main (no amend, reset or rebase of it)
- [ ] Expected numbers in ci/expected.env were produced by the scripts, not typed
- [ ] No secret in the diff, the pull request text or the evidence

## Review gate

<!-- Required when the pull request changes a gated path (docs/PROCESS.md 2: the SPI and SPEC, the specification and
     IR schema, the grammar, validation and generators, the TCK comparison and expected results, the toolchain
     protocol, ci/expected.env, .github/ and the governance documents). The review-gate check fails until all six
     boxes are ticked and the Reviewed-by line is filled in. Delete this section when no gated path changes. -->

- [ ] Decision: the change is recorded in vdbc/DECISIONS.md (D-number: ) or the PR says why no decision is needed
- [ ] Consumers: every consumer of the changed contract (three cores, drivers, TCK, generators, docs) is updated
      here, or listed as an open item with an ID
- [ ] Test: a test fails before this change and passes after it (named above)
- [ ] Compatibility: the change is additive, or announced as breaking with its version change (vdbc/COMPATIBILITY.md)
- [ ] Evidence: the CI run of this branch and, for host or server behaviour, the local run are linked
- [ ] Read: the diff of every gated file was read line by line, not only its summary

Reviewed-by: 
