/**
 * Python host files for the editor: a tokenizer for what EMBEDDING.md needs (comments, string literals, names,
 * operators, logical line ends) and the decoder of string literals with their position maps. vecdsl-lint reads the
 * same files with Python's own ast and tokenize modules; the shared fixtures keep the two in step.
 */

import { FragmentBuilder } from './fragment';
import { UNICODE_NAMES } from './unicodeNames';

export class SourceError extends Error { }

export type PyKind = 'comment' | 'string' | 'name' | 'op' | 'newline' | 'nl' | 'number';

export interface PyPiece {
  readonly prefix: string;
  readonly quote: string;
  readonly start: number;
  readonly bodyStart: number;
  readonly bodyEnd: number;
  readonly end: number;
}

export interface PyToken {
  readonly kind: PyKind;
  readonly start: number;
  readonly end: number;
  readonly text: string;
  readonly piece?: PyPiece;
}

const PREFIX = /^[rRuUfFbB]{1,2}$/;
const SIMPLE: Record<string, string> = {
  '\\': '\\', '\'': '\'', '"': '"', a: '\x07', b: '\b', f: '\f', n: '\n', r: '\r', t: '\t', v: '\v',
};

function isIdentStart(ch: string): boolean {
  return /[\p{L}\p{Nl}_]/u.test(ch);
}

function isIdentPart(ch: string): boolean {
  return /[\p{L}\p{Nl}\p{Mn}\p{Mc}\p{Nd}\p{Pc}]/u.test(ch);
}

/** Prefix and quote of a string literal beginning at `i`, or undefined. */
export function stringStart(text: string, i: number): [string, string] | undefined {
  let j = i;
  while (j < text.length && j - i < 2 && 'rRuUfFbB'.includes(text.charAt(j))) {
    j++;
  }
  const ch = text.charAt(j);
  if (ch !== '\'' && ch !== '"') {
    return undefined;
  }
  const prefix = text.slice(i, j);
  if (prefix.length > 0 && !PREFIX.test(prefix)) {
    return undefined;
  }
  if (prefix.length === 2 && !['rf', 'fr', 'rb', 'br'].includes(prefix.toLowerCase())) {
    return undefined;
  }
  const quote = text.startsWith(ch.repeat(3), j) ? ch.repeat(3) : ch;
  return [prefix, quote];
}

/** Offset of the `}` that closes the f-string replacement field opened at `i`. */
export function fieldEnd(text: string, i: number): number {
  let depth = 0;
  let j = i + 1;
  while (j < text.length) {
    const ch = text.charAt(j);
    const before = j > 0 ? text.charAt(j - 1) : '';
    const found = '\'"rRuUfFbB'.includes(ch) ? stringStart(text, j) : undefined;
    if (found !== undefined && (ch === '\'' || ch === '"' || !(isIdentPart(before)))) {
      j = scanPiece(text, j).end;
      continue;
    }
    if ('([{'.includes(ch)) {
      depth++;
    } else if (')]}'.includes(ch)) {
      if (depth === 0) {
        if (ch === '}') {
          return j;
        }
        throw new SourceError(`unbalanced replacement field at offset ${String(i)}`);
      }
      depth--;
    }
    j++;
  }
  throw new SourceError(`unterminated replacement field at offset ${String(i)}`);
}

export function scanPiece(text: string, i: number): PyPiece {
  const found = stringStart(text, i);
  if (found === undefined) {
    throw new SourceError(`no string literal at offset ${String(i)}`);
  }
  const [prefix, quote] = found;
  const fstring = prefix.toLowerCase().includes('f');
  const bodyStart = i + prefix.length + quote.length;
  let j = bodyStart;
  while (j < text.length) {
    const ch = text.charAt(j);
    if (ch === '\\') {
      j += 2;
      continue;
    }
    if (fstring && ch === '{') {
      if (text.charAt(j + 1) === '{') {
        j += 2;
        continue;
      }
      j = fieldEnd(text, j) + 1;
      continue;
    }
    if (text.startsWith(quote, j)) {
      return { prefix, quote, start: i, bodyStart, bodyEnd: j, end: j + quote.length };
    }
    if (quote.length === 1 && (ch === '\n' || ch === '\r')) {
      break;
    }
    j++;
  }
  throw new SourceError(`unterminated string literal at offset ${String(i)}`);
}

