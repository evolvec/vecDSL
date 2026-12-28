#!/usr/bin/env bash
# Job "count-audit": every count of ci/expected.env that is a function of the folders (samples,
# conformance programs, TCK cases at level Core and Execute per target, JAVA_EQUALITY) is derived from the folders by
# ci/count_audit.py and compared with the file. The audit never writes ci/expected.env. The unit tests of the audit
# run first. shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

status=0
"$PYTHON" -I "$ROOT/ci/test_count_audit.py" > "$WORK/count-audit-tests.txt" 2>&1 || status=$?
tail -n 3 "$WORK/count-audit-tests.txt"
expect "test_count_audit.py exit status" "$status" 0
status=0
"$PYTHON" -I "$ROOT/ci/count_audit.py" --root "$(native "$ROOT")" > "$WORK/count-audit.txt" 2>&1 || status=$?
cat "$WORK/count-audit.txt"
expect "count audit: counts of ci/expected.env equal to the folders (exit status)" "$status" 0

finish
