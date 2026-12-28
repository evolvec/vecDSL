#!/usr/bin/env python3
"""Tests of ci/release_files.py: the names and the order of the files, the links of the package pages, the page for pip."""
from __future__ import annotations

import contextlib
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_files as rf  # noqa: E402


def quiet(function, *arguments) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        status = function(*arguments)
    return status, out.getvalue()


class ReleaseFilesTest(unittest.TestCase):
    def test_every_project_is_in_the_order_once_and_after_what_it_needs(self):
        names = [re.sub(r"-\d.*", "", name) for name in rf.pypi_order()]
        projects = {rf.project(folder)[0].replace("-", "_") for folder in rf.python_projects()}
        self.assertEqual(set(names), projects)
        self.assertEqual(names[0], "vecdsl")
        self.assertEqual(list(dict.fromkeys(names))[:3], ["vecdsl", "vecdsl_toolchain", "vecdsl_driver_duckdb"])
        self.assertEqual(len(rf.pypi_order()), len(set(rf.pypi_order())))
        npm = rf.npm_order()
        self.assertLess(npm.index(rf.npm_platform_files()[0]), npm.index(rf.tarball(rf.ROOT / "vdbc-typescript/toolchain/package")))
        core = npm.index(rf.tarball(rf.ROOT / "vdbc-typescript/core"))
        self.assertTrue(all(core < i for i, name in enumerate(npm) if name.startswith("vecdsl-driver-") and i != core))

    def test_a_missing_platform_is_a_warning_and_another_missing_file_an_error(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            for file, platform in rf.expected().items():
                if not platform:
                    (folder / file).write_bytes(b"x")
            status, text = quiet(rf.check, folder)
            self.assertEqual((status, "FAIL" in text, "WARN" in text), (0, False, True))
            self.assertNotIn("SHA256SUMS", (folder / "SHA256SUMS").read_text(encoding="utf-8"))
            self.assertEqual(quiet(rf.check, folder)[0], 0)  # a second run reads its own SHA256SUMS as such
            (folder / "vecdsl-cli.jar").unlink()
            self.assertEqual(quiet(rf.check, folder)[0], 1)
            (folder / "vecdsl-cli.jar").write_bytes(b"x")
            (folder / "notes.txt").write_bytes(b"x")
            self.assertIn("not a file of the release: notes.txt", quiet(rf.check, folder)[1])

    def test_links_of_a_readme_become_absolute(self):
        text = "[a](../../vdbc/SPEC.md#x) [b](#here) [c](https://x.y/z) [d](EMBEDDING.md)\n```\n[e](../f.md)\n```\n"
        blob = f"{rf.REPOSITORY}/blob/v9"
        self.assertEqual(rf.absolute_links(text, "vdbc-python/core", "v9"),
                         f"[a]({blob}/vdbc/SPEC.md#x) [b](#here) [c](https://x.y/z) [d]({blob}/vdbc-python/core/EMBEDDING.md)\n"
                         "```\n[e](../f.md)\n```\n")

    def test_the_page_links_python_files_with_their_digests(self):
        with tempfile.TemporaryDirectory() as name:
            sums = Path(name) / "sums/v9.0.0"
            sums.mkdir(parents=True)
            text = ("aa  vecdsl-0.2.0-py3-none-any.whl\nbb  vecdsl-driver-0.1.0.tgz\ncc  vecdsl-0.2.0.tar.gz\n"
                    "dd  vecdsl-cli.jar\n")
            (sums / "SHA256SUMS").write_text(text, encoding="utf-8", newline="\n")
            status, _ = quiet(rf.page, Path(name) / "sums", Path(name) / "packages.html")
            links = re.findall(r'href="([^"]+)">vecdsl', (Path(name) / "packages.html").read_text(encoding="utf-8"))
            base = f"{rf.REPOSITORY}/releases/download/v9.0.0"
            self.assertEqual((status, links), (0, [f"{base}/vecdsl-0.2.0-py3-none-any.whl#sha256=aa", f"{base}/vecdsl-0.2.0.tar.gz#sha256=cc"]))


if __name__ == "__main__":
    unittest.main()
