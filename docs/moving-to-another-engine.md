# Moving to another engine

What changes when a program runs on another engine, shown on one real move: a small application on DuckDB goes to
Chroma. The outputs below are those of the commands above them.

| part | what you do |
|---|---|
| the driver | install the one of the new engine |
| the address | one string in `connect` |
| the program | nothing, when the check finds nothing. Otherwise the clauses it names, and some of these edits change what the program means |
| the records | copy them yourself. vecDSL has no command for it, but a short program does it (step 4) |
| the server | start it, secure it, size it. vecDSL does not do this |

## 1. The start

`bookshop.vecDSL` holds the collection, three records and one search. The search asks for the exact nearest books:

```
script bookshop
param q : vector

create collection books {
    primary id
    field id type int
    field title type varchar
    field price type float
    vector-field embedding type float_vector dim 3 metric cosine
} if-not-exists

seed: insert into books values [
    { id: 1, title: "Vector search in practice", price: 39.5, embedding: [0.9, 0.1, 0.0] },
    { id: 2, title: "Graph databases",           price: 28.0, embedding: [0.6, 0.7, 0.1] },
    { id: 3, title: "Search engines",            price: 95.0, embedding: [0.8, 0.2, 0.1] }
] wait

nearest: vector-search in books top 2 query vector $q using embedding exact
    output [title, price]
    where price lt 50
```

`search.py` takes the address, prints what the check found, and runs the search alone:

```python
import sys
from vecdsl import vdbc

with vdbc.connect(sys.argv[1]) as connection:
    statement = connection.prepare(open("bookshop.vecDSL", encoding="utf-8").read())
    for finding in statement.diagnostics():
        print(finding.code, finding.message)
    if "--seed" in sys.argv:
        statement.execute(0)
        statement.execute("seed")
    for hit in statement.execute("nearest", {"q": [1.0, 0.0, 0.0]}).rows():
        print(hit.key, hit.score, hit.fields)
```

```
$ python search.py vecdsl:duckdb:books.duckdb --seed
1 0.993884 {'title': 'Vector search in practice', 'price': 39.5}
2 0.646997 {'title': 'Graph databases', 'price': 28}
```

## 2. Ask before you move

The check needs neither the new driver nor a server. `check.py`:

```python
from vecdsl import vdbc

program = open("bookshop.vecDSL", encoding="utf-8").read()
for engine in ("chroma", "qdrant", "pgvector"):
    report = vdbc.prepare(program, engine).report()
    print(engine, "- runs" if report.runnable else "- does not run")
    for finding in report.diagnostics:
        print("   refused: ", finding.message)
    for statement in report.statements:
        for row in statement.concealed:
            print("   composed:", statement.label or statement.construct, "-", row.construct)
```

```
$ python check.py
chroma - does not run
   refused:  unsupported on chroma: Chroma searches its HNSW graph and has no exhaustive search option
   refused:  the 'exact' clause; Chroma searches its HNSW graph and has no exhaustive search option is not supported for target chroma
   composed: Method Create - Concept PayloadField
   composed: seed - Method Insert
   composed: seed - Insert.waitForPersistence
qdrant - runs
   composed: Method Create - Concept PayloadField
   composed: seed - Method Insert
pgvector - runs
   composed: seed - Insert.waitForPersistence
   composed: nearest - VectorSearch.exact
```

- **Refused**: the engine cannot do it, and the program does not run there until you change it. The same construct can
  appear twice, once from the coverage matrix and once from the generator.
- **Composed**: vecDSL reaches the effect with other calls than a direct one, for example pgvector searches exactly by
  switching the index off for the query. The result keeps its contract, but it can cost time or have a limit. The
  engine's page in the [Capability Matrix](https://evolvec.github.io/vecDSL/) says how it is done. The driver API calls
  these constructs `concealed`, and `connection.prepare(program, concealed=vdbc.ConcealedPolicy.DENY)` refuses them.

`vecdsl explain bookshop.vecDSL --target chroma` prints every construct with its status, calls and source on the command
line, and `vecdsl check --target chroma bookshop.vecDSL` only the findings.

If you skip this step, nothing is lost: `execute` makes the same check before the first statement and stops with the
same text.

## 3. Change the program

Chroma refuses `exact`, so there are three ways out: take another engine, do without the search, or drop the word:

```diff
-nearest: vector-search in books top 2 query vector $q using embedding exact
+nearest: vector-search in books top 2 query vector $q using embedding
```

