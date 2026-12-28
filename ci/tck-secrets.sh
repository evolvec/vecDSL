#!/usr/bin/env bash
# Job "tck-secrets": no recording under vdbc-tck/expected holds the value of a secret
# variable of the environment or the fixed MinIO test secret. Prints file names and counts only. Run it
# also in a shell that holds the credentials the recordings were made with.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

status=0
"$PYTHON" -I "$ROOT/ci/test_tck_secrets.py" > "$WORK/tck-secrets-tests.txt" 2>&1 || status=$?
tail -n 3 "$WORK/tck-secrets-tests.txt"
expect "test_tck_secrets.py exit status" "$status" 0
status=0
"$PYTHON" -I "$ROOT/ci/tck_secrets.py" --root "$(native "$ROOT")" > "$WORK/tck-secrets.txt" 2>&1 || status=$?
cat "$WORK/tck-secrets.txt"
expect "tck secret check exit status" "$status" 0

finish
