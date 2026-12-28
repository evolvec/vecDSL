# @vecdsl/toolchain

Checks and generates vecDSL programs for `@vecdsl/driver`. It brings its own Java, so you do not need to install one.
`@vecdsl/driver` finds it by itself.

This package only chooses the right one of these, which holds the program:

| system | package |
|---|---|
| Linux x64 (glibc) | `@vecdsl/toolchain-linux-x64` |
| Linux arm64 (glibc) | `@vecdsl/toolchain-linux-arm64` |
| macOS Intel | `@vecdsl/toolchain-darwin-x64` |
| macOS Apple silicon | `@vecdsl/toolchain-darwin-arm64` |
| Windows x64 | `@vecdsl/toolchain-win32-x64` |

On another system, for example Alpine Linux, install Java 21 and set `VECDSL_CLI_JAR` to `vecdsl-cli.jar` from the
[release](https://github.com/EvolVEC/vecDSL/releases). If npm was called with `--omit=optional`, the package for your system
is missing: install again without it.

One of these packages is about 59 MB to download and 111 MB on disk. The license of this package is Apache-2.0; the package
for your system lists the licenses of the Java parts it contains.
