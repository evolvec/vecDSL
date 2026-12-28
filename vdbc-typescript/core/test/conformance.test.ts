// The conformance of @vecdsl/driver to its contract, vdbc/api/typescript/vdbc.d.ts: compiled with
// tsc --strict (tsconfig.test.json) and run by node:test. Every name vdbc.d.ts exports is checked here:
//
// - types and interfaces the implementation exports as they are declared: equal in both directions;
// - interfaces the implementation renders as classes (Connection, PreparedStatement, ...): the class's instances are
//   assignable to the declared interface (the classes add internal members, so the reverse does not hold);
// - classes: the implementation's class is assignable to the declared class type, and its instances to the declared
//   instance type;
// - functions and the constant: the implementation is assignable to the declared type; the declared function is
//   assignable to the implementation's type where the result is not one of the classes above, and otherwise every
//   argument list the declaration accepts is accepted by the implementation;
// - ExecutionEntry holds the implementation's VdbcError, whose class adds internal members, so it is checked in one
//   direction; `parameter` is declared since the amendment (D29) (with `ToolchainOptions.jar`, the
//   detached `prepareIr` and `VendorDriver.runtime()`), checked below.
import assert from "node:assert/strict";
import { test } from "node:test";
import type * as Declared from "../../../vdbc/api/typescript/vdbc.js";
import * as Impl from "@vecdsl/driver";

type Same<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
type Assignable<A, B> = [A] extends [B] ? true : false;

// ---------------------------------------------------------------- types: both directions
export const sameBatchResult: Same<Impl.BatchResult, Declared.BatchResult> = true;
export const sameCandidateHit: Same<Impl.CandidateHit, Declared.CandidateHit> = true;
export const sameCollectionInfo: Same<Impl.CollectionInfo, Declared.CollectionInfo> = true;
export const sameColumnInfo: Same<Impl.ColumnInfo, Declared.ColumnInfo> = true;
export const sameConnectOptions: Same<Impl.ConnectOptions, Declared.ConnectOptions> = true;
export const sameCountResult: Same<Impl.CountResult, Declared.CountResult> = true;
export const sameCoverageRow: Same<Impl.CoverageRow, Declared.CoverageRow> = true;
export const sameCoverageSummary: Same<Impl.CoverageSummary, Declared.CoverageSummary> = true;
export const sameDescriptor: Same<Impl.Descriptor, Declared.Descriptor> = true;
export const sameDoneResult: Same<Impl.DoneResult, Declared.DoneResult> = true;
export const sameDriverFeatures: Same<Impl.DriverFeatures, Declared.DriverFeatures> = true;
export const sameExecuteOptions: Same<Impl.ExecuteOptions, Declared.ExecuteOptions> = true;
export const sameExecutionContext: Same<Impl.ExecutionContext, Declared.ExecutionContext> = true;
export const sameGroup: Same<Impl.Group, Declared.Group> = true;
export const sameHit: Same<Impl.Hit, Declared.Hit> = true;
export const sameListener: Same<Impl.Listener, Declared.Listener> = true;
export const sameParameterInfo: Same<Impl.ParameterInfo, Declared.ParameterInfo> = true;
export const samePrepareOptions: Same<Impl.PrepareOptions, Declared.PrepareOptions> = true;
export const sameProgramReport: Same<Impl.ProgramReport, Declared.ProgramReport> = true;
export const sameProvenanceEntry: Same<Impl.ProvenanceEntry, Declared.ProvenanceEntry> = true;
export const sameRowsResult: Same<Impl.RowsResult, Declared.RowsResult> = true;
export const sameScoreInfo: Same<Impl.ScoreInfo, Declared.ScoreInfo> = true;
export const sameSdkInfo: Same<Impl.SdkInfo, Declared.SdkInfo> = true;
export const sameSession: Same<Impl.Session, Declared.Session> = true;
export const sameSkippedResult: Same<Impl.SkippedResult, Declared.SkippedResult> = true;
export const sameSourceRange: Same<Impl.SourceRange, Declared.SourceRange> = true;
export const sameSparseVector: Same<Impl.SparseVector, Declared.SparseVector> = true;
export const sameStatementInfo: Same<Impl.StatementInfo, Declared.StatementInfo> = true;
export const sameStatementPlan: Same<Impl.StatementPlan, Declared.StatementPlan> = true;
export const sameStatementReport: Same<Impl.StatementReport, Declared.StatementReport> = true;
export const sameValueResult: Same<Impl.ValueResult, Declared.ValueResult> = true;
export const sameVdbcEvent: Same<Impl.VdbcEvent, Declared.VdbcEvent> = true;
export const sameVendorDetail: Same<Impl.VendorDetail, Declared.VendorDetail> = true;
export const sameVendorDriver: Same<Impl.VendorDriver, Declared.VendorDriver> = true;
export const sameVendorFailure: Same<Impl.VendorFailure, Declared.VendorFailure> = true;
export const sameVersions: Same<Impl.Versions, Declared.Versions> = true;
export const sameConcealedPolicy: Same<Impl.ConcealedPolicy, Declared.ConcealedPolicy> = true;
export const sameConformance: Same<Impl.Conformance, Declared.Conformance> = true;
export const sameCoverageStatus: Same<Impl.CoverageStatus, Declared.CoverageStatus> = true;
export const sameErrorCategory: Same<Impl.ErrorCategory, Declared.ErrorCategory> = true;
export const sameHost: Same<Impl.Host, Declared.Host> = true;
export const sameJsonValue: Same<Impl.JsonValue, Declared.JsonValue> = true;
export const sameOnError: Same<Impl.OnError, Declared.OnError> = true;
export const sameParamType: Same<Impl.ParamType, Declared.ParamType> = true;
export const sameParameterValue: Same<Impl.ParameterValue, Declared.ParameterValue> = true;
export const samePending: Same<Impl.Pending, Declared.Pending> = true;
export const sameRawResult: Same<Impl.RawResult, Declared.RawResult> = true;
export const sameResultKind: Same<Impl.ResultKind, Declared.ResultKind> = true;
export const sameSeverity: Same<Impl.Severity, Declared.Severity> = true;
export const sameStatementResult: Same<Impl.StatementResult, Declared.StatementResult> = true;
export const sameStatementSelector: Same<Impl.StatementSelector, Declared.StatementSelector> = true;

