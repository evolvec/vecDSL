#!/usr/bin/env python3
"""Build the npm platform package @vecdsl/toolchain-<platform>-<arch>, and pack the meta package @vecdsl/toolchain
(VDBC D19).

Usage (from the repository root, with an Eclipse Temurin 21 JDK of the target platform whose `jmods` folder exists):

  python vdbc-typescript/toolchain/tools/build_package.py --jar vecdsl-cli/target/vecdsl-cli.jar \
      --jdk <Temurin 21 home> [--out vdbc-typescript/toolchain/build] [--platform linux-x64] [--meta]

The runtime recipe is the Python toolchain wheel's: this script imports vdbc-python/toolchain/tools/build_wheel.py
and uses its module list, its jdeps check, its removed files, its notice and component tables and its SPDX expression,
so that the wheel and the npm packages hold the same runtime image. It refuses to run when the wheel's jlink
options are not the ones it uses (a drift guard). Steps: jdeps; jlink with the wheel's options; on Linux without
lib/libjsound.so; the jar; the coverage index files read from the jar (they must equal vdbc-typescript/core/index,
which the core checks at start); a start of `version` with -Xshare:on, an AppCDS archive created and mapped with
-Xshare:on (the mechanism serveCommand() uses), and a protocol exchange (initialize, shutdown) on the command
serveCommand() returns, with every line of standard output parsed as JSON; the notices; package.json with `os`, `cpu`
(and `libc` on Linux); toolchain.json; then `npm pack`, and checks of the tarball (the files, the execute bits, the size
budget). Nothing is published and nothing is committed.

--cross builds an image for another platform (the target JDK's jmods, the jlink of --jlink-jdk, which must be the same
Temurin release for this machine) as a dry build: no default CDS archive can be generated for another platform (jlink
refuses), the target's native debug symbols cannot be stripped by this machine's objcopy, and nothing can be started;
the result is measured and checked but not packed, because a package without the default CDS archive cannot use AppCDS
. Release packages are built on their own platform (tools/ci-matrix.yml).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import inspect
import json
import os
import platform as host_platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLCHAIN = HERE.parent
ROOT = TOOLCHAIN.parent.parent
WHEEL_SCRIPT = ROOT / "vdbc-python" / "toolchain" / "tools" / "build_wheel.py"
CORE_INDEX = ROOT / "vdbc-typescript" / "core" / "index"
PLATFORMS = json.loads((HERE / "platforms.json").read_text(encoding="utf-8"))
VERSION = "0.1.0"
INDEX_IN_JAR = "org/ftn/vecDSL/coverage/index/"

# The jlink options of the wheel (build_wheel.py, main()); checked against its source below.
JLINK = ["--strip-debug", "--no-man-pages", "--no-header-files", "--compress=zip-6", "--generate-cds-archive"]
# The logging rule of serveCommand(): before the CDS options, so that no runtime message reaches stdout.
LOGGING = ["-Xlog:disable", "-Xlog:all=warning:stderr"]
# Size budget per platform package: the tarball and what npm unpacks.
BUDGET_PACKED = 64 * 1024 * 1024
BUDGET_UNPACKED = 160 * 1024 * 1024


def _clear_readonly(function, path, _error):
    """AM_RMTREE_ONEXC: shutil.rmtree's onexc (onerror before Python 3.12). On Windows the previous stage holds
    read-only files (the JDK's lib/server/classes.jsa), which os.unlink refuses: clear the flag, try once more."""
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    function(path)


_ONEXC = {"onexc": _clear_readonly} if sys.version_info >= (3, 12) else {"onerror": _clear_readonly}



def load_recipe():
    spec = importlib.util.spec_from_file_location("vecdsl_build_wheel", WHEEL_SCRIPT)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load the wheel's build script {WHEEL_SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True  # leave no __pycache__ in vdbc-python/toolchain/tools
    spec.loader.exec_module(module)
    source = inspect.getsource(module.main)
    for option in JLINK:
        if f'"{option}"' not in source:
            raise SystemExit(f"the wheel's jlink options no longer include {option}: update JLINK in {__file__}")
    if "NO_SOUND" not in source:
        raise SystemExit("the wheel no longer removes NO_SOUND: update this script")
    return module


def host_key() -> str:
    machine = host_platform.machine().lower()
    arch = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(machine, machine)
    system = {"linux": "linux", "darwin": "darwin", "win32": "win32"}.get(sys.platform, sys.platform)
    return f"{system}-{arch}"


def release_of(jdk: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    path = jdk / "release"
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"')
    return values


def jdk_key(release: dict[str, str]) -> str:
    system = {"Linux": "linux", "Darwin": "darwin", "Windows": "win32"}.get(release.get("OS_NAME", ""), "?")
    arch = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(release.get("OS_ARCH", ""), "?")
    return f"{system}-{arch}"


def clean_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in ("JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS", "JDK_JAVA_OPTIONS")}


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(command, text=True, capture_output=True, env=clean_env())
    if done.returncode != 0:
        raise SystemExit(f"{' '.join(command[:5])} ... failed ({done.returncode}): {done.stderr[-2000:]}")
    return done


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def tree_bytes(folder: Path) -> tuple[int, int]:
    files = [p for p in folder.rglob("*") if p.is_file()]
    return len(files), sum(p.stat().st_size for p in files)


def write_index(jar: Path, target: Path) -> str:
    target.mkdir(parents=True)
    with zipfile.ZipFile(jar) as archive:
        names = sorted(n for n in archive.namelist() if n.startswith(INDEX_IN_JAR) and n.endswith(".json"))
        if len(names) != 14:
            raise SystemExit(f"the jar holds {len(names)} coverage index files under {INDEX_IN_JAR}, not 14")
        for name in names:
            (target / name.rsplit("/", 1)[1]).write_bytes(archive.read(name))
    sums = "".join(f"{sha256(target / n)}  {n}\n" for n in sorted(p.name for p in target.glob("*.json")))
    (target / "SHA256SUMS").write_text(sums, encoding="utf-8", newline="\n")
    core = (CORE_INDEX / "SHA256SUMS").read_text(encoding="utf-8").replace("\r\n", "\n") if CORE_INDEX.is_dir() else None
    if core is not None and core != sums:
        raise SystemExit("the jar's coverage index differs from vdbc-typescript/core/index/SHA256SUMS: @vecdsl/driver "
                         "would refuse this toolchain at start (vecdsl.toolchain.coverage); build the jar of this tree")
    return hashlib.sha256(sums.encode("utf-8")).hexdigest()


def protocol_check(command: list[str]) -> str:
    """initialize and shutdown on the serve command; every line of standard output must be JSON."""
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, encoding="utf-8", env=clean_env())
    requests = [{"jsonrpc": "2.0", "id": 1, "method": "initialize"}, {"jsonrpc": "2.0", "id": 2, "method": "shutdown"}]
    out, err = process.communicate("".join(json.dumps(r) + "\n" for r in requests), timeout=180)
    lines = [line for line in out.splitlines() if line.strip()]
    for line in lines:
        try:
            json.loads(line)
        except ValueError:
            raise SystemExit(f"the serve command wrote a line that is not JSON: {line[:160]!r} (stderr: {err[-500:]})")
    answers = {json.loads(line).get("id"): json.loads(line) for line in lines}
    initialize = answers.get(1, {}).get("result", {})
    if initialize.get("protocol") != "1":
        raise SystemExit(f"no initialize answer with protocol 1: {out[:500]!r} {err[-500:]!r}")
    return f"protocol 1, vecDSL {initialize.get('language')}, {len(lines)} JSON lines on stdout, none other"


