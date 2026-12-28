/**
 * The editor path without VS Code: the extension's detection and mapping with the real vecdsl-lsp, one fragment at a
 * time as src/embedded/forward.ts does it (open, wait for publishDiagnostics, close). The diagnostics must land where
 * vecdsl-lint puts them (vecdsl-lint/examples/expected/lint.json), and the server must see every fragment alone.
 *
 * The jar: VECDSL_LSP_JAR, else ../vecdsl-lsp/target/vecdsl-lsp.jar, else server/vecdsl-lsp.jar (npm run server).
 */

import * as assert from 'node:assert/strict';
import { spawn, type ChildProcessWithoutNullStreams } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import * as path from 'node:path';
import { after, before, test } from 'node:test';
import { extract, type Host } from '../src/embedded/detect';
import type { Fragment } from '../src/embedded/fragment';
import { fragmentPosition, toHost, type LspRange } from '../src/embedded/mapping';

const ROOT = path.join(__dirname, '..', '..');
const LINT = path.join(ROOT, '..', 'vecdsl-lint');
const JAR = [process.env['VECDSL_LSP_JAR'], path.join(ROOT, '..', 'vecdsl-lsp', 'target', 'vecdsl-lsp.jar'),
  path.join(ROOT, 'server', 'vecdsl-lsp.jar')].find((candidate) => candidate !== undefined && existsSync(candidate));

interface Message { id?: number; method?: string; params?: Record<string, unknown>; result?: unknown }
interface Diagnostic { range: LspRange; severity: number; code?: string; message: string }

class Server {
  private readonly process: ChildProcessWithoutNullStreams;
  private buffer = Buffer.alloc(0);
  private nextId = 1;
  private readonly waiting = new Map<number, (result: unknown) => void>();
  private readonly diagnostics = new Map<string, (diagnostics: Diagnostic[]) => void>();
  private sequence = 0;

  constructor(jar: string) {
    this.process = spawn('java', ['-jar', jar], { stdio: ['pipe', 'pipe', 'pipe'] });
    this.process.stderr.resume();
    this.process.stdout.on('data', (chunk: Buffer) => {
      this.buffer = Buffer.concat([this.buffer, chunk]);
      for (;;) {
        const header = this.buffer.indexOf('\r\n\r\n');
        if (header < 0) {
          return;
        }
        const length = Number(/Content-Length: (\d+)/i.exec(this.buffer.subarray(0, header).toString())?.[1]);
        if (this.buffer.length < header + 4 + length) {
          return;
        }
        const message = JSON.parse(this.buffer.subarray(header + 4, header + 4 + length).toString('utf8')) as Message;
        this.buffer = this.buffer.subarray(header + 4 + length);
        this.receive(message);
      }
    });
  }

  private receive(message: Message): void {
    if (message.method === 'textDocument/publishDiagnostics') {
      const uri = String(message.params?.['uri']);
      const resolve = this.diagnostics.get(uri);
      if (resolve !== undefined) {
        this.diagnostics.delete(uri);
        resolve(message.params?.['diagnostics'] as Diagnostic[]);
      }
    } else if (message.id !== undefined && message.method === undefined) {
      this.waiting.get(message.id)?.(message.result);
      this.waiting.delete(message.id);
    }
  }

  private send(message: object): void {
    const body = Buffer.from(JSON.stringify({ jsonrpc: '2.0', ...message }), 'utf8');
    this.process.stdin.write(Buffer.concat([Buffer.from(`Content-Length: ${String(body.length)}\r\n\r\n`), body]));
  }

  request(method: string, params: object): Promise<unknown> {
    const id = this.nextId++;
    return new Promise((resolve) => {
      this.waiting.set(id, resolve);
      this.send({ id, method, params });
    });
  }

  notify(method: string, params: object): void {
    this.send({ method, params });
  }

