// Builds and packs every publishable package of the TypeScript host except the toolchain packages, in publish order: the
// core, on which the others depend, then the drivers, the tag and the builder. Writes the tarballs and publish-order.txt,
// one file name per line, into the output folder. Publishes nothing.
//   node vdbc-typescript/tools/pack_all.mjs OUT        (from the repository root)
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../..", import.meta.url));
if (process.argv.length !== 3) {
  console.error("usage: node vdbc-typescript/tools/pack_all.mjs OUT");
  process.exit(2);
}
const out = resolve(process.argv[2]);
mkdirSync(out, { recursive: true });

const drivers = readdirSync(join(root, "vdbc-typescript/drivers"), { withFileTypes: true })
  .filter((entry) => entry.isDirectory() && entry.name !== "tools" && entry.name !== "node_modules")
  .map((entry) => `vdbc-typescript/drivers/${entry.name}`)
  .sort();
const packages = ["vdbc-typescript/core", ...drivers, "vdbc-typescript/tag", "builders/typescript"];

// npm is a script on Windows, which Node starts only through a shell; every argument is fixed or a path of this repository
const npm = (folder, ...args) => execFileSync("npm", args, { cwd: join(root, folder), encoding: "utf8", shell: process.platform === "win32",
  stdio: ["ignore", "pipe", "inherit"] });

const quoted = (path) => (process.platform === "win32" ? `"${path}"` : path);

const order = [];
for (const folder of packages) {
  const manifest = JSON.parse(readFileSync(join(root, folder, "package.json"), "utf8"));
  npm(folder, "ci", "--no-audit", "--no-fund");
  npm(folder, "run", "build");
  const [packed] = JSON.parse(npm(folder, "pack", "--json", "--ignore-scripts", "--pack-destination", quoted(out)));
  if (packed.version !== manifest.version || !packed.files.some((file) => file.path.startsWith("dist/"))) {
    throw new Error(`${manifest.name}: the tarball has no built files`);
  }
  order.push(packed.filename);
  console.log(`${manifest.name} ${manifest.version}: ${packed.filename}, ${packed.files.length} files`);
}
writeFileSync(join(out, "publish-order.txt"), order.join("\n") + "\n");
console.log(`${order.length} packages in ${out}`);
