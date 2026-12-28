// Fixture of EMBEDDING.md 6.1: `vecdsl-lint: ignore` on the literal's first line, and comments that do not suppress.
import { connect } from "@vecdsl/driver";

const conn = await connect("vecdsl:duckdb::memory:");
conn.prepare("script broken\nx: drop\n"); // vecdsl-lint: ignore (a negative test of VP000)
// vecdsl-lint: ignore -- on the line before: does not apply
conn.prepare("script lineBefore\n");
conn.prepare("script notIgnored\n"); // vecdsl-lint: ignored is another word
/* vecdsl-lint: ignore */ const tagged = vecdsl`script tagged ${conn}
`;
