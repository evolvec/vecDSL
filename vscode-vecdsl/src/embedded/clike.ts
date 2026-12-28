/**
 * TypeScript, JavaScript and Java host files for the editor: the tokenizer of vecdsl-lint's lex_clike.py and the
 * decoders of its decode_clike.py, in TypeScript (EMBEDDING.md, section 3).
 */

import { FragmentBuilder } from './fragment';
import { SourceError } from './python';

export type Lang = 'ts' | 'java';
export type Kind = 'comment' | 'string' | 'template' | 'textblock' | 'char' | 'ident' | 'number' | 'regex' | 'punct';

export interface Token {
  kind: Kind;
  start: number;
  end: number;
  text: string;
  broken: boolean;
  parts: [number, number][];
  exprs: [number, number][];
  nested: boolean;
}

export function isLiteral(token: Token): boolean {
  return (token.kind === 'string' || token.kind === 'template' || token.kind === 'textblock') && !token.broken;
}

const REGEX_AFTER = new Set(['return', 'typeof', 'instanceof', 'in', 'of', 'new', 'delete', 'void', 'throw', 'case',
  'do', 'else', 'yield', 'await']);
const PUNCT4 = ['>>>='];
const PUNCT3 = ['...', '===', '!==', '**=', '<<=', '>>=', '>>>', '&&=', '||=', '??='];
const PUNCT2 = ['=>', '==', '!=', '<=', '>=', '&&', '||', '??', '?.', '++', '--', '+=', '-=', '*=', '/=', '%=', '&=',
  '|=', '^=', '**', '<<', '>>', '::', '->'];
const SPACE = new Set([' ', '\t', '\r', '\n', '\f', '\v', '﻿', ' ', ' ', ' ']);

function identStart(ch: string): boolean {
  return /[\p{L}\p{Nl}_$]/u.test(ch);
}

function identPart(ch: string): boolean {
  return /[\p{L}\p{Nl}\p{Mn}\p{Mc}\p{Nd}\p{Pc}_$‌‍]/u.test(ch);
}

function token(kind: Kind, start: number, end: number, text: string, broken = false): Token {
  return { kind, start, end, text, broken, parts: [], exprs: [], nested: false };
}

class Lexer {
  readonly tokens: Token[] = [];

  constructor(private readonly text: string, private readonly lang: Lang) { }

  private regexAllowed(previous: Token | undefined): boolean {
    if (previous === undefined) {
      return true;
    }
    if (previous.kind === 'punct') {
      return ![')', ']', '}', '++', '--'].includes(previous.text);
    }
    if (previous.kind === 'ident') {
      return REGEX_AFTER.has(previous.text);
    }
    return false;
  }

  run(start: number, stopAtBrace: boolean, nested: boolean): number {
    const text = this.text;
    let depth = 0;
    let previous: Token | undefined;
    let i = start;
    while (i < text.length) {
      const ch = text.charAt(i);
      if (SPACE.has(ch)) {
        i++;
        continue;
      }
      const next = text.charAt(i + 1);
      if (ch === '/' && next === '/') {
        let end = i;
        while (end < text.length && !'\r\n  '.includes(text.charAt(end))) {
          end++;
        }
        this.add({ ...token('comment', i, end, text.slice(i, end)), nested });
        i = end;
        continue;
      }
      if (ch === '/' && next === '*') {
        const end = text.indexOf('*/', i + 2);
        if (end < 0) {
          throw new SourceError(`unterminated comment at offset ${String(i)}`);
        }
        this.add({ ...token('comment', i, end + 2, text.slice(i, end + 2)), nested });
        i = end + 2;
        continue;
      }
      if (i === 0 && ch === '#' && next === '!' && this.lang === 'ts') {
        let end = i;
        while (end < text.length && text.charAt(end) !== '\r' && text.charAt(end) !== '\n') {
          end++;
        }
        this.add(token('comment', i, end, text.slice(i, end)));
        i = end;
        continue;
      }
      let current: Token;
      if (this.lang === 'java' && text.startsWith('"""', i)) {
        current = this.textBlock(i);
      } else if (ch === '"' || (ch === '\'' && this.lang === 'ts')) {
        current = this.string(i, ch);
      } else if (ch === '\'' && this.lang === 'java') {
        current = this.char(i);
      } else if (ch === '`' && this.lang === 'ts') {
        current = this.template(i);
      } else if (identStart(ch) || (ch === '\\' && next === 'u') || /[\ud800-\udbff]/.test(ch)) {
        let end = i + 1;
        while (end < text.length && (identPart(text.charAt(end)) || /[\ud800-\udfff]/.test(text.charAt(end))
          || (text.charAt(end) === '\\' && text.charAt(end + 1) === 'u'))) {
          end++;
        }
        current = token('ident', i, end, text.slice(i, end));
      } else if (/[0-9]/.test(ch) || (ch === '.' && /[0-9]/.test(next))) {
        let end = i + 1;
        const hex = text.slice(i, i + 2).toLowerCase() === '0x';
        while (end < text.length && (/[0-9a-zA-Z._]/.test(text.charAt(end))
          || ('+-'.includes(text.charAt(end)) && 'eEpP'.includes(text.charAt(end - 1)) && !hex))) {
          end++;
        }
        current = token('number', i, end, text.slice(i, end));
      } else if (ch === '/' && this.lang === 'ts' && this.regexAllowed(previous)) {
        current = this.regex(i);
      } else {
        let width = 1;
        if (PUNCT4.includes(text.slice(i, i + 4))) {
          width = 4;
        } else if (PUNCT3.includes(text.slice(i, i + 3))) {
          width = 3;
        } else if (PUNCT2.includes(text.slice(i, i + 2))) {
          width = 2;
        }
        current = token('punct', i, i + width, text.slice(i, i + width));
        if (stopAtBrace) {
          if (current.text === '{') {
            depth++;
          } else if (current.text === '}') {
            if (depth === 0) {
              return i;
            }
            depth--;
          }
        }
      }
      current.nested = nested;
      this.add(current);
      previous = current;
      i = current.end;
    }
    if (stopAtBrace) {
      throw new SourceError('unterminated template expression');
    }
    return i;
  }