// ---------------------------------------------------------------- interfaces rendered as classes: implementation to declaration
export const assignableCapabilities: Assignable<Impl.Capabilities, Declared.Capabilities> = true;
export const assignableConnection: Assignable<Impl.Connection, Declared.Connection> = true;
export const assignableDiagnostic: Assignable<Impl.Diagnostic, Declared.Diagnostic> = true;
export const assignableDriver: Assignable<Impl.Driver, Declared.Driver> = true;
export const assignableExecutionResult: Assignable<Impl.ExecutionResult, Declared.ExecutionResult> = true;
export const assignablePreparedProgram: Assignable<Impl.PreparedProgram, Declared.PreparedProgram> = true;
export const assignablePreparedStatement: Assignable<Impl.PreparedStatement, Declared.PreparedStatement> = true;
export const assignableResultSet: Assignable<Impl.ResultSet, Declared.ResultSet> = true;
export const assignableToolchainOptions: Assignable<Impl.ToolchainOptions, Declared.ToolchainOptions> = true;

export const assignableExecutionEntry: Assignable<Impl.ExecutionEntry, Declared.ExecutionEntry> = true;

// ---------------------------------------------------------------- classes
export const classVdbcError: typeof Declared.VdbcError = Impl.VdbcError;
export const instanceVdbcError: Assignable<InstanceType<typeof Impl.VdbcError>, InstanceType<typeof Declared.VdbcError>> = true;
export const classPrepareError: typeof Declared.PrepareError = Impl.PrepareError;
export const instancePrepareError: Assignable<InstanceType<typeof Impl.PrepareError>, InstanceType<typeof Declared.PrepareError>> = true;
export const classCapabilityError: typeof Declared.CapabilityError = Impl.CapabilityError;
export const instanceCapabilityError: Assignable<InstanceType<typeof Impl.CapabilityError>, InstanceType<typeof Declared.CapabilityError>> = true;
export const classBindingError: typeof Declared.BindingError = Impl.BindingError;
export const instanceBindingError: Assignable<InstanceType<typeof Impl.BindingError>, InstanceType<typeof Declared.BindingError>> = true;
export const classVendorError: typeof Declared.VendorError = Impl.VendorError;
export const instanceVendorError: Assignable<InstanceType<typeof Impl.VendorError>, InstanceType<typeof Declared.VendorError>> = true;
export const classConnectionError: typeof Declared.ConnectionError = Impl.ConnectionError;
export const instanceConnectionError: Assignable<InstanceType<typeof Impl.ConnectionError>, InstanceType<typeof Declared.ConnectionError>> = true;
export const classTimeoutError: typeof Declared.TimeoutError = Impl.TimeoutError;
export const instanceTimeoutError: Assignable<InstanceType<typeof Impl.TimeoutError>, InstanceType<typeof Declared.TimeoutError>> = true;
export const classStateError: typeof Declared.StateError = Impl.StateError;
export const instanceStateError: Assignable<InstanceType<typeof Impl.StateError>, InstanceType<typeof Declared.StateError>> = true;
export const classInternalError: typeof Declared.InternalError = Impl.InternalError;
export const instanceInternalError: Assignable<InstanceType<typeof Impl.InternalError>, InstanceType<typeof Declared.InternalError>> = true;
export const classExecutionError: typeof Declared.ExecutionError = Impl.ExecutionError;
export const instanceExecutionError: Assignable<InstanceType<typeof Impl.ExecutionError>, InstanceType<typeof Declared.ExecutionError>> = true;
export const classRuntimeRefusal: typeof Declared.RuntimeRefusal = Impl.RuntimeRefusal;
export const instanceRuntimeRefusal: Assignable<InstanceType<typeof Impl.RuntimeRefusal>, InstanceType<typeof Declared.RuntimeRefusal>> = true;

