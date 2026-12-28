import * as assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as path from 'node:path';
import { before, test } from 'node:test';
import * as oniguruma from 'vscode-oniguruma';
import * as textmate from 'vscode-textmate';

const ROOT = path.join(__dirname, '..', '..');
const EXAMPLES = path.join(ROOT, '..', 'vecdsl-lint', 'examples');
const EMBEDDED = 'meta.embedded.block.vecdsl';
/** VS Code's grammars of the hosts (tm-grammars, the copies Shiki takes from microsoft/vscode). */
const HOSTS: Record<string, string> = {
  'source.python': 'python.json', 'source.ts': 'typescript.json', 'source.tsx': 'tsx.json',
  'source.js': 'javascript.json', 'source.js.jsx': 'jsx.json', 'source.java': 'java.json',
};
/** The grammar contributions of package.json, as VS Code reads them. */
const CONTRIBUTIONS = (JSON.parse(readFileSync(path.join(ROOT, 'package.json'), 'utf8')) as {
  contributes: { grammars: Contribution[] };
}).contributes.grammars;
let registry: textmate.Registry;

/** The grammar contributions of package.json: every injection is declared with its injectTo. */
interface Contribution { scopeName: string; path: string; injectTo?: string[]; embeddedLanguages?: Record<string, string> }

function grammarFile(scope: string): string | undefined {
  if (scope === 'source.vecdsl') {
    return path.join(ROOT, 'syntaxes', 'vecdsl.tmLanguage.json');
  }
  const own = CONTRIBUTIONS.find((g) => g.scopeName === scope);
  if (own !== undefined) {
    return path.join(ROOT, own.path);
  }
  const host = HOSTS[scope];
  return host === undefined ? undefined : require.resolve(`tm-grammars/grammars/${host}`);
}

before(async () => {
  const wasm = readFileSync(require.resolve('vscode-oniguruma/release/onig.wasm'));
  await oniguruma.loadWASM(wasm.buffer.slice(wasm.byteOffset, wasm.byteOffset + wasm.byteLength));
  registry = new textmate.Registry({
    onigLib: Promise.resolve({
      createOnigScanner: (patterns) => new oniguruma.OnigScanner(patterns),
      createOnigString: (text) => new oniguruma.OnigString(text),
    }),
    loadGrammar: (scope) => {
      const file = grammarFile(scope);
      return Promise.resolve(file === undefined ? null : textmate.parseRawGrammar(readFileSync(file, 'utf8'), file));
    },
    getInjections: (scope) => CONTRIBUTIONS.filter((g) => g.injectTo?.includes(scope)).map((g) => g.scopeName),
  });
});

interface Token { line: number; text: string; scopes: string[] }

async function tokens(text: string, scope: string): Promise<Token[]> {
  const grammar = await registry.loadGrammar(scope);
  assert.ok(grammar, scope);
  let state = textmate.INITIAL;
  const result: Token[] = [];
  text.split(/\r?\n/).forEach((line, index) => {
    const tokenized = grammar.tokenizeLine(line, state);
    for (const token of tokenized.tokens) {
      result.push({ line: index + 1, text: line.substring(token.startIndex, token.endIndex), scopes: token.scopes });
    }
    state = tokenized.ruleStack;
  });
  return result;
}

function find(all: Token[], text: string, line?: number): Token {
  const found = all.find((t) => t.text.trim() === text && (line === undefined || t.line === line));
  assert.ok(found, `token ${text}${line === undefined ? '' : ` on line ${String(line)}`}`);
  return found;
}

function isVecdsl(token: Token, scope = 'keyword.other.vecdsl'): boolean {
  return token.scopes.includes(EMBEDDED) && token.scopes.includes(scope);
}

void test('package.json declares the injection grammars of the four hosts', () => {
  const injections = CONTRIBUTIONS.filter((g) => g.injectTo !== undefined);
  const hosts = {
    python: ['source.python'], typescript: ['source.ts', 'source.tsx'], javascript: ['source.js', 'source.js.jsx'],
    java: ['source.java'],
  };
  assert.deepEqual(Object.fromEntries(injections.map((g) => [g.scopeName, g.injectTo])), Object.fromEntries(
    Object.entries(hosts).flatMap(([host, to]) => [[`inline.vecdsl.${host}`, to], [`inline.vecdsl.${host}.marker`, to]])));
  for (const injection of injections) {
    assert.deepEqual(injection.embeddedLanguages, { [EMBEDDED]: 'vecdsl' });
  }
});

void test('Python example: marker and prepare( are vecDSL, other strings are not', async () => {
  const all = await tokens(readFileSync(path.join(EXAMPLES, 'catalog.py'), 'utf8'), 'source.python');
  assert.ok(isVecdsl(find(all, 'script', 10)));
  assert.ok(isVecdsl(find(all, 'targets', 11)));
  assert.ok(isVecdsl(find(all, 'duckdb', 11), 'support.constant.vendor.vecdsl'));
  assert.ok(isVecdsl(find(all, '$queryVector', 21), 'variable.parameter.vecdsl'));
  assert.ok(isVecdsl(find(all, 'script', 30)), 'prepare("""script ... on one line');
  assert.ok(isVecdsl(find(all, 'vector-search', 37)));
  assert.ok(!find(all, 'vecdsl:duckdb::memory:').scopes.includes(EMBEDDED));
  assert.ok(isVecdsl(find(all, 'collection', 32)));
  assert.ok(!find(all, 'queryVector', 39).scopes.includes(EMBEDDED));
  assert.ok(find(all, 'def').scopes.some((s) => s.startsWith('storage.type.function')), 'Python after the regions');
});