  /** forward.ts's cycle: open the fragment under vecdsl-embedded, take its diagnostics, close it. */
  async check(fragment: Fragment): Promise<Diagnostic[]> {
    this.sequence++;
    const uri = `vecdsl-embedded:/${String(this.sequence)}/host.vecDSL`;
    const published = new Promise<Diagnostic[]>((resolve) => this.diagnostics.set(uri, resolve));
    this.notify('textDocument/didOpen', { textDocument: { uri, languageId: 'vecdsl', version: 1, text: fragment.text } });
    const diagnostics = await published;
    this.notify('textDocument/didClose', { textDocument: { uri } });
    return diagnostics;
  }

  async hover(fragment: Fragment, offset: number): Promise<string> {
    this.sequence++;
    const uri = `vecdsl-embedded:/${String(this.sequence)}/host.vecDSL`;
    const published = new Promise<Diagnostic[]>((resolve) => this.diagnostics.set(uri, resolve));
    this.notify('textDocument/didOpen', { textDocument: { uri, languageId: 'vecdsl', version: 1, text: fragment.text } });
    await published;
    const result = await this.request('textDocument/hover', { textDocument: { uri }, position: fragmentPosition(fragment, offset) });
    this.notify('textDocument/didClose', { textDocument: { uri } });
    return JSON.stringify(result);
  }

  async stop(): Promise<void> {
    await this.request('shutdown', {});
    this.notify('exit', {});
  }
}

let server: Server | undefined;
const skip = JAR === undefined ? 'vecdsl-lsp.jar not found (VECDSL_LSP_JAR, ../vecdsl-lsp/target, server/)' : false;

before(async () => {
  if (JAR === undefined) {
    return;
  }
  server = new Server(JAR);
  await server.request('initialize', { processId: null, rootUri: null, capabilities: {} });
  server.notify('initialized', {});
});

after(async () => {
  await server?.stop();
});

const EXAMPLES: [string, Host][] = [['Catalog.java', 'java'], ['catalog.py', 'python'], ['catalog.ts', 'typescript']];

void test('the examples: the server\'s diagnostics land where vecdsl-lint puts them', { skip }, async () => {
  const expected = JSON.parse(readFileSync(path.join(LINT, 'examples', 'expected', 'lint.json'), 'utf8')) as {
    files: { path: string; findings: { line: number; column: number; code: string; message: string }[] }[];
  };
  for (const [name, host] of EXAMPLES) {
    const extraction = extract(readFileSync(path.join(LINT, 'examples', name), 'utf8'), host);
    const found: string[] = [];
    for (const fragment of extraction.fragments) {
      for (const diagnostic of await (server as Server).check(fragment)) {
        if (diagnostic.severity === 1) {
          const at = toHost(fragment, diagnostic.range);
          found.push(`${String(at.start.line + 1)}:${String(at.start.character + 1)} ${String(diagnostic.code)} ${diagnostic.message}`);
        }
      }
    }
    const file = expected.files.find((f) => f.path === `examples/${name}`);
    assert.ok(file, name);
    assert.deepEqual(found.sort(), file.findings.map((f) => `${String(f.line)}:${String(f.column)} ${f.code} ${f.message}`).sort(), name);
  }
});

void test('each fragment is checked alone (a declaration in another fragment does not resolve)', { skip }, async () => {
  const text = [
    'from vecdsl import vdbc',
    '# language=vecdsl',
    'A = "script a\\nitems: create collection items { primary id field id type int } if-not-exists"',
    'b = connection.prepare("script b\\nn: count in items")',
  ].join('\n');
  const extraction = extract(text, 'python');
  assert.equal(extraction.fragments.length, 2);
  const first = await (server as Server).check(extraction.fragments[0] as Fragment);
  const second = await (server as Server).check(extraction.fragments[1] as Fragment);
  assert.deepEqual(first, []);
  assert.equal(second.length, 1);
  const at = toHost(extraction.fragments[1] as Fragment, (second[0] as Diagnostic).range);
  assert.deepEqual(at, { start: { line: 3, character: 46 }, end: { line: 3, character: 51 } });
});

void test('hover in a fragment answers from the server', { skip }, async () => {
  const extraction = extract('// language=vecdsl\nconst p = `script a\nn: count in items`;\n', 'typescript');
  const fragment = extraction.fragments[0] as Fragment;
  const hover = await (server as Server).hover(fragment, fragment.text.indexOf('count'));
  assert.match(hover, /count/);
});