// ---------------------------------------------------------------- functions and the constant: both directions
export const functionaddListener: typeof Declared.addListener = Impl.addListener;
export const reverseaddListener: Assignable<typeof Declared.addListener, typeof Impl.addListener> = true;
export const functioncapabilities: typeof Declared.capabilities = Impl.capabilities;
export const parameterscapabilities: Assignable<Parameters<typeof Declared.capabilities>, Parameters<typeof Impl.capabilities>> = true;
export const functionconnect: typeof Declared.connect = Impl.connect;
export const parametersconnect: Assignable<Parameters<typeof Declared.connect>, Parameters<typeof Impl.connect>> = true;
export const functiondriver: typeof Declared.driver = Impl.driver;
export const parametersdriver: Assignable<Parameters<typeof Declared.driver>, Parameters<typeof Impl.driver>> = true;
export const functiondriverError: typeof Declared.driverError = Impl.driverError;
export const parametersdriverError: Assignable<Parameters<typeof Declared.driverError>, Parameters<typeof Impl.driverError>> = true;
export const functiondriverFeatures: typeof Declared.driverFeatures = Impl.driverFeatures;
export const reversedriverFeatures: Assignable<typeof Declared.driverFeatures, typeof Impl.driverFeatures> = true;
export const functiondrivers: typeof Declared.drivers = Impl.drivers;
export const parametersdrivers: Assignable<Parameters<typeof Declared.drivers>, Parameters<typeof Impl.drivers>> = true;
export const functionprepare: typeof Declared.prepare = Impl.prepare;
export const parametersprepare: Assignable<Parameters<typeof Declared.prepare>, Parameters<typeof Impl.prepare>> = true;
export const functionregisterDriver: typeof Declared.registerDriver = Impl.registerDriver;
export const reverseregisterDriver: Assignable<typeof Declared.registerDriver, typeof Impl.registerDriver> = true;
export const functionsdkInfo: typeof Declared.sdkInfo = Impl.sdkInfo;
export const reversesdkInfo: Assignable<typeof Declared.sdkInfo, typeof Impl.sdkInfo> = true;
export const functionwrap: typeof Declared.wrap = Impl.wrap;
export const parameterswrap: Assignable<Parameters<typeof Declared.wrap>, Parameters<typeof Impl.wrap>> = true;
export const versionConstant: typeof Declared.VDBC_VERSION = Impl.VDBC_VERSION;

// ---------------------------------------------------------------- the amendment (D29)
export const sameRuntimeLibrary: Same<Impl.RuntimeLibrary, Declared.RuntimeLibrary> = true;
export const sameRuntimeSupport: Same<Impl.RuntimeSupport, Declared.RuntimeSupport> = true;
export const functionprepareIr: typeof Declared.prepareIr = Impl.prepareIr;
export const parametersprepareIr: Assignable<Parameters<typeof Declared.prepareIr>, Parameters<typeof Impl.prepareIr>> = true;
export const toolchainJar: Same<Impl.ToolchainOptions["jar"], Declared.ToolchainOptions["jar"]> = true;
export const errorParameter: Same<InstanceType<typeof Impl.VdbcError>["parameter"], InstanceType<typeof Declared.VdbcError>["parameter"]> = true;
export const driverRuntime: Same<NonNullable<Impl.CoreVendorDriver["runtime"]>, NonNullable<Declared.VendorDriver["runtime"]>> = true;

test("vdbc.d.ts: every declared value exists in the implementation", () => {
  const values = [Impl.VdbcError, Impl.PrepareError, Impl.CapabilityError, Impl.BindingError, Impl.VendorError, Impl.ConnectionError, Impl.TimeoutError, Impl.StateError, Impl.InternalError, Impl.ExecutionError, Impl.RuntimeRefusal, Impl.addListener, Impl.capabilities, Impl.connect, Impl.driver, Impl.driverError, Impl.driverFeatures, Impl.drivers, Impl.prepare, Impl.registerDriver, Impl.sdkInfo, Impl.wrap, Impl.prepareIr];
  for (const value of values) assert.equal(typeof value, "function");
  assert.equal(Impl.VDBC_VERSION, "0.1");
});

