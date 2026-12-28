#!/usr/bin/env python3
"""Tests of ci/lint_scripts.py: every rule fires on the real bug it was written for, and stays quiet on
the fixed form of the repository.

  python -m unittest ci/test_lint_scripts.py        (or: python ci/test_lint_scripts.py)
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lint_scripts as ls  # noqa: E402

LIB_SH = """\
set -euo pipefail
unset MSYS_NO_PATHCONV
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
WORK=${CI_WORK:-$ROOT/ci/.work}
native() {
	if command -v cygpath > /dev/null 2>&1; then cygpath -m "$1"; else printf '%s\\n' "$1"; fi
}
"""


def bash_rules(text: str, lib: bool = True) -> list[tuple[str, int]]:
    """Rules found in a script ci/x.sh next to a ci/lib.sh like the repository's."""
    with tempfile.TemporaryDirectory(prefix="lint scripts ") as tmp:
        ci = Path(tmp, "ci")
        ci.mkdir()
        if lib:
            ci.joinpath("lib.sh").write_text(LIB_SH, encoding="utf-8", newline="\n")
        script = ci / "x.sh"
        script.write_text(text, encoding="utf-8", newline="\n")
        found = ls.lint_text("ci/x.sh", text.encode("utf-8"), Path(tmp), {}, ["*.sh"], script)
        return [(f.rule, f.line) for f in found]


def py_rules(text: str, path: str = "vdbc-tck/tools/x.py") -> list[str]:
    return [f.rule for f in ls.lint_text(path, text.encode("utf-8"), Path("."), {}, ["*.sh"], None)]


class Pl1PathsToWindowsTools(unittest.TestCase):
    def test_an_venv_under_c_c_users(self) -> None:
        # the venv was made under
        # C:\\c\\Users\\... because "$venv" was a /c/... path handed to Windows Python under MSYS_NO_PATHCONV=1
        bug = 'source "$(dirname "$0")/lib.sh"\nexport MSYS_NO_PATHCONV=1\nvenv="$WORK/reset-venv"\n' \
              '"$PYTHON" -m venv "$venv"\n'
        self.assertIn(("PL1", 4), bash_rules(bug))
        fixed = bug.replace('-m venv "$venv"', '-m venv "$(native "$venv")"')
        self.assertEqual([r for r in bash_rules(fixed) if r[0] == "PL1"], [])

    def test_ai_ao_script_folder_from_dirname(self) -> None:
        # AI and AO tck_execute.sh: here="$(cd "$(dirname "$0")" && pwd)" made the comparison tools unreachable
        bug = 'export MSYS_NO_PATHCONV=1\nhere="$(cd "$(dirname "$0")" && pwd)"\npython "$here/compare_tck.py" a b\n'
        self.assertIn(("PL1", 3), bash_rules(bug, lib=False))
        fixed = 'export MSYS_NO_PATHCONV=1\nhere="$(cd "$(dirname "$0")" && { pwd -W 2> /dev/null || pwd; })"\n' \
                'python "$here/compare_tck.py" a b\n'
        self.assertEqual(bash_rules(fixed, lib=False), [])

    def test_inherited_variable_without_lib(self) -> None:
        # a script that does not unset MSYS_NO_PATHCONV may inherit 1 from its caller
        bug = 'out=$(mktemp -d)\nnode tools/x.mjs --out "$out"\n'
        self.assertIn(("PL1", 2), bash_rules(bug, lib=False))
        safe = 'unset MSYS_NO_PATHCONV\nout=$(mktemp -d)\nnode tools/x.mjs --out "$out"\n'
        self.assertEqual(bash_rules(safe, lib=False), [])

    def test_each_tool_and_source(self) -> None:
        for tool in ("python", "node", "java", "javac", "mvn", "npm", "$py", '"$PYTHON"', "docker"):
            for source in ('"$PWD/a"', '"$ROOT/a"', '"$(dirname "$0")/a"', '"$(mktemp -d)"', "/tmp/a", "/c/Users/a"):
                text = f'source "$(dirname "$0")/lib.sh"\nexport MSYS_NO_PATHCONV=1\n{tool} x {source}\n'
                with self.subTest(tool=tool, source=source):
                    self.assertIn(("PL1", 3), bash_rules(text))

    def test_lib_sh_scope_is_clean(self) -> None:
        text = 'source "$(dirname "$0")/lib.sh"\n"$PYTHON" -m venv "$WORK/v"\n'
        self.assertEqual(bash_rules(text), [])

    def test_prefix_assignment_and_export(self) -> None:
        text = 'source "$(dirname "$0")/lib.sh"\nMSYS_NO_PATHCONV=1 java -jar "$ROOT/x.jar"\n'
        self.assertIn(("PL1", 2), bash_rules(text))
        text = 'source "$(dirname "$0")/lib.sh"\nexport MSYS_NO_PATHCONV=1\nexport VECDSL_TCK_PYTHON="$WORK/v/bin/python"\n'
        self.assertIn("PL1", [r for r, _ in bash_rules(text)])

    def test_redirects_relative_paths_and_classpath(self) -> None:
        text = ('source "$(dirname "$0")/lib.sh"\nexport MSYS_NO_PATHCONV=1\n'
                '(cd "$ROOT" && node vdbc-typescript/tck/adapter.mjs > "$WORK/a.txt" 2>&1)\n'
                'tck=$(cd "$ROOT" && "$PYTHON" vdbc-tck/run_tck.py --out "$(native "$WORK/tck")" 2>&1)\n'
                'classpath=$(cd "$ROOT" && bash vdbc-java/tck/adapter.sh --classpath)\n'
                'java -cp "$classpath" X < /dev/null\n')
        self.assertEqual(bash_rules(text), [])

    def test_sanitised_by_cygpath_in_a_branch(self) -> None:
        # vdbc-java/tck/adapter.sh: root is made a C:/ path when cygpath exists
        text = ('set -u\nhere="$(cd "$(dirname "$0")" && pwd)"\nroot="$(cd "$here/../.." && pwd)"\n'
                'if command -v cygpath > /dev/null 2>&1; then here="$(cygpath -m "$here")"; root="$(cygpath -m "$root")"; fi\n'
                'export MSYS_NO_PATHCONV=1\ncore="$root/vdbc-java/core/target/x.jar"\njavac -cp "$core" -d "$here/out" a.java\n')
        self.assertEqual(bash_rules(text, lib=False), [])


