# Platforms of the scripts and tools

The platform contract of the repository's scripts and tools ([decision D35](../../vdbc/DECISIONS.md)). Product code (the
packages of `vdbc-python`, `vdbc-typescript`, `vdbc-java`, the toolchain) states its own platforms; this file is
about what runs the build, and the checks. Each rule names the lint rule of `ci/lint_scripts.py` that checks
it (PLn) and the step of `ci/platform-smoke.sh` that shows it on the real OS.

## Where each class of script runs

| class | files | must run on | how it is checked |
|---|---|---|---|
| CI scripts | `ci/*.sh`, `ci/*.py` | Linux; Windows 10/11 in Git Bash (Git for Windows, bash 5); macOS best effort | `windows.yml`: lint on both OSes, the portable scripts on Windows and from a folder with a space |
| repository tools | `*/tools/*`, `vdbc-tck/`, `*/check.sh`, the TCK adapters, `builders/generator/` | as CI scripts | lint; the tools the portable scripts call run on Windows |
| tests | `*/tests/*`, `*.test.*` | Linux; the portable set on Windows | `windows-core`, `windows-extended` |
| PowerShell entry | `ci/run_all.ps1` | Windows PowerShell 5.1 and PowerShell 7 | `windows-core` runs `run_all.ps1 coverage-index` |

WSL is not a supported shell for these scripts (its Linux programs are not the Windows JDK, Node and Python). The
server jobs (TCK Execute against Qdrant, pgvector, Chroma, Weaviate, Milvus, Elasticsearch and the others) run on Linux
runners, which have Linux containers, and with Docker Desktop on a developer machine.

## Product limits by platform

A driver that cannot run on a platform is listed here with the reason and the way to run it there; the CI script of the
driver reports it as skipped with the same reason on that platform and checks the other drivers with their own counts.

| host | driver | runs on | reason | on Windows |
|---|---|---|---|---|
| Java | LanceDB (`vdbc-java/drivers/lancedb`) | Linux (x86-64, aarch64) and macOS (Apple silicon) only | `org.lance:lance-core` 14.0.2 ships its JNI library (`nativelib/`) for linux-x86-64, linux-aarch64 and darwin-aarch64 only, so `JniLoader` finds no `win32-x86-64/lance_jni.dll` (no released lance-core has a Windows library) | `ci/java-drivers.sh` in Git Bash runs DuckDB and reports LanceDB as skipped; run LanceDB in WSL2 or in Docker (below) |

The Java LanceDB job in Docker from Git Bash, at the repository root (Docker Desktop with Linux containers; the jar of
build-cli in `vecdsl-cli/target`):

```
MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W):/repo" -w /repo maven:3.9-eclipse-temurin-21 bash -c "apt-get update -qq >/dev/null && apt-get install -y -qq python3 >/dev/null && bash ci/run_all.sh java-drivers"
```

The Python and TypeScript LanceDB drivers run on Windows (their packages carry a Windows library).

## Rules

**P1 Paths.**
(a) A path handed to a Windows program (python, node, npm, npx, java, javac, jar, mvn, docker, curl) inside a string,
an option value or after `MSYS_NO_PATHCONV=1` is native: `$(native "$x")` from `ci/lib.sh`, `pwd -W` or
`cygpath -m`. This includes `python -m venv "$(native "$venv")"`, script folders (`here=$(cd "$(dirname "$0")" &&
{ pwd -W 2> /dev/null || pwd; })`) and exported variables that a Windows program reads (PL1).
(b) A script that does not source `ci/lib.sh` (which unsets `MSYS_NO_PATHCONV`) may inherit `MSYS_NO_PATHCONV=1`
from its caller: it unsets it or makes every such path native (PL1).
(c) A checkout folder may hold a space: every expansion is quoted; a command line handed to a runner quotes its paths
(`--adapter "java -cp \"$classpath\" ..."`; `run_tck.split_command` reads it on both OSes); a javac argfile holds
relative paths (smoke P1c, job `space-path`).
(d) A repository path has 150 characters or less, so that with a checkout folder it stays under Windows' MAX_PATH of
260 (PL13, smoke P1d).
(e) Python uses `pathlib`, `tempfile` and `os.devnull`, never `/tmp` or `/dev/null` as text; JavaScript uses
`fileURLToPath(import.meta.url)`, never `.pathname` (PL12).

