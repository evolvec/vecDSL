# vecdsl-toolchain

Checks and generates vecDSL programs for the Python package `vecdsl`. It brings its own Java, so you do not need to install
one:

```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[duckdb]" vecdsl-toolchain
```

`vecdsl` finds it by itself. There is a version for Linux (x86-64 and ARM), macOS (Apple silicon and Intel) and Windows
(x86-64). On other systems install Java 21 and set `VECDSL_CLI_JAR` to `vecdsl-cli.jar` from the
[release](https://github.com/EvolVEC/vecDSL/releases).

The first start takes about a second longer, because it writes a cache to `%LOCALAPPDATA%\vecdsl\Cache` on Windows,
`~/Library/Caches/vecdsl` on macOS or `~/.cache/vecdsl` on Linux.

The package contains a part of OpenJDK 21 and other components under their own licenses; the folder `legal` lists them.
