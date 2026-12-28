/**
 * Canonical JSON and the IR hash as the vecDSL toolchain computes them (vecdsl-cli/PROTOCOL.md, section 5;
 * `Canonical.java`): object keys sorted by Unicode code point, no whitespace, strings with the escapes
 * `\" \\ \b \t \n \f \r` and `\u00XX` (lower-case hex) for the other control characters, numbers as the IR writer
 * writes them: an integral value below 10^15 without a fraction, any other value as Java's `Double.toString` (the
 * shortest decimal of at least two digits that reads back to the same double, `1.0E-5`, `0.001`, `1.5E21`).
 *
 * `programIdentity(document)` is the comparison of the builder TCK: the program without `$norm`, which the toolchain
 * derives (BUILDERS.md, section 6).
 */
import { createHash } from "node:crypto";

/** A number as the IR writer writes it (SEMANTICS N14; Java's `Double.toString` outside the integral range). */
export function number(value: number): string {
  if (!Number.isFinite(value)) throw new RangeError("NaN and infinity have no JSON form");
  if (Number.isInteger(value) && Math.abs(value) < 1e15) return String(value === 0 ? 0 : value);
  const negative = value < 0;
  const x = Math.abs(value);
  // Shortest round-trip digits; Java selects among decimals of length >= 2, so a single digit is widened to the
  // closest two-digit decimal, then trailing zeros are dropped again.
  let exp = x.toExponential();
  let [mantissa, exponentText] = exp.split("e") as [string, string];
  if (!mantissa.includes(".")) {
    exp = x.toExponential(1);
    [mantissa, exponentText] = exp.split("e") as [string, string];
  }
  let digits = mantissa.replace(".", "").replace(/0+$/, "");
  if (digits === "") digits = "0";
  const e = Number(exponentText);
  let text: string;
  if (x >= 1e-3 && x < 1e7) {
    if (e >= 0) {
      const whole = digits.slice(0, e + 1).padEnd(e + 1, "0");
      const fraction = digits.slice(e + 1);
      text = `${whole}.${fraction === "" ? "0" : fraction}`;
    } else {
      text = `0.${"0".repeat(-e - 1)}${digits}`;
    }
  } else {
    text = `${digits[0]}.${digits.length > 1 ? digits.slice(1) : "0"}E${e}`;
  }
  return negative ? `-${text}` : text;
}

function string(value: string): string {
  let out = '"';
  for (const ch of value) {
    const c = ch.codePointAt(0) as number;
    if (ch === '"') out += '\\"';
    else if (ch === "\\") out += "\\\\";
    else if (ch === "\b") out += "\\b";
    else if (ch === "\t") out += "\\t";
    else if (ch === "\n") out += "\\n";
    else if (ch === "\f") out += "\\f";
    else if (ch === "\r") out += "\\r";
    else if (c < 0x20) out += `\\u${c.toString(16).padStart(4, "0")}`;
    else out += ch;
  }
  return out + '"';
}

function compareCodePoints(a: string, b: string): number {
  const x = [...a];
  const y = [...b];
  for (let i = 0; i < Math.min(x.length, y.length); i++) {
    const d = (x[i] as string).codePointAt(0)! - (y[i] as string).codePointAt(0)!;
    if (d !== 0) return d;
  }
  return x.length - y.length;
}

/** Canonical JSON of a JSON value. */
export function canonical(value: unknown): string {
  if (value === null) return "null";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "number") return number(value);
  if (typeof value === "string") return string(value);
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>).filter(([, v]) => v !== undefined);
    entries.sort(([a], [b]) => compareCodePoints(a, b));
    return "{" + entries.map(([k, v]) => string(k) + ":" + canonical(v)).join(",") + "}";
  }
  throw new TypeError(`not JSON: ${typeof value}`);
}

/** The IR hash of an IR document: SHA-256 of the canonical JSON of its `program` (with `$norm` as it is). */
export function irHash(document: { readonly program: unknown }): string {
  return createHash("sha256").update(canonical(document.program), "utf8").digest("hex");
}

/** The value without `$norm` members, recursively. */
export function withoutNorm(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(withoutNorm);
  if (typeof value === "object" && value !== null) {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value)) if (k !== "$norm") out[k] = withoutNorm(v);
    return out;
  }
  return value;
}

/** Canonical JSON of the program without `$norm`: equal for a parsed program and its builder program. */
export function programIdentity(document: { readonly program: unknown }): string {
  return canonical(withoutNorm(document.program));
}