def readme(key: str, spec: dict[str, str], name: str, spdx: str, modules: list[str], removed: list[str]) -> str:
    template = (TOOLCHAIN / "platform" / "README.template.md").read_text(encoding="utf-8")
    return (template.replace("{{NAME}}", name).replace("{{PLATFORM}}", key).replace("{{VERSION}}", VERSION)
            .replace("{{TEMURIN}}", PLATFORMS["temurin"]["version"]).replace("{{LICENSE}}", spdx)
            .replace("{{MODULES}}", ", ".join(modules))
            .replace("{{REMOVED}}", ", ".join(f"`{r}`" for r in removed) if removed else "nothing"))


def pack(folder: Path, out: Path) -> Path:
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if npm is None:
        raise SystemExit("npm is not on the PATH")
    command = [npm]
    node = shutil.which("node")
    if os.name == "nt" and node:  # run npm-cli.js with node rather than the npm.cmd batch file
        cli = Path(node).resolve().parent / "node_modules" / "npm" / "bin" / "npm-cli.js"
        if cli.is_file():
            command = [node, str(cli)]
    done = subprocess.run([*command, "pack", "--json", "--pack-destination", str(out)], cwd=folder, text=True,
                          capture_output=True, shell=False)
    if done.returncode != 0:
        raise SystemExit(f"npm pack failed: {done.stderr[-2000:]}")
    info = json.loads(done.stdout)[0]
    return out / info["filename"]


