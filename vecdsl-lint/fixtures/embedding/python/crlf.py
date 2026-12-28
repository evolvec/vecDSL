import vecdsl

# language=vecdsl
P = """script crlf
create collection c { primary id field id type int }
  n: count in c
"""
q = vecdsl.vdbc.connect("x").prepare("script two\r\nn: count in c")
