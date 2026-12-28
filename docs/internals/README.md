# For maintainers and contributors

You do not need these pages to use vecDSL. They describe how it is built, tested and released.

| page | about |
|---|---|
| [drivers.md](drivers.md) | the drivers: how they work, their tests, timeouts and cancelling |
| [tools.md](tools.md) | the builders, the linter, the MCP server and the language server: tests and generated files |
| [process.md](process.md) | how a change reaches `main` |
| [releasing.md](releasing.md) | how a release is made |
| [platforms.md](platforms.md) | what the scripts promise on Linux, Windows and macOS |
| [../../vdbc/SPEC.md](../../vdbc/SPEC.md) | the specification of the driver interface VDBC |
| [../../vdbc/DECISIONS.md](../../vdbc/DECISIONS.md) | the design decisions with their alternatives |

Comments in the source code use short references:

| you see | it means |
|---|---|
| `D7`, `D26` in the drivers, the tests and `ci/` | the decision with this number in [vdbc/DECISIONS.md](../../vdbc/DECISIONS.md) |
| `D1` to `D15` in the grammar, the generators and the coverage matrices | the decisions about the language, in the comment at the start of [the grammar](../../spec/VecDSL-1.1.xtext); `D3` is the most frequent: a higher score is always better |
| `SPEC 6.4` | section 6.4 of [vdbc/SPEC.md](../../vdbc/SPEC.md) |
| `N1` to `N14` | the normalization rules in [spec/SEMANTICS.md](../../spec/SEMANTICS.md) |
| `T1`, `T30` | a point in [spec/TARGET-DEFINED.md](../../spec/TARGET-DEFINED.md) |
| `T-EXEC-5` | a check of the compatibility kit, in [vdbc-tck/CHECKS.md](../../vdbc-tck/CHECKS.md) |
| `VC001`, `VN000` | an [error code](../errors.md) |
| Tier 1, Tier 2 | engines that are tested on every pull request, and engines that are tested before a release |
