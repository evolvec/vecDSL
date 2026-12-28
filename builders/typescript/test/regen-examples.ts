// Writes examples/samples/<sample>.ts with ir2builder (style short) from the samples' IR through `vecdsl serve`.
//   npm run regen-examples
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { toSource } from "@vecdsl/builder/ir2builder";
import { EXAMPLES, exampleTitle, jarPath, parseSamples, Toolchain } from "./toolchain.js";

const jar = jarPath();
if (jar === null) throw new Error("set VECDSL_CLI_JAR to vecdsl-cli.jar");
const toolchain = new Toolchain(jar);
try {
  const parsed = await parseSamples(toolchain);
  mkdirSync(EXAMPLES, { recursive: true });
  for (const [name, p] of parsed) {
    writeFileSync(join(EXAMPLES, `${name}.ts`), toSource(p.ir, { style: "short", title: exampleTitle(name) }), "utf8");
  }
  console.log(`examples written: ${parsed.size}`);
} finally {
  await toolchain.close();
}
