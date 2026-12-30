/**
 * vecDSL inside host-language strings in the editor (vecdsl-lint/EMBEDDING.md, section 8).
 *
 * The VS Code guide "Embedded Programming Languages" describes request forwarding through virtual documents; it does
 * not cover diagnostics, which VS Code cannot pull. Here the forwarding goes to the vecDSL language server the
 * extension already runs: each fragment is opened as a document of its own under the scheme `vecdsl-embedded`, the
 * server publishes its diagnostics, the extension maps them to the host document and closes the fragment before the
 * next one, so that the server sees every fragment alone, as VDBC prepare loads it (EMBEDDING.md, section 6). Hover
 * and completion go the same way: open, ask, close. One request at a time, through one queue.
 */

import * as vscode from 'vscode';
import type { LanguageClient } from 'vscode-languageclient/node';
import { extract, HOST_LANGUAGES, type Extraction, type Host } from './detect';
import type { Fragment } from './fragment';
import { fragmentPosition, toHost, type LspRange } from './mapping';

export const SCHEME = 'vecdsl-embedded';
/** The LSP completion kinds the server sends, as VS Code's kinds. */
const KINDS: Readonly<Record<number, vscode.CompletionItemKind>> = {
  3: vscode.CompletionItemKind.Function, 6: vscode.CompletionItemKind.Variable, 7: vscode.CompletionItemKind.Class,
  10: vscode.CompletionItemKind.Property, 12: vscode.CompletionItemKind.Value, 14: vscode.CompletionItemKind.Keyword,
  15: vscode.CompletionItemKind.Snippet, 18: vscode.CompletionItemKind.Reference, 21: vscode.CompletionItemKind.Constant,
};
const SOURCE = 'vecdsl';
const DIAGNOSTICS_TIMEOUT_MS = 20_000;

interface LspDiagnostic {
  range: LspRange;
  severity?: number;
  code?: string | number;
  /** The page about the code, for a coverage warning the Capability Matrix. */
  codeDescription?: { href: string };
  message: string;
  source?: string;
}

/** Host-language documents the feature reads: the language ids of EMBEDDING.md, section 1, on disk or unsaved. */
export function hostOf(document: vscode.TextDocument): Host | undefined {
  if (document.uri.scheme !== 'file' && document.uri.scheme !== 'untitled') {
    return undefined;
  }
  return HOST_LANGUAGES[document.languageId];
}

/** A fragment's range in the host document. */
export function hostRange(fragment: Fragment, range: LspRange): vscode.Range {
  const mapped = toHost(fragment, range);
  return new vscode.Range(mapped.start.line, mapped.start.character, mapped.end.line, mapped.end.character);
}

function severity(value: number | undefined): vscode.DiagnosticSeverity {
  switch (value) {
    case 2: return vscode.DiagnosticSeverity.Warning;
    case 3: return vscode.DiagnosticSeverity.Information;
    case 4: return vscode.DiagnosticSeverity.Hint;
    default: return vscode.DiagnosticSeverity.Error;
  }
}

/** Serializes the open, request and close cycles of the fragments. */
class Queue {
  private tail: Promise<unknown> = Promise.resolve();

  run<T>(job: () => Promise<T>): Promise<T> {
    const next = this.tail.then(job, job);
    this.tail = next.catch(() => undefined);
    return next;
  }
}

export class EmbeddedSupport implements vscode.Disposable, vscode.HoverProvider, vscode.CompletionItemProvider {
  private readonly collection = vscode.languages.createDiagnosticCollection('vecdsl-embedded');
  private readonly queue = new Queue();
  private readonly waiting = new Map<string, (diagnostics: LspDiagnostic[]) => void>();
  private readonly timers = new Map<string, NodeJS.Timeout>();
  private readonly versions = new Map<string, number>();
  private readonly disposables: vscode.Disposable[] = [];
  private sequence = 0;

  /**
   * @param client the running language client, or undefined while the server is not running
   * @param ensureServer starts the server when a document with fragments needs it (none is started for documents
   *   without fragments)
   */
  constructor(private readonly client: () => LanguageClient | undefined,
    private readonly ensureServer: () => Promise<void>) {
    const selector = Object.keys(HOST_LANGUAGES).flatMap((language) => [
      { scheme: 'file', language }, { scheme: 'untitled', language }]);
    this.disposables.push(
      vscode.workspace.onDidOpenTextDocument((document) => { this.schedule(document, 0); }),
      vscode.workspace.onDidChangeTextDocument((event) => { this.schedule(event.document, this.delay()); }),
      vscode.workspace.onDidCloseTextDocument((document) => { this.forget(document); }),
      vscode.workspace.onDidChangeConfiguration((event) => {
        if (event.affectsConfiguration('vecdsl.embedded')) {
          this.refresh();
        }
      }),
      vscode.languages.registerHoverProvider(selector, this),
      vscode.languages.registerCompletionItemProvider(selector, this, '.'));
  }

