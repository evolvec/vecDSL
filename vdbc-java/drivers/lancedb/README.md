# LanceDB driver for vecDSL (Java)

Works on Linux (x86-64 and ARM) and on macOS with Apple silicon. It does not work on Windows, because LanceDB's Java library
has no Windows version. On Windows use WSL 2 or a Linux container, or the Python or TypeScript driver, which run there.

Start Java with `--add-opens=java.base/java.nio=ALL-UNNAMED`; LanceDB's library needs it.

The address and the options are in [the list of all Java drivers](../README.md).