This edit is small, but it changes the meaning. The program asked for the nearest books, and now it asks for books found
through an approximate index, which can miss one. Decide it, do not only make it pass. How often this happens: we
counted the edits for two applications and every ordered pair of the fourteen engines, 364 moves. In every move fewer
words changed in vecDSL than in Python code for the engines' own clients. In 198 of the 364 moves at least one edit
changed a guarantee or an operation of the application, as here. The count was made on a development version of 2.0 and
compares program texts; it does not measure working time.

## 4. Copy the records

Start the new engine and install its driver. For this example:

<!-- driver:begin -->
```bash
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[chroma]"
python -m venv chroma-server                       # a server in a folder of its own; or its Docker image
chroma-server/bin/pip install chromadb==1.5.9      # Windows: chroma-server/Scripts/pip and .../chroma
chroma-server/bin/chroma run --path chroma-data --port 8000
```
<!-- driver:end -->

`copy_books.py` reads the collection in pages, in the order of the key, with the vectors, and inserts each page:

```python
from vecdsl import vdbc

COLLECTION = """
create collection books {
    primary id
    field id type int
    field title type varchar
    field price type float
    vector-field embedding type float_vector dim 3 metric cosine
} if-not-exists
"""
READ = "script readBooks param last : int" + COLLECTION + """
page: scroll in books limit 1000 sort { sort-by id asc } with-vectors output * where id gt $last
"""
WRITE = "script writeBooks param rows : records" + COLLECTION + """
insert into books from-param $rows wait
total: count in books
"""

with (vdbc.connect("vecdsl:duckdb:books.duckdb") as source,
      vdbc.connect("vecdsl:chroma:http://localhost:8000") as target):
    read, write = source.prepare(READ), target.prepare(WRITE)
    last = 0
    while True:
        read.bind("last", last)
        page = list(read.execute()["page"].rows())
        if not page:
            break
        write.bind("rows", [{"id": hit.key, **hit.fields, **hit.vectors} for hit in page])
        print("copied", len(page), "records, the target holds", write.execute()["total"].value())
        last = page[-1].key
```

```
$ python copy_books.py
copied 3 records, the target holds 3
```

Before you use it on your data:

- The declaration of the collection must be the one of the program. Fields that it does not name are not read.
- It starts from the smallest key: for keys below 1 or for text keys choose another first value of `last`.
- `insert` fails when a key exists, so a second run after an interruption needs `upsert`, or an empty collection.
- Compare the counts, and a few records with their vectors. An engine can store a vector in another form, for example
  normalized or with 32 bits per number.
- Indexes are built again on the new engine, so the first searches after a large copy can be slow.

We ran it from DuckDB to Chroma with 2,500 records and compared every field and vector: all were equal. `prepare` accepts
the two programs on all fourteen engines. For large collections a loader is faster:

- the bulk import of vecDSL (`bulk-import`) or of the engine, from a file that you export;
- the tool of the target's vendor: the [Qdrant migration tool](https://qdrant.tech/documentation/migrate-to-qdrant/)
  copies into Qdrant, the [Vector Transport Service](https://zilliz.com/vector-transport-service) into Milvus;
- [vector-io](https://github.com/AI-Northstar-Tech/vector-io), which has a file format of its own and lists Pinecone,
  Qdrant, Milvus, LanceDB and Chroma among the engines it reads and writes. Its last package is of August 2024.

## 5. Run it on the new engine

```
$ python search.py vecdsl:chroma:http://localhost:8000
1 0.993884 {'title': 'Vector search in practice', 'price': 39.5}
2 0.646997 {'title': 'Graph databases', 'price': 28}
```

Nothing else changed: `search.py` is the same file, and the score has the same scale.

## 6. What the check cannot see

The check compares the program with what an engine offers. It does not see these points, so look at them yourself:

- **What each engine decides.** Default values, the order of equal scores, how text is split into words, the scale of
  keyword scores and more. [spec/TARGET-DEFINED.md](../spec/TARGET-DEFINED.md) lists every such point and how to write a
  program that does not depend on it.
- **Quality.** An approximate search returns other records with another index. Measure the recall with your vectors and
  set the index and search parameters again.
- **Limits of size and speed**, which belong to the server and its machine.
- **The [known issues](releases/v2.0.0.md#known-issues)** of the new engine.
