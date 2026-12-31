#!/usr/bin/env python3
"""Builds the vecDSL Capability Matrix, a static site, from the coverage indexes.

Reads org.ftn.vecDSL/src/org/ftn/vecDSL/coverage/index/<vendor>.json (written by coverage_index.py from each
vendor's COVERAGE.md), the vendor order of VecDSLOutputConfigurationProvider.java, model/generated/VecDSL.ecore and
VecDSL.xtext (the area of each construct), each COVERAGE.md (its header paragraphs, checked against the SHA-256 the
index records, and a tier when the header names one), the samples, the code examples of code_index.py when they were
built, the descriptions of the constructs (coverage-site/descriptions.json), the notes on a first run
(coverage-site/start.json), and the matrices of the releases (coverage-site/releases/). Writes coverage-site/site/: the application
(index.html, site.css, site.js, fonts/, data/), the plain pages (about.html, vendors/, constructs/, samples/, generated/), badges/
and manifest.json. README.md describes the site.

Usage: build_site.py [--workspace DIR] [--out DIR] [--date YYYY-MM-DD] [--ci-run TEXT] [--check]
       build_site.py [--workspace DIR] [--date YYYY-MM-DD] --snapshot TAG
  --workspace DIR  the repository root (default: two levels above this file's folder)
  --out DIR        the site folder (default: coverage-site/site of the repository)
  --date DATE      the generation date shown on every page (default: today, UTC)
  --ci-run TEXT    the CI run shown on the badges, for example "passing, run 12"
  --check          write nothing; exit 1 when an input changed after the site was built or a page was edited
  --snapshot TAG   write only coverage-site/releases/<TAG>.json, the matrix of a release, before the release is tagged
"""

import argparse
import datetime
import hashlib
import html
import json
import re
import shutil
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path

BUNDLE = Path("org.ftn.vecDSL")
REPOSITORY = "https://github.com/EvolVEC/vecDSL"
INDEX = BUNDLE / "src/org/ftn/vecDSL/coverage/index"
GENERATOR = BUNDLE / "src/org/ftn/vecDSL/generator"
VENDOR_LIST = GENERATOR / "VecDSLOutputConfigurationProvider.java"
ECORE = BUNDLE / "model/generated/VecDSL.ecore"
GRAMMAR = BUNDLE / "src/org/ftn/vecDSL/VecDSL.xtext"
SAMPLES = Path("org.ftn.vecDSL.tests/samples")
SITE_SOURCES = Path("coverage-site")
APP = SITE_SOURCES / "app"
FONTS = SITE_SOURCES / "fonts"
CODE = SITE_SOURCES / "code"
EXAMPLES = SITE_SOURCES / "examples"
DESCRIPTIONS = SITE_SOURCES / "descriptions.json"
START = SITE_SOURCES / "start.json"
RELEASES = SITE_SOURCES / "releases"
XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
STATEMENT_ROOT = "Method"
UNRELEASED = "main"

STATUSES = ("native", "concealed", "unsupported", "not-applicable")
COLUMNS = STATUSES + ("pending",)
PENDING = ("none", "part", "construct")
LANGUAGES = (("python", "Python"), ("typescript", "TypeScript"), ("java", "Java"))
LANG_OPTION = {"python": "py", "typescript": "ts", "java": "java"}  # of vecdsl gen --lang
UNASSIGNED = "to be assigned"

# The marks of the matrix, shared by every page: the shape carries the status, colour never does alone.
GLYPHS = """<svg width="0" height="0" style="position:absolute" aria-hidden="true">
<symbol id="g-native" viewBox="0 0 16 16"><circle cx="8" cy="8" r="5.5" fill="currentColor"/></symbol>
<symbol id="g-concealed" viewBox="0 0 16 16"><circle cx="8" cy="8" r="5.5" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M8 2.5a5.5 5.5 0 0 1 0 11z" fill="currentColor"/></symbol>
<symbol id="g-unsupported" viewBox="0 0 16 16"><circle cx="8" cy="8" r="5.5" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M4.5 11.5l7-7" stroke="currentColor" stroke-width="1.5"/></symbol>
<symbol id="g-na" viewBox="0 0 16 16"><path d="M4.5 8h7" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" opacity="0.55"/></symbol>
<symbol id="g-pending" viewBox="0 0 16 16"><circle cx="8" cy="8" r="5.5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-dasharray="2.2 2"/></symbol>
</svg>"""
GLYPH = {"native": "g-native", "concealed": "g-concealed", "unsupported": "g-unsupported", "not-applicable": "g-na"}


class SiteError(Exception):
    pass


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def esc(text):
    return html.escape(text, quote=True)


def cell(entry):
    """The cell vecdsl coverage counts a row under: pending when the generator does not emit the construct yet."""
    return "pending" if entry["pending"] == "construct" else entry["status"]


def slug(construct):
    return re.sub(r"[^A-Za-z0-9.]+", "-", construct)


def short(url):
    """Link text of a URL: the host and the last path segment."""
    host, _, path = url.split("://", 1)[1].partition("/")
    segments = [segment for segment in re.split(r"[/#]", path) if segment]
    return host if not segments else f"{host}/{segments[0]}" if len(segments) == 1 else f"{host}/.../{segments[-1]}"