**P2 Line ends.**
(a) `.gitattributes` keeps every file byte for byte (`* -text`); the files bash reads (`*.sh`, `*.env`) are
`text eol=lf`, and a script with a shell shebang has a name such an attribute covers (PL11; smoke P2 shows bash
refusing a CRLF script).
(b) Every text file of the repository is LF except the allowlist of `CRLF_ALLOWED` in `ci/lint_scripts.py`: Windows
scripts (`*.cmd`, `*.bat`, `*.ps1`), Eclipse metadata and Xtext output, `spec/csv` (Excel), deliberate CRLF fixtures
of vecdsl-lint (PL8).
(c) A tool states `newline=` on every text write: `newline="\n"` for files of the repository and evidence,
`newline=""` to write a given text byte for byte (PL5; smoke P2 shows Python's CRLF on Windows). Node and Java write
the bytes they are given; Java's `println` to a file is avoided for the same reason.

**P3 Processes.**
(a) A CI script sources `ci/lib.sh` (`set -euo pipefail`), counts failures with `expect` and ends with `finish`; a
command's status is taken with `|| status=$?` or `PIPESTATUS`, never lost in a pipeline.
(b) curl writes to `/dev/null` only by redirection (`curl -fsS "$url" > /dev/null`), never by `-o /dev/null`, which
curl.exe opens as a file (PL2, smoke P3).
(c) Python is `$PYTHON` (resolved by `ci/lib.sh`, which skips the Microsoft Store stub of `python3`), never `python3`
by name; a program started from Python, Node or Java is started by `sys.executable` or a full path, never `bash` or
`python3` by name, because Windows finds `System32\bash.exe` (WSL) before Git's (PL9).
(d) No apostrophe inside a `${NAME?message}`, `${NAME:?message}` or `${NAME:-word}`: bash waits for the closing quote
(PL6, smoke P3).

**P4 File system.**
(a) A tree that may hold read-only files (a JDK or jlink image, a `.git` folder, an extracted archive) is removed by
`shutil.rmtree` with an `onexc` (Python 3.12 and later) or `onerror` (3.10, 3.11) function that clears the flag and
tries again, chosen by `sys.version_info` (PL3, PL4, smoke P4); `ignore_errors=True` only for a best-effort removal of
a temporary folder (PL3w, a warning).
(b) Windows locks a file a process holds open (an embedded LanceDB or DuckDB database, a jar a JVM loaded): a script
closes or stops the holder before it removes the folder, and a tool that removes a folder a child process used retries
for a few seconds (`python_adapter.remove_folder`) and then leaves it.
(c) The repository holds no symbolic links.

**P5 External tools.**
Java 21 (Temurin in CI); the JVM library folder is `bin/server` on Windows and `lib/server` elsewhere (PL7, smoke
P5). Python 3.10 or later for the tools, 3.11 or later for the TCK runner; a venv's interpreter is
`Scripts/python.exe` on Windows and `bin/python` elsewhere (PL10). Node.js 22.13 or later with npm (`npm.cmd`, called
as `npm` from bash). Maven 3.9 or later (`mvn.cmd`). curl in Git Bash is Git's. Docker only for the server jobs.

## Enforcement

`.github/workflows/windows.yml`, on every push to `main` and `platform/**` and on every pull request:

| job | runs on | what | status |
|---|---|---|---|
| `lint-scripts` | ubuntu-latest, windows-latest | `ci/test_lint_scripts.py`, `ci/test_platform_fixes.py`, `ci/lint_scripts.py` | required |
| `windows-core` | windows-latest, Git Bash | `platform-smoke.sh`; `run_all.ps1 coverage-index`; `platform-core.sh`; `typescript-core.sh`; `java-core.sh` | required |
| `space-path` | ubuntu-latest, checkout folder `vecdsl checkout` | `platform-core.sh`; `typescript-core.sh`; `java-core.sh` | required |
| `windows-extended` | windows-latest, Git Bash | the other server-free scripts, each step on its own | information |

A step of `windows-extended` moves into `windows-core` after five green runs on `main`. A finding of the linter is
accepted only by a comment `platform-ok: PLn <reason>` on its line (or the comment line above it) or by an entry of
`ci/lint_scripts_baseline.jsonl` with its reason; a baseline entry that matches nothing fails the job. A new class of
Windows bug becomes a lint rule with a test from the bug and a line here.

```
python ci/lint_scripts.py                         # the repository; exit 1 on an error that is not accepted
python ci/lint_scripts.py --list-rules
python ci/lint_scripts.py --audit DIR --markdown audit.md   # a folder outside the repository, a report
bash ci/platform-smoke.sh                         # the rules' premises and safe forms on this OS
```