  private add(current: Token): void {
    this.tokens.push(current);
  }

  private string(i: number, quote: string): Token {
    const text = this.text;
    let j = i + 1;
    while (j < text.length) {
      const ch = text.charAt(j);
      if (ch === '\\') {
        j += text.slice(j + 1, j + 3) === '\r\n' ? 3 : 2;
        continue;
      }
      if (ch === quote) {
        return token('string', i, j + 1, text.slice(i, j + 1));
      }
      if (ch === '\r' || ch === '\n') {
        break;
      }
      j++;
    }
    return token('string', i, j, text.slice(i, j), true);
  }

  private char(i: number): Token {
    const text = this.text;
    let j = i + 1;
    while (j < text.length && !'\'\r\n'.includes(text.charAt(j))) {
      j += text.charAt(j) === '\\' ? 2 : 1;
    }
    const end = j < text.length && text.charAt(j) === '\'' ? j + 1 : j;
    return token('char', i, end, text.slice(i, end));
  }

  private textBlock(i: number): Token {
    const text = this.text;
    let j = i + 3;
    while (j < text.length) {
      if (text.charAt(j) === '\\') {
        j += 2;
        continue;
      }
      if (text.startsWith('"""', j)) {
        return token('textblock', i, j + 3, text.slice(i, j + 3));
      }
      j++;
    }
    throw new SourceError(`unterminated text block at offset ${String(i)}`);
  }

  private template(i: number): Token {
    const text = this.text;
    const current = token('template', i, i, '');
    let j = i + 1;
    let part = j;
    while (j < text.length) {
      const ch = text.charAt(j);
      if (ch === '\\') {
        j += 2;
        continue;
      }
      if (ch === '`') {
        current.parts.push([part, j]);
        current.end = j + 1;
        current.text = text.slice(i, j + 1);
        return current;
      }
      if (ch === '$' && text.charAt(j + 1) === '{') {
        current.parts.push([part, j]);
        const close = this.run(j + 2, true, true);
        current.exprs.push([j, close + 1]);
        j = close + 1;
        part = j;
        continue;
      }
      j++;
    }
    throw new SourceError(`unterminated template at offset ${String(i)}`);
  }

  private regex(i: number): Token {
    const text = this.text;
    let j = i + 1;
    let inClass = false;
    while (j < text.length) {
      const ch = text.charAt(j);
      if (ch === '\\') {
        j += 2;
        continue;
      }
      if (ch === '\r' || ch === '\n') {
        break;
      }
      if (ch === '[') {
        inClass = true;
      } else if (ch === ']') {
        inClass = false;
      } else if (ch === '/' && !inClass) {
        j++;
        while (j < text.length && identPart(text.charAt(j))) {
          j++;
        }
        return token('regex', i, j, text.slice(i, j));
      }
      j++;
    }
    return token('punct', i, i + 1, '/');
  }
}

