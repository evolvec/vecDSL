#!/usr/bin/env python3
"""Build the platform wheel of vecdsl-toolchain (VDBC D19).

Usage (from the repository root, with a JDK 21 whose `jmods` folder exists, and the `build` package installed):

  python vdbc-python/toolchain/tools/build_wheel.py --jar vecdsl-cli/target/vecdsl-cli.jar --out dist \
      [--jdk <JAVA_HOME>] [--plat-name manylinux_2_28_x86_64]

Steps: the modules vecdsl-cli needs (jdeps, checked against the six of the native-image spike); a jlink image of them
with its default CDS archive; the jar; a start of `version` on the image with -Xshare:on (the build fails if the
image's CDS archive does not load) and a start that creates an AppCDS archive in a scratch folder and a second start that
maps it with -Xshare:on (the mechanism the installed package uses, `serve_command()`); the notices of the image's
`legal/` folder and of the jar's components in `legal/`; the SPDX expression of everything the wheel holds (an unknown
notice fails the build); then `python -m build --wheel` on a copy of the project, tagged py3-none-<platform>. No sdist.
The wheel is never uploaded by this script and never committed.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import zipfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
MODULES = "java.base,java.desktop,java.management,java.naming,java.sql,jdk.unsupported"

# The notices a JDK image's legal/<module>/ folder may hold, with the SPDX identifier of each (OpenJDK 21 of Ubuntu
# 24.04 and of Eclipse Temurin). A file not listed here fails the build: add it with its license after reading it.
LEGAL = {
    "ASSEMBLY_EXCEPTION": None, "LICENSE": None, "ADDITIONAL_LICENSE_INFO": None,  # OpenJDK's own (below)
    "aes.md": "LicenseRef-Cryptix", "asm.md": "BSD-3-Clause", "c-libutl.md": "BSD-2-Clause",
    "cldr.md": "Unicode-DFS-2016", "icu.md": "Unicode-DFS-2016", "unicode.md": "Unicode-DFS-2016",
    "gcc.md": "GPL-3.0-only WITH GCC-exception-3.1", "public_suffix.md": "MPL-2.0", "siphash.md": "CC0-1.0",
    "zlib.md": "Zlib", "colorimaging.md": "LicenseRef-Kodak-Notice", "mesa3d.md": "MIT", "pipewire.md": "MIT",
    "xwd.md": "MIT-open-group", "freetype.md": "FTL", "giflib.md": "MIT", "harfbuzz.md": "MIT-Modern-Variant",
    "jpeg.md": "IJG", "lcms.md": "MIT", "libpng.md": "libpng-2.0",
    # java.xml, which java.desktop and java.management require (jlink adds the modules the six require)
    "bcel.md": "Apache-2.0", "xalan.md": "Apache-2.0", "xerces.md": "Apache-2.0", "dom.md": "W3C",
    "jcup.md": "LicenseRef-CUP-Parser-Generator",
    # Eclipse Temurin 21 on Windows: java.base's wepoll (BSD 2-clause, Bert Belder)
    "wepoll.md": "BSD-2-Clause",
}
OPENJDK = "GPL-2.0-only WITH Classpath-exception-2.0"

# The native library of javax.sound in a Linux image: removed after jlink (libasound.so.2 is outside every manylinux
# policy, so auditwheel would tag the wheel linux_x86_64 for it alone).
NO_SOUND = ("libjsound.so",)

# The components of vecdsl-cli.jar by package root, with their licenses (the jar's META-INF/maven entries, about.html of
# the Eclipse bundles, META-INF/LICENSE and NOTICE). A class package not listed here fails the build.
JAR = {
    "org/ftn/vecDSL": ("vecDSL", "Apache-2.0"),
    "com/google/common": ("Guava", "Apache-2.0"), "com/google/thirdparty": ("Guava", "Apache-2.0"),
    "com/google/inject/internal/asm": ("ASM, repackaged in Guice", "BSD-3-Clause"),
    "com/google/inject": ("Guice", "Apache-2.0"), "com/google/errorprone": ("Error Prone annotations", "Apache-2.0"),
    "com/google/j2objc": ("J2ObjC annotations", "Apache-2.0"), "jakarta/inject": ("Jakarta Inject", "Apache-2.0"),
    "org/jspecify": ("JSpecify", "Apache-2.0"), "org/apache/log4j": ("reload4j", "Apache-2.0"),
    "org/apache/felix": ("Apache Felix resolver (in Equinox)", "Apache-2.0"), "org/osgi": ("OSGi API", "Apache-2.0"),
    "org/eclipse/xtext": ("Eclipse Xtext", "EPL-2.0"), "org/eclipse/xtend": ("Eclipse Xtend", "EPL-2.0"),
    "org/eclipse/xtend2": ("Eclipse Xtend", "EPL-2.0"), "org/eclipse/emf": ("Eclipse EMF", "EPL-2.0"),
    "org/eclipse/osgi": ("Eclipse Equinox", "EPL-2.0"), "org/eclipse/equinox": ("Eclipse Equinox", "EPL-2.0"),
    "org/eclipse/core": ("Eclipse Platform runtime", "EPL-2.0"), "org/antlr/runtime": ("ANTLR 3 runtime", "BSD-3-Clause"),
    "org/aopalliance": ("AOP Alliance (in Guice)", "LicenseRef-Public-Domain"),
}
JAR_NOTICES = ("about.html", "about_org.eclipse.xtend.lib.html", "about_org.eclipse.xtend.lib.macro.html",
               "about_org.eclipse.xtext.xbase.lib.html", "about_files/LICENSE-2.0.txt", "META-INF/LICENSE",
               "META-INF/NOTICE", "META-INF/LICENSE.txt", "META-INF/NOTICE.md", "META-INF/DEPENDENCIES")


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in ("JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS")}
    try:
        return subprocess.run(command, check=True, text=True, capture_output=True, env=env)
    except subprocess.CalledProcessError as error:
        raise SystemExit(f"{' '.join(command[:4])} ... failed ({error.returncode}): {error.stderr[-2000:]}") from error


def default_plat_name() -> str:
    """The platform tag of this machine. On Linux the glibc of the build machine decides the manylinux tag; a release
    wheel is built on a JDK whose binaries need no newer glibc than the tag names (release.yml passes it)."""
    tag = sysconfig.get_platform().replace("-", "_").replace(".", "_")
    if sys.platform.startswith("linux"):
        libc, version = platform.libc_ver()
        if libc == "glibc":
            major, minor = version.split(".")[:2]
            return f"manylinux_{major}_{minor}_{platform.machine()}"
    return tag


def jar_components(jar: Path) -> dict[str, tuple[str, str]]:
    with zipfile.ZipFile(jar) as archive:
        roots = sorted({"/".join(n.split("/")[:-1]) for n in archive.namelist() if n.endswith(".class") and "/" in n})
    found: dict[str, tuple[str, str]] = {}
    unknown = []
    for root in roots:
        key = next((k for k in sorted(JAR, key=len, reverse=True) if root == k or root.startswith(k + "/")), None)
        if key is None:
            unknown.append(root)
        else:
            found[key] = JAR[key]
    if unknown:
        raise SystemExit(f"classes of unknown origin in the jar (add them to JAR with their license): {unknown[:10]}")
    return found


def expression(image: Path, components: dict[str, tuple[str, str]]) -> tuple[str, list[str]]:
    licenses = {OPENJDK}
    notices = []
    unknown = []
    for path in sorted((image / "legal").rglob("*")):
        if path.is_dir():
            continue
        name = path.name
        if name not in LEGAL:
            unknown.append(path.relative_to(image).as_posix())
            continue
        notices.append(path.relative_to(image).as_posix())
        if LEGAL[name]:
            licenses.add(str(LEGAL[name]))
    if unknown:
        raise SystemExit(f"unknown notices in the runtime image (add each to LEGAL with its license): {', '.join(unknown)}")
    licenses.update(lic for _, lic in components.values())
    order = ["Apache-2.0", "EPL-2.0", "BSD-3-Clause", OPENJDK]
    ranked = [l for l in order if l in licenses] + sorted(licenses - set(order))
    return " AND ".join(ranked), notices


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jar", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jdk", type=Path, default=None, help="the JDK (default: JAVA_HOME, else the jlink on the PATH)")
    parser.add_argument("--plat-name", default=None)
    parser.add_argument("--keep", type=Path, default=None, help="keep the staged project in this folder")
    args = parser.parse_args()
    jdk: Path | None = args.jdk or (Path(os.environ["JAVA_HOME"]) if os.environ.get("JAVA_HOME") else None)
    if jdk is None:
        found = shutil.which("jlink")
        if found is None:
            raise SystemExit("no JDK found: set JAVA_HOME or put the JDK's bin folder (jlink) on the PATH")
        jdk = Path(found).resolve().parent.parent
    suffix = ".exe" if os.name == "nt" else ""
    jlink, jdeps = jdk / "bin" / f"jlink{suffix}", jdk / "bin" / f"jdeps{suffix}"
    release = {}
    if (jdk / "release").is_file():
        for line in (jdk / "release").read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, value = line.partition("=")
            release[key.strip()] = value.strip().strip('"')
    major = release.get("JAVA_VERSION", "0").split(".")[0]
    if not major.isdigit() or int(major) < 21:
        raise SystemExit(f"{jdk} is Java {release.get('JAVA_VERSION', 'unknown')}: the toolchain needs a JDK 21 or later "
                         "(vecdsl-cli is compiled for Java 21); set JAVA_HOME to a JDK 21")
    if not (jdk / "jmods").is_dir():
        raise SystemExit(f"{jdk} has no jmods folder: the wheel is built from the jmods of a JDK 21 (Eclipse Temurin 21 "
                         "has them; Oracle JDK 24 and later ship without them, JEP 493); set JAVA_HOME to such a JDK")
    jar = args.jar.resolve()
    plat = args.plat_name or default_plat_name()
    modules = run([str(jdeps), "--multi-release", "21", "--print-module-deps", "--ignore-missing-deps", str(jar)]).stdout.strip()
    if modules != MODULES:
        raise SystemExit(f"jdeps gives the modules {modules}, the package is built for {MODULES}: check the spike")
    components = jar_components(jar)

    stage = Path(tempfile.mkdtemp(prefix="vecdsl-toolchain-"))
    project = stage / "project"
    shutil.copytree(PROJECT, project, ignore=shutil.ignore_patterns("build", "dist", "*.egg-info", "__pycache__",
                                                                    "tools", "tests", "runtime", "lib", "legal"))
    package = project / "src" / "vecdsl_toolchain"
    image = package / "runtime"
    run([str(jlink), "--add-modules", MODULES, "--strip-debug", "--no-man-pages", "--no-header-files",
         "--compress=zip-6", "--generate-cds-archive", "--output", str(image)])
    # java.desktop brings the sound library, linked against ALSA's libasound, which no manylinux policy allows and a
    # slim container lacks; vecdsl-cli plays no sound (javax.sound is never loaded), so the image goes without it
    for name in NO_SOUND:
        (image / "lib" / name).unlink(missing_ok=True)
    (package / "lib").mkdir()
    shutil.copy2(jar, package / "lib" / "vecdsl-cli.jar")
    java = image / "bin" / ("java.exe" if os.name == "nt" else "java")
    run([str(java), "-Xshare:on", "-jar", str(package / "lib" / "vecdsl-cli.jar"), "version"])
    scratch = stage / "cds"
    scratch.mkdir()
    archive = scratch / "check.jsa"
    run([str(java), "-XX:+AutoCreateSharedArchive", f"-XX:SharedArchiveFile={archive}", "-jar",
         str(package / "lib" / "vecdsl-cli.jar"), "version"])
    run([str(java), "-Xshare:on", f"-XX:SharedArchiveFile={archive}", "-jar", str(package / "lib" / "vecdsl-cli.jar"),
         "version"])

    legal = package / "legal"
    legal.mkdir()
    shutil.copytree(image / "legal", legal / "runtime")
    with zipfile.ZipFile(jar) as archive_file:
        inside = set(archive_file.namelist())
        for name in JAR_NOTICES:
            if name in inside:
                target = legal / "vecdsl-cli" / name.replace("/", "_")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive_file.read(name))
    spdx, notices = expression(image, components)
    rows = "\n".join(f"| {name} | `{root}` | {lic} |" for root, (name, lic) in sorted(components.items()))
    (legal / "THIRD-PARTY.md").write_text(
        "# Third-party components of vecdsl-toolchain\n\n"
        f"License expression of the wheel: `{spdx}`\n\n"
        f"The Java runtime: an OpenJDK 21 jlink image ({OPENJDK}) of the modules {MODULES} and the "
        "modules they require; its notices are in `runtime/legal/` and `legal/runtime/`.\n\n"
        "## vecdsl-cli.jar\n\n| component | package | license |\n|---|---|---|\n" + rows + "\n\n"
        "The notices the jar carries are in `legal/vecdsl-cli/`.\n", encoding="utf-8", newline="\n")
    # copy the notices next to pyproject.toml so that license-files can name them (paths inside the project)
    shutil.copytree(legal, project / "legal")
    pyproject = project / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    text = text.replace('license = "Apache-2.0"', f'license = "{spdx}"')
    text = text.replace('license-files = ["LICENSE", "NOTICE"]', 'license-files = ["LICENSE", "NOTICE", "legal/**/*"]')
    text = text.replace('vecdsl_toolchain = ["py.typed"]',
                        'vecdsl_toolchain = ["py.typed", "runtime/**/*", "lib/*", "legal/**/*"]')
    pyproject.write_text(text, encoding="utf-8", newline="\n")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    run([sys.executable, "-m", "build", "--wheel", "--outdir", str(out), str(project),
         "-C--build-option=--plat-name", f"-C--build-option={plat}"])
    wheels = sorted(out.glob(f"vecdsl_toolchain-0.1.0-py3-none-{plat}.whl"))
    if not wheels:
        raise SystemExit(f"no wheel tagged py3-none-{plat} in {out}")
    with zipfile.ZipFile(wheels[-1]) as built:
        names = built.namelist()
        executable = "vecdsl_toolchain/runtime/bin/" + ("java.exe" if os.name == "nt" else "java")
        for needed in (executable, "vecdsl_toolchain/lib/vecdsl-cli.jar", "vecdsl_toolchain/legal/THIRD-PARTY.md"):
            if needed not in names:
                raise SystemExit(f"the wheel lacks {needed}")
        mode = (built.getinfo(executable).external_attr >> 16) & 0o777
        if os.name != "nt" and not mode & 0o100:
            raise SystemExit(f"{executable} is not executable in the wheel (mode {oct(mode)})")
    if args.keep:
        shutil.copytree(project, args.keep, dirs_exist_ok=True)
    shutil.rmtree(stage, ignore_errors=True)
    print(f"wheel: {wheels[-1]}")
    print(f"license: {spdx}")
    print(f"notices: {len(notices)} of the runtime image, components of the jar: {len(components)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