# The matrices name two decisions about the language by their number. The pages say what they mean instead.
WORDING = (
    (r" \(D\d+(?:, D\d+)*\)|, D\d+(?=\))", ""),
    (r"\b(?:the canonical )?similarity of D3\b", "canonical similarity"),
    (r"\bD3's similarity\b", "the canonical similarity"),
    (r"\bD3 (similarity|scores?)\b", r"canonical \1"),
    (r"\bD3 conversion\b", "similarity conversion"),
    (r"\bD3 fusion\b", "vecDSL's fusion"),
    (r"\bD3\b", "vecDSL"),
    (r"\bwith D8 combine\b", "with vecDSL's combine"),
    (r"\bD8\b", "vecDSL's boost rules"),
)


def reworded(text):
    for pattern, replacement in WORDING:
        text = re.sub(pattern, replacement, text)
    return text.replace("the canonical similarity from _score", "the canonical similarity, from _score")


def inline(text, vendor=None, ref=UNRELEASED):
    """Text with `code` spans, URLs and, for a vendor, the names of repository files as markup."""
    out = []
    for index, part in enumerate(re.split(r"`([^`]*)`", reworded(text))):
        if index % 2:
            out.append(f"<code>{esc(part)}</code>")
            continue
        position = 0
        for match in re.finditer(r"https?://[^\s;,)]+|\borg\.ftn\.vecDSL[\w.]*/[\w./-]+\w|\bMAPPING\.md\b", part):
            target = match.group(0).rstrip(".")
            if target.startswith("http"):
                label = short(target)
            elif vendor is None:
                continue
            else:
                label = target.split("/")[-1]
                path = target if "/" in target else (GENERATOR / vendor / target).as_posix()
                target = f"{REPOSITORY}/blob/{ref}/{path}"
            out.append(esc(part[position:match.start()]))
            out.append(f'<a href="{esc(target)}">{esc(label)}</a>')
            position = match.start() + len(match.group(0).rstrip("."))
        out.append(esc(part[position:]))
    return "".join(out)


def explanation(entry):
    """The reason and the notes of a row without repetition: the index cuts a long note to make the reason."""
    reason, notes = entry["reason"], entry["notes"]
    if reason.endswith(" ...") or notes == reason:
        return notes, ""
    return reason, notes


def host_call(calls, host):
    """The call of one host language, written out: the tables shorten a call that is like the Python one with "same"."""
    python, text = calls["python"], calls[host]
    if host == "python" or not re.search(r"\bsame\b", text):
        return text
    if text[:6] in ("same; ", "same, "):  # only the last part differs
        separator = text[4:6]
        return python.rpartition(separator)[0] + text[4:]
    if text.startswith(python):  # the Python call, then one or two remarks; the last one is of this language
        remark = re.findall(r" \(same((?:[^()]|\([^()]*\))*)\)", text[len(python):])[-1]
        call = python.replace("`rt.", "`") if host == "java" else python
        if remark.startswith(" in camelCase"):
            call = re.sub(r"`[^`]*`", lambda code: re.sub(r"(?<=[a-z0-9])_([a-z])", lambda m: m.group(1).upper(), code.group(0)), call)
        remark = re.sub(r"^ (?:YQL|filter|in camelCase)(?:[,;] )?", "", remark).strip()
        return f"{call} ({remark})" if remark else call
    comment = re.search(r"\((?:[^()]|\([^()]*\))*\)$", python)  # the names of this language, the remark of Python
    return re.sub(r"\(same[^()]*\)$", lambda _: comment.group(0), text) if comment else text


def first_sentence(text):
    """The text up to the first full stop outside parentheses and code."""
    depth, code = 0, False
    for position, character in enumerate(text):
        if character == "`":
            code = not code
        elif not code:
            depth += {"(": 1, ")": -1}.get(character, 0)
            if character == "." and depth == 0 and text[position + 1:position + 2] in ("", " "):
                return text[:position + 1]
    return text


def versions(text):
    """The versions of the first sentence of a COVERAGE.md header, without its remarks: what is in parentheses (ports,
    images, when the versions were checked) and how an embedded engine works."""
    kept, depth = "", 0
    for character in first_sentence(text):
        depth += character == "("
        kept += character if depth == 0 else ""
        depth -= character == ")"
    return re.sub(r", embedded: .*", ", embedded.", re.sub(r" +(?=[,.; ]|$)", "", kept))


class Inputs:
    """Everything the site is built from, each file read once and hashed for the manifest."""

    def __init__(self, workspace):
        self.workspace = workspace
        self.digests = {}

    def read_bytes(self, relative):
        path = self.workspace / relative
        if not path.is_file():
            raise SiteError(f"missing input {relative.as_posix()}")
        data = path.read_bytes()
        self.digests[relative.as_posix()] = sha256(data)
        return data

    def read(self, relative):
        return self.read_bytes(relative).decode("utf-8")


