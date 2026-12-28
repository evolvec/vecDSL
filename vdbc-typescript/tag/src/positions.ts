// Where an interpolation `${...}` of the `vecdsl` tag may stand (vecdsl-lint/EMBEDDING.md, section "The vecdsl tag").
//
// The tag binds every interpolation as a parameter. A parameter reference `$name` is a `Literal` of the vecDSL grammar
// (rule ParamRef), so an interpolation is allowed exactly where the grammar takes a Literal: after a comparison or text
// operator of a filter, after `query vector` and the other query modes, inside the value lists `ids [...]`,
// `positive [...]`, `negative [...]` and any list literal in a value position, after the `:` of a record field, after
// `=` of a vendor extension or a collection property, and after the few keywords whose argument is a Literal. Anywhere
// else (a name, a reference, a keyword, a number the grammar wants as INT, a string, a comment, the program header) it
// would splice text into the program, which the tag never does: that is VL001, raised when the tag runs.
//
// The rules are lexical, decided on the token before the interpolation and a small state (the open brackets, whether a
// filter (`where`, a boost's `when`, or the condition of `within F ( ... )`) is open in the current statement, a pending `between`, a `decay` clause, the declaration a `default`
// belongs to). They are checked against the toolchain's parser over the repository's programs by tools/oracle.mjs
// (every position where `$p` parses is a value position here, and the other way round); the golden result is
// vecdsl-lint/fixtures/tag/positions.json, which vecdsl-lint's Python port of these rules reads too.

/** The character that stands for an interpolation while the template is scanned (a private-use code point). */
export const SLOT = "";

export type TokenKind = "word" | "string" | "number" | "punct" | "slot";

export interface Token {
  readonly kind: TokenKind;
  readonly text: string;
  /** Offset in the joined text (template chunks joined by SLOT). */
  readonly start: number;
  readonly end: number;
  /** For kind "slot": the index of the interpolation (0-based). */
  readonly slot: number;
}

/** Why an interpolation is refused; null when it is a value position. */
export type Refusal =
  | "string" | "comment" | "joined" | "header" | "position";

export interface SlotVerdict {
  readonly slot: number;
  /** Offset of the SLOT character in the joined text. */
  readonly offset: number;
  readonly refusal: Refusal | null;
  /** The token before the interpolation (for messages), or null at the start. */
  readonly after: string | null;
}

export interface Analysis {
  readonly tokens: readonly Token[];
  readonly verdicts: readonly SlotVerdict[];
  /** Offset in the joined text where generated `param` declarations go (before the first statement). */
  readonly declarationOffset: number;
  /** Words of the text, to avoid generated names that clash with a name the program uses. */
  readonly words: ReadonlySet<string>;
}

const WORD = /\^?[A-Za-z_][A-Za-z0-9_]*(?:-[A-Za-z0-9_]+)*/y;
const NUMBER = /[0-9]+(?:\.[0-9]+)?/y;
const NAME_CHAR = /[A-Za-z0-9_]/;

/** Statement keywords of the grammar (every `Labeled '<keyword>'`): a new statement resets the statement state. */
export const STATEMENT_KEYWORDS: ReadonlySet<string> = new Set([
  "alter", "await-index", "batch-query", "bulk-import", "clone", "compact", "count", "create", "delete", "describe",
  "distance-matrix", "drop", "drop-snapshot", "flush", "generate", "get", "hybrid-search", "insert", "list", "load",
  "migrate-embeddings", "rebuild-index", "recommend", "refresh", "release", "restore", "sample", "scroll", "search",
  "snapshot", "swap-alias", "transaction", "truncate", "update", "upsert", "vector-search",
]);

/** EComparisonOp and ETextOp: a Literal follows them inside a filter. */
export const FILTER_OPERATORS: ReadonlySet<string> = new Set([
  "eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "like", "prefix", "contains", "contains_any", "contains_all",
  "match", "match_all_terms", "match_any_term", "phrase", "fuzzy", "wildcard", "regex", "contains_text",
]);

/** EQueryInputMode: `query <mode> Literal`. */
export const QUERY_MODES: ReadonlySet<string> = new Set(["vector", "sparse_vector", "multi_vector", "text", "id", "image"]);

/** Keywords whose argument is a Literal wherever they occur. */
export const LITERAL_KEYWORDS: ReadonlySet<string> = new Set([
  "as-of", "single-prompt", "grouped-task", "from-param", "target", "context", "vs", "example", "origin", "scale",
  "between",
]);

/** Keywords that open a list whose items are Literals. */
export const VALUE_LIST_KEYWORDS: ReadonlySet<string> = new Set(["ids", "positive", "negative"]);

/** `<kind>-limit NAME TYPE = INT`: the one `=` followed by an INT rather than a Literal outside the header. */
const LIMIT_KEYWORDS: ReadonlySet<string> = new Set(["cluster-limit", "collection-limit", "field-limit"]);