  dispose(): void {
    for (const timer of this.timers.values()) {
      clearTimeout(timer);
    }
    this.disposables.forEach((d) => { d.dispose(); });
    this.collection.dispose();
  }

  private enabled(): boolean {
    return vscode.workspace.getConfiguration('vecdsl').get<boolean>('embedded.enabled', true);
  }

  private delay(): number {
    return vscode.workspace.getConfiguration('vecdsl').get<number>('embedded.delay', 300);
  }

  /** Checks every open host document again (the setting changed or the server restarted). */
  refresh(): void {
    if (!this.enabled()) {
      this.collection.clear();
      return;
    }
    for (const document of vscode.workspace.textDocuments) {
      this.schedule(document, 0);
    }
  }

  /**
   * Called by the client's middleware for every publishDiagnostics: true when the diagnostics are a fragment's and
   * were taken here, false for the server's own documents.
   */
  takeDiagnostics(uri: vscode.Uri, diagnostics: readonly LspDiagnostic[] | readonly vscode.Diagnostic[]): boolean {
    if (uri.scheme !== SCHEME) {
      return false;
    }
    const resolve = this.waiting.get(uri.toString());
    if (resolve !== undefined) {
      this.waiting.delete(uri.toString());
      resolve(diagnostics.map((d) => toLsp(d)));
    }
    return true;
  }

  private forget(document: vscode.TextDocument): void {
    const key = document.uri.toString();
    clearTimeout(this.timers.get(key));
    this.timers.delete(key);
    this.versions.delete(key);
    this.collection.delete(document.uri);
  }

  private schedule(document: vscode.TextDocument, delay: number): void {
    const host = hostOf(document);
    if (host === undefined) {
      return;
    }
    if (!this.enabled()) {
      this.collection.delete(document.uri);
      return;
    }
    const key = document.uri.toString();
    clearTimeout(this.timers.get(key));
    this.timers.set(key, setTimeout(() => {
      this.timers.delete(key);
      void this.check(document, host);
    }, delay));
  }

  /** Extracts the fragments of a document; with fragments, checks each with the server and shows the result. */
  async check(document: vscode.TextDocument, host: Host): Promise<void> {
    const version = document.version;
    const key = document.uri.toString();
    this.versions.set(key, version);
    const extraction = extract(document.getText(), host);
    if (extraction.fragments.length === 0 && extraction.findings.length === 0) {
      this.collection.delete(document.uri);
      return;
    }
    const diagnostics = extraction.findings.map((finding) => {
      const start = extraction.hostText.position(finding.start);
      const end = extraction.hostText.position(Math.max(finding.end, finding.start + 1));
      const diagnostic = new vscode.Diagnostic(new vscode.Range(start.line, start.character, end.line, end.character),
        finding.message, finding.severity === 'error' ? vscode.DiagnosticSeverity.Error : vscode.DiagnosticSeverity.Warning);
      diagnostic.code = finding.code;
      diagnostic.source = 'vecdsl-lint';
      return diagnostic;
    });
    const checked = extraction.fragments.filter((fragment) => fragment.checked && !fragment.suppressed);
    if (checked.length > 0) {
      await this.ensureServer();
    }
    for (const fragment of checked) {
      const published = await this.diagnosticsOf(fragment, extraction);
      if (published === undefined) {
        break; // no server: the VL findings alone
      }
      for (const lsp of published) {
        const offset = fragment.offset(lsp.range.start.line, lsp.range.start.character);
        if (fragment.inPlaceholder(offset)) {
          continue;
        }
        const diagnostic = new vscode.Diagnostic(hostRange(fragment, lsp.range), lsp.message, severity(lsp.severity));
        if (lsp.code !== undefined) {
          const link = lsp.codeDescription?.href;
          diagnostic.code = link === undefined ? lsp.code : { value: lsp.code, target: vscode.Uri.parse(link) };
        }
        diagnostic.source = SOURCE;
        diagnostics.push(diagnostic);
      }
    }
    if (this.versions.get(key) === version && document.version === version && !document.isClosed) {
      this.collection.set(document.uri, diagnostics);
    }
  }

  private nextUri(extraction: Extraction): vscode.Uri {
    this.sequence++;
    return vscode.Uri.from({ scheme: SCHEME, path: `/${String(this.sequence)}/${extraction.host}.vecDSL` });
  }

