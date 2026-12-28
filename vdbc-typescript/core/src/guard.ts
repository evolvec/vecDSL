// SPEC 6.3, item 11, and 5, item 7 (D18): the core refuses to load on a host below the minimum, Node 22, rather than
// fail at a later call. Imported first by index.ts.
const NODE_MIN = 22;
const major = Number(process.versions.node.split(".")[0]);
if (!(major >= NODE_MIN)) {
  throw new Error(`@vecdsl/driver requires Node ${NODE_MIN} or later (VDBC 0.1 minimum host version); this is Node `
    + process.versions.node);
}
export {};