/** Header keywords (rule Script) and the shape of their arguments. */
const HEADER_STRING_KEYWORDS: ReadonlySet<string> = new Set(["version", "description", "created", "modified"]);

interface Frame {
  readonly bracket: "[" | "{" | "(";
  /** A list literal in a value position, or a list of Literals (ids, positive, negative). */
  readonly values: boolean;
  /** `values [ ... ]`: the items are record literals. */
  readonly records: boolean;
  /** `{ field: Literal, ... }`: a record literal. */
  readonly record: boolean;
  /** The condition of `within F ( ... )`: a filter that ends with the bracket. */
  readonly filter?: boolean;
}

/** Tokenizes the joined text and decides each interpolation. */
export function analyze(joined: string): Analysis {
  const tokens: Token[] = [];
  const early: Map<number, Refusal> = new Map();
  const words = new Set<string>();
  let slot = 0;
  let i = 0;
  const n = joined.length;
  while (i < n) {
    const c = joined[i] as string;
    if (c === " " || c === "\t" || c === "\r" || c === "\n" || c === "\f") { i++; continue; }
    if (c === "/" && joined[i + 1] === "/") {
      let j = i + 2;
      while (j < n && joined[j] !== "\n") { if (joined[j] === SLOT) early.set(slot++, "comment"); j++; }
      i = j;
      continue;
    }
    if (c === "/" && joined[i + 1] === "*") {
      let j = i + 2;
      while (j < n && !(joined[j] === "*" && joined[j + 1] === "/")) { if (joined[j] === SLOT) early.set(slot++, "comment"); j++; }
      i = Math.min(n, j + 2);
      continue;
    }
    if (c === "\"" || c === "'") {
      let j = i + 1;
      while (j < n && joined[j] !== c) {
        if (joined[j] === SLOT) early.set(slot++, "string");
        if (joined[j] === "\\" && j + 1 < n) { j++; if (joined[j] === SLOT) early.set(slot++, "string"); }
        j++;
      }
      j = Math.min(n, j + 1);
      tokens.push({ kind: "string", text: joined.slice(i, j), start: i, end: j, slot: -1 });
      i = j;
      continue;
    }
    if (c === SLOT) {
      const before = i > 0 ? joined[i - 1] as string : "";
      const after = i + 1 < n ? joined[i + 1] as string : "";
      if (NAME_CHAR.test(before) || "$^.-".includes(before) && before !== "" || NAME_CHAR.test(after) || after === "."
        || after === SLOT) {
        early.set(slot, "joined");
      }
      tokens.push({ kind: "slot", text: SLOT, start: i, end: i + 1, slot: slot++ });
      i++;
      continue;
    }
    WORD.lastIndex = i;
    const word = WORD.exec(joined);
    if (word !== null) {
      tokens.push({ kind: "word", text: word[0], start: i, end: i + word[0].length, slot: -1 });
      words.add(word[0].startsWith("^") ? word[0].slice(1) : word[0]);
      i += word[0].length;
      continue;
    }
    NUMBER.lastIndex = i;
    const number = NUMBER.exec(joined);
    if (number !== null) {
      tokens.push({ kind: "number", text: number[0], start: i, end: i + number[0].length, slot: -1 });
      i += number[0].length;
      continue;
    }
    tokens.push({ kind: "punct", text: c, start: i, end: i + 1, slot: -1 });
    i++;
  }

  const headerEnd = headerLength(tokens);
  const declarationOffset = headerEnd < tokens.length ? (tokens[headerEnd] as Token).start : n;

  const verdicts: SlotVerdict[] = [];
  const stack: Frame[] = [];
  let inFilter = false;
  let between = false;
  let decay = false;
  let declaration: "field" | "partition" | null = null;

  const valueAt = (k: number): boolean => {
    const p = tokens[k - 1];
    if (p === undefined) return false;
    const top = stack[stack.length - 1];
    if (p.kind === "punct") {
      if (p.text === "=") {
        const kw = tokens[k - 4];
        return !(kw !== undefined && kw.kind === "word" && LIMIT_KEYWORDS.has(kw.text));
      }
      if (p.text === "[" || p.text === ",") return top !== undefined && top.bracket === "[" && top.values;
      if (p.text === ":") return top !== undefined && top.bracket === "{" && top.record;
      return false;
    }
    if (p.kind !== "word") return false;
    const w = p.text;
    // `length gt 3` compares an array's length with an INT
    if ((inFilter || stack.some((frame) => frame.filter)) && FILTER_OPERATORS.has(w)) return tokens[k - 2]?.text !== "length";
    if (w === "to") return between;
    if (QUERY_MODES.has(w) && tokens[k - 2]?.text === "query") return true;
    if (LITERAL_KEYWORDS.has(w)) return true;
    if (w === "offset") return decay;
    if (w === "default") return declaration === "field";
    return false;
  };

  for (let k = 0; k < tokens.length; k++) {
    const t = tokens[k] as Token;
    if (between && tokens[k - 2]?.text === "to") between = false;
    if (t.kind === "slot") {
      const refusal: Refusal | null = early.get(t.slot) ?? (k < headerEnd ? "header" : valueAt(k) ? null : "position");
      verdicts.push({ slot: t.slot, offset: t.start, refusal, after: tokens[k - 1]?.text ?? null });
      continue;
    }
    if (t.kind === "word") {
      if (STATEMENT_KEYWORDS.has(t.text) && k >= headerEnd) {
        inFilter = false; between = false; decay = false; declaration = null;
      }
      if (t.text === "where" || t.text === "when") inFilter = true;
      else if (t.text === "between") between = true;
      else if (t.text === "decay") decay = true;
      else if (t.text === "field" || t.text === "vector-field") declaration = "field";
      else if (t.text === "partition") declaration = "partition";
      continue;
    }
    if (t.kind === "punct") {
      if (t.text === "[") {
        const p = tokens[k - 1];
        const listKeyword = p !== undefined && p.kind === "word" && VALUE_LIST_KEYWORDS.has(p.text);
        stack.push({ bracket: "[", values: listKeyword || valueAt(k), records: p?.text === "values", record: false });
      } else if (t.text === "{") {
        const p = tokens[k - 1];
        const top = stack[stack.length - 1];
        const record = p?.text === "set"
          || (top !== undefined && top.bracket === "[" && top.records && (p?.text === "[" || p?.text === ","));
        stack.push({ bracket: "{", values: false, records: false, record });
      } else if (t.text === "(") {
        stack.push({ bracket: "(", values: false, records: false, record: false, filter: opensScope(tokens, k) });
      } else if (t.text === "]" || t.text === "}" || t.text === ")") {
        stack.pop();
      }
    }
  }
  // interpolations inside strings and comments have no token: add them in order
  for (const [index, refusal] of early) {
    if (!verdicts.some((v) => v.slot === index)) {
      verdicts.push({ slot: index, offset: slotOffset(joined, index), refusal, after: null });
    }
  }
  verdicts.sort((a, b) => a.slot - b.slot);
  return { tokens, verdicts, declarationOffset, words };
}