def vendor_order(inputs):
    source = inputs.read(VENDOR_LIST)
    match = re.search(r"VENDORS\s*=\s*List\.of\(([^)]*)\)", source)
    if not match:
        raise SiteError(f"{VENDOR_LIST.as_posix()}: no VENDORS list")
    return re.findall(r'"([^"]+)"', match.group(1))


def supertypes(inputs):
    root = ElementTree.fromstring(inputs.read(ECORE))
    result = {}
    for classifier in root.findall("eClassifiers"):
        if classifier.get(XSI_TYPE) == "ecore:EClass":
            result[classifier.get("name")] = [ref.split("//")[-1] for ref in classifier.get("eSuperTypes", "").split()]
    return result


def sections(inputs):
    """Rule name -> (section number, section title) from the numbered section comments of the grammar."""
    result = {}
    current = None
    for line in inputs.read(GRAMMAR).splitlines():
        heading = re.fullmatch(r"// (\d+)\. (.+)", line.strip())
        if heading:
            current = (int(heading.group(1)), heading.group(2).strip())
            continue
        rule = re.match(r"([A-Z][A-Za-z0-9]*)\s*(?:returns\s+\S+\s*)?:", line)
        if rule and current:
            result.setdefault(rule.group(1), current)
    return result


def area_class(name, parents):
    """The class that decides a construct's area: the alternative of Method it descends from, else its root class."""
    chain = [name]
    while parents.get(chain[-1]):
        if STATEMENT_ROOT in parents[chain[-1]]:
            return chain[-1]
        chain.append(parents[chain[-1]][0])
    return chain[-1]


def title(heading):
    words, _, rest = re.sub(r" \(D\d+(?:, D\d+)*\)", "", heading).partition("(")
    return words.strip().capitalize() + (f" ({rest}" if rest else "")


def header_paragraphs(text):
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("| construct |"))
    body = "\n".join(line for line in lines[1:start] if not line.startswith("#")).strip()
    return [paragraph.replace("\n", " ") for paragraph in re.split(r"\n\s*\n", body) if paragraph.strip()]


def tier(inputs, vendor):
    """The "Tier: <n>" line of the header of the vendor's COVERAGE.md (above the table), with its line number."""
    relative = GENERATOR / vendor / "COVERAGE.md"
    for number, line in enumerate(inputs.read(relative).splitlines(), 1):
        if line.startswith("| construct |"):
            break
        match = re.match(r"Tier: ([123])\b", line)
        if match:
            return match.group(1), f"{relative.as_posix()}, line {number}"
    return UNASSIGNED, None


def load(workspace):
    inputs = Inputs(workspace)
    vendors = vendor_order(inputs)
    parents = supertypes(inputs)
    rules = sections(inputs)
    data = {}
    for vendor in vendors:
        relative = INDEX / f"{vendor}.json"
        if not (workspace / relative).is_file():
            data[vendor] = None
            continue
        index = json.loads(inputs.read(relative))
        matrix = Path(index["source"])
        text = inputs.read(matrix)
        if sha256(text.encode("utf-8")) != index["sourceSha256"]:
            raise SiteError(f"{relative.as_posix()} is stale: {matrix.as_posix()} changed after coverage_index.py ran")
        if len(index["constructs"]) != index["rows"]:
            raise SiteError(f"{relative.as_posix()}: rows {index['rows']}, entries {len(index['constructs'])}")
        level, source = tier(inputs, vendor)
        data[vendor] = {
            "index": index,
            "entries": {entry["construct"]: entry for entry in index["constructs"]},
            "header": header_paragraphs(text),
            "tier": level,
            "tierSource": source,
            "counts": {column: sum(1 for entry in index["constructs"] if cell(entry) == column) for column in COLUMNS},
        }
    if not any(data.values()):
        raise SiteError("no coverage index found")
    constructs = {}
    for vendor in vendors:
        for entry in data[vendor]["index"]["constructs"] if data[vendor] else []:
            constructs.setdefault(entry["construct"], entry)
    areas = {}
    for construct, entry in constructs.items():
        owner = area_class(entry["eClass"], parents)
        if owner not in rules:
            raise SiteError(f"construct '{construct}': no grammar section for rule {owner}")
        areas.setdefault(rules[owner], []).append(construct)
    ordered = []
    for (number, heading), names in sorted(areas.items()):
        names.sort(key=lambda name: (constructs[name]["eClass"], constructs[name]["feature"] is not None, name))
        ordered.append((number, title(heading), names))
    slugs = {}
    for construct in constructs:
        key = slug(construct).lower()
        if key in slugs:
            raise SiteError(f"constructs '{construct}' and '{slugs[key]}' share a file name")
        slugs[key] = construct
    samples = {}
    for vendor in vendors:
        names = sorted(path.name for path in (workspace / SAMPLES).glob(f"{vendor}_*.vecDSL"))
        samples[vendor] = [(Path(name).stem, inputs.read(SAMPLES / name)) for name in names]
    inputs.read(SITE_SOURCES / "tools/build_site.py")
    return inputs, vendors, data, constructs, ordered, samples


