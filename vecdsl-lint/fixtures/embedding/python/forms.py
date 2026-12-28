"""Fixture of EMBEDDING.md: every Python form, escapes, and the cases that are not fragments."""
from vecdsl import vdbc  # the import that enables the prepare( form

# language=vecdsl
CATALOG = """script catalog
targets [ duckdb ]
items: create collection items { primary id field id type int } if-not-exists
"""

conn = vdbc.connect("vecdsl:duckdb::memory:")
first = conn.prepare(  # the call form, a single-quoted literal with escapes
    "script esc\n\tn: count in caf\u00e9 // \N{BULLET} \U0001F600 \x41 \101 \q")
second = conn.prepare("""script crlfless
    n: count in items""", options=None)
# language=VECDSL prefix=x
joined = ("script joined\n"  # a comment between the pieces
          'n: count ' r"in \items")
holes = conn.prepare(f"script holes\nn: count in {coll!r} top {k:{width}} {{literal braces}}")
raw = conn.prepare(r"""script raw
n: count in \n""")
emoji = "😀"; inline = conn.prepare("script e 😀 n: count in x")  # a non-BMP character before the literal
# language=vecdsl
data = b"script bytes"
x = 1  # language=vecdsl
y = "not a fragment: the marker ends with its statement"
# language=vecdsl
# language=vecdsl
z = "script twice"
plus = conn.prepare("script plus " + suffix)
percent = conn.prepare("script pct %s" % name)
fmt = conn.prepare("script fmt {}".format(name))
sql = cursor.prepare("SELECT * FROM t WHERE id = ?")
paren = conn.prepare(("script parenthesized"))
other = conn.prepare("not a program", "script")
