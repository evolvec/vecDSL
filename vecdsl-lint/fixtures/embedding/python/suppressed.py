"""Fixture of EMBEDDING.md 6.1: `vecdsl-lint: ignore` on the literal's first line, and comments that do not suppress."""
from vecdsl import vdbc

conn = vdbc.connect("vecdsl:duckdb::memory:")
conn.prepare("script broken\nx: drop\n")  # vecdsl-lint: ignore (a negative test of VP000)
# vecdsl-lint: ignore -- on the line before: does not apply
conn.prepare("script lineBefore\n")
conn.prepare("script notIgnored\n")  # vecdsl-lint: ignored is another word
program = (  # language=vecdsl
    "script marked $_x\n"  # VECDSL-LINT: IGNORE
)
interpolated = conn.prepare(f"script interpolated {program}\n")  # noqa: E501  # vecdsl-lint: ignore