def code_of(entry):
    """One cell of a matrix document: the status plus four times the pending state, as a hexadecimal digit."""
    return "-" if entry is None else f"{STATUSES.index(entry['status']) + 4 * PENDING.index(entry['pending']):x}"


def described(constructs, document):
    """Construct -> its description, and construct -> the everyday words that find it. A construct has a description of its
    own or that of its clause; a word names constructs, or with "*." a clause of every statement."""
    own, clauses = document["constructs"], document["features"]
    clause = {construct: construct.partition(".")[2] for construct in constructs}
    texts = {construct: own.get(construct) or clauses.get(clause[construct]) for construct in constructs}
    missing = [construct for construct, text in texts.items() if not text]
    used = {clause[construct] for construct in constructs if construct not in own}
    unknown = [name for name in own if name not in clause] + [name for name in clauses if name not in used]
    words = {}
    for group, targets in document["words"].items():
        for target in targets:
            found = [construct for construct in constructs if construct == target or f"*.{clause[construct]}" == target]
            if not found:
                unknown.append(target)
            for construct in found:
                words.setdefault(construct, []).extend(group.split())
    if missing or unknown:
        raise SiteError(f"{DESCRIPTIONS.as_posix()}: no description of {missing}, unknown or unused {unknown}")
    return texts, {construct: " ".join(dict.fromkeys(found)) for construct, found in words.items()}


def matrix_document(data, areas):
    """The areas with their constructs, and per vendor one character per construct in that order."""
    order = [construct for _, _, names in areas for construct in names]
    return {"areas": [{"id": heading.split()[0].lower(), "name": heading, "constructs": names} for _, heading, names in areas],
            "cells": {vendor: "".join(code_of(info["entries"].get(construct)) for construct in order)
                      for vendor, info in data.items() if info}}


def content_digest(inputs):
    """What a release is recognized by: the coverage indexes and the samples."""
    lines = [f"{path} {digest}" for path, digest in sorted(inputs.digests.items())
             if path.startswith((INDEX.as_posix(), SAMPLES.as_posix()))]
    return sha256("\n".join(lines).encode("utf-8"))


def releases(inputs):
    """The matrices of the releases, the newest first."""
    names = [path.name for path in (inputs.workspace / RELEASES).glob("v*.json")]
    documents = [json.loads(inputs.read(RELEASES / name)) for name in names]
    return sorted(documents, key=lambda document: [int(part) for part in re.findall(r"\d+", document["version"])],
                  reverse=True)


def snapshot(workspace, tag, date):
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise SiteError(f"--snapshot {tag}: expected v<major>.<minor>.<patch>")
    inputs, _, data, _, areas, _ = load(workspace)
    document = {"version": tag, "date": date, "content": content_digest(inputs), **matrix_document(data, areas)}
    path = workspace / RELEASES / f"{tag}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{path}: {len(data)} engines")
    return 0


def top_bar(root):
    """The bar of the plain pages; the application has its own in app/index.html."""
    return (f'<header class="top"><a class="brand" href="{root}index.html">vecDSL<span>Capability Matrix</span></a>'
            f'<nav><a href="{root}index.html">Matrix</a><a href="{root}about.html">About</a>'
            f'<a href="{REPOSITORY}#readme">Documentation</a><a href="{REPOSITORY}">GitHub</a></nav></header>')


class Writer:
    def __init__(self, out, date):
        self.out = out
        self.date = date
        self.ref = UNRELEASED  # of the links to files of the repository
        self.files = {}

    def add(self, relative, content):
        self.files[relative] = content if isinstance(content, bytes) else content.encode("utf-8")

    def json(self, relative, document):
        self.add(relative, json.dumps(document, ensure_ascii=False, separators=(",", ":")) + "\n")

    def page(self, relative, heading, body, kicker="", mono=False):
        root = "../" * relative.count("/")
        self.add(relative, f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(heading)} - vecDSL Capability Matrix</title>
