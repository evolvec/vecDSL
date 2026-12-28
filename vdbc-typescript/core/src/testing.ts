// @vecdsl/driver/testing: what the tests of a driver or an application need from the core, and nothing else: the
// toolchain bridge, so that a test process ends the `vecdsl serve` child it started (`await BRIDGE.shutdown()` in an
// `after` hook). Not part of the VDBC API; it may change in any release. The tests of the drivers import it instead
// of @vecdsl/driver/internal, which stays for the core's own tests, the TCK adapter and the tools.
export { BRIDGE } from "./toolchain.js";
