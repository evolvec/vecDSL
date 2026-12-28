// Fixture of EMBEDDING.md: every TypeScript form, escapes, and the cases that are not fragments.
import { connect, type Connection } from "@vecdsl/driver";

const pattern = /["`']\/{2}/g; const half = total / 2 / count;
// language=vecdsl
const catalog = `script catalog
targets [ duckdb ]
n: count in items
`;
const conn: Connection = await connect("vecdsl:duckdb::memory:");
const first = await conn.prepare("script esc\n\tn: count in caf\u00e9 \u{1F600} \x41 \q \
continued");
const holes = await conn.prepare(`script holes
n: count in ${coll} top ${ { k: 3 }.k } ${`nested ${deep}`}`);
const tagged = vecdsl`script tagged
n: count in items`;
const notTagged = sql.vecdsl`script member`;
const block = /* language=vecdsl */ 'script block😀';
/** language=vecdsl */
const doc = "script doc";
// language=vecdsl
let none; const later = "the marker stops at ;";
const plus = await conn.prepare("script plus " + suffix);
const sqlStatement = db.prepare("SELECT 1");
const other = conn.prepare(name, "script");
