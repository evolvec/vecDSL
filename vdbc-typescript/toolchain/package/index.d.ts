// Types of @vecdsl/toolchain (index.js).
/** What the build recorded in toolchain.json (the same type as the platform packages' `manifest`). */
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
/** The platform packages, by `${process.platform}-${process.arch}`. */
export const PLATFORMS: Readonly<Record<string, string>>;

export class ToolchainPackageError extends Error {
  readonly code: "VECDSL_TOOLCHAIN_UNSUPPORTED" | "VECDSL_TOOLCHAIN_MISSING" | "VECDSL_TOOLCHAIN_VERSION";
}

/** The platform package a machine needs, or null when there is none. */
export function packageName(platform?: string, arch?: string): string | null;
/** The command that starts `vecdsl serve` on the bundled runtime of this machine; throws ToolchainPackageError. */
export function serveCommand(options?: { cds?: boolean }): string[];

export interface Installed {
  readonly package: string;
  readonly version: string;
  readonly root: string;
  readonly java: string;
  readonly jar: string;
  readonly index: string;
  readonly manifest: ToolchainManifest;
}
/** What is installed for this machine, or null when nothing usable is. */
export function resolve(): Installed | null;
