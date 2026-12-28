// @vecdsl/driver: the VDBC 0.1 core for TypeScript (vdbc/SPEC.md; the contract is vdbc/api/typescript/vdbc.d.ts).
import "./guard.js";

export type * from "./api.js";
export {
  Capabilities, Connection, CORE_VERSION, Driver, ExecutionResult, PreparedProgram, PreparedStatement, ResultSet,
  VDBC_VERSION, VECDSL_RANGE, capabilities, connect, coreConnection as _coreConnection, driver, drivers, prepare, prepareIr,
  registerDriver, unregisterDriver as _unregisterDriver, wrap, type CoreVendorDriver, type ToolchainOptions,
} from "./core.js";
export {
  BindingError, CapabilityError, ConnectionError, Diagnostic, ExecutionError, InternalError, PrepareError, StateError,
  TimeoutError, VdbcError, VendorError,
} from "./errors.js";
export { addListener, JsonLinesRecorder, RECORDER_FORMAT, type Event } from "./events.js";
export { RuntimeRefusal, driverFeatures, driverError, kindOf, sdkInfo } from "./spi.js";
export type { RuntimeLibrary, RuntimeSupport } from "./load.js";