/** Tokens of a TypeScript/JavaScript (`ts`) or Java text, sorted by start (a template before its nested tokens). */
export function tokenize(text: string, lang: Lang): Token[] {
  const lexer = new Lexer(text, lang);
  lexer.run(0, false, false);
  return lexer.tokens.sort((a, b) => a.start - b.start || Number(a.nested) - Number(b.nested));
}

// ------------------------------------------------------------------------------------------------------- decoders

const JS_SIMPLE: Record<string, string> = { b: '\b', f: '\f', n: '\n', r: '\r', t: '\t', v: '\v' };
const JAVA_SIMPLE: Record<string, string> = {
  b: '\b', s: ' ', t: '\t', n: '\n', f: '\f', r: '\r', '"': '"', '\'': '\'', '\\': '\\',
};
const HEX = /^[0-9a-fA-F]+$/;

function jsEscape(text: string, i: number, limit: number, out: FragmentBuilder): number {
  const next = i + 1 < limit ? text.charAt(i + 1) : '';
  if (next === '\n' || next === ' ' || next === ' ') {
    return i + 2;
  }
  if (next === '\r') {
    return text.charAt(i + 2) === '\n' ? i + 3 : i + 2;
  }
  const simple = JS_SIMPLE[next];
  if (simple !== undefined) {
    out.produced(simple, i, i + 2);
    return i + 2;
  }
  if (next === '0' && !/[0-9]/.test(text.charAt(i + 2))) {
    out.produced('\0', i, i + 2);
    return i + 2;
  }
  if (next === 'x' && HEX.test(text.slice(i + 2, i + 4)) && text.slice(i + 2, i + 4).length === 2) {
    out.produced(String.fromCharCode(parseInt(text.slice(i + 2, i + 4), 16)), i, i + 4);
    return i + 4;
  }
  if (next === 'u') {
    if (text.charAt(i + 2) === '{') {
      const close = text.indexOf('}', i + 3);
      if (close > i + 3 && HEX.test(text.slice(i + 3, close))) {
        out.produced(String.fromCodePoint(parseInt(text.slice(i + 3, close), 16)), i, close + 1);
        return close + 1;
      }
    } else if (text.slice(i + 2, i + 6).length === 4 && HEX.test(text.slice(i + 2, i + 6))) {
      const code = parseInt(text.slice(i + 2, i + 6), 16);
      const end = i + 6;
      const low = text.slice(end + 2, end + 6);
      if (code >= 0xd800 && code < 0xdc00 && text.slice(end, end + 2) === '\\u' && low.length === 4 && HEX.test(low)
        && parseInt(low, 16) >= 0xdc00 && parseInt(low, 16) < 0xe000) {
        out.produced(String.fromCharCode(code, parseInt(low, 16)), i, end + 6);
        return end + 6;
      }
      out.produced(String.fromCharCode(code), i, end);
      return end;
    }
  }
  if (next !== '') {
    // A non-escape character after a backslash is the character itself (both units of a surrogate pair).
    const code = text.codePointAt(i + 1) ?? 0;
    const char = String.fromCodePoint(code);
    out.produced(char, i, i + 1 + char.length);
    return i + 1 + char.length;
  }
  return i + 1;
}

function jsText(text: string, start: number, end: number, out: FragmentBuilder, template: boolean): void {
  let i = start;
  while (i < end) {
    const ch = text.charAt(i);
    if (ch === '\\') {
      i = jsEscape(text, i, end, out);
    } else if (template && ch === '\r') {
      const stop = text.charAt(i + 1) === '\n' ? i + 2 : i + 1;
      out.produced('\n', i, stop);
      i = stop;
    } else {
      out.copy(ch, i);
      i++;
    }
  }
}

/** Decodes a TypeScript/JavaScript string or template; returns the offset of its closing delimiter. */
export function decodeJs(text: string, literal: Token, out: FragmentBuilder): number {
  if (literal.kind === 'string') {
    jsText(text, literal.start + 1, literal.end - 1, out, false);
    return literal.end - 1;
  }
  literal.parts.forEach(([a, b], index) => {
    jsText(text, a, b, out, true);
    const expr = literal.exprs[index];
    if (expr !== undefined) {
      out.placeholder(expr[0], expr[1]);
    }
  });
  return literal.end - 1;
}

interface Item {
  char: string;
  start: number;
  end: number;
  copy: boolean;
}

