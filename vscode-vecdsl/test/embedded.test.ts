import * as assert from 'node:assert/strict';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import { extract, guard, isMarker, isSuppression, type Host } from '../src/embedded/detect';
import { decodePiece, scanPiece } from '../src/embedded/python';
import { FragmentBuilder } from '../src/embedded/fragment';
import { tokenize } from '../src/embedded/clike';

const ROOT = path.join(__dirname, '..', '..');
const FIXTURES = path.join(ROOT, '..', 'vecdsl-lint', 'fixtures', 'embedding');
const HOSTS: Record<string, Host> = {
  '.py': 'python', '.ts': 'typescript', '.tsx': 'typescript', '.js': 'javascript', '.mjs': 'javascript',
  '.cjs': 'javascript', '.java': 'java',
};

function fixtureFiles(): string[] {
  const files: string[] = [];
  for (const folder of readdirSync(FIXTURES).sort()) {
    const dir = path.join(FIXTURES, folder);
    if (!statSync(dir).isDirectory()) {
      continue;
    }
    for (const name of readdirSync(dir).sort()) {
      if (!name.endsWith('.expected.json')) {
        files.push(path.join(dir, name));
      }
    }
  }
  return files;
}

/** The JSON of vecdsl-lint/tests/tools/fixture_json.py, computed by the extension's implementation. */
function computed(file: string): unknown {
  const host = HOSTS[path.extname(file)];
  assert.ok(host, file);
  const text = readFileSync(file, 'utf8').replace(/^\ufeff/, '');
  const result = extract(text, host);
  const at = (offset: number): number[] => {
    const position = result.hostText.position(offset);
    return [position.line + 1, position.character + 1];
  };
  return {
    host,
    fragments: result.fragments.map((fragment) => ({
      form: fragment.form,
      start: at(fragment.literalStart),
      end: at(fragment.literalEnd - 1),
      text: fragment.text,
      checked: fragment.checked,
      interpolations: fragment.interpolations.map(at),
      runs: fragment.runs(),
      ...(fragment.suppressed ? { suppressed: true } : {}),
    })),
    findings: result.findings.filter((f) => f.code === 'VL000' || f.code === 'VL002').map((f) => {
      const [line, column] = at(f.start);
      return { code: f.code, line, column };
    }),
  };
}

for (const file of fixtureFiles()) {
  void test(`embedded fixture ${path.relative(FIXTURES, file)}`, () => {
    const expected = JSON.parse(readFileSync(`${file}.expected.json`, 'utf8')) as unknown;
    assert.deepEqual(computed(file), expected);
  });
}

void test('vecdsl-lint: ignore comments', () => {
  for (const comment of ['# vecdsl-lint: ignore', '// vecdsl-lint:ignore (a negative test)', '/* VECDSL-LINT: IGNORE */',
    '# noqa: E501  # vecdsl-lint: ignore']) {
    assert.ok(isSuppression(comment), comment);
  }
  for (const comment of ['# vecdsl-lint: ignored', '// vecdsl-lint ignore', '# language=vecdsl', '# my-vecdsl-lint:ignore']) {
    assert.ok(!isSuppression(comment), comment);
  }
});

void test('markers and the content guard', () => {
  for (const comment of ['# language=vecdsl', '// language=vecDSL', '/* language=vecdsl */', '/** language=vecdsl */',
    '// language=vecdsl prefix=a']) {
    assert.ok(isMarker(comment), comment);
  }
  for (const comment of ['# language=sql', '# language = vecdsl', '// see language=vecdsl']) {
    assert.ok(!isMarker(comment), comment);
  }
  assert.ok(guard('  // c\n/* d */script a'));
  assert.ok(!guard('scripts a'));
  assert.ok(!guard('SELECT script'));
  assert.ok(!guard('$_interp1 script'));
});

void test('Python literal values', () => {
  const cases: [string, string][] = [
    ['"a\\nb"', 'a\nb'], ["'\\x41\\101\\u00e9\\U0001F600\\N{BULLET}'", 'AAé😀•'], ['r"\\n"', '\\n'],
    ['"\\q"', '\\q'], ['"""a\r\nb"""', 'a\nb'], ['"line\\\ncontinued"', 'linecontinued'],
  ];
  for (const [source, value] of cases) {
    const builder = new FragmentBuilder();
    decodePiece(source, scanPiece(source, 0), builder);
    assert.equal(builder.text, value, source);
  }
});

void test('tokenizer: regular expressions, division and nested templates', () => {
  const tokens = tokenize('a = b / c / d; r = /"`/g; s = `x${ {k: `y${z}`}.k }w`', 'ts');
  assert.deepEqual(tokens.filter((t) => t.kind === 'regex').map((t) => t.text), ['/"`/g']);
  const template = tokens.find((t) => t.kind === 'template' && !t.nested);
  assert.equal(template?.exprs.length, 1);
  assert.ok(tokens.some((t) => t.kind === 'template' && t.nested));
});

void test('a file that cannot be tokenized is VL000 and has no fragments', () => {
  for (const [text, host] of [['/* never closed', 'typescript'], ['x = """never closed', 'python']] as const) {
    const result = extract(text, host);
    assert.deepEqual(result.findings.map((f) => f.code), ['VL000']);
    assert.equal(result.fragments.length, 0);
  }
});