<link rel="stylesheet" href="{root}site.css">
</head>
<body>
{GLYPHS}
{top_bar(root)}
<main class="page">
{f'<p class="kicker">{esc(kicker)}</p>' if kicker else ''}
<h1{' class="mono"' if mono else ''}>{esc(heading)}</h1>
{body}
<footer>vecDSL Capability Matrix, {self.date}</footer>
</main>
</body>
</html>
""")

    def write(self, inputs, options):
        if self.out.exists():
            shutil.rmtree(self.out)
        for relative, data in self.files.items():
            target = self.out / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        manifest = {
            "generator": "coverage-site/tools/build_site.py",
            "date": self.date,
            "options": options,
            "inputs": dict(sorted(inputs.digests.items())),
            "outputs": {relative: sha256(data) for relative, data in sorted(self.files.items())},
        }
        (self.out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n")


def bar(counts, rows):
    """A thin bar with the share of each status."""
    parts = "".join(f'<i class="n{index}" style="width:{100 * counts[status] / rows:.2f}%"></i>'
                    for index, status in enumerate(STATUSES))
    return f'<div class="bar-share" aria-hidden="true">{parts}</div>'


def counts_table(vendors, data, prefix):
    """The counts of the engines, one row each; check_agreement.py reads them by their attributes."""
    head = "".join(f'<th scope="col">{column.replace("-", " ")}</th>' for column in COLUMNS)
    rows = "".join(
        f'<tr><th scope="row"><a class="mono" href="{prefix}{vendor}.html">{vendor}</a></th>'
        + "".join(f'<td data-vendor="{vendor}" data-status="{column}">{data[vendor]["counts"][column]}</td>'
                  for column in COLUMNS) + "</tr>" for vendor in vendors)
    return f'<table class="list counts"><thead><tr><th scope="col">engine</th>{head}</tr></thead><tbody>{rows}</tbody></table>'


def status_cell(entry, vendor):
    """A status with its mark, for the tables of the plain pages."""
    icon = "g-pending" if entry["pending"] == "construct" else GLYPH[entry["status"]]
    return f'<svg aria-hidden="true"><use href="#{icon}"/></svg><span>{esc(status_text(entry, vendor))}</span>'


def status_definitions(vendor, paragraphs):
    """The four definitions of a COVERAGE.md header: 'Status: native (...), concealed (...), ...'."""
    pattern = r"Status: native \((.*?)\), concealed \((.*?)\), unsupported \((.*?)\), not-applicable \((.*?)\)\."
    for paragraph in paragraphs:
        match = re.search(pattern, paragraph)
        if match:
            return dict(zip(STATUSES, match.groups()))
    raise SiteError(f"{vendor}: COVERAGE.md has no 'Status: native (...), concealed (...), ...' sentence")


def status_text(entry, vendor):
    if entry["pending"] == "construct":
        return f"{entry['status']}, supported by {vendor}, not generated yet"
    if entry["pending"] == "part":
        return f"{entry['status']}, a part not generated yet"
    return entry["status"]


def badge(vendor, level, counts, ci_run):
    label = vendor if level == UNASSIGNED else f"{vendor} (tier {level})"
    value = " | ".join(f"{column if column != 'not-applicable' else 'n/a'} {counts[column]}" for column in COLUMNS)
    return svg([(label, "#555"), (value, "#2b5b84")] + ([(f"CI {ci_run}", "#2e7d32")] if ci_run else []))


def ci_badge(ci_run, date):
    return svg([("vecDSL CI", "#555"), (ci_run, "#2e7d32") if ci_run else (f"not run in CI; site built {date}", "#777")])


def svg(segments):
    """A flat badge: one rectangle per (text, color) segment, monospace text so that widths need no font metrics."""
    widths = [len(text) * 7 + 12 for text, _ in segments]
    total = sum(widths)
    parts = []
    x = 0
    for (text, color), width in zip(segments, widths):
        parts.append(f'<rect x="{x}" width="{width}" height="20" fill="{color}"/>'
                     f'<text x="{x + width // 2}" y="14">{esc(text)}</text>')
        x += width
    summary = ": ".join(text for text, _ in segments[:2]) + "".join(f"; {text}" for text, _ in segments[2:])
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{total}" height="20" role="img" '
            f'aria-label="{esc(summary)}"><title>{esc(summary)}</title>'
            f'<g font-family="DejaVu Sans Mono,Consolas,monospace" font-size="11.5" fill="#fff" '
            f'text-anchor="middle">{"".join(parts)}</g></svg>\n')


def listing(text):
    """A file with line numbers; every line can be linked to as #L<number>."""
    lines = "\n".join(f'<span id="L{number}"><span class="ln">{number:4d}</span>{esc(line)}</span>'
                      for number, line in enumerate(text.splitlines(), 1))
    return f'<pre class="source">{lines}</pre>'


def runtime_files(workspace, vendor):
    """Host language -> the source of the runtime module in the repository."""
    patterns = {"python": "*_runtime.py", "typescript": "*Runtime.ts", "java": "*Runtime.java.template"}
    found = {}
    for host, pattern in patterns.items():
        files = sorted((workspace / GENERATOR / vendor / host).glob(pattern))
        if len(files) != 1:
            raise SiteError(f"{vendor}: {len(files)} files {host}/{pattern}, expected one runtime module")
        found[host] = files[0].relative_to(workspace).as_posix()
    return found


def generated_pages(writer, vendor, name, source, program, runtimes):
    """The program that the generator writes for a program of the folder source, one page per host language. An example
    program is generated for every engine, so its pages have the engine in their names."""
    page = name if source == SAMPLES else f"{name}.{vendor}"
    for host, label in LANGUAGES:
        body = listing(program[host]) if program else "<p>This copy of the site was built without the generated code.</p>"
        writer.page(f"generated/{page}.{host}.html", f"{name}, {label}", f"""
<p class="sub">Generated for <a href="../vendors/{vendor}.html">{vendor}</a> from
<a href="../samples/{name}.html">{name}.vecDSL</a> by</p>
<pre class="source">{esc(f"vecdsl gen {source.as_posix()}/{name}.vecDSL --target {vendor} --lang {LANG_OPTION[host]} -o out")}</pre>
<p class="sub">It also writes the runtime module that this program imports, from
<a href="{REPOSITORY}/blob/{writer.ref}/{runtimes[host]}">{esc(runtimes[host].split("/")[-1])}</a>.</p>
{body}
""", kicker="Generated program", mono=True)


