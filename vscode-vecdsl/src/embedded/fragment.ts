/**
 * Fragments and their position maps (vecdsl-lint/EMBEDDING.md, sections 4 and 5). JavaScript strings are UTF-16, so
 * every offset here is a UTF-16 offset, the unit of the LSP and of vecdsl check.
 */

export const PLACEHOLDER = '$_interp';

export type Form = 'marker' | 'tag' | 'call';

/** One UTF-16 unit of a fragment and the host text that produced it. */
interface Unit {
  readonly start: number;
  readonly end: number;
}

export class FragmentBuilder {
  readonly chars: string[] = [];
  readonly units: Unit[] = [];
  readonly interpolations: number[] = [];

  /** A character written as itself in the host file (one or two UTF-16 units, each mapping to its own host unit). */
  copy(char: string, host: number): void {
    for (let k = 0; k < char.length; k++) {
      this.chars.push(char.charAt(k));
      this.units.push({ start: host + k, end: host + k + 1 });
    }
  }

  /** Characters produced by host text [start, end): an escape, a normalized line break. */
  produced(text: string, start: number, end: number): void {
    for (let k = 0; k < text.length; k++) {
      this.chars.push(text.charAt(k));
      this.units.push({ start, end });
    }
  }

  placeholder(start: number, end: number): void {
    this.interpolations.push(start);
    this.produced(`${PLACEHOLDER}${String(this.interpolations.length)}`, start, end);
  }

  get text(): string {
    return this.chars.join('');
  }

  build(host: HostText, form: Form, literalStart: number, literalEnd: number, closing: number, checked = true): Fragment {
    return new Fragment(host, form, literalStart, literalEnd, closing, [...this.units], this.chars.join(''),
      [...this.interpolations], checked);
  }
}

/** Line starts of a text (line breaks LF, CR LF, CR; LF only when `lfOnly`). */
export function lineStarts(text: string, lfOnly = false): number[] {
  const starts = [0];
  for (let i = 0; i < text.length; i++) {
    const ch = text.charCodeAt(i);
    if (ch === 10) {
      starts.push(i + 1);
    } else if (ch === 13 && !lfOnly) {
      if (text.charCodeAt(i + 1) === 10) {
        i++;
      }
      starts.push(i + 1);
    }
  }
  return starts;
}

/** 0-based line and character (LSP) of a UTF-16 offset. */
export interface Position {
  readonly line: number;
  readonly character: number;
}

export class HostText {
  readonly starts: number[];

  constructor(readonly text: string) {
    this.starts = lineStarts(text);
  }

  position(offset: number): Position {
    let low = 0;
    let high = this.starts.length - 1;
    while (low < high) {
      const middle = (low + high + 1) >> 1;
      if ((this.starts[middle] ?? 0) <= offset) {
        low = middle;
      } else {
        high = middle - 1;
      }
    }
    return { line: low, character: offset - (this.starts[low] ?? 0) };
  }
}

export class Fragment {
  /** A `vecdsl-lint: ignore` comment on the literal's first line (vecdsl-lint/EMBEDDING.md, 6.1): not checked. */
  suppressed = false;
  private readonly lineStarts16: number[];
  private readonly holes: [number, number][] = [];

  constructor(readonly host: HostText, readonly form: Form, readonly literalStart: number, readonly literalEnd: number,
    readonly closing: number, private readonly units: Unit[], readonly text: string,
    readonly interpolations: number[], readonly checked: boolean) {
    this.lineStarts16 = lineStarts(text, true);
    let from = 0;
    for (let index = 1; index <= interpolations.length; index++) {
      const name = `${PLACEHOLDER}${String(index)}`;
      const at = text.indexOf(name, from);
      this.holes.push([at, at + name.length]);
      from = at + name.length;
    }
  }

  get length(): number {
    return this.units.length;
  }

  /** Fragment offset of a 0-based fragment line and character (lines counted at LF, as Xtext counts). */
  offset(line: number, character: number): number {
    const clamped = Math.max(0, Math.min(line, this.lineStarts16.length - 1));
    return Math.min((this.lineStarts16[clamped] ?? 0) + Math.max(character, 0), this.length);
  }

  inPlaceholder(offset: number): boolean {
    return this.holes.some(([a, b]) => a <= offset && offset < b);
  }

  /** start(i) of section 5. */
  hostStart(offset: number): number {
    const i = Math.max(0, Math.min(offset, this.length));
    return i === this.length ? this.closing : (this.units[i]?.start ?? this.closing);
  }

  /** end(b) of section 5. */
  hostEnd(offset: number): number {
    if (offset <= 0) {
      return this.hostStart(0);
    }
    return this.units[Math.min(offset, this.length) - 1]?.end ?? this.closing;
  }

  /** The inverse direction: the fragment offset of a host offset inside the literal, or undefined. */
  fragmentOffset(host: number): number | undefined {
    for (let i = 0; i < this.units.length; i++) {
      const unit = this.units[i];
      if (unit !== undefined && unit.start <= host && host < unit.end) {
        return i;
      }
    }
    return host === this.closing ? this.length : undefined;
  }

  /** The canonical runs of section 5: [fragmentOffset, hostLine, hostColumn, length], 1-based line and column. */
  runs(): number[][] {
    const result: number[][] = [];
    for (let i = 0; i < this.units.length; i++) {
      const position = this.host.position(this.units[i]?.start ?? 0);
      const line = position.line + 1;
      const column = position.character + 1;
      const last = result.at(-1);
      if (last !== undefined && last[1] === line && (last[2] ?? 0) + (last[3] ?? 0) === column
        && (last[0] ?? 0) + (last[3] ?? 0) === i) {
        last[3] = (last[3] ?? 0) + 1;
      } else {
        result.push([i, line, column, 1]);
      }
    }
    return result;
  }
}
