// Types of @vecdsl/toolchain-<platform>-<arch> (index.js).

/** What the build recorded in toolchain.json. */
export interface ToolchainManifest {
  readonly schema: 1;
  readonly package: string;
  readonly version: string;
  readonly platform: string;
  readonly arch: string;
  readonly jar: { readonly path: string; readonly sha256: string; readonly bytes: number };
  readonly runtime: {
    readonly path: string;
    readonly vendor: string;
    readonly version: string;
    readonly modules: readonly string[];
    /** "default": the image carries its default CDS archive, and serveCommand() adds the AppCDS options. */
    readonly cds: "default" | "none";
    readonly removed: readonly string[];
  };
  readonly index: { readonly path: string; readonly files: number; readonly sha256sums: string };
  readonly license: string;
  readonly build: { readonly host: string; readonly checks: readonly string[] };
}

export const VERSION: string;
export const manifest: ToolchainManifest;
/** The package's folder. */
export const root: string;
export function javaPath(): string;
export function jarPath(): string;
export function indexDir(): string;
export function archivePath(): string;
/** The command that starts `vecdsl serve` on the bundled runtime. */
export function serveCommand(options?: { cds?: boolean }): string[];