def application(inputs, writer, vendors, data, areas, samples, descriptions, words):
    """index.html with the matrix, the style, the script and the fonts, and what the panels load. Returns the version
    of the site (the newest release when nothing changed since, else main) and the git ref its links use."""
    history = releases(inputs)
    released = bool(history) and history[0]["content"] == content_digest(inputs)
    version = history[0]["version"] if released else UNRELEASED
    date = history[0]["date"] if released else writer.date
    writer.ref = version
    examples = [path.stem for path in sorted((inputs.workspace / EXAMPLES).glob("*.vecDSL"))]
    document = {
        "version": version, "ref": version, "date": date,
        "releases": [{"tag": release["version"], "date": release["date"]} for release in history],
        "repository": REPOSITORY, "samples": SAMPLES.as_posix(), "examples": EXAMPLES.as_posix(),
        "matrices": (GENERATOR / "*/COVERAGE.md").as_posix(),
        "engines": {vendor: {"tier": data[vendor]["tier"] if data[vendor]["tierSource"] else None,
                             "versions": inline(versions(data[vendor]["header"][0]), vendor, version),
                             "samples": [name for name, _ in samples[vendor]]} for vendor in vendors},
        "descriptions": descriptions, "words": words,
        **matrix_document(data, areas)}
    page = inputs.read(APP / "index.html")
    values = {"glyphs": GLYPHS, "version": version, "repository": REPOSITORY,
              "engines": counts_table(vendors, data, "vendors/"),
              "matrix": json.dumps(document, separators=(",", ":")).replace("<", "\\u003c")}
    writer.add("index.html", re.sub(r"\{\{(\w+)\}\}", lambda match: values[match.group(1)], page))
    for name in ("site.css", "site.js"):
        writer.add(name, inputs.read_bytes(APP / name))
    for path in sorted((inputs.workspace / FONTS).iterdir()):
        writer.add(f"fonts/{path.name}", inputs.read_bytes(FONTS / path.name))
    for release in history:
        writer.json(f"data/{release['version']}/matrix.json", release)
    first_run = json.loads(inputs.read(START))
    if set(first_run) - set(vendors):
        raise SiteError(f"{START.as_posix()}: unknown engines {sorted(set(first_run) - set(vendors))}")
    for vendor in vendors:
        details = {}
        for construct, entry in data[vendor]["entries"].items():
            reason, notes = explanation(entry)
            details[construct] = {
                "reason": inline(reason, vendor, version), "notes": inline(notes, vendor, version),
                "calls": {key: inline(host_call(entry["calls"], key), vendor, version) for key, _ in LANGUAGES},
                "reference": "<br>".join(inline(part, vendor, version) for part in re.split(r";\s+", entry["reference"])),
                "test": entry["test"]}
        writer.json(f"data/{version}/{vendor}.json", details)
        code = CODE / f"{vendor}.json"
        index = json.loads(inputs.read(code)) if (inputs.workspace / code).is_file() else {}
        programs = index.pop("programs", {})
        runtimes = runtime_files(inputs.workspace, vendor)
        if index:
            notes = dict(first_run.get(vendor, {}))
            if "variables" in notes:
                notes["variables"] = dict.fromkeys(notes["variables"], "")
            index = {**index, "runtimes": runtimes, "start": {**index["start"], **notes}}
        writer.json(f"data/{version}/{vendor}.code.json", index)
        for name, source in [(name, SAMPLES) for name, _ in samples[vendor]] + [(name, EXAMPLES) for name in examples]:
            generated_pages(writer, vendor, name, source, programs.get(f"{name}.vecDSL"), runtimes)
    return version


