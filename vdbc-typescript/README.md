# vecDSL for TypeScript and JavaScript

| folder | package | for |
|---|---|---|
| [core](core/README.md) | `@vecdsl/driver` | running programs; start here |
| [drivers](drivers) | `@vecdsl/driver-<engine>` | one package per engine |
| [tag](tag/README.md) | `@vecdsl/tag` | programs inside TypeScript, with `${value}` as a safe parameter |
| [toolchain](toolchain/README.md) | `@vecdsl/toolchain` | checks and generates programs, with its own Java |

[docs/install.md](../docs/install.md#typescript) installs them, and
[examples/typescript](../examples/typescript/first_search.mjs) is a first program. To work on the packages, see
[docs/internals/drivers.md](../docs/internals/drivers.md).
