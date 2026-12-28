// @vecdsl/driver/internal: the parts of the core that the TCK adapter, the tools and the tests reach, as the Python
// adapter reaches vecdsl._toolchain and vecdsl._cache. Not part of the VDBC API; it may change in any release.
export { BRIDGE, Toolchain, ToolchainFailure, resolveCommand, javaMajor, type Answer, type Served, type Settings } from "./toolchain.js";
export * as cache from "./cache.js";
export * as coverage from "./coverage.js";
export * as ir from "./ir.js";
export { LoadFailure, readRun, toCommonJs } from "./load.js";
export { emit, eventJson, globalListeners, stringify, SESSION } from "./events.js";
export { applyCoreOptions, coreConnection, typeOk, inRange, binary32Value, type Prepared } from "./core.js";
export { checkRead, integerFields, wholeValue, type WideIntegers } from "./whole.js";