  /** Opens the fragment in the server, runs `request` while it is open, closes it. */
  private withFragment<T>(fragment: Fragment, extraction: Extraction,
    request: (client: LanguageClient, uri: string) => Promise<T>): Promise<T | undefined> {
    return this.queue.run(async () => {
      const client = this.client();
      if (client === undefined || !client.isRunning()) {
        return undefined;
      }
      const uri = this.nextUri(extraction).toString();
      await client.sendNotification('textDocument/didOpen', {
        textDocument: { uri, languageId: 'vecdsl', version: 1, text: fragment.text },
      });
      try {
        return await request(client, uri);
      } finally {
        await client.sendNotification('textDocument/didClose', { textDocument: { uri } });
      }
    });
  }

  private diagnosticsOf(fragment: Fragment, extraction: Extraction): Promise<LspDiagnostic[] | undefined> {
    return this.withFragment(fragment, extraction, (_client, uri) => new Promise<LspDiagnostic[]>((resolve) => {
      const timer = setTimeout(() => {
        this.waiting.delete(uri);
        resolve([]);
      }, DIAGNOSTICS_TIMEOUT_MS);
      this.waiting.set(uri, (diagnostics) => {
        clearTimeout(timer);
        resolve(diagnostics);
      });
    }));
  }

  /** The fragment of a document at a position, with the fragment offset of the position. */
  private at(document: vscode.TextDocument, position: vscode.Position):
    [Fragment, number, Extraction] | undefined {
    const host = hostOf(document);
    if (host === undefined || !this.enabled()) {
      return undefined;
    }
    const extraction = extract(document.getText(), host);
    const offset = document.offsetAt(position);
    for (const fragment of extraction.fragments) {
      if (!fragment.checked || offset < fragment.literalStart || offset >= fragment.literalEnd) {
        continue;
      }
      const inside = fragment.fragmentOffset(offset);
      if (inside !== undefined) {
        return [fragment, inside, extraction];
      }
    }
    return undefined;
  }

  async provideHover(document: vscode.TextDocument, position: vscode.Position): Promise<vscode.Hover | undefined> {
    const found = this.at(document, position);
    if (found === undefined || this.client() === undefined) {
      return undefined;
    }
    const [fragment, offset, extraction] = found;
    const answer = await this.withFragment(fragment, extraction, (client, uri) =>
      client.sendRequest<{ contents: { kind?: string; value: string } | string; range?: LspRange } | null>(
        'textDocument/hover', { textDocument: { uri }, position: fragmentPosition(fragment, offset) }));
    if (answer === undefined || answer === null) {
      return undefined;
    }
    const value = typeof answer.contents === 'string' ? answer.contents : answer.contents.value;
    return new vscode.Hover(new vscode.MarkdownString(value),
      answer.range === undefined ? undefined : hostRange(fragment, answer.range));
  }

  async provideCompletionItems(document: vscode.TextDocument, position: vscode.Position):
    Promise<vscode.CompletionItem[] | undefined> {
    const found = this.at(document, position);
    if (found === undefined || this.client() === undefined) {
      return undefined;
    }
    const [fragment, offset, extraction] = found;
    interface Item { label: string; kind?: number; detail?: string; sortText?: string; textEdit?: { range: LspRange; newText: string } }
    const answer = await this.withFragment(fragment, extraction, (client, uri) =>
      client.sendRequest<{ items: Item[] } | Item[] | null>('textDocument/completion',
        { textDocument: { uri }, position: fragmentPosition(fragment, offset) }));
    if (answer === undefined || answer === null) {
      return undefined;
    }
    const items = Array.isArray(answer) ? answer : answer.items;
    return items.map((item) => {
      const completion = new vscode.CompletionItem(item.label, item.kind === undefined ? undefined : KINDS[item.kind]);
      if (item.detail !== undefined) {
        completion.detail = item.detail;
      }
      if (item.sortText !== undefined) {
        completion.sortText = item.sortText;
      }
      if (item.textEdit !== undefined) {
        completion.insertText = item.textEdit.newText;
        completion.range = hostRange(fragment, item.textEdit.range);
      }
      return completion;
    });
  }
}

function toLsp(diagnostic: LspDiagnostic | vscode.Diagnostic): LspDiagnostic {
  if (diagnostic instanceof vscode.Diagnostic) {
    const code = typeof diagnostic.code === 'object' ? diagnostic.code.value : diagnostic.code;
    return {
      range: {
        start: { line: diagnostic.range.start.line, character: diagnostic.range.start.character },
        end: { line: diagnostic.range.end.line, character: diagnostic.range.end.character },
      },
      severity: diagnostic.severity + 1,
      ...(code === undefined ? {} : { code }),
      message: diagnostic.message,
    };
  }
  return diagnostic;
}
