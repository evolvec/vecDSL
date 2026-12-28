// A stand-in for `vecdsl serve` in the bridge tests: JSON-RPC 2.0, one message per line. The mode (argv[2]) varies how
// it answers: "crlf" ends every line with CRLF and writes a blank line and an answer to another id first; "garbage"
// answers `prepare` with a line that is not JSON; "silent" never answers; "exit" exits during `prepare`; "protocol2"
// speaks protocol 2.
import { createInterface } from "node:readline";
const mode = process.argv[2] ?? "plain";
const end = mode === "crlf" ? "\r\n" : "\n";
const write = (value) => process.stdout.write(JSON.stringify(value) + end);
const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
for await (const line of lines) {
  if (!line.trim()) continue;
  const message = JSON.parse(line);
  if (mode === "silent") continue;
  if (message.method === "initialize") {
    write({ jsonrpc: "2.0", id: message.id, result: { protocol: mode === "protocol2" ? "2" : "1", toolchain: "fake", build: "sha256:0", language: "1.1", ir: { writes: ["1.1"], reads: ["1.0", "1.1"] }, targets: [] } });
    continue;
  }
  if (message.method === "prepare") {
    if (mode === "exit") process.exit(3);
    if (mode === "garbage") { process.stdout.write("this is not JSON" + end); continue; }
    if (mode === "crlf") {
      process.stdout.write(end);
      write({ jsonrpc: "2.0", id: 9999, result: { stale: true } });
    }
    write({ jsonrpc: "2.0", id: message.id, result: { echo: message.params ?? null, id: message.id } });
    continue;
  }
  if (message.method === "fail") {
    write({ jsonrpc: "2.0", id: message.id, error: { code: -32000, message: "Toolchain failure: generation failed", data: { code: "VI000" } } });
    continue;
  }
  if (message.method === "shutdown") {
    write({ jsonrpc: "2.0", id: message.id, result: null });
    process.exit(0);
  }
  write({ jsonrpc: "2.0", id: message.id, error: { code: -32601, message: "Method not found" } });
}
