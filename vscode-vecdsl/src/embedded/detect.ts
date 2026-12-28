/**
 * Which literals of a host document are vecDSL (vecdsl-lint/EMBEDDING.md, sections 2 to 4): the rules of vecdsl-lint
 * implemented once for the extension. Tested against the fixtures of vecdsl-lint/fixtures/embedding.
 */

import { decodeJava, decodeJs, isLiteral, tokenize, type Lang, type Token } from './clike';
import { Fragment, FragmentBuilder, HostText, PLACEHOLDER, type Form } from './fragment';
import { decodePiece, isBytes, SourceError, tokenizePython, type PyToken } from './python';
import { analyze, SLOT, type Refusal } from './tagPositions';

export type Host = 'python' | 'typescript' | 'javascript' | 'java';

/** VS Code language ids of the host documents. */
export const HOST_LANGUAGES: Readonly<Record<string, Host>> = {
  python: 'python',
  typescript: 'typescript',
  typescriptreact: 'typescript',
  javascript: 'javascript',
  javascriptreact: 'javascript',
  java: 'java',
};

export const LINT_MESSAGES: Readonly<Record<string, string>> = {
  VL000: 'the file cannot be read or tokenized, so its vecDSL fragments are not checked',
  VL001: 'use a $parameter instead of interpolation',
  VL002: 'the language=vecdsl marker applies to no text literal',
  VL003: 'the program is assembled at run time; write it as one literal and bind values with $parameters',
};

/** A finding of the detection itself (VL codes), at a host offset range. */
export interface LintFinding {
  readonly code: string;
  readonly start: number;
  readonly end: number;
  readonly message: string;
  /** Set for a finding that is an error (VL001 of the vecdsl tag); the others are warnings. */
  readonly severity?: 'error';
}

/** Why the vecdsl tag refuses an interpolation (EMBEDDING.md, section 9), as vecdsl-lint words it. */
export const TAG_REFUSALS: Readonly<Record<Refusal, string>> = {
  string: 'inside a string literal; interpolate the whole value instead',
  comment: 'inside a comment',
  joined: 'joined to a name or keyword',
  header: 'in the program header, which takes literals only',
  position: 'in a name, keyword or other non-value position',
};

/** Per interpolation of a tag fragment: null when the tag binds it as a parameter, else why the tag refuses it. */
export function tagRefusals(fragment: Fragment): (Refusal | null)[] {
  let joined = fragment.text;
  for (let index = 1; index <= fragment.interpolations.length; index++) {
    joined = joined.replace(`${PLACEHOLDER}${String(index)}`, SLOT);
  }
  return analyze(joined).verdicts.map((v) => v.refusal);
}

export interface Extraction {
  readonly host: Host;
  readonly hostText: HostText;
  readonly fragments: Fragment[];
  readonly findings: LintFinding[];
}

const MARKER = /^language=vecdsl(?:\s+\S+=\S*)*$/i;
const SUPPRESSION = /(?<![\w-])vecdsl-lint:\s*ignore(?![\w-])/i;
const PRIORITY: Record<Form, number> = { marker: 0, tag: 1, call: 2 };
const TS_MODULE = '@vecdsl/driver';
const JAVA_PACKAGE = 'org.ftn.vecdsl.vdbc';
const JAVA_HELPER = 'org.ftn.vecdsl.vdbc.embedded.Vecdsl';
const JAVA_HELPER_METHODS = ['program', 'of'];
const PY_MODULE = 'vecdsl';

export function isMarker(comment: string): boolean {
  let body = comment;
  if (body.startsWith('#')) {
    body = body.slice(1);
  } else if (body.startsWith('//')) {
    body = body.slice(2);
  } else if (body.startsWith('/*')) {
    body = (body.endsWith('*/') ? body.slice(2, -2) : body.slice(2)).trim();
    if (body.startsWith('*')) {
      body = body.slice(1);
    }
  }
  return MARKER.test(body.trim());
}

/** Whether a comment (delimiters included) holds `vecdsl-lint: ignore` (section 6.1). */
export function isSuppression(comment: string): boolean {
  return SUPPRESSION.test(comment);
}

/** The content guard of section 2.3: the text begins with the keyword `script`. */
export function guard(text: string): boolean {
  let i = 0;
  while (i < text.length) {
    if (/\s/.test(text.charAt(i))) {
      i++;
    } else if (text.startsWith('//', i)) {
      while (i < text.length && text.charAt(i) !== '\r' && text.charAt(i) !== '\n') {
        i++;
      }
    } else if (text.startsWith('/*', i)) {
      const end = text.indexOf('*/', i + 2);
      if (end < 0) {
        return false;
      }
      i = end + 2;
    } else {
      break;
    }
  }
  if (!text.startsWith('script', i)) {
    return false;
  }
  const after = text.charAt(i + 6);
  return after === '' || /\s/.test(after) || after === '/';
}