def check_tarball(tarball: Path, key: str) -> dict[str, int]:
    executable = "package/runtime/bin/" + ("java.exe" if key.startswith("win32") else "java")
    needed = {executable, "package/lib/vecdsl-cli.jar", "package/toolchain.json", "package/index.js",
              "package/index/SHA256SUMS", "package/legal/THIRD-PARTY.md", "package/package.json"}
    with tarfile.open(tarball) as archive:
        members = {m.name: m for m in archive.getmembers() if m.isfile()}
    needed |= {f"package/runtime/legal/{module}/LICENSE" for module in ("java.base", "java.desktop", "java.sql")}
    missing = sorted(needed - set(members))
    if missing:
        raise SystemExit(f"{tarball.name} lacks {missing}")
    if not key.startswith("win32"):
        for name in (executable, "package/runtime/lib/jspawnhelper"):
            if name in members and not members[name].mode & 0o100:
                raise SystemExit(f"{name} is not executable in {tarball.name} (mode {oct(members[name].mode)})")
    packed = tarball.stat().st_size
    unpacked = sum(m.size for m in members.values())
    if packed > BUDGET_PACKED or unpacked > BUDGET_UNPACKED:
        raise SystemExit(f"{tarball.name}: {packed} bytes packed, {unpacked} unpacked: over the budget "
                         f"({BUDGET_PACKED}, {BUDGET_UNPACKED})")
    return {"packed": packed, "unpacked": unpacked, "files": len(members)}


