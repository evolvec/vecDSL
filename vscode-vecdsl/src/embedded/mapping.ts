/**
 * Positions between a fragment and its host document in LSP terms (0-based lines and UTF-16 characters), free of
 * the vscode module so that the tests can run it under Node (vecdsl-lint/EMBEDDING.md, section 5).
 */

import type { Fragment } from './fragment';

export interface LspPosition { line: number; character: number }
export interface LspRange { start: LspPosition; end: LspPosition }

/** A fragment range as a host range: [start(a), end(b)), an empty range at start(a). */
export function toHost(fragment: Fragment, range: LspRange): LspRange {
  const a = fragment.offset(range.start.line, range.start.character);
  const b = Math.max(a, fragment.offset(range.end.line, range.end.character));
  return {
    start: fragment.host.position(fragment.hostStart(a)),
    end: fragment.host.position(b === a ? fragment.hostStart(a) : fragment.hostEnd(b)),
  };
}

/** The fragment position (LSP) of a fragment offset; lines counted at LF, as the server counts them. */
export function fragmentPosition(fragment: Fragment, offset: number): LspPosition {
  const before = fragment.text.slice(0, offset);
  const line = before.split('\n').length - 1;
  return { line, character: offset - (before.lastIndexOf('\n') + 1) };
}