class Collector {
  private readonly chosen = new Map<number, Fragment>();
  readonly findings: LintFinding[] = [];
  /** 0-based lines with a `vecdsl-lint: ignore` comment. */
  readonly suppressionLines = new Set<number>();

  constructor(readonly host: Host, readonly hostText: HostText) { }

  suppressAt(comment: { text: string; start: number }): void {
    if (isSuppression(comment.text)) {
      this.suppressionLines.add(this.hostText.position(comment.start).line);
    }
  }

  offer(fragment: Fragment): void {
    const previous = this.chosen.get(fragment.literalStart);
    if (previous === undefined || PRIORITY[fragment.form] < PRIORITY[previous.form]) {
      this.chosen.set(fragment.literalStart, fragment);
    }
  }

  finding(code: string, start: number, end = start, message = LINT_MESSAGES[code] ?? code, error = false): void {
    this.findings.push(error ? { code, start, end, message, severity: 'error' } : { code, start, end, message });
  }

  finish(): Extraction {
    const fragments = [...this.chosen.values()].sort((a, b) => a.literalStart - b.literalStart);
    for (const fragment of fragments) {
      if (this.suppressionLines.has(this.hostText.position(fragment.literalStart).line)) {
        fragment.suppressed = true;
        continue;
      }
      if (!fragment.checked) {
        this.finding('VL003', fragment.literalStart, fragment.literalEnd);
        continue;
      }
      const refusals = fragment.form === 'tag' ? tagRefusals(fragment) : null;
      fragment.interpolations.forEach((offset, k) => {
        if (refusals === null) {
          this.finding('VL001', offset, offset + 1);
          return;
        }
        const refusal = refusals[k] ?? null;
        if (refusal === null) {
          return; // the tag binds it as a parameter (EMBEDDING.md, section 9)
        }
        this.finding('VL001', offset, offset + 1, `the vecdsl tag refuses this interpolation, ${TAG_REFUSALS[refusal]}: it `
          + 'binds every ${...} as a parameter and only a value (Literal) position takes one', true);
      });
    }
    this.findings.sort((a, b) => a.start - b.start || a.code.localeCompare(b.code));
    return { host: this.host, hostText: this.hostText, fragments, findings: this.findings };
  }
}

/** The fragments and VL findings of a host document's text. */
export function extract(text: string, host: Host): Extraction {
  return host === 'python' ? extractPython(text) : extractClike(text, host);
}

// ----------------------------------------------------------------------------------------------------------- Python

function extractPython(text: string): Extraction {
  const hostText = new HostText(text);
  const out = new Collector('python', hostText);
  let tokens: PyToken[];
  try {
    tokens = tokenizePython(text);
  } catch (error) {
    out.finding('VL000', 0, 0, `${LINT_MESSAGES['VL000'] ?? ''}: ${(error as Error).message}`);
    return out.finish();
  }
  const significant = tokens.filter((t) => t.kind !== 'comment' && t.kind !== 'nl');
  const indexOf = new Map(significant.map((t, i) => [t, i]));

  /** The pieces of the implicit concatenation that begins at the string token `first`. */
  const literalAt = (first: PyToken): PyToken[] => {
    const pieces = [first];
    let i = (indexOf.get(first) ?? 0) + 1;
    while (significant[i]?.kind === 'string') {
      pieces.push(significant[i] as PyToken);
      i++;
    }
    return pieces;
  };

  const assembled = (pieces: PyToken[]): boolean => {
    const first = indexOf.get(pieces[0] as PyToken) ?? 0;
    const last = indexOf.get(pieces.at(-1) as PyToken) ?? 0;
    const before = significant[first - 1];
    const after = significant[last + 1];
    if (before?.kind === 'op' && (before.text === '+' || before.text === '%')) {
      return true;
    }
    if (after?.kind === 'op' && (after.text === '+' || after.text === '%')) {
      return true;
    }
    return after?.text === '.' && significant[last + 2]?.text === 'format' && significant[last + 3]?.text === '(';
  };

  const fragment = (pieces: PyToken[], form: Form): Fragment | undefined => {
    if (pieces.some((p) => p.piece === undefined || isBytes(p.piece))) {
      return undefined;
    }
    const builder = new FragmentBuilder();
    try {
      for (const piece of pieces) {
        decodePiece(text, piece.piece!, builder); // eslint-disable-line @typescript-eslint/no-non-null-assertion
      }
    } catch (error) {
      if (error instanceof SourceError) {
        return undefined;
      }
      throw error;
    }
    const last = pieces.at(-1) as PyToken;
    const lastPiece = last.piece!; // eslint-disable-line @typescript-eslint/no-non-null-assertion
    return builder.build(hostText, form, (pieces[0] as PyToken).start, last.end, last.end - lastPiece.quote.length,
      !assembled(pieces));
  };

  for (const tok of tokens) {
    if (tok.kind === 'comment') {
      out.suppressAt(tok);
    }
  }

  // Markers: the first string token of the same logical line.
  let pending: PyToken | undefined;
  for (const tok of tokens) {
    if (tok.kind === 'comment' && isMarker(tok.text)) {
      if (pending !== undefined) {
        out.finding('VL002', pending.start);
      }
      pending = tok;
      continue;
    }
    if (pending === undefined) {
      continue;
    }
    if (tok.kind === 'newline') {
      out.finding('VL002', pending.start);
      pending = undefined;
    } else if (tok.kind === 'string') {
      const made = fragment(literalAt(tok), 'marker');
      if (made === undefined) {
        out.finding('VL002', pending.start);
      } else {
        out.offer(made);
      }
      pending = undefined;
    }
  }
  if (pending !== undefined) {
    out.finding('VL002', pending.start);
  }

  // prepare( in files that import vecdsl.
  if (pythonImportsVdbc(significant)) {
    significant.forEach((tok, i) => {
      if (tok.kind !== 'name' || tok.text !== 'prepare' || significant[i + 1]?.text !== '('
        || significant[i - 1]?.text === 'def') {
        return;
      }
      const first = significant[i + 2];
      if (first?.kind !== 'string') {
        return;
      }
      const made = fragment(literalAt(first), 'call');
      if (made !== undefined && guard(made.text)) {
        out.offer(made);
      }
    });
  }
  return out.finish();
}

