# {{NAME}}

The vecDSL toolchain (vecdsl-cli {{VERSION}}) with a Java runtime of its own, for {{PLATFORM}}. Do not install this
package by itself: install `@vecdsl/toolchain`, which lists every platform package as an optional dependency, so that
npm installs the one that matches the machine (the esbuild and swc layout).

```
npm install @vecdsl/driver @vecdsl/toolchain
```

`@vecdsl/driver` then finds the toolchain by itself, without Java on the machine (VDBC D19;
`vdbc-typescript/core/README.md`, "The toolchain").

| part | what |
|---|---|
| `runtime/` | a jlink image of Eclipse Temurin {{TEMURIN}} with the modules vecdsl-cli needs and the modules they require ({{MODULES}}) and its default CDS archive; removed after jlink: {{REMOVED}} |
| `lib/vecdsl-cli.jar` | the toolchain, version {{VERSION}} |
| `index/` | the toolchain's fourteen coverage index files with `SHA256SUMS`, equal to the files `@vecdsl/driver` ships |
| `legal/` | the notices of the runtime image and of the jar's components; `THIRD-PARTY.md` lists them |
| `toolchain.json` | what the build recorded: versions, the jar's SHA-256, the module list, the build's checks |

`serveCommand()` returns the command `@vecdsl/driver` starts: the bundled `java` with `-Xlog:disable
-Xlog:all=warning:stderr` first (standard output is the protocol channel, so every message of the runtime goes to
standard error), then `-XX:+AutoCreateSharedArchive -XX:SharedArchiveFile=<cache>/vecdsl/cds/vecdsl-cli-<version>-<jar
digest>-npm-<folder digest>.jsa`, then `-jar <jar> serve`. The application class-data archive is created by the
runtime on the first start and reused after it; it cannot be shipped, because a dynamic archive records the absolute
path of the jar. The cache folder is `%LOCALAPPDATA%\vecdsl\Cache\cds` on Windows, `~/Library/Caches/vecdsl/cds` on
macOS and `$XDG_CACHE_HOME/vecdsl/cds` (or `~/.cache/vecdsl/cds`) elsewhere; deleting it costs one slower start.

License: `{{LICENSE}}` (derived by the build from what the package holds).
