# Changelog of the npm toolchain packages

## 0.1.0

- `@vecdsl/toolchain`: the meta package, with the five platform packages as optional dependencies and the resolver
  (`serveCommand()`, `resolve()`, `packageName()`, `ToolchainPackageError`).
- `@vecdsl/toolchain-<platform>-<arch>` for linux-x64, linux-arm64, darwin-x64, darwin-arm64 and win32-x64: vecdsl-cli
  0.1.0 on a jlink image of Eclipse Temurin 21.0.13+9 (twelve modules, the default CDS archive, AppCDS created on the
  first start), the coverage index and the notices; the Python toolchain wheel's recipe.
  Each is built on its own platform (`.github/workflows/release.yml`).
- `@vecdsl/driver`: the resolution order option, `VECDSL_TOOLCHAIN`, `@vecdsl/toolchain`, the platform package, Java;
  `@vecdsl/toolchain` an optional peer dependency.