class Pl2CurlDevNull(unittest.TestCase):
    def test_curl_output_dev_null(self) -> None:
        # curl.exe failed on -o /dev/null under pipefail (exit 23)
        for bug in ('curl -fsS -o /dev/null "$url"', 'curl -sSo /dev/null http://x', 'curl --output /dev/null x',
                    'curl -o/dev/null x', 'code=$(curl -s -w "%{http_code}" -o /dev/null "$u")'):
            with self.subTest(bug=bug):
                self.assertIn("PL2", [r for r, _ in bash_rules(bug + "\n", lib=False)])
        for fine in ('curl -fsS "$url" > /dev/null 2>&1', 'curl -fsSL -o "$WORK/g.jar" https://x'):
            with self.subTest(fine=fine):
                self.assertNotIn("PL2", [r for r, _ in bash_rules(fine + "\n")])

    def test_in_an_external_markdown_block(self) -> None:
        md = "Step 1\n\n```bash\ncurl -fsS -o /dev/null http://localhost:6333/readyz && echo up\n```\n"
        found = ls.lint_text("local outputs/ZZ/steps.md", md.encode(), Path("."), {}, ["*.sh"], None)
        self.assertEqual([(f.rule, f.line) for f in found], [("PL2", 4)])


class Pl3Pl4Rmtree(unittest.TestCase):
    def test_classes_jsa(self) -> None:
        # AM build_package.py: the previous stage held the JDK's read-only lib/server/classes.jsa
        self.assertEqual(py_rules("import shutil\nshutil.rmtree(stage)\n"), ["PL3"])
        self.assertEqual(py_rules("from shutil import rmtree\nrmtree(stage)\n"), ["PL3"])
        fixed = ("import shutil, sys\n_ONEXC = {'onexc': f} if sys.version_info >= (3, 12) else {'onerror': f}\n"
                 "shutil.rmtree(stage, **_ONEXC)\nshutil.rmtree(a, onerror=f)\n")
        self.assertEqual(py_rules(fixed), [])

    def test_ignore_errors_is_a_warning(self) -> None:
        self.assertEqual(py_rules("import shutil\nshutil.rmtree(tmp, ignore_errors=True)\n"), ["PL3w"])

    def test_onexc_needs_a_version_gate(self) -> None:
        self.assertEqual(py_rules("import shutil\nshutil.rmtree(stage, onexc=f)\n"), ["PL4"])


