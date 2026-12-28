#!/usr/bin/env bash
# Job "workflow-check": no workflow gives a secret to code from a fork. pull_request_target never
# checks out the pull request's head; a secret appears only in a manual or scheduled workflow, in a job with a protected
# environment that runs only on main; the plain credentials of the local service containers are the test-only values
# that ci/README.md lists. The unit tests of the check run first.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

status=0
"$PYTHON" -I "$ROOT/ci/test_workflow_check.py" > "$WORK/workflow-check-tests.txt" 2>&1 || status=$?
tail -n 3 "$WORK/workflow-check-tests.txt"
expect "test_workflow_check.py exit status" "$status" 0
status=0
"$PYTHON" -I "$ROOT/ci/workflow_check.py" --root "$(native "$ROOT")" > "$WORK/workflow-check.txt" 2>&1 || status=$?
cat "$WORK/workflow-check.txt"
expect "workflow check exit status" "$status" 0

finish