function dottedName(tokens: PyToken[], start: number): [string, number] {
  // name ('.' name)*
  let name = '';
  let i = start;
  while (tokens[i]?.kind === 'name') {
    name += tokens[i]?.text ?? '';
    i++;
    if (tokens[i]?.text !== '.' || tokens[i + 1]?.kind !== 'name') {
      break;
    }
    name += '.';
    i++;
  }
  return [name, i];
}

function pythonImportsVdbc(tokens: PyToken[]): boolean {
  const matches = (name: string): boolean => name === PY_MODULE || name.startsWith(`${PY_MODULE}.`);
  for (let i = 0; i < tokens.length; i++) {
    const tok = tokens[i] as PyToken;
    if (tok.kind !== 'name') {
      continue;
    }
    if (tok.text === 'from' && tokens[i + 1]?.kind === 'name') {
      const [name] = dottedName(tokens, i + 1);
      if (matches(name)) {
        return true;
      }
    } else if (tok.text === 'import') {
      let j = i + 1;
      while (j < tokens.length) {
        const [name, end] = dottedName(tokens, j);
        if (matches(name)) {
          return true;
        }
        j = end;
        if (tokens[j]?.text === 'as') {
          j += 2;
        }
        if (tokens[j]?.text !== ',') {
          break;
        }
        j++;
      }
    }
  }
  return false;
}

// -------------------------------------------------------------------------------------------------- TS, JS, Java

function stringValue(text: string, literal: Token, lang: Lang): string {
  const builder = new FragmentBuilder();
  if (lang === 'java') {
    decodeJava(text, literal, builder);
  } else {
    decodeJs(text, literal, builder);
  }
  return builder.text;
}

function clikeImportsVdbc(text: string, significant: Token[], lang: Lang): boolean {
  for (let index = 0; index < significant.length; index++) {
    const tok = significant[index] as Token;
    if (lang === 'java') {
      if (tok.kind === 'ident' && (tok.text === 'import' || tok.text === 'package')) {
        let j = index + 1;
        if (significant[j]?.text === 'static') {
          j++;
        }
        let name = '';
        while (j < significant.length && significant[j]?.text !== ';') {
          name += significant[j]?.text ?? '';
          j++;
        }
        if (name === JAVA_PACKAGE || name.startsWith(`${JAVA_PACKAGE}.`)) {
          return true;
        }
      }
    } else if (tok.kind === 'string' && !tok.nested) {
      const value = stringValue(text, tok, lang);
      if (value !== TS_MODULE && !value.startsWith(`${TS_MODULE}/`)) {
        continue;
      }
      const before = significant[index - 1];
      if (before?.kind === 'ident' && (before.text === 'from' || before.text === 'import')) {
        return true;
      }
      if (before?.text === '(' && ['require', 'import'].includes(significant[index - 2]?.text ?? '')) {
        return true;
      }
    }
  }
  return false;
}

