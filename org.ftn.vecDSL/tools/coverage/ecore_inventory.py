"""Construct inventory of vecDSL from model/generated/VecDSL.ecore: concrete Method, Concept, AlterOperation and
ExtensionItem classes, and every structural feature of each Method class (inherited features included)."""
import sys, json
import xml.etree.ElementTree as ET

XSI = '{http://www.w3.org/2001/XMLSchema-instance}type'
ROOTS = ['Method', 'Concept', 'AlterOperation', 'ExtensionItem']

def load(path):
    tree = ET.parse(path)
    classes = {}
    for c in tree.getroot().iter('eClassifiers'):
        if c.get(XSI) != 'ecore:EClass':
            continue
        supers = [s.split('//')[-1] for s in (c.get('eSuperTypes') or '').split()]
        feats = [(f.get('name'), f.tag == 'eStructuralFeatures' and f.get(XSI).split(':')[-1], f.get('eType', '').split('//')[-1],
                  f.get('upperBound') == '-1') for f in c.findall('eStructuralFeatures')]
        classes[c.get('name')] = {'supers': supers, 'abstract': c.get('abstract') == 'true',
                                  'interface': c.get('interface') == 'true', 'features': feats}
    return classes

def ancestors(classes, name):
    seen, todo = [], [name]
    while todo:
        n = todo.pop(0)
        for s in classes[n]['supers']:
            if s not in seen:
                seen.append(s); todo.append(s)
    return seen

def all_features(classes, name):
    order = list(reversed(ancestors(classes, name))) + [name]
    result = []
    for n in order:
        for f in classes[n]['features']:
            if f[0] not in [r[0] for r in result]:
                result.append(f)
    return result

def inventory(path):
    classes = load(path)
    rows = {r: [] for r in ROOTS}
    for name, c in classes.items():
        if c['abstract'] or c['interface'] or name in ROOTS:
            continue
        anc = ancestors(classes, name)
        for r in ROOTS:
            if r in anc:
                rows[r].append(name)
    for r in ROOTS:
        rows[r].sort()
    features = {m: all_features(classes, m) for m in rows['Method']}
    return classes, rows, features

if __name__ == '__main__':
    classes, rows, features = inventory(sys.argv[1])
    for r in ROOTS:
        print(r, len(rows[r]), rows[r])
    print('method features', sum(len(v) for v in features.values()))
    if len(sys.argv) > 2:
        json.dump({'rows': rows, 'features': {k: [f[0] for f in v] for k, v in features.items()}}, open(sys.argv[2], 'w', newline='\n'), indent=1)
