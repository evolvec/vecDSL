// The content-addressed module cache and the ahead-of-time directory (SPEC 3.1, items 3 and 4; D1, D24). A port of
// vdbc-python/core/src/vecdsl/_cache.py with the same on-disk format: the folder name is the SHA-256 of the five key
// parts (IR hash, target, host, toolchain version, build) joined by line feeds; the folder holds the generated files at
// their paths, `vecdsl-manifest.json` (the toolchain's manifest) and `vecdsl-refusals.json` (the refusals the toolchain
// found), both written as JSON with an indent of one space. The format is host neutral: the Python and TypeScript cores
// can share one cache directory, and their folders never collide because the host is a key part.
import { createHash } from "node:crypto";
import {
  existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, renameSync, rmSync, statSync, writeFileSync,
} from "node:fs";
import { homedir, tmpdir } from "node:os";
import { dirname, join } from "node:path";

export const MANIFEST = "vecdsl-manifest.json";
export const REFUSALS = "vecdsl-refusals.json";

type Json = null | boolean | number | string | Json[] | { [key: string]: Json };
export type Manifest = { [key: string]: Json };
export type Refusal = { [key: string]: Json };

const LITERAL = String.raw`("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')`;
export const REFUSAL = new RegExp(String.raw`\brt\.unsupported\(\s*` + LITERAL + String.raw`\s*,\s*` + LITERAL + String.raw`\s*\)`, "g");
/** A method of the generated program class: `  async <name>(...) {` at the class's indentation. */
const METHOD = /^ {2}(?:async\s+)?([A-Za-z_$][\w$]*)\s*\(/;
/** The support libraries a generated TypeScript program imports: its vendor's runtime and the shared result-shape module. */
export const RUNTIME_FILE = /^vecdsl(?:[A-Z][A-Za-z0-9]*Runtime|Shapes)\.ts$/;

export class Key {
  constructor(readonly irHash: string, readonly target: string, readonly lang: string, readonly toolchain: string,
    /** The toolchain's build identity; empty for a toolchain that does not report one. */
    readonly build = "") {}

  folderName(): string {
    const parts = [this.irHash, this.target, this.lang, this.toolchain, ...(this.build ? [this.build] : [])];
    return createHash("sha256").update(parts.join("\n"), "utf8").digest("hex");
  }

  matches(manifest: Manifest): boolean {
    return manifest.irHash === this.irHash && manifest.target === this.target && manifest.lang === this.lang
      && manifest.toolchain === this.toolchain;
  }
}

export interface Module {
  readonly folder: string;
  readonly manifest: Manifest;
  readonly refusals: Refusal[];
  /** "cache", "aot" or "toolchain". */
  readonly origin: "cache" | "aot" | "toolchain";
}

/** The per-user cache directory of the host (the same folder the Python core uses). */
export function defaultDir(): string {
  if (process.platform === "win32") {
    const base = process.env.LOCALAPPDATA || join(homedir(), "AppData", "Local");
    return join(base, "vecdsl", "Cache", "modules");
  }
  if (process.platform === "darwin") return join(homedir(), "Library", "Caches", "vecdsl", "modules");
  const base = process.env.XDG_CACHE_HOME || join(homedir(), ".cache");
  return join(base, "vecdsl", "modules");
}

function sha256(data: Buffer | string): string {
  return createHash("sha256").update(data).digest("hex");
}

function manifestFiles(manifest: Manifest): { path: string; sha256: string }[] {
  const files = Array.isArray(manifest.files) ? manifest.files : [];
  return files.map((entry) => {
    const object = (entry ?? {}) as { [key: string]: Json };
    return { path: String(object.path), sha256: String(object.sha256) };
  });
}

export { manifestFiles };

/** The manifest of a folder when it matches the key and every file has the SHA-256 the manifest records. */
export function verified(folder: string, key: Key): Manifest | null {
  let manifest: unknown;
  try {
    manifest = JSON.parse(readFileSync(join(folder, MANIFEST), "utf8"));
  } catch {
    return null;
  }
  if (typeof manifest !== "object" || manifest === null || Array.isArray(manifest)) return null;
  const value = manifest as Manifest;
  if (!key.matches(value)) return null;
  for (const entry of manifestFiles(value)) {
    try {
      if (sha256(readFileSync(join(folder, entry.path))) !== entry.sha256) return null;
    } catch {
      return null;
    }
  }
  return value;
}

export function lookup(cacheDir: string, key: Key): Module | null {
  const folder = join(cacheDir, key.folderName());
  const manifest = verified(folder, key);
  if (manifest === null) return null;
  let refusals: unknown;
  try {
    refusals = JSON.parse(readFileSync(join(folder, REFUSALS), "utf8"));
  } catch {
    return null;
  }
  return { folder, manifest, refusals: Array.isArray(refusals) ? refusals as Refusal[] : [], origin: "cache" };
}

/** Remove a cached module's folder (a module that failed a check after it was found). */
export function drop(module: Module): void {
  rmSync(module.folder, { recursive: true, force: true });
}

/** Write a module into the cache (atomically: a complete folder or none) and return it. */
export function store(cacheDir: string, key: Key, files: { path: string; content: string }[], manifest: Manifest,
  refusals: Refusal[]): Module {
  mkdirSync(cacheDir, { recursive: true });
  const final = join(cacheDir, key.folderName());
  const staging = mkdtempSync(join(cacheDir, ".partial-"));
  try {
    for (const entry of files) {
      const path = join(staging, entry.path);
      mkdirSync(dirname(path), { recursive: true });
      writeFileSync(path, Buffer.from(entry.content, "utf8"));
    }
    writeFileSync(join(staging, MANIFEST), JSON.stringify(manifest, null, 1), "utf8");
    writeFileSync(join(staging, REFUSALS), JSON.stringify(refusals, null, 1), "utf8");
    try {
      renameSync(staging, final);
    } catch {
      // Another process stored the same key first; its folder is equivalent.
      rmSync(staging, { recursive: true, force: true });
    }
  } catch (error) {
    rmSync(staging, { recursive: true, force: true });
    throw error;
  }
  const module = lookup(cacheDir, key);
  if (module === null) return { folder: final, manifest, refusals, origin: "toolchain" };
  return { ...module, origin: "toolchain" };
}

/** The program files of a generated TypeScript module: the `.ts` files that are not its support libraries. */
export function programFiles(manifest: Manifest): string[] {
  return manifestFiles(manifest).map((e) => e.path)
    .filter((path) => path.endsWith(".ts") && !RUNTIME_FILE.test(path.slice(path.lastIndexOf("/") + 1)));
}

function unquote(literal: string): string {
  try {
    return String(JSON.parse('"' + literal.slice(1, -1).replace(/\\'/g, "'") + '"'));
  } catch {
    return literal.slice(1, -1);
  }
}

/** Refusal calls in the program files of an ahead-of-time module, attributed to the statement whose generated method (a
 * method named after the statement's label) contains them. */
export function scanRefusals(folder: string, manifest: Manifest, vendor: string, labels: (string | null)[]): Refusal[] {
  const found: Refusal[] = [];
  for (const path of programFiles(manifest)) {
    let current: string | null = null;
    const lines = readFileSync(join(folder, path), "utf8").split(/\r?\n/);
    lines.forEach((line, position) => {
      const method = METHOD.exec(line);
      if (method) current = method[1] as string;
      for (const call of line.matchAll(REFUSAL)) {
        const feature = unquote(call[2] as string);
        const index = current !== null && labels.includes(current) ? labels.indexOf(current) : null;
        found.push({
          statement: index !== null ? current : null, index, vendor: unquote(call[1] as string) || vendor, feature,
          message: `${feature} is not supported for target ${vendor}`, path, line: position + 1,
        });
      }
    });
  }
  return found;
}

function* manifestsUnder(folder: string): Generator<string> {
  let entries: string[];
  try {
    entries = readdirSync(folder).sort();
  } catch {
    return;
  }
  for (const name of entries) {
    const path = join(folder, name);
    let isDir = false;
    try { isDir = statSync(path).isDirectory(); } catch { continue; }
    if (isDir) yield* manifestsUnder(path);
    else if (name === MANIFEST) yield path;
  }
}

/** A module of the ahead-of-time directory whose manifest matches the key and whose files are intact. */
export function lookupAot(aotDir: string, key: Key): [string, Manifest] | null {
  if (!existsSync(aotDir)) return null;
  for (const path of manifestsUnder(aotDir)) {
    const folder = dirname(path);
    const manifest = verified(folder, key);
    if (manifest !== null) return [folder, manifest];
  }
  return null;
}

export function fallbackDir(): string {
  return join(tmpdir(), "vecdsl-modules");
}