function extractClike(text: string, host: Host): Extraction {
  const hostText = new HostText(text);
  const out = new Collector(host, hostText);
  const lang: Lang = host === 'java' ? 'java' : 'ts';
  let tokens: Token[];
  try {
    tokens = tokenize(text, lang);
  } catch (error) {
    out.finding('VL000', 0, 0, `${LINT_MESSAGES['VL000'] ?? ''}: ${(error as Error).message}`);
    return out.finish();
  }
  const significant = tokens.filter((t) => t.kind !== 'comment');
  const indexOf = new Map(significant.map((t, i) => [t, i]));
  for (const tok of tokens) {
    if (tok.kind === 'comment') {
      out.suppressAt(tok);
    }
  }
  const previous = (tok: Token, k = 1): Token | undefined => significant[(indexOf.get(tok) ?? 0) - k];
  const following = (tok: Token, k = 1): Token | undefined => significant[(indexOf.get(tok) ?? 0) + k];

  const assembled = (tok: Token): boolean => {
    const before = previous(tok);
    const after = following(tok);
    if (before?.kind === 'punct' && (before.text === '+' || before.text === '+=')) {
      return true;
    }
    if (after?.kind === 'punct' && after.text === '+') {
      return true;
    }
    return lang === 'java' && after?.text === '.' && following(tok, 2)?.text === 'formatted';
  };

  const fragment = (tok: Token, form: Form): Fragment => {
    const builder = new FragmentBuilder();
    const closing = lang === 'java' ? decodeJava(text, tok, builder) : decodeJs(text, tok, builder);
    return builder.build(hostText, form, tok.start, tok.end, closing, !assembled(tok));
  };

  tokens.forEach((tok, position) => {
    if (tok.kind !== 'comment' || !isMarker(tok.text)) {
      return;
    }
    let bound: Token | undefined;
    for (const later of tokens.slice(position + 1)) {
      if (later.kind === 'comment') {
        if (isMarker(later.text)) {
          break;
        }
        continue;
      }
      if (later.kind === 'punct' && [';', '{', '}'].includes(later.text)) {
        break;
      }
      if (later.kind === 'string' || later.kind === 'template' || later.kind === 'textblock') {
        bound = isLiteral(later) ? later : undefined;
        break;
      }
    }
    if (bound === undefined) {
      out.finding('VL002', tok.start);
    } else {
      out.offer(fragment(bound, 'marker'));
    }
  });

  if (lang === 'ts') {
    for (const tok of significant) {
      if (tok.kind !== 'template') {
        continue;
      }
      const tag = previous(tok);
      if (tag?.kind !== 'ident' || tag.text !== 'vecdsl') {
        continue;
      }
      const before = previous(tag);
      if (before?.text === '.' || before?.text === '?.') {
        continue;
      }
      out.offer(fragment(tok, 'tag'));
    }
  }

  if (clikeImportsVdbc(text, significant, lang)) {
    // in Java also the embedded helper: Vecdsl.program( and Vecdsl.of(, or the methods imported statically
    const helper = lang === 'java' ? javaStaticHelperImports(significant) : new Set<string>();
    for (const tok of significant) {
      if (tok.kind !== 'ident') {
        continue;
      }
      if (tok.text !== 'prepare') {
        if (lang !== 'java' || !JAVA_HELPER_METHODS.includes(tok.text)) {
          continue;
        }
        const dot = previous(tok);
        const qualified = dot?.text === '.' && previous(tok, 2)?.text === 'Vecdsl';
        if (!qualified && !(helper.has(tok.text) && dot?.text !== '.')) {
          continue;
        }
      }
      const paren = following(tok);
      const literal = following(tok, 2);
      if (paren?.text !== '(' || literal === undefined || !isLiteral(literal)) {
        continue;
      }
      const made = fragment(literal, 'call');
      if (guard(made.text)) {
        out.offer(made);
      }
    }
  }
  return out.finish();
}

/** The helper's methods a Java file imports statically (`import static ...Vecdsl.program;` or `...Vecdsl.*;`). */
function javaStaticHelperImports(significant: Token[]): Set<string> {
  const found = new Set<string>();
  significant.forEach((tok, index) => {
    if (tok.kind !== 'ident' || tok.text !== 'import' || significant[index + 1]?.text !== 'static') {
      return;
    }
    let name = '';
    for (let j = index + 2; j < significant.length && significant[j]?.text !== ';'; j++) {
      name += significant[j]?.text ?? '';
    }
    if (name === `${JAVA_HELPER}.*`) {
      JAVA_HELPER_METHODS.forEach((m) => found.add(m));
    } else if (name.startsWith(`${JAVA_HELPER}.`) && JAVA_HELPER_METHODS.includes(name.slice(JAVA_HELPER.length + 1))) {
      found.add(name.slice(JAVA_HELPER.length + 1));
    }
  });
  return found;
}