/** The tokens of a Python text (comments and line ends included). */
export function tokenizePython(text: string): PyToken[] {
  const tokens: PyToken[] = [];
  let depth = 0;
  let lineHasCode = false;
  let i = 0;
  while (i < text.length) {
    const ch = text.charAt(i);
    if (ch === '\n' || ch === '\r') {
      const end = ch === '\r' && text.charAt(i + 1) === '\n' ? i + 2 : i + 1;
      const logical = depth === 0 && lineHasCode;
      tokens.push({ kind: logical ? 'newline' : 'nl', start: i, end, text: text.slice(i, end) });
      if (logical) {
        lineHasCode = false;
      }
      i = end;
      continue;
    }
    if (ch === ' ' || ch === '\t' || ch === '\f' || ch === '﻿') {
      i++;
      continue;
    }
    if (ch === '\\' && (text.charAt(i + 1) === '\n' || text.charAt(i + 1) === '\r')) {
      i += text.charAt(i + 1) === '\r' && text.charAt(i + 2) === '\n' ? 3 : 2;
      continue;
    }
    if (ch === '#') {
      let end = i;
      while (end < text.length && text.charAt(end) !== '\n' && text.charAt(end) !== '\r') {
        end++;
      }
      tokens.push({ kind: 'comment', start: i, end, text: text.slice(i, end) });
      i = end;
      continue;
    }
    const start = stringStart(text, i);
    if (start !== undefined) {
      const piece = scanPiece(text, i);
      tokens.push({ kind: 'string', start: i, end: piece.end, text: text.slice(i, piece.end), piece });
      lineHasCode = true;
      i = piece.end;
      continue;
    }
    const code = text.codePointAt(i) ?? 0;
    const char = String.fromCodePoint(code);
    if (isIdentStart(char)) {
      let end = i + char.length;
      while (end < text.length) {
        const next = String.fromCodePoint(text.codePointAt(end) ?? 0);
        if (!isIdentPart(next)) {
          break;
        }
        end += next.length;
      }
      tokens.push({ kind: 'name', start: i, end, text: text.slice(i, end) });
      lineHasCode = true;
      i = end;
      continue;
    }
    if (/[0-9]/.test(ch) || (ch === '.' && /[0-9]/.test(text.charAt(i + 1)))) {
      let end = i + 1;
      while (end < text.length && /[0-9a-zA-Z_.]/.test(text.charAt(end))) {
        end++;
      }
      tokens.push({ kind: 'number', start: i, end, text: text.slice(i, end) });
      lineHasCode = true;
      i = end;
      continue;
    }
    if ('([{'.includes(ch)) {
      depth++;
    } else if (')]}'.includes(ch)) {
      depth = Math.max(0, depth - 1);
    }
    tokens.push({ kind: 'op', start: i, end: i + 1, text: ch });
    lineHasCode = true;
    i += char.length;
  }
  return tokens;
}

function escape(text: string, i: number, out: FragmentBuilder): number {
  const next = text.charAt(i + 1);
  if (next === '\n') {
    return i + 2;
  }
  if (next === '\r') {
    return text.charAt(i + 2) === '\n' ? i + 3 : i + 2;
  }
  const simple = SIMPLE[next];
  if (simple !== undefined) {
    out.produced(simple, i, i + 2);
    return i + 2;
  }
  if (/[0-7]/.test(next)) {
    let j = i + 1;
    while (j < text.length && j < i + 4 && /[0-7]/.test(text.charAt(j))) {
      j++;
    }
    out.produced(String.fromCodePoint(parseInt(text.slice(i + 1, j), 8)), i, j);
    return j;
  }
  for (const [letter, width] of [['x', 2], ['u', 4], ['U', 8]] as const) {
    if (next === letter) {
      const digits = text.slice(i + 2, i + 2 + width);
      if (digits.length === width && /^[0-9a-fA-F]+$/.test(digits)) {
        out.produced(String.fromCodePoint(parseInt(digits, 16)), i, i + 2 + width);
        return i + 2 + width;
      }
      throw new SourceError(`bad \\${letter} escape at offset ${String(i)}`);
    }
  }
  if (next === 'N' && text.charAt(i + 2) === '{') {
    const close = text.indexOf('}', i + 3);
    if (close < 0) {
      throw new SourceError(`bad \\N escape at offset ${String(i)}`);
    }
    const name = text.slice(i + 3, close).toUpperCase();
    // The editor carries a table of common names; any other name becomes U+FFFD (EMBEDDING.md, section 3).
    out.produced(String.fromCodePoint(UNICODE_NAMES[name] ?? 0xfffd), i, close + 1);
    return close + 1;
  }
  out.copy('\\', i);
  return i + 1;
}

function lineBreak(text: string, i: number, out: FragmentBuilder): number {
  if (text.charAt(i) === '\r') {
    const end = text.charAt(i + 1) === '\n' ? i + 2 : i + 1;
    out.produced('\n', i, end);
    return end;
  }
  out.copy('\n', i);
  return i + 1;
}

/** Decodes one piece into `out`. */
export function decodePiece(text: string, piece: PyPiece, out: FragmentBuilder): void {
  const raw = piece.prefix.toLowerCase().includes('r');
  const fstring = piece.prefix.toLowerCase().includes('f');
  let i = piece.bodyStart;
  while (i < piece.bodyEnd) {
    const ch = text.charAt(i);
    if (fstring && (ch === '{' || ch === '}')) {
      if (text.charAt(i + 1) === ch) {
        out.produced(ch, i, i + 2);
        i += 2;
        continue;
      }
      if (ch === '{') {
        const close = fieldEnd(text, i);
        out.placeholder(i, close + 1);
        i = close + 1;
        continue;
      }
    }
    if (ch === '\\' && !raw) {
      i = escape(text, i, out);
      continue;
    }
    if (ch === '\\' && raw && i + 1 < piece.bodyEnd) {
      out.copy('\\', i);
      i++;
      if (text.charAt(i) === '\r' || text.charAt(i) === '\n') {
        i = lineBreak(text, i, out);
      } else {
        out.copy(text.charAt(i), i);
        i++;
      }
      continue;
    }
    if (ch === '\r' || ch === '\n') {
      i = lineBreak(text, i, out);
      continue;
    }
    out.copy(ch, i);
    i++;
  }
}

export function isBytes(piece: PyPiece): boolean {
  return piece.prefix.toLowerCase().includes('b');
}