def build(args: argparse.Namespace, recipe) -> dict:
    key = args.platform or host_key()
    if key not in PLATFORMS["platforms"]:
        raise SystemExit(f"unknown platform {key}: {', '.join(PLATFORMS['platforms'])}")
    spec = PLATFORMS["platforms"][key]
    cross = key != host_key()
    if cross and not args.cross:
        raise SystemExit(f"{key} is not this machine ({host_key()}): build it on its own platform, or pass --cross for "
                         "a dry build")
    jdk = args.jdk.resolve()
    release = release_of(jdk)
    major = release.get("JAVA_VERSION", "0").split(".")[0]
    if not major.isdigit() or int(major) < 21:
        raise SystemExit(f"{jdk} is Java {release.get('JAVA_VERSION', 'unknown')}: a JDK 21 is needed")
    if not (jdk / "jmods").is_dir():
        raise SystemExit(f"{jdk} has no jmods folder (Eclipse Temurin 21 has them)")
    if jdk_key(release) != key:
        raise SystemExit(f"{jdk} is a JDK for {jdk_key(release)}, not {key}")
    tool_jdk = (args.jlink_jdk or jdk).resolve()
    tool_release = release_of(tool_jdk)
    if tool_release.get("JAVA_RUNTIME_VERSION") != release.get("JAVA_RUNTIME_VERSION"):
        raise SystemExit(f"jlink of {tool_jdk} is {tool_release.get('JAVA_RUNTIME_VERSION')}, the jmods are "
                         f"{release.get('JAVA_RUNTIME_VERSION')}: jlink needs the same release")
    suffix = ".exe" if os.name == "nt" else ""
    jlink, jdeps = tool_jdk / "bin" / f"jlink{suffix}", tool_jdk / "bin" / f"jdeps{suffix}"
    jar = args.jar.resolve()
    modules = run([str(jdeps), "--multi-release", "21", "--print-module-deps", "--ignore-missing-deps",
                   str(jar)]).stdout.strip()
    if modules != recipe.MODULES:
        raise SystemExit(f"jdeps gives the modules {modules}, the recipe is {recipe.MODULES}")
    components = recipe.jar_components(jar)

    name = f"@vecdsl/toolchain-{key}"
    out = args.out.resolve()
    stage = out / "stage" / f"toolchain-{key}"
    if stage.exists():
        shutil.rmtree(stage, **_ONEXC)
    stage.mkdir(parents=True)
    image = stage / "runtime"
    options = list(JLINK)
    checks: list[str] = []
    if cross:
        options = [o for o in options if o not in ("--generate-cds-archive", "--strip-debug")]
        options.insert(0, "--strip-java-debug-attributes")
    # natively the jlink of the target JDK uses its own jmods, as the wheel does (an explicit --module-path changes the
    # bytes of the java.lang.invoke classes jlink pregenerates, so the image would no longer equal the wheel's)
    module_path = ["--module-path", str(jdk / "jmods")] if tool_jdk != jdk else []
    run([str(jlink), *module_path, "--add-modules", recipe.MODULES, *options, "--output", str(image)])
    # jlink links legal/<module>/LICENSE (and two more) to java.base's on Linux and macOS; npm pack drops symbolic links,
    # so they become copies and every module keeps its notices in runtime/legal (as in the wheel, whose zip follows them)
    for link in sorted(p for p in image.rglob("*") if p.is_symlink()):
        target = link.resolve()
        link.unlink()
        shutil.copy2(target, link)
    removed = []
    for relative in spec.get("removed", []):
        path = image / relative
        if path.exists():
            path.unlink()
            removed.append(relative)
    (stage / "lib").mkdir()
    shutil.copy2(jar, stage / "lib" / "vecdsl-cli.jar")
    index_digest = write_index(jar, stage / "index")
    java = image / "bin" / ("java.exe" if key.startswith("win32") else "java")
    package_jar = stage / "lib" / "vecdsl-cli.jar"
    cds = "none" if cross else "default"
    if not cross:
        run([str(java), "-Xshare:on", "-jar", str(package_jar), "version"])
        checks.append("version with -Xshare:on (the default CDS archive maps)")
        scratch = Path(tempfile.mkdtemp(prefix="vecdsl-cds-"))
        archive = scratch / "check.jsa"
        run([str(java), *LOGGING, "-XX:+AutoCreateSharedArchive", f"-XX:SharedArchiveFile={archive}", "-jar",
             str(package_jar), "version"])
        run([str(java), *LOGGING, "-Xshare:on", f"-XX:SharedArchiveFile={archive}", "-jar", str(package_jar), "version"])
        checks.append("AppCDS archive created by -XX:+AutoCreateSharedArchive and mapped with -Xshare:on")
        checks.append(protocol_check([str(java), *LOGGING, "-XX:+AutoCreateSharedArchive",
                                      f"-XX:SharedArchiveFile={scratch / 'serve.jsa'}", "-jar", str(package_jar),
                                      "serve"]))
        shutil.rmtree(scratch, ignore_errors=True)
    else:
        checks.append("dry cross build: not started on this machine; no default CDS archive")

    legal = stage / "legal"
    legal.mkdir()
    shutil.copytree(image / "legal", legal / "runtime")
    with zipfile.ZipFile(jar) as archive_file:
        inside = set(archive_file.namelist())
        for notice in recipe.JAR_NOTICES:
            if notice in inside:
                target = legal / "vecdsl-cli" / notice.replace("/", "_")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive_file.read(notice))
    spdx, notices = recipe.expression(image, components)
    rows = "\n".join(f"| {label} | `{root}` | {lic} |" for root, (label, lic) in sorted(components.items()))
    (legal / "THIRD-PARTY.md").write_text(
        f"# Third-party components of {name}\n\n"
        f"License expression of the package: `{spdx}`\n\n"
        f"The Java runtime: an Eclipse Temurin {PLATFORMS['temurin']['version']} jlink image "
        f"({recipe.OPENJDK}) of the modules {recipe.MODULES} and the modules they require; its notices are in "
        "`runtime/legal/` and `legal/runtime/`.\n\n"
        "## vecdsl-cli.jar\n\n| component | package | license |\n|---|---|---|\n" + rows + "\n\n"
        "The notices the jar carries are in `legal/vecdsl-cli/`.\n", encoding="utf-8", newline="\n")
    linked = sorted(release_of(image).get("MODULES", "").split())
    for file in ("LICENSE", "NOTICE"):
        shutil.copy2(TOOLCHAIN / "package" / file, stage / file)
    for file in ("index.js", "index.d.ts"):
        shutil.copy2(TOOLCHAIN / "platform" / file, stage / file)
    (stage / "README.md").write_text(readme(key, spec, name, spdx, linked, removed), encoding="utf-8", newline="\n")
    manifest = {
        "schema": 1, "package": name, "version": VERSION, "platform": spec["os"], "arch": spec["cpu"],
        "jar": {"path": "lib/vecdsl-cli.jar", "sha256": sha256(package_jar), "bytes": package_jar.stat().st_size},
        "runtime": {"path": "runtime", "vendor": release.get("IMPLEMENTOR", "?"),
                    "version": release.get("JAVA_RUNTIME_VERSION", "?"), "modules": linked, "cds": cds,
                    "removed": removed},
        "index": {"path": "index", "files": 14, "sha256sums": index_digest},
        "license": spdx,
        "build": {"host": host_key(), "checks": checks},
    }
    (stage / "toolchain.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    package = {
        "name": name, "version": VERSION,
        "description": f"The vecDSL toolchain (vecdsl-cli {VERSION}) with a bundled Java runtime for {key}; installed "
                       "through @vecdsl/toolchain",
        "license": spdx, "author": "Elena Akik",
        "os": [spec["os"]], "cpu": [spec["cpu"]], **({"libc": [spec["libc"]]} if spec.get("libc") else {}),
        "engines": {"node": ">=22"}, "preferUnplugged": True,
        "main": "./index.js", "types": "./index.d.ts",
        "exports": {".": {"types": "./index.d.ts", "default": "./index.js"}, "./package.json": "./package.json",
                    "./toolchain.json": "./toolchain.json"},
        "files": ["index.js", "index.d.ts", "toolchain.json", "runtime", "lib", "index", "legal", "README.md",
                  "LICENSE", "NOTICE"],
    }
    (stage / "package.json").write_text(json.dumps(package, indent=2) + "\n", encoding="utf-8", newline="\n")
    if os.name != "nt":  # npm pack keeps modes: the same tarball whatever the checkout's modes
        for path in stage.rglob("*"):
            executable = image in path.parents and bool(path.stat().st_mode & 0o111)
            path.chmod(0o755 if path.is_dir() or (path.is_file() and executable) else 0o644)
    image_files, image_bytes = tree_bytes(image)
    result = {"platform": key, "package": name, "cross": cross, "license": spdx, "notices": len(notices),
              "components": len(components), "modules": linked, "removed": removed, "cds": cds,
              "image_files": image_files, "image_bytes": image_bytes, "jar_bytes": package_jar.stat().st_size,
              "checks": checks, "stage": str(stage)}
    if not cross and not args.no_pack:
        tarball = pack(stage, out)
        result["tarball"] = str(tarball)
        result["tarball_md5"] = hashlib.md5(tarball.read_bytes()).hexdigest()
        result.update(check_tarball(tarball, key))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jar", type=Path, default=None)
    parser.add_argument("--jdk", type=Path, default=None, help="Temurin 21 of the target platform (default JAVA_HOME)")
    parser.add_argument("--jlink-jdk", type=Path, default=None, help="--cross: the Temurin of this machine")
    parser.add_argument("--platform", default=None)
    parser.add_argument("--out", type=Path, default=TOOLCHAIN / "build")
    parser.add_argument("--cross", action="store_true")
    parser.add_argument("--no-pack", action="store_true")
    parser.add_argument("--meta", action="store_true", help="also pack @vecdsl/toolchain")
    parser.add_argument("--meta-only", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    results = []
    if not args.meta_only:
        if args.jar is None:
            raise SystemExit("--jar is required")
        if args.jdk is None:
            if not os.environ.get("JAVA_HOME"):
                raise SystemExit("name the Temurin 21 JDK with --jdk or JAVA_HOME")
            args.jdk = Path(os.environ["JAVA_HOME"])
        recipe = load_recipe()
        results.append(build(args, recipe))
    if args.meta or args.meta_only:
        meta = args.out.resolve() / "stage" / "toolchain"
        if meta.exists():
            shutil.rmtree(meta, **_ONEXC)
        shutil.copytree(TOOLCHAIN / "package", meta)
        if os.name != "nt":  # the same tarball whatever the checkout's modes
            for path in meta.rglob("*"):
                path.chmod(0o755 if path.is_dir() else 0o644)
        tarball = pack(meta, args.out.resolve())
        with tarfile.open(tarball) as archive:
            files = [m for m in archive.getmembers() if m.isfile()]
        results.append({"package": "@vecdsl/toolchain", "tarball": str(tarball), "packed": tarball.stat().st_size,
                        "files": len(files), "tarball_md5": hashlib.md5(tarball.read_bytes()).hexdigest()})
    summary = args.out / "build-summary.json"
    previous = json.loads(summary.read_text(encoding="utf-8")) if summary.is_file() else {}
    for result in results:
        previous[result.get("platform", "meta")] = result
    summary.write_text(json.dumps(previous, indent=2) + "\n", encoding="utf-8")
    for result in results:
        line = {k: v for k, v in result.items() if k not in ("modules", "checks", "stage")}
        print(json.dumps(line))
        for check in result.get("checks", []):
            print(f"  check: {check}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
