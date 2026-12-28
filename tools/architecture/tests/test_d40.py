"""D40: the SPI gives a driver the kind of a BATCH plan's children, so the register of D38 permits no
import of the core's kind table any more. A driver that imports vecdsl._ir or @vecdsl/driver/internal again, whatever
its name, is a violation of ARCH-IMPORT that the repository's register does not allow; the SPI's own kind_of and kindOf
are no finding."""

from __future__ import annotations

import json
import re
import unittest

from helpers import CLEAN, REPO, findings, make_repo

from archcheck import rules

REGISTER = REPO / "tools/architecture/exceptions.json"
INTERNAL = ("import vecdsl._ir", "import @vecdsl/driver/internal")


def violations(host: str, source: str, vendor: str) -> set[tuple[str, str]]:
    found = findings(make_repo((host,), {host: source}, vendor=vendor))
    rules.apply_register(found, rules.load_register(REGISTER))
    return {(f.rule, f.symbol) for f in found if not f.allowed}


class RegisterPermitsNoInternalKind(unittest.TestCase):
    def test_no_register_entry_matches_an_import_of_the_kind_table(self):
        register = json.loads(REGISTER.read_text(encoding="utf-8"))["exceptions"]
        for entry in register:
            if entry["rule"] != "ARCH-IMPORT":
                continue
            for symbol in INTERNAL:
                self.assertIsNone(re.fullmatch(entry["symbol"], symbol), f"{entry['symbol']} permits {symbol}")

    def test_a_python_driver_importing_ir_again_is_a_violation(self):
        for vendor in ("duckdb", "acme"):
            src = CLEAN["python"].replace("from vecdsl import _driver, vdbc", "from vecdsl import _driver, _ir, vdbc")
            self.assertIn(("ARCH-IMPORT", "import vecdsl._ir"), violations("python", src, vendor))

    def test_a_typescript_driver_importing_the_internal_entry_again_is_a_violation(self):
        for vendor in ("duckdb", "acme"):
            src = CLEAN["typescript"].replace("\nexport const driver",
                                              '\nimport { ir } from "@vecdsl/driver/internal";\n\nexport const driver', 1)
            self.assertIn(("ARCH-IMPORT", "import @vecdsl/driver/internal"), violations("typescript", src, vendor))

    def test_the_spi_kind_of_is_no_finding(self):
        py = CLEAN["python"].replace("from vecdsl import _driver, vdbc", "from vecdsl import _driver, spi, vdbc")
        self.assertEqual(violations("python", py, "acme"), set())


if __name__ == "__main__":
    unittest.main()
