#!/usr/bin/env node
// vecdsl-ir2builder (TypeScript): an IR document to a TypeScript builder module. See ir2builder.ts.
import { readFileSync, writeFileSync } from "node:fs";
import { toSource } from "./ir2builder.js";

function main(argv: string[]): number {
  let input: string | undefined;
  let output: string | undefined;
  let style: "short" | "nodes" = "short";
  let variable = "program";
  let title: string | undefined;
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i] as string;
    if (arg === "-o" || arg === "--output") output = argv[++i];
    else if (arg === "--style") {
      const value = argv[++i];
      if (value !== "short" && value !== "nodes") {
        process.stderr.write("ir2builder: --style is short or nodes\n");
        return 2;
      }
      style = value;
    } else if (arg === "--name") variable = argv[++i] ?? variable;
    else if (arg === "--title") title = argv[++i];
    else input = arg;
  }
  if (input === undefined) {
    process.stderr.write("usage: vecdsl-ir2builder <document.json|-> [-o file.ts] [--style short|nodes] "
      + "[--name program] [--title text]\n");
    return 2;
  }
  const text = readFileSync(input === "-" ? 0 : input, "utf8");
  let source: string;
  try {
    source = toSource(JSON.parse(text), { style, variable, ...(title === undefined ? {} : { title }) });
  } catch (error) {
    process.stderr.write(`ir2builder: ${(error as Error).message}\n`);
    return 1;
  }
  if (output !== undefined) writeFileSync(output, source, "utf8");
  else process.stdout.write(source);
  return 0;
}

process.exitCode = main(process.argv.slice(2));
