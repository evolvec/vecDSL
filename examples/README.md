# Examples

vecDSL programs can be written in an editor or used from an application. There is an example for both:

- **In Eclipse or Visual Studio Code:** open [programs/bookshop.vecDSL](programs/bookshop.vecDSL). The editor checks it
  while you type, and generates a project for the engine you choose. [docs/editors.md](../docs/editors.md) has the steps.
- **In your application:** the Python, TypeScript and Java files below run programs through the driver interface VDBC.

## Examples for applications

Each file is a complete program that you can copy into your own project. They run on DuckDB, which works inside the
program, so you need no server and no account.

## Run one

Install the packages once, in the root of this repository:

```bash
python -m venv .venv
source .venv/bin/activate                 # Windows, Git Bash: source .venv/Scripts/activate
pip install --find-links https://evolvec.github.io/vecDSL/packages.html "vecdsl[duckdb,lancedb]" vecdsl-toolchain
python examples/python/01_first_search.py
```

It prints the two closest books with their scores (1 is the best score for cosine):

```
0.994  Vector search in practice
0.647  Graph databases
```

## What is here

| example | shows |
|---|---|
| [01_first_search.py](python/01_first_search.py) | create a collection, store records, search |
| [02_filters.py](python/02_filters.py) | conditions on price and category; the same search with other values |
| [03_hybrid_search.py](python/03_hybrid_search.py) | search by meaning and by words, merged into one ranking |
| [04_update_and_delete.py](python/04_update_and_delete.py) | update, upsert, delete, count |
| [05_switch_engine.py](python/05_switch_engine.py) | one program on DuckDB and LanceDB, and how to point it at a server |
| [06_check_before_running.py](python/06_check_before_running.py) | find out whether an engine can run a program before you install it |
| [07_ask_your_documents.py](python/07_ask_your_documents.py) | retrieval for a language model (RAG) |
| [first_search.mjs](typescript/first_search.mjs) | the first example in TypeScript or JavaScript |
| [FirstSearch.java](java/FirstSearch.java) | the first example in Java |

The output of each Python example is in [expected](expected). `python examples/run_all.py` runs them all and compares.

[docs/install.md](../docs/install.md) installs the packages for TypeScript and Java.

## Use your own engine

Install its driver, for example `vecdsl[qdrant]`, and change the address in the example:

```python
with vdbc.connect("vecdsl:qdrant:http://localhost:6333") as connection:
```

The names of all fourteen engines are in the [README](../README.md#engines).