/** Whether the bracket at k opens the condition of `within FIELD [collapse KIND [collapse-k N]] ( ... )`. */
function opensScope(tokens: readonly Token[], k: number): boolean {
  return [2, 4, 6].some((back) => tokens[k - back]?.kind === "word" && tokens[k - back]?.text === "within");
}

function slotOffset(joined: string, index: number): number {
  let seen = -1;
  for (let i = 0; i < joined.length; i++) {
    if (joined[i] === SLOT && ++seen === index) return i;
  }
  return joined.length;
}

/**
 * The number of tokens of the program header (rule Script up to the parameters): `script NAME`, then `targets [...]`,
 * `version`, `language`, `description`, `created`, `modified`, `hint`, `provenance`, and `param` declarations with their
 * defaults. Every token from this index on belongs to a statement.
 */
export function headerLength(tokens: readonly Token[]): number {
  let k = 0;
  const at = (j: number): Token | undefined => tokens[j];
  if (at(k)?.text !== "script") return 0;
  k += 2;
  for (;;) {
    const t = at(k);
    if (t === undefined || t.kind !== "word") return k;
    if (t.text === "targets") { k = skipGroup(tokens, k + 1); continue; }
    if (HEADER_STRING_KEYWORDS.has(t.text) || t.text === "language") { k += 2; continue; }
    if (t.text === "hint") { k += 4; continue; }
    if (t.text === "provenance") {
      k += 7;
      if (at(k)?.text === "model-hash") k += 2;
      continue;
    }
    if (t.text === "param") {
      k += 4;
      if (at(k)?.text === "=") k = skipLiteral(tokens, k + 1);
      continue;
    }
    return k;
  }
}

/** Skips a bracketed group starting at index k (which holds the opening bracket); returns the index after it. */
function skipGroup(tokens: readonly Token[], k: number): number {
  let depth = 0;
  for (let j = k; j < tokens.length; j++) {
    const t = (tokens[j] as Token).text;
    if (t === "[" || t === "{" || t === "(") depth++;
    else if (t === "]" || t === "}" || t === ")") { depth--; if (depth === 0) return j + 1; }
    else if (depth === 0) return j;
  }
  return tokens.length;
}

/** Skips one Literal (a list, `sparse {...}`, `env("V")`, `$name`, a signed number or a single token). */
function skipLiteral(tokens: readonly Token[], k: number): number {
  const t = tokens[k];
  if (t === undefined) return k;
  if (t.text === "[") return skipGroup(tokens, k);
  if (t.text === "sparse" || t.text === "env") return skipGroup(tokens, k + 1);
  if (t.text === "$" || t.text === "-") return k + 2;
  return k + 1;
}
