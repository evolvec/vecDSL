// Signature dump of a TypeScript declaration file (D36): one element per exported declaration and per
// member, printed without comments and with whitespace collapsed, so a dump changes only when a declaration does.
// Usage: node dump_ts.mjs <file.d.ts> [<spi marker text>] ; prints JSON on standard output.
// The TypeScript compiler is resolved from VECDSL_TS_MODULE (a folder that holds node_modules/typescript), else from
// this folder, else from the current working directory. Only the parser and the printer are used, no type checker.
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
let ts = null;
for (const base of [process.env.VECDSL_TS_MODULE, here, process.cwd()]) {
  if (!base) continue;
  try {
    ts = createRequire(path.join(base, "noop.js"))("typescript");
    break;
  } catch {
    // try the next base
  }
}
if (ts === null) {
  console.error("dump_ts: the typescript package was not found "
    + "(npm ci --prefix vdbc/api/check, or set VECDSL_TS_MODULE)");
  process.exit(2);
}

const file = process.argv[2];
const marker = process.argv[3] ?? "";
const text = readFileSync(file, "utf8").replace(/\r\n/g, "\n");
const source = ts.createSourceFile(file, text, ts.ScriptTarget.ES2022, true, ts.ScriptKind.TS);
const printer = ts.createPrinter({ removeComments: true, newLine: ts.NewLineKind.LineFeed });
const markerAt = marker ? text.indexOf(marker) : -1;

const print = (node) => printer.printNode(ts.EmitHint.Unspecified, node, source).replace(/\s+/g, " ").trim();
const section = (node) => (markerAt >= 0 && node.getStart(source) > markerAt ? "spi" : "api");
const exported = (node) => (ts.getCombinedModifierFlags(node) & ts.ModifierFlags.Export) !== 0;

function literalsOf(type) {
  if (!type) return null;
  const parts = ts.isUnionTypeNode(type) ? type.types : [type];
  const values = [];
  for (const part of parts) {
    if (ts.isLiteralTypeNode(part)) values.push(print(part));
    else return null;
  }
  return values.sort();
}

function paramsOf(parameters) {
  return parameters.map((p) => ({
    name: print(p.name),
    type: p.type ? print(p.type) : "any",
    optional: Boolean(p.questionToken || p.initializer || p.dotDotDotToken),
  }));
}

function memberName(member) {
  if (ts.isConstructorDeclaration(member) || ts.isConstructSignatureDeclaration(member)) return "constructor";
  if (ts.isCallSignatureDeclaration(member)) return "()";
  if (ts.isIndexSignatureDeclaration(member)) return "[index]";
  return member.name ? print(member.name) : "?";
}

const elements = {};
function put(key, value) {
  if (elements[key]) {
    // overloads: one element whose signature lists every overload in source order
    elements[key].sig += " | " + value.sig;
    elements[key].params = null;
    elements[key].returns = null;
  } else {
    elements[key] = value;
  }
}

function members(owner, list, sect) {
  for (const member of list) {
    if (member.modifiers && member.modifiers.some((m) => m.kind === ts.SyntaxKind.PrivateKeyword)) continue;
    const name = memberName(member);
    let params = null;
    let returns = null;
    let literals = null;
    if (member.parameters) {
      params = paramsOf(member.parameters);
      returns = member.type ? print(member.type) : null;
    } else if (member.type && ts.isFunctionTypeNode(member.type)) {
      params = paramsOf(member.type.parameters);
      returns = print(member.type.type);
    } else if (member.type) {
      literals = literalsOf(member.type);
    }
    put(`${owner}.${name}`, {
      kind: "member",
      section: sect,
      sig: print(member),
      optional: Boolean(member.questionToken),
      params,
      returns,
      literals,
    });
  }
}

function header(node, word) {
  const parts = [word, node.name ? print(node.name) : "default"];
  if (node.typeParameters) parts.push("<" + node.typeParameters.map(print).join(", ") + ">");
  for (const clause of node.heritageClauses ?? []) parts.push(print(clause));
  return parts.join(" ");
}

for (const statement of source.statements) {
  if (!exported(statement)) continue;
  const sect = section(statement);
  if (ts.isInterfaceDeclaration(statement)) {
    const name = print(statement.name);
    put(name, { kind: "interface", section: sect, sig: header(statement, "interface") });
    members(name, statement.members, sect);
  } else if (ts.isClassDeclaration(statement)) {
    const name = statement.name ? print(statement.name) : "default";
    put(name, { kind: "class", section: sect, sig: header(statement, "class") });
    members(name, statement.members, sect);
  } else if (ts.isTypeAliasDeclaration(statement)) {
    const name = print(statement.name);
    put(name, { kind: "type", section: sect, sig: print(statement), literals: literalsOf(statement.type) });
  } else if (ts.isFunctionDeclaration(statement)) {
    const name = statement.name ? print(statement.name) : "default";
    put(name, {
      kind: "function", section: sect, sig: print(statement),
      params: paramsOf(statement.parameters), returns: statement.type ? print(statement.type) : null,
    });
  } else if (ts.isVariableStatement(statement)) {
    for (const declaration of statement.declarationList.declarations) {
      const name = print(declaration.name);
      put(name, {
        kind: "const", section: sect, sig: print(declaration),
        literals: literalsOf(declaration.type),
      });
    }
  } else if (ts.isEnumDeclaration(statement)) {
    const name = print(statement.name);
    put(name, {
      kind: "enum", section: sect, sig: `enum ${name}`,
      literals: statement.members.map((m) => print(m)).sort(),
    });
  } else if (ts.isExportDeclaration(statement)) {
    put(`export:${print(statement)}`, { kind: "reexport", section: sect, sig: print(statement) });
  }
}

process.stdout.write(JSON.stringify(elements) + "\n");
