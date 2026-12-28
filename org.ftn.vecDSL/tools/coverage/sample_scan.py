#!/usr/bin/env python3
"""Keyword cross-check: which coverage constructs a sample program visibly exercises.

The check is lexical. For every grammar rule it records the keyword that introduces each feature (the quoted terminal
right before the assignment, or the terminal of a '?=' assignment), and the keyword that opens the rule. A sample
statement whose opening keyword belongs to a Method class is checked for the feature keywords of that class (fragments
included). A feature without its own keyword counts as present when its class is present. This is a necessary
condition, not a parse: it can confirm that a claimed sample row is plausible and flag the rows it cannot confirm.

Usage as a module: scan(grammar_path, sample_path) -> set of construct ids ("Method X", "Concept X", "X.feature", ...).
"""
import re
from pathlib import Path

TOKEN = re.compile(r"'(?:[^'\\]|\\.)*'|[A-Za-z_]\w*\s*(?:\+=|\?=|=)|[A-Za-z_]\w*|[()|?*+\[\]{}]|\S")


def rules(grammar_text):
    text = re.sub(r"//[^\n]*", "", grammar_text)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    result = {}
    for match in re.finditer(r"^(fragment\s+)?([A-Z]\w*)\s*\*?\s*(?:returns\s+[\w:]+\s*)?:(.*?)^\s*;", text, re.S | re.M):
        result[match.group(2)] = (bool(match.group(1)), match.group(3))
    return result


def analyse(body):
    tokens = TOKEN.findall(body)
    features = {}
    calls = []
    literals = [t for t in tokens if t.startswith("'")]
    for index, token in enumerate(tokens):
        assignment = re.fullmatch(r"([A-Za-z_]\w*)\s*(\+=|\?=|=)", token)
        if assignment:
            name, operator = assignment.groups()
            keyword = None
            if operator == "?=" and index + 1 < len(tokens) and tokens[index + 1].startswith("'"):
                keyword = tokens[index + 1][1:-1]
            else:
                back = index - 1
                while back >= 0 and tokens[back] in ("(", "["):
                    back -= 1
                if back >= 0 and tokens[back].startswith("'") and tokens[back] not in ("'{'", "'['", "'('", "','", "':'"):
                    keyword = tokens[back][1:-1]
                elif back >= 1 and tokens[back] in ("'{'", "'['", "'('") and tokens[back - 1].startswith("'"):
                    keyword = tokens[back - 1][1:-1]
            features.setdefault(name, keyword)
        elif re.fullmatch(r"[A-Z]\w*", token):
            calls.append(token)
    opening = next((t[1:-1] for t in literals), None)
    return features, calls, opening


class Grammar:
    def __init__(self, path):
        raw = rules(Path(path).read_text(encoding="utf-8"))
        self.fragments = {name for name, (fragment, _) in raw.items() if fragment}
        self.info = {name: analyse(body) for name, (_, body) in raw.items()}

    def features(self, name, seen=None):
        seen = seen or set()
        if name in seen or name not in self.info:
            return {}
        seen.add(name)
        own, calls, _ = self.info[name]
        result = dict(own)
        for call in calls:
            if call in self.fragments:
                for key, value in self.features(call, seen).items():
                    result.setdefault(key, value)
        return result

    def opening(self, name):
        return self.info.get(name, (None, None, None))[2]


def uncomment(line):
    """The line without a // comment; // inside a string literal (a URI) is kept."""
    quoted = False
    for index, char in enumerate(line):
        if char == '"' and (index == 0 or line[index - 1] != "\\"):
            quoted = not quoted
        elif not quoted and line.startswith("//", index):
            return line[:index]
    return line


def statements(sample_text):
    text = "\n".join(uncomment(line) for line in sample_text.splitlines())
    result = []
    current = None
    for line in text.splitlines():
        match = re.match(r"^([A-Za-z_]\w*)\s*:\s*(\S.*)$", line)
        if match and not line.startswith((" ", "\t")):
            current = [match.group(1), [match.group(2)]]
            result.append(current)
        elif current is not None:
            current[1].append(line)
    return [(label, " ".join(parts)) for label, parts in result]


def words(statement):
    return set(re.findall(r"[A-Za-z_][\w-]*", statement))


def scan(grammar, sample_path, methods, concepts, alters, extension_items=()):
    """Class names per kind in; construct id -> labels of the statements that visibly exercise it out."""
    present = {}
    labelled = statements(Path(sample_path).read_text(encoding="utf-8"))
    texts = [text for _, text in labelled]
    label_of = {text: label for label, text in labelled}
    by_class = {}
    for statement in texts:
        head = statement.split()[0] if statement.split() else ""
        for name in methods:
            opening = grammar.opening(name)
            if opening and opening == head:
                by_class.setdefault(name, []).append(statement)
    def add(construct, hits):
        present.setdefault(construct, [])
        present[construct] += [label_of[h] for h in hits if label_of[h] not in present[construct]]
    for name, found in by_class.items():
        add("Method " + name, found)
        for feature, keyword in grammar.features(name).items():
            hits = found if keyword is None else [s for s in found if keyword in words(s) or keyword in s.split()]
            if hits:
                add(f"{name}.{feature}", hits)
    for name in list(concepts) + list(alters):
        opening = grammar.opening(name)
        hits = [s for s in texts if opening and opening in words(s)]
        if hits:
            kind = "Concept " if name in concepts else "AlterOperation "
            add(kind + name, hits)
            for feature, keyword in grammar.features(name).items():
                feature_hits = hits if keyword is None else [s for s in hits if keyword in words(s)]
                if feature_hits:
                    add(f"{name}.{feature}", feature_hits)
    for name in extension_items:
        opening = grammar.opening(name)
        if opening == "=":
            hits = [s for s in texts if "extension" in words(s) and re.search(r"\bextension\s+\w+\s*\{[^}]*=", s)]
        else:
            hits = [s for s in texts if opening is not None and "extension" in words(s) and opening in words(s)]
        if hits:
            add("ExtensionItem " + name, hits)
            for feature, keyword in grammar.features(name).items():
                feature_hits = hits if keyword in (None, "=") else [s for s in hits if keyword in words(s)]
                if feature_hits:
                    add(f"{name}.{feature}", feature_hits)
    return present