def build(workspace, out, date, ci_run):
    inputs, vendors, data, constructs, areas, samples = load(workspace)
    writer = Writer(out, date)
    present = [vendor for vendor in vendors if data[vendor]]
    descriptions, words = described(constructs, json.loads(inputs.read(DESCRIPTIONS)))
    ref = application(inputs, writer, present, data, areas, samples, descriptions, words)

    for vendor in present:
        info = data[vendor]
        index = info["index"]
        counts = info["counts"]
        rows = []
        for _, heading, names in areas:
            rows.append(f'<tr class="area"><th scope="rowgroup" colspan="8">{esc(heading)}</th></tr>')
            for construct in names:
                entry = info["entries"].get(construct)
                if entry is None:
                    continue
                reason, notes = explanation(entry)
                rows.append(
                    f'<tr id="{slug(construct)}" data-construct="{esc(construct)}"><th scope="row">'
                    f'<a href="../constructs/{slug(construct)}.html">{esc(construct)}</a></th>'
                    f'<td class="status" data-vendor="{vendor}" data-cell="{cell(entry)}">{status_cell(entry, vendor)}</td>'
                    f'<td>{inline(reason, vendor, ref)}</td>'
                    + "".join(f'<td>{inline(host_call(entry["calls"], key), vendor, ref)}</td>' for key, _ in LANGUAGES)
                    + f'<td>{inline(entry["reference"], vendor, ref)}</td>'
                    f'<td>{inline(notes, vendor, ref)}<div class="test">{esc(entry["test"])}</div></td></tr>')
        sample_links = "<br>".join(f'<a class="mono" href="../samples/{name}.html">{name}</a>' for name, _ in samples[vendor])
        tier_line = f"<dt>Tier</dt><dd>{info['tier']}</dd>" if info["tierSource"] else ""
        header = "\n".join(f"<p>{inline(paragraph, vendor, ref)}</p>" for paragraph in info["header"])
        writer.page(f"vendors/{vendor}.html", vendor, f"""
<p class="sub">{counts['native'] + counts['concealed']} of <span data-vendor="{vendor}" data-status="rows">{index['rows']}</span>
constructs run. <a href="../index.html#engines={vendor}&amp;cell={vendor}">Open {vendor} in the matrix</a></p>
{bar(counts, index['rows'])}
<dl>
{"".join(f'<dt>{column.replace("-", " ")}</dt><dd data-vendor="{vendor}" data-status="{column}">{counts[column]}</dd>' for column in COLUMNS)}
{tier_line}
<dt>Sample programs</dt><dd>{sample_links or "none"}</dd>
<dt>Badge</dt><dd><img src="../badges/{vendor}.svg" alt="coverage badge of {vendor}"></dd>
</dl>
<h2>Versions and definitions</h2>
{header}
<p class="note">Source: <a href="{REPOSITORY}/blob/{ref}/{esc(index['source'])}">{esc(index['source'])}</a>,
SHA-256 <span class="hash">{index['sourceSha256']}</span></p>
<h2 id="constructs">Constructs</h2>
<table class="list wide">
<colgroup><col style="width:13%"><col style="width:9%"><col style="width:16%"><col style="width:12%"><col style="width:12%"><col style="width:11%"><col style="width:13%"><col style="width:14%"></colgroup>
<thead><tr><th scope="col">construct</th><th scope="col">status</th><th scope="col">reason</th>
{''.join(f'<th scope="col">{label} call</th>' for _, label in LANGUAGES)}<th scope="col">reference</th>
<th scope="col">notes and test</th></tr></thead>
<tbody>
{chr(10).join(rows)}
</tbody>
</table>
""", kicker="Engine", mono=True)
        for name, text in samples[vendor]:
            programs = ", ".join(f'<a href="../generated/{name}.{host}.html">{label}</a>' for host, label in LANGUAGES)
            writer.page(f"samples/{name}.html", f"{name}.vecDSL", f"""
<p class="sub">Sample program of <a href="../vendors/{vendor}.html">{vendor}</a>,
<a href="{REPOSITORY}/blob/{ref}/{SAMPLES.as_posix()}/{name}.vecDSL">on GitHub</a>. Generated program: {programs}</p>
{listing(text)}
""", kicker="Sample program", mono=True)
        writer.add(f"badges/{vendor}.svg", badge(vendor, info["tier"], counts, ci_run))

    for path in sorted((workspace / EXAMPLES).glob("*.vecDSL")):
        writer.page(f"samples/{path.stem}.html", path.name, f"""
<p class="sub">Short statements for clauses that the sample programs of the engines do not write</p>
{listing(inputs.read(EXAMPLES / path.name))}
""", kicker="Examples", mono=True)

    writer.add("badges/ci.svg", ci_badge(ci_run, date))

    area_of = {construct: heading for _, heading, names in areas for construct in names}
    for construct, first in constructs.items():
        rows = []
        for vendor in present:
            entry = data[vendor]["entries"].get(construct)
            if entry is None:
                rows.append(f'<tr><th scope="row" class="mono">{vendor}</th><td colspan="2">not in the matrix</td></tr>')
                continue
            rows.append(f'<tr><th scope="row"><a class="mono" href="../vendors/{vendor}.html#{slug(construct)}">{vendor}</a></th>'
                        f'<td class="status">{status_cell(entry, vendor)}</td>'
                        f'<td>{inline(explanation(entry)[0], vendor, ref)}</td></tr>')
        entries = [data[vendor]["entries"][construct] for vendor in present if construct in data[vendor]["entries"]]
        running = sum(cell(entry) in ("native", "concealed") for entry in entries)
        writer.page(f"constructs/{slug(construct)}.html", construct, f"""
<p class="about">{esc(descriptions[construct])}</p>
<p class="sub">{running} of {len(present)} engines run it. <a href="../index.html#constructs={esc(construct.replace(' ', '+'))}">Open it in the matrix</a></p>
<dl><dt>Grammar rule</dt><dd><code>{esc(first['rule'])}</code></dd></dl>
<table class="list">
<colgroup><col style="width:150px"><col style="width:230px"><col></colgroup>
<thead><tr><th scope="col">engine</th><th scope="col">status</th><th scope="col">reason</th></tr></thead>
<tbody>
{chr(10).join(rows)}
</tbody>
</table>
<p class="note">The name of an engine leads to its calls, references and tests.</p>
""", kicker=area_of[construct])

    definitions = status_definitions(present[0], data[present[0]]["header"])
    writer.page("about.html", "About the matrix", f"""
<p>vecDSL is a domain-specific language for vector databases: one program runs on {len(present)} engines. The matrix says,
for each of the {len(constructs)} constructs of the language, what each engine does with it.</p>
<h2>Statuses</h2>
<p>Each engine's page quotes its own definitions. These are the ones of {present[0]}:</p>
<dl>
{"".join(f"<dt>{status.replace('-', ' ')}</dt><dd>{inline(definitions[status])}</dd>" for status in STATUSES)}
</dl>
<p>Native and concealed constructs run. A program that uses an unsupported construct is refused with the reason, before
anything is sent to the engine.</p>
<p>A construct that the engine supports and the generator does not emit yet has a dotted circle and is counted as pending,
not under its status. A small plus says that only a part of the construct is not generated yet.</p>
<p>A status describes the generated code and the documented interface of the engine, at the versions its page names. What
was observed on a running server is in the MAPPING.md of each generator.</p>
<h2>Links to a view</h2>
<p>The address of the matrix holds the whole view, so every view is a link.</p>
<dl>
<dt><code>engines=qdrant,milvus</code></dt><dd>only these engines</dd>
<dt><code>constructs=VectorSearch.exact,Method+Clone</code></dt><dd>these constructs are ticked, and the engines are sorted by how many of them they run</dd>
<dt><code>only=1</code></dt><dd>only the ticked constructs</dd>
<dt><code>q=</code>, <code>area=</code>, <code>status=</code>, <code>diff=1</code>, <code>colour=1</code></dt><dd>the search, the area, the status filter, "Differences only" and "Colour"</dd>
<dt><code>cell=qdrant|VectorSearch.exact</code></dt><dd>the open panel</dd>
</dl>
<h2>Keyboard</h2>
<p>The arrow keys move over the matrix, Enter opens a cell, Space ticks a construct, "/" goes to the search and Escape
closes the panel.</p>
<h2>How it is produced</h2>
<p>The generator of each engine has a <a href="{REPOSITORY}/blob/main/docs/development.md#coverage-matrices">coverage
matrix</a> with the status, the calls, a reference and a test for every construct. The editors, the language server and the
command line read the same data; <code>vecdsl coverage</code> prints it. Continuous integration builds this site and compares
every count and every cell with that command. The code examples are generated when the site is built,
from the sample programs of the engine or, where these do not use a construct, from another program.</p>
<h2 id="tiers">Tiers</h2>
<p>Tier 1: the generated code is checked in continuous integration against a local instance of the engine. Tier 2: it is
verified against the engine at release time. Tier 3: the engine is specified, with a coverage matrix and validation only. An
engine without a tier shows none.</p>
<h2>Badges</h2>
<p>Every engine has a badge with its counts for README files, <code>badges/&lt;engine&gt;.svg</code>. <code>badges/ci.svg</code>
names the CI run that built this site.</p>
""")
    return inputs, writer