class Pl5TextWrites(unittest.TestCase):
    def test_gate3_runs_json(self) -> None:
        # vdbc-tck/tools/gate3_table.py --fill on Windows: gate3_runs.json was written with CRLF (173 of 173
        # lines); it is committed
        bug = 'DATA.write_text(json.dumps(data, indent=2) + "\\n", encoding="utf-8")\n'
        self.assertEqual(py_rules(bug), ["PL5"])
        self.assertEqual(py_rules(bug.replace('encoding="utf-8"', 'encoding="utf-8", newline="\\n"')), [])

    def test_open_modes(self) -> None:
        self.assertEqual(py_rules('with open(p, "w", encoding="utf-8") as f: pass\n'), ["PL5"])
        self.assertEqual(py_rules('with out.open("a", encoding="utf-8") as f: pass\n'), ["PL5"])
        self.assertEqual(py_rules('with open(p, "wb") as f: pass\nwith open(p) as f: pass\n'
                                  'with open(p, "w", newline="") as f: pass\nfd = os.open(p, os.O_RDONLY)\n'
                                  'tarfile.open(p, "w:gz")\n'), [])

    def test_only_tools_and_ci(self) -> None:
        bug = 'p.write_text("x", encoding="utf-8")\n'
        self.assertEqual(py_rules(bug, "vdbc-python/core/tests/test_x.py"), [])
        self.assertEqual(py_rules(bug, "ci/junit_counts.py"), ["PL5"])


class Pl6Apostrophes(unittest.TestCase):
    def test_av_password_message(self) -> None:
        # a "${CI_ELASTIC_PASSWORD:?export the server's password}" left Git Bash waiting for a quote
        bug = 'echo "${CI_ELASTIC_PASSWORD:?export the server\'s password}"\n'
        self.assertIn("PL6", [r for r, _ in bash_rules(bug, lib=False)])
        for fine in ('echo "${CI_ELASTIC_PASSWORD:?export the AV password}"\n', "echo \"${X:-'a b'}\"\n",
                     'echo "it\'s ${X:-fine}"\n'):
            with self.subTest(fine=fine):
                self.assertNotIn("PL6", [r for r, _ in bash_rules(fine, lib=False)])


class Pl7JvmFolder(unittest.TestCase):
    def test_lib_server_only(self) -> None:
        # vdbc-typescript/toolchain/test/toolchain.test.mjs before AW: the JVM folder was lib/server everywhere
        bug = 'const jvm = join(runtime, "lib/server");\n'
        self.assertEqual([f.rule for f in ls.lint_text("vdbc-typescript/toolchain/test/t.mjs", bug.encode(), Path("."),
                                                       {}, [], None)], ["PL7"])
        fixed = 'const jvm = join(runtime, process.platform === "win32" ? "bin/server" : "lib/server");\n'
        self.assertEqual(ls.lint_text("x/t.mjs", fixed.encode(), Path("."), {}, [], None), [])
        self.assertEqual(py_rules('p = runtime / "lib" / "server"\n'), ["PL7"])
        self.assertEqual(py_rules("x = 'tcklib/servers.py'\n"), [])


class Pl8LineEnds(unittest.TestCase):
    def test_crlf(self) -> None:
        data = b'{\r\n  "rows": []\r\n}\r\n'
        found = ls.lint_text("vdbc-tck/tools/gate3_runs.json", data, Path("."), {}, [], None)
        self.assertEqual([f.rule for f in found], ["PL8"])
        self.assertEqual(ls.lint_text("vecdsl-cli/bin/vecdsl.cmd", b"@echo off\r\n", Path("."), {}, [], None), [])
        self.assertEqual(ls.lint_text("org.ftn.vecDSL/.project", b"<a/>\r\n", Path("."), {}, [], None), [])

    def test_expected_env_crlf(self) -> None:
        # ci/expected.env had CRLF on 94 lines on the device, which bash rejects
        found = ls.lint_text("ci/expected.env", b"A=1\r\nB=2\r\n", Path("."), {}, [], None)
        self.assertEqual([f.rule for f in found], ["PL8"])


