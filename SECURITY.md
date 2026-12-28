# Security policy

## Supported versions

vecDSL is in its 0.x phase for VDBC and its drivers (see [vdbc/COMPATIBILITY.md](vdbc/COMPATIBILITY.md)). Security fixes are made on `main`
and in the next release only; earlier releases are not patched.

## Reporting a vulnerability

Do not open a public issue. Use GitHub's private vulnerability reporting (the repository's Security tab, "Report a
vulnerability"), which the maintainer enables when the repository is public. Where it is not available, write to the
maintainer at the e-mail address of the commits of this repository and put "vecDSL security" in the subject.

Include the component (toolchain, a core, a driver, the MCP server, the VS Code extension, a generator), the version or
commit, the steps to reproduce, and what an attacker gains. You get an answer within 7 days. A fix is planned within
30 days for a high-severity problem and within 90 days otherwise; the report is credited unless you ask otherwise.

## What is in scope

- Code the generators emit and the runtimes they copy (injection of user values into vendor query languages, for
  example the escaping of Redis TAG values).
- The cores and drivers of VDBC (connection strings, credentials from the environment, cancellation).
- `vecdsl-mcp`, whose `execute` tool runs programs against real databases (its read-only refusals).
- The toolchain jar and the npm and Python packages that bundle it.

## Secrets

- Credentials are read from the environment (`VECDSL_*` variables) and are never written to files, recordings,
  evidence or logs of this repository.
- CI holds no long-lived secret. Releases publish through trusted publishing (OIDC), see [releasing](docs/internals/releasing.md).
- A key that was exposed (pasted somewhere, committed, printed in a log) is rotated first; removing it from the
  history comes after, and is a maintainer decision.
- GitHub's secret scanning with push protection is enabled when the repository is public
  (`.github/governance/protect_main.sh`).
