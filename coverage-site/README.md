# vecDSL Capability Matrix

The site <https://evolvec.github.io/vecDSL/>: what each of the 14 engines does with every construct of the language. It is
static and generated from the coverage matrices. The scripts need Python 3.10 or later and nothing else. Run them from the
repository root:

```
python3 -I coverage-site/tools/code_index.py -- java -jar vecdsl-cli/target/vecdsl-cli.jar   # the code examples, about 2 minutes
python3 -I coverage-site/tools/build_site.py                 # writes coverage-site/site/
python3 -I coverage-site/tools/build_site.py --check         # exit 1 when an input changed after the build
python3 -I coverage-site/tools/check_agreement.py -- java -jar vecdsl-cli/target/vecdsl-cli.jar
python3 -I coverage-site/tools/test_site.py                  # the tests of these scripts
python3 -m http.server -d coverage-site/site                 # then open http://localhost:8000
```

`code_index.py` is optional: without it the site says that it has no code examples. The site is not committed. CI builds and
checks it (job `site`), and the workflow `pages.yml` publishes it with each release, or when it is started by hand.

## Files

| here | what it is |
|---|---|
| `app/` | the application: `index.html` (a template), `site.css`, which every page uses, and `site.js` |
| `fonts/` | Inter and JetBrains Mono, Latin subset, with their licenses (SIL Open Font License 1.1) |
| `examples/` | short statements for clauses that the samples do not write, for the code examples |
| `releases/<tag>.json` | the matrix of each release, for the version switch and the list of changes |
| `tools/` | the scripts above |
| `code/`, `site/` | written by the scripts, not committed |

The fonts are part of the site so that it looks the same on every system and requests nothing from another host. There is no
framework and no build step for the script.

## What is in the site

| file | content |
|---|---|
| `index.html`, `site.js` | the application. The matrix is embedded in the page: one character per cell, the status (0 native, 1 concealed, 2 unsupported, 3 not applicable) plus 4 when a part of the construct is not generated yet, or plus 8 when the construct is not generated yet, as a hexadecimal digit |
| `data/<version>/<engine>.json` | the reason, notes, calls, reference and test of every cell, as HTML fragments; loaded when a panel opens |
| `data/<version>/<engine>.code.json` | the code examples; loaded with them |
| `data/<tag>/matrix.json` | the matrix of a release |
| `generated/` | the program generated for each sample, one page per host language |
| `vendors/`, `constructs/`, `samples/`, `about.html` | plain pages that work without JavaScript |
| `badges/` | one SVG per engine with its counts, and `ci.svg` with the CI run given by `--ci-run` |
| `manifest.json` | the date, the options and the SHA-256 of every input and output, which `--check` compares |

## Where the data comes from

| input | used for |
|---|---|
| `org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/index/<engine>.json` | every cell |
| `generator/VecDSLOutputConfigurationProvider.java` | the engines and their order |
| `model/generated/VecDSL.ecore`, `VecDSL.xtext` | the area of a construct: the numbered section of the grammar that defines its statement or root class |
| `generator/<engine>/COVERAGE.md` | the versions and definitions on the engine's page, and its tier; the build stops when the file is newer than its index |
| `org.ftn.vecDSL.tests/samples/<engine>_*.vecDSL` | the sample pages and the code examples |

A code example is the shortest statement of the engine's samples that uses the construct, with the Python, TypeScript and
Java method generated for it. Where the samples of the engine do not use it, the statement comes from `examples/`, then from
the sample of another engine, generated for this one; statements that the engine refuses are left out. To fill a gap, add a
statement to `examples/clauses.vecDSL`. `vecdsl serve` names the constructs of each statement.

## Links to a view

The hash of the address holds the view. Other tools can link to constructs, for example
`https://evolvec.github.io/vecDSL/#engines=chroma&constructs=VectorSearch.exact,HybridSearch.fusion`. The parameters are
described on the [About page](https://evolvec.github.io/vecDSL/about.html). Names that the site does not know are ignored and
counted in the toolbar.

## A new release

Before the tag, record its matrix and commit the file:

```
python3 -I coverage-site/tools/build_site.py --snapshot v2.1.0
```

The site then calls itself v2.1.0 and lists the changes since the release before. When a coverage index or a sample changes
after the newest release, the site calls itself `main` and lists the changes since that release.

## Agreement with the command line

`check_agreement.py` compares the embedded matrix, every row and count of the engine pages (`data-vendor`, `data-construct`,
`data-cell`, `data-status`) and every badge with what `vecdsl coverage` prints.
