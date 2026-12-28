// The coverage index files the core ships, byte for byte as the toolchain's runtime bundle holds them (D10, SPEC 7.2,
// item 4). Every construct answer of the core comes from these files and from nothing else. Each file records the
// COVERAGE.md it was built from (`source`) and that file's SHA-256 (`sourceSha256`); the SHA-256 of the index file
// itself is what the toolchain reports in `initialize`, so the core can prove that it and the toolchain read the same
// index. The files live in the package's `index/` folder (beside `dist/`), written by vdbc-typescript/tools/sync_index.mjs.
import { createHash } from "node:crypto";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

export interface Row {
  readonly vendor: string;
  readonly construct: string;
  readonly status: string;
  readonly pending: string;
  readonly reason: string | null;
  readonly reference: string | null;
  readonly calls: Readonly<Record<string, string>>;
}

export interface Index {
  readonly vendor: string;
  readonly source: string;
  readonly sourceSha256: string;
  readonly fileSha256: string;
  readonly rows: readonly Row[];
  readonly byConstruct: ReadonlyMap<string, Row>;
}

/** The folder of the shipped index files: `<package>/index`. */
export const INDEX_DIR = fileURLToPath(new URL("../index/", import.meta.url));

const CACHE = new Map<string, Index>();
let VENDORS: string[] | null = null;

/** The vendor ids with an index file, in name order. */
export function vendors(): string[] {
  if (VENDORS === null) {
    VENDORS = readdirSync(INDEX_DIR).filter((name) => name.endsWith(".json")).map((name) => name.slice(0, -5)).sort();
  }
  return [...VENDORS];
}

/** Overlay: a folder of index files that replaces the shipped ones of the vendors it holds, for the TCK's synthetic coverage index fixtures (VC002 without a pending row); the toolchain reads the same variable, so both still read the same bytes. Leave it unset. */
export const OVERLAY_ENV = "VECDSL_COVERAGE_INDEX_OVERLAY";

export function fileBytes(vendor: string): Buffer {
  const overlay = process.env[OVERLAY_ENV];
  if (overlay && existsSync(join(overlay, `${vendor}.json`))) return readFileSync(join(overlay, `${vendor}.json`));
  return readFileSync(`${INDEX_DIR}${vendor}.json`);
}

function text(value: unknown): string | null {
  return value === null || value === undefined ? null : String(value);
}

/** The index of a vendor, or null when the core ships none. */
export function load(vendor: string): Index | null {
  const cached = CACHE.get(vendor);
  if (cached) return cached;
  if (!vendors().includes(vendor)) return null;
  const data = fileBytes(vendor);
  const document = JSON.parse(data.toString("utf8")) as {
    vendor: string; source: string; sourceSha256: string; constructs: Record<string, unknown>[];
  };
  const rows: Row[] = document.constructs.map((entry) => {
    const calls: Record<string, string> = {};
    for (const [key, value] of Object.entries((entry.calls ?? {}) as Record<string, unknown>)) {
      if (value !== null && value !== undefined) calls[key] = String(value);
    }
    return {
      vendor, construct: String(entry.construct), status: String(entry.status), pending: String(entry.pending),
      reason: text(entry.reason), reference: text(entry.reference), calls,
    };
  });
  const byConstruct = new Map<string, Row>();
  for (const row of rows) byConstruct.set(row.construct, row);
  const index: Index = {
    vendor: String(document.vendor), source: String(document.source), sourceSha256: String(document.sourceSha256),
    fileSha256: createHash("sha256").update(data).digest("hex"), rows, byConstruct,
  };
  CACHE.set(vendor, index);
  return index;
}