function javaUnicode(text: string, i: number): [string, number] | undefined {
  let j = i + 1;
  while (j < text.length && text.charAt(j) === 'u') {
    j++;
  }
  const digits = text.slice(j, j + 4);
  if (j > i + 1 && digits.length === 4 && HEX.test(digits)) {
    return [String.fromCharCode(parseInt(digits, 16)), j + 4];
  }
  return undefined;
}

function items(text: string, start: number, end: number): Item[] {
  const result: Item[] = [];
  let i = start;
  while (i < end) {
    const ch = text.charAt(i);
    if (ch === '\\') {
      const unicode = javaUnicode(text, i);
      if (unicode !== undefined) {
        result.push({ char: unicode[0], start: i, end: unicode[1], copy: false });
        i = unicode[1];
        continue;
      }
      result.push({ char: ch, start: i, end: i + 1, copy: true });
      if (i + 1 < end && text.charAt(i + 1) !== '\r' && text.charAt(i + 1) !== '\n') {
        result.push({ char: text.charAt(i + 1), start: i + 1, end: i + 2, copy: true });
        i += 2;
        continue;
      }
      i++;
      continue;
    }
    if (ch === '\r') {
      const stop = text.charAt(i + 1) === '\n' ? i + 2 : i + 1;
      result.push({ char: '\n', start: i, end: stop, copy: false });
      i = stop;
      continue;
    }
    result.push({ char: ch, start: i, end: i + 1, copy: true });
    i++;
  }
  return result;
}

function javaEscapes(list: Item[], out: FragmentBuilder): void {
  let i = 0;
  while (i < list.length) {
    const item = list[i] as Item;
    const next = list[i + 1];
    if (item.char !== '\\' || next === undefined) {
      if (item.copy) {
        out.copy(item.char, item.start);
      } else {
        out.produced(item.char, item.start, item.end);
      }
      i++;
      continue;
    }
    if (next.char === '\n') {
      i += 2;
      continue;
    }
    const simple = JAVA_SIMPLE[next.char];
    if (simple !== undefined) {
      out.produced(simple, item.start, next.end);
      i += 2;
      continue;
    }
    if (/[0-7]/.test(next.char)) {
      const limit = /[0-3]/.test(next.char) ? 3 : 2;
      let j = i + 1;
      let digits = '';
      while (j < list.length && digits.length < limit && /[0-7]/.test(list[j]?.char ?? '')) {
        digits += list[j]?.char ?? '';
        j++;
      }
      out.produced(String.fromCharCode(parseInt(digits, 8)), item.start, list[j - 1]?.end ?? item.end);
      i = j;
      continue;
    }
    out.copy('\\', item.start);
    i++;
  }
}

function isSpace(ch: string): boolean {
  return /\s/.test(ch) && !'   ﻿'.includes(ch);
}

/** Decodes a Java string or text block; returns the offset of its closing delimiter. */
export function decodeJava(text: string, literal: Token, out: FragmentBuilder): number {
  if (literal.kind === 'string') {
    javaEscapes(items(text, literal.start + 1, literal.end - 1), out);
    return literal.end - 1;
  }
  let i = literal.start + 3;
  while (' \t\f'.includes(text.charAt(i))) {
    i++;
  }
  i += text.slice(i, i + 2) === '\r\n' ? 2 : 1;
  const closing = literal.end - 3;
  const lines: Item[][] = [[]];
  const breaks: Item[] = [];
  for (const item of items(text, i, closing)) {
    if (item.char === '\n') {
      breaks.push(item);
      lines.push([]);
    } else {
      lines.at(-1)?.push(item);
    }
  }
  const blank = (line: Item[]): boolean => line.every((item) => isSpace(item.char));
  const indent = (line: Item[]): number => {
    let count = 0;
    for (const item of line) {
      if (!isSpace(item.char)) {
        break;
      }
      count++;
    }
    return count;
  };
  const last = lines.at(-1) ?? [];
  const candidates = lines.slice(0, -1).filter((line) => !blank(line)).map(indent);
  candidates.push(blank(last) ? last.length : indent(last));
  const strip = Math.min(...candidates);
  const kept: Item[] = [];
  lines.forEach((line, index) => {
    let content = blank(line) ? [] : line.slice(strip);
    while (content.length > 0 && isSpace(content.at(-1)?.char ?? '')) {
      content = content.slice(0, -1);
    }
    kept.push(...content);
    const lineBreak = breaks[index];
    if (lineBreak !== undefined) {
      kept.push(lineBreak);
    }
  });
  javaEscapes(kept, out);
  return closing;
}
