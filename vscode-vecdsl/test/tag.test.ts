// The vecdsl tag and the Java helper in the extension (vecdsl-lint/EMBEDDING.md, sections 9 and 10): the
// position rules are the tag package's own file, they agree with the parser's golden file, the detection finds what
// vecdsl-lint finds in vecdsl-lint/fixtures/tag (forms, positions, VL001 errors), and the injection grammar highlights
// the tag body around its ${...} expressions.
import * as assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import * as path from 'node:path';
import { before, test } from 'node:test';
import * as oniguruma from 'vscode-oniguruma';
import * as textmate from 'vscode-textmate';
import { extract } from '../src/embedded/detect';
import { analyze, SLOT } from '../src/embedded/tagPositions';

const ROOT = path.join(__dirname, '..', '..');
const REPO = path.join(ROOT, '..');
const TAG = path.join(REPO, 'vecdsl-lint', 'fixtures', 'tag');
const SOURCE = path.join(REPO, 'vdbc-typescript', 'tag', 'src', 'positions.ts');
const EMBEDDED = 'meta.embedded.block.vecdsl';

void test('the position rules are the tag package\'s file, byte for byte', { skip: existsSync(SOURCE) ? false : `${SOURCE} is missing` }, () => {
  assert.equal(readFileSync(path.join(ROOT, 'src', 'embedded', 'tagPositions.ts'), 'utf8'), readFileSync(SOURCE, 'utf8'));
});

void test('the position rules agree with the parser on every golden case', () => {
  const golden = JSON.parse(readFileSync(path.join(TAG, 'positions.json'), 'utf8')) as {
    cases: { program: string; offset: number; replaced: string; value: boolean }[];
  };
  const texts = new Map<string, string>();
  const wrong: string[] = [];
  for (const c of golden.cases) {
    const text = texts.get(c.program) ?? readFileSync(path.join(REPO, c.program), 'utf8').replace(/\r\n/g, '\n');
    texts.set(c.program, text);
    assert.equal(text.slice(c.offset, c.offset + c.replaced.length), c.replaced, `${c.program} changed`);
    const verdict = analyze(text.slice(0, c.offset) + SLOT + text.slice(c.offset + c.replaced.length)).verdicts[0];
    if ((verdict?.refusal === null) !== c.value) {
      wrong.push(`${c.program}@${String(c.offset)}`);
    }
  }
  assert.deepEqual(wrong, []);
  assert.ok(golden.cases.length > 2000);
});

interface LintFile {
  path: string;
  fragments: { form: string; start: [number, number] }[];
  findings: { code: string; severity: string; line: number; column: number }[];
}

void test('the detection finds what vecdsl-lint finds in fixtures/tag: forms, positions, VL001 errors', () => {
  const report = JSON.parse(readFileSync(path.join(TAG, 'expected.json'), 'utf8')) as { files: LintFile[] };
  for (const file of report.files) {
    const name = path.basename(file.path);
    const host = name.endsWith('.java') ? 'java' : 'typescript';
    const extraction = extract(readFileSync(path.join(TAG, name), 'utf8'), host);
    const fragments = extraction.fragments.map((f) => {
      const at = extraction.hostText.position(f.literalStart);
      return { form: f.form, start: [at.line + 1, at.character + 1] };
    });
    assert.deepEqual(fragments, file.fragments.map((f) => ({ form: f.form, start: f.start })), name);
    const vl = extraction.findings.map((f) => {
      const at = extraction.hostText.position(f.start);
      return { code: f.code, severity: f.severity ?? 'warning', line: at.line + 1, column: at.character + 1 };
    });
    const expected = file.findings.filter((f) => f.code.startsWith('VL'))
      .map((f) => ({ code: f.code, severity: f.severity, line: f.line, column: f.column }));
    assert.deepEqual(vl, expected, name);
  }
});

void test('another form keeps VL001 as a warning; a tag interpolation in a value position has none', () => {
  const python = extract('import vecdsl\nconnection.prepare(f"script s\\nc: count in d where x eq {x}")\n', 'python');
  assert.deepEqual(python.findings.map((f) => [f.code, f.severity ?? 'warning']), [['VL001', 'warning']]);
  const tagged = extract('const p = vecdsl`script s\nc: count in d where x eq ${x}`;\n', 'typescript');
  assert.equal(tagged.fragments.length, 1);
  assert.deepEqual(tagged.findings, []);
});

// ---------------------------------------------------------------------------------------------- the injection grammar

const HOSTS: Record<string, string> = { 'source.ts': 'typescript.json', 'source.tsx': 'tsx.json' };
const CONTRIBUTIONS = (JSON.parse(readFileSync(path.join(ROOT, 'package.json'), 'utf8')) as {
  contributes: { grammars: { scopeName: string; path: string; injectTo?: string[] }[] };
}).contributes.grammars;
let registry: textmate.Registry;

before(async () => {
  const wasm = readFileSync(require.resolve('vscode-oniguruma/release/onig.wasm'));
  await oniguruma.loadWASM(wasm.buffer.slice(wasm.byteOffset, wasm.byteOffset + wasm.byteLength));
  registry = new textmate.Registry({
    onigLib: Promise.resolve({
      createOnigScanner: (patterns) => new oniguruma.OnigScanner(patterns),
      createOnigString: (text) => new oniguruma.OnigString(text),
    }),
    loadGrammar: (scope) => {
      const own = CONTRIBUTIONS.find((g) => g.scopeName === scope);
      const host = HOSTS[scope];
      const file = scope === 'source.vecdsl' ? path.join(ROOT, 'syntaxes', 'vecdsl.tmLanguage.json')
        : own !== undefined ? path.join(ROOT, own.path)
          : host !== undefined ? require.resolve(`tm-grammars/grammars/${host}`) : undefined;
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

function on(all: Token[], line: number, text: string, nth = 0): Token {
  const found = all.filter((t) => t.line === line && t.text.trim() === text)[nth];
  assert.ok(found, `token ${text} on line ${String(line)}`);
  return found;
}

void test('the tag body is vecDSL around its ${...} expressions, which stay TypeScript', async () => {
  const file = readFileSync(path.join(TAG, 'catalog.ts'), 'utf8');
  for (const scope of ['source.ts', 'source.tsx']) {
    const all = await tokens(file, scope);
    // line 17: similar: vector-search in products top 3 query vector ${embedding} using embedding
    for (const keyword of ['vector-search', 'query', 'using']) {
      const token = on(all, 17, keyword);
      assert.ok(token.scopes.includes(EMBEDDED) && token.scopes.some((s) => s.startsWith('keyword.')), `${scope} ${keyword}`);
    }
    const expression = on(all, 17, 'embedding');
    assert.ok(expression.scopes.includes('meta.template.expression.ts'), `${scope}: \${embedding} is a TypeScript expression`);
    assert.ok(!expression.scopes.some((s) => s.endsWith('.vecdsl') && s !== EMBEDDED), `${scope}: no vecDSL scope inside \${}`);
    // line 18: the filter keeps its vecDSL operators after an expression
    const eq = on(all, 18, 'eq');
    assert.ok(eq.scopes.includes(EMBEDDED), `${scope} eq`);
    const lte = on(all, 18, 'lte');
    assert.ok(lte.scopes.includes(EMBEDDED), `${scope} lte`);
    // the host resumes after the closing backquote (line 19) and the next function is TypeScript again
    assert.ok(!on(all, 20, 'return').scopes.includes(EMBEDDED), `${scope} return after the tag`);
  }
});
