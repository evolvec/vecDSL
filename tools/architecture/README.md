# tools/architecture: architecture conformance and driver thinness 

One command checks, on the source of every VDBC driver and core, the parts of [vdbc/SPEC.md](../../vdbc/SPEC.md), sections 3 and 9.4, that can be checked
without running anything, and measures how thin each driver is. It needs Python 3.10 or later and nothing else.

```
python tools/architecture/check.py                  # exit 0: every rule holds or is in the register, every driver within budget
python tools/architecture/check.py --metrics        # also print the table of vdbc/ARCHITECTURE-METRICS.md
python tools/architecture/check.py --unplaced <root> # also check drivers that are not in the repository yet
python -m unittest discover -s tools/architecture/tests -v
```

CI runs both on Linux and Windows (`.github/workflows/architecture.yml`).

## What is checked

| rule | SPEC | checked |
|---|---|---|
| ARCH-IMPORT | 3, 9.4 rule 5 | no import of the toolchain, the parser, the validator or a core internal (Python `vecdsl._*` except the driver toolkit `vecdsl._driver`; TypeScript `@vecdsl/driver/internal`, `@vecdsl/toolchain`; Java `org.ftn.vecdsl.vdbc.core`, `org.ftn.vecDSL`, Xtext, EMF), also through a fully qualified name or a reflective load |
| ARCH-PROCESS | 9.4 rule 5 | no process started (subprocess, child_process, ProcessBuilder) |
| ARCH-MANIFEST | 9.4 rule 5 | no toolchain dependency in pyproject.toml, package.json or pom.xml |
| ARCH-PLAN | 3 | only the fields of the SPI's StatementPlan are read (read from `vdbc/api`) |
| ARCH-COMPILED | 3.1, D1 | `execute` calls `plan.compiled` |
| ARCH-RUNTIME-SYNC | 3.1, 9.1, D1 | every shipped runtime file is one the host's `sync_runtime` compares with the generator |
| ARCH-RETRY | 9.4 rule 3 | no retry names, no counted or unbounded loop that catches and continues or falls through to try again |
| ARCH-CACHE | 9.4 rule 3 | no memoization library or decorator; module-level or static mutable state only with a register entry |
| ARCH-POOL | 9.4 rule 3 | no pool, executor or HTTP agent the driver creates |
| ARCH-LOG | 9.4 rule 4 | no logging or printing at all |
| ARCH-SECRET | 9.4 rule 4, 10 | no option that holds a secret (an option names an environment variable: `apiKeyEnv`) |
| ARCH-SLEEP | 9.4 rule 6 | no sleep, timer or wait primitive without a register entry |
| ARCH-VISIBILITY | 9.4 rule 6 | no refresh, flush or wait-for call, no `refresh` argument |
| ARCH-SPI | 9.1 | the public surface is the driver object or class and literal constants |
| ARCH-PENDING-PHRASE | wording rule | the refusal "has no <Vendor> mapping yet" only in the generator, runtime and driver sources of a vendor with a pending row in the shipped coverage index (`archcheck/pending_phrase.py`); with 0 pending rows, nowhere |

The core identity scan lists every vendor id, vendor SDK name and comparison on a value named vendor or target in the
code of the three cores, comments and docstrings masked; each must be justified in `core-vendors.json`.

The metrics (hand-written lines, runtime lines, share generated, cyclomatic complexity, duplication between the drivers
of one host) are defined in `archcheck/metrics.py` and in `vdbc/ARCHITECTURE-METRICS.md`.

## Files

| file | what |
|---|---|
| `check.py` | the command |
| `archcheck/lex.py` | masks comments and literals of TypeScript and Java, keeping every offset |
| `archcheck/functions.py` | functions and their complexity in TypeScript and Java |
| `archcheck/rules.py` | the rules, the manifest and runtime checks, the register |
| `archcheck/metrics.py` | the measures |
| `archcheck/core_identity.py` | the scan of the cores |
| `exceptions.json` | the register: findings D38 permits or that are open items, each with its reason |
| `core-vendors.json` | the justification of every vendor occurrence in the cores |
| `budget.json` | per driver its budget of hand-written lines and of its most complex function; per host the ceilings of a new driver |

## When the check fails

- A violation: fix the driver. If the construct is permitted by D38 (a memo of module loading, session recovery after a
  stop, a cancellation watch), add an entry to `exceptions.json` with the driver named explicitly and the reason; the
  reviewer of the change decides.
- A stale register entry: the item was fixed; remove the driver from the entry (or the entry).
- Over budget: a driver grew more than 10 % (or its most complex function by more than 3) since the budget was set.
  Either move the code where it belongs (the generated runtime, the core's SPI toolkit) or raise the budget in the same
  change, with the reason in the commit message. `python tools/architecture/check.py --write-baseline` prints a budget
  for the current tree; copy only the entries that should change.
- A new driver has no budget entry and must stay within its host's ceilings (the Tukey upper fence of the measured
  drivers); add its entry once it is reviewed.