class Pl9Pl10Pl11Pl12(unittest.TestCase):
    def test_python3_and_bash_by_name(self) -> None:
        self.assertIn("PL9", [r for r, _ in bash_rules("python3 tools/x.py\n")])
        self.assertNotIn("PL9", [r for r, _ in bash_rules('for c in python3 python; do "$c" -V; done\n')])
        self.assertEqual(py_rules('subprocess.run(["python3", "x.py"])\n'), ["PL9"])
        self.assertEqual(py_rules('subprocess.run(["bash", "vdbc-java/tck/adapter.sh"])\n'), ["PL9"])
        self.assertEqual(py_rules('subprocess.run([sys.executable, "x.py"])\n'), [])

    def test_venv_bin_python(self) -> None:
        bug = 'source "$(dirname "$0")/lib.sh"\n"$PYTHON" -m venv "$WORK/v"\npy=$WORK/v/bin/python\n"$py" -V\n'
        self.assertIn("PL10", [r for r, _ in bash_rules(bug)])
        fixed = bug.replace("py=$WORK/v/bin/python",
                            'if [ -x "$WORK/v/Scripts/python.exe" ]; then py=$WORK/v/Scripts/python.exe; '
                            'else py=$WORK/v/bin/python; fi')
        self.assertNotIn("PL10", [r for r, _ in bash_rules(fixed)])

    def test_shebang_attribute(self) -> None:
        found = ls.lint_text("tools/run", b"#!/usr/bin/env bash\necho hi\n", Path("."), {}, ["*.sh"], None)
        self.assertEqual([f.rule for f in found], ["PL11"])

    def test_import_meta_pathname(self) -> None:
        bug = 'const here = new URL(".", import.meta.url).pathname;\n'
        self.assertEqual([f.rule for f in ls.lint_text("t/x.mjs", bug.encode(), Path("."), {}, [], None)], ["PL12"])


class Pl13PathLength(unittest.TestCase):
    def test_long_path(self) -> None:
        with tempfile.TemporaryDirectory(prefix="lint long ") as tmp:
            rel = "a/" + "b" * 150 + ".txt"
            Path(tmp, rel).parent.mkdir(parents=True)
            Path(tmp, rel).write_bytes(b"x\n")
            self.assertEqual([f.rule for f in ls.run(Path(tmp), [rel], [])], ["PL13"])
            self.assertEqual(ls.run(Path(tmp), [], []), [])


class Mechanics(unittest.TestCase):
    def test_marker_and_baseline(self) -> None:
        with tempfile.TemporaryDirectory(prefix="lint root ") as tmp:
            root = Path(tmp)
            (root / "ci").mkdir()
            (root / "tools").mkdir()
            (root / "tools" / "a.py").write_text('p.write_text("x")  # platform-ok: PL5 an ignored log\n'
                                                 'q.write_text("y")\n', encoding="utf-8", newline="\n")
            base = root / "ci" / "lint_scripts_baseline.jsonl"
            base.write_text(json.dumps({"rule": "PL5", "path": "tools/a.py", "line_text": 'q.write_text("y")',
                                        "reason": "test"}) + "\n", encoding="utf-8", newline="\n")
            found = ls.run(root, ["tools/a.py"], ls.load_baseline(base))
            self.assertEqual([f.accepted for f in found], ["marked", "baseline: test"])
            self.assertEqual(ls.main(["--root", str(root), "--quiet"]), 0)
            base.write_text("", encoding="utf-8", newline="\n")
            self.assertEqual(ls.main(["--root", str(root), "--quiet"]), 1)

    def test_heredoc_and_multiline_strings(self) -> None:
        text = ('export MSYS_NO_PATHCONV=1\ncat > x.py <<\'EOF\'\npython "$PWD/x"\nEOF\n'
                '"$PYTHON" -c "import sys\nprint(sys.argv)" ok\nnode "$PWD/y.mjs"\n')
        self.assertEqual(bash_rules(text, lib=False), [("PL1", 7)])

    def test_cli_from_a_path_with_a_space(self) -> None:
        with tempfile.TemporaryDirectory(prefix="path with space ") as tmp:
            root = Path(tmp)
            (root / "ci").mkdir()
            (root / "ci" / "ok.sh").write_text('source "$(dirname "$0")/lib.sh"\necho ok\n', encoding="utf-8",
                                                newline="\n")
            (root / "ci" / "lib.sh").write_text(LIB_SH, encoding="utf-8", newline="\n")
            done = subprocess.run([sys.executable, str(HERE / "lint_scripts.py"), "--root", str(root)],
                                  capture_output=True, text=True, cwd=tmp)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("0 error(s)", done.stdout)


if __name__ == "__main__":
    unittest.main()