def check(out, workspace):
    manifest_path = out / "manifest.json"
    if not manifest_path.is_file():
        print(f"build_site: {out} has no manifest.json; run build_site.py", file=sys.stderr)
        return 1
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    inputs, _ = build(workspace, out, manifest["date"], manifest["options"].get("ciRun"))
    problems = []
    for relative in sorted(set(manifest["inputs"]) | set(inputs.digests)):
        if manifest["inputs"].get(relative) != inputs.digests.get(relative):
            problems.append(f"input changed since the site was built: {relative}")
    for relative, digest in manifest["outputs"].items():
        page = out / relative
        if not page.is_file() or sha256(page.read_bytes()) != digest:
            problems.append(f"page missing or edited: {relative}")
    for problem in problems:
        print(problem)
    print(f"{out}: {'stale' if problems else 'up to date'} ({len(manifest['inputs'])} inputs, "
          f"{len(manifest['outputs'])} files, built {manifest['date']})")
    return 1 if problems else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workspace", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--out", type=Path)
    parser.add_argument("--date", default=datetime.datetime.now(datetime.timezone.utc).date().isoformat())
    parser.add_argument("--ci-run")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--snapshot", metavar="TAG")
    arguments = parser.parse_args()
    workspace = arguments.workspace.resolve()
    out = (arguments.out or workspace / SITE_SOURCES / "site").resolve()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", arguments.date):
        raise SiteError(f"--date {arguments.date}: expected YYYY-MM-DD")
    if arguments.snapshot:
        return snapshot(workspace, arguments.snapshot, arguments.date)
    if arguments.check:
        return check(out, workspace)
    inputs, writer = build(workspace, out, arguments.date, arguments.ci_run)
    writer.write(inputs, {"ciRun": arguments.ci_run} if arguments.ci_run else {})
    print(f"{out}: {len(writer.files)} files from {len(inputs.digests)} inputs, {arguments.date}")
    if not (workspace / CODE).is_dir():
        print("without code examples; coverage-site/tools/code_index.py writes them")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SiteError as error:
        print(f"build_site: {error}", file=sys.stderr)
        sys.exit(2)
