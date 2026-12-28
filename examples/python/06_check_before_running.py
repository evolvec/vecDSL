"""Ask whether an engine can run a program, without a server and without its driver."""

from vecdsl import vdbc

PROGRAM = """
script exactSearch
param q : vector

create collection books {
    primary id
    field id type int
    field title type varchar
    vector-field embedding type float_vector dim 3 metric cosine
}

// "exact" compares every record instead of using the index.
nearest: vector-search in books top 2 query vector $q using embedding exact output [title]
"""

for engine in ("duckdb", "pgvector", "chroma"):
    report = vdbc.prepare(PROGRAM, engine).report()   # checks only: nothing is sent to an engine
    print(f"{engine}: {'can run it' if report.runnable else 'cannot run it'}")
    for problem in report.diagnostics:
        if problem.code == "VC001":                   # the engine does not have this feature
            print(f"  {problem.message}")