void test('Python: f-string interpolation, escapes, SQL prepare and a marker without a literal', async () => {
  const all = await tokens([
    'from vecdsl import vdbc',
    's = c.prepare(f"script a\\nn: count in {coll} {{x}}")',
    'q = cursor.prepare("SELECT 1")',
    'x = 1  # language=vecdsl',
    'y = "plain"',
  ].join('\n'), 'source.python');
  assert.ok(isVecdsl(find(all, 'script', 2)));
  assert.ok(find(all, '\\n', 2).scopes.includes('constant.character.escape.python'));
  assert.ok(find(all, 'coll', 2).scopes.includes('meta.interpolation.python'));
  assert.ok(find(all, '{{', 2).scopes.includes('constant.character.escape.python'));
  assert.ok(!find(all, 'SELECT 1', 3).scopes.includes(EMBEDDED));
  assert.ok(!all.filter((t) => t.line === 5).some((t) => t.scopes.includes(EMBEDDED)));
});

void test('TypeScript example: marker, tag and prepare(', async () => {
  const all = await tokens(readFileSync(path.join(EXAMPLES, 'catalog.ts'), 'utf8'), 'source.ts');
  assert.ok(isVecdsl(find(all, 'script', 11)));
  assert.ok(isVecdsl(find(all, 'if-not-exists', 21)));
  assert.ok(isVecdsl(find(all, 'list', 27)), 'the tagged template');
  assert.ok(find(all, 'vecdsl', 26).scopes.some((s) => s.startsWith('entity.name.function')));
  assert.ok(isVecdsl(find(all, 'script', 33)), 'prepare(`script ...');
  assert.ok(isVecdsl(find(all, 'vector-search', 40)));
  assert.ok(!find(all, 'vecdsl:duckdb::memory:').scopes.includes(EMBEDDED));
  assert.ok(find(all, 'function').scopes.some((s) => s.startsWith('storage.type')), 'TypeScript after the regions');
});

void test('TypeScript and JavaScript: template interpolation is host code; regular strings are not vecDSL', async () => {
  const source = [
    'const p = vecdsl`script a top ${limit + 1} n: count in items`;',
    'const q = db.prepare("SELECT 1");',
    'const r = /* language=vecdsl */ \'script b\';',
    '// language=vecdsl',
    'let none; const later = "the marker stops at ;";',
  ].join('\n');
  for (const scope of ['source.ts', 'source.tsx', 'source.js', 'source.js.jsx']) {
    const all = await tokens(source, scope);
    assert.ok(isVecdsl(find(all, 'script', 1)), scope);
    const limit = find(all, 'limit', 1);
    assert.ok(limit.scopes.some((s) => s.startsWith('meta.template.expression')), scope);
    assert.ok(!limit.scopes.includes('keyword.other.vecdsl'), scope);
    assert.ok(!find(all, 'SELECT 1', 2).scopes.includes(EMBEDDED), scope);
    assert.ok(isVecdsl(find(all, 'script', 3)), scope);
    assert.ok(!all.filter((t) => t.line === 5).some((t) => t.scopes.includes(EMBEDDED)), scope);
  }
});

void test('Java example: the marker text block; a text block argument of prepare( is not highlighted', async () => {
  const all = await tokens(readFileSync(path.join(EXAMPLES, 'Catalog.java'), 'utf8'), 'source.java');
  assert.ok(isVecdsl(find(all, 'script', 14)));
  assert.ok(isVecdsl(find(all, 'qdrant', 15), 'support.constant.vendor.vecdsl'));
  assert.ok(isVecdsl(find(all, 'output', 26)));
  assert.ok(!all.filter((t) => t.line === 33).some((t) => t.scopes.includes(EMBEDDED)), 'script is on the next line');
  const one = await tokens('import org.ftn.vecdsl.vdbc.Vdbc;\nclass A { Object p = c.prepare("script a\\nn: count in x"); }',
    'source.java');
  assert.ok(isVecdsl(find(one, 'script', 2)));
  assert.ok(find(one, '\\n', 2).scopes.includes('constant.character.escape.java'));
});

void test('host files without fragments get no vecDSL scope', async () => {
  const cases: [string, string][] = [
    ['import sqlite3\ncur.prepare("SELECT 1")\n# a comment\nx = """text"""\n', 'source.python'],
    ['const a = `text ${b}`;\nconst c = db.prepare("SELECT 1");\n', 'source.ts'],
    ['class A { String s = """\n  text\n  """; Object p = st.prepare("SELECT 1"); }\n', 'source.java'],
  ];
  for (const [text, scope] of cases) {
    assert.ok(!(await tokens(text, scope)).some((t) => t.scopes.includes(EMBEDDED)), scope);
  }
});
