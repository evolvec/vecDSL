// The test-support entry @vecdsl/driver/testing: it gives the tests of drivers the toolchain bridge
// without @vecdsl/driver/internal, and it is the same bridge the core uses.
import assert from "node:assert/strict";
import { test } from "node:test";
import { BRIDGE } from "@vecdsl/driver/testing";
import { BRIDGE as INTERNAL_BRIDGE } from "@vecdsl/driver/internal";

test("@vecdsl/driver/testing exports the core's toolchain bridge and nothing else", async () => {
  const testing = await import("@vecdsl/driver/testing");
  assert.deepEqual(Object.keys(testing).sort(), ["BRIDGE"]);
  assert.equal(BRIDGE, INTERNAL_BRIDGE);
  assert.equal(typeof BRIDGE.shutdown, "function");
  await BRIDGE.shutdown();
});
