#!/usr/bin/env bash
# Branch protection of main and the merge settings (vdbc/DECISIONS.md D37), with the GitHub CLI.
#
#   bash .github/governance/protect_main.sh                 read only: GET the repository and main's protection,
#                                                           build the payload from the workflows, print the plan
#   bash .github/governance/protect_main.sh --apply         path A: PUT the protection, PATCH the merge settings,
#                                                           GET again and print what GitHub holds
#   options: --repo OWNER/NAME (default: $GH_REPO, else the origin remote), --host HOST (default github.com)
#
# Path A needs a plan with protected branches for this repository: every public repository, or a private one with
# GitHub Pro/Team. On a private repository of GitHub Free the GET answers 403 ("Upgrade to GitHub Pro or make this
# repository public"): then the script prints PATH B and installs the pre-push hook instead (D37 path B). Run it again
# after a pull request adds a CI job: the required checks are built from the workflows each time.
# Needs: gh (logged in with admin rights on the repository), git, python. Writes only ci/.work/governance/.
set -u -o pipefail
unset MSYS_NO_PATHCONV
cd "$(git rev-parse --show-toplevel)" || exit 1

apply=0
repo="${GH_REPO:-}"
host="${GH_HOST:-github.com}"
while [ $# -gt 0 ]; do
	case "$1" in
		--apply) apply=1 ;;
		--repo) repo="$2"; shift ;;
		--host) host="$2"; shift ;;
		*) echo "protect_main: unknown argument $1"; exit 2 ;;
	esac
	shift
done
say() { echo "[$(date +%H:%M:%S)] $*"; }
fail() { say "FAILED: $*"; exit 1; }
PY=python; command -v python > /dev/null 2>&1 || PY=python3
W=ci/.work/governance
mkdir -p "$W"

if [ -z "$repo" ]; then
	url=$(git remote get-url origin) || fail "no origin remote; pass --repo OWNER/NAME"
	repo=$(printf '%s\n' "$url" | sed -E 's#^(https://[^/]+/|git@[^:]+:|ssh://git@[^/]+/)##; s#\.git$##')
fi
case "$repo" in */*) ;; *) fail "cannot read OWNER/NAME from the origin remote ($repo); pass --repo" ;; esac
export GH_HOST="$host"
gh auth status --hostname "$host" > "$W/auth.txt" 2>&1 || { cat "$W/auth.txt"; fail "gh is not logged in to $host (gh auth login)"; }
say "repository: $repo on $host"

gh api --method GET "repos/$repo" --jq '"visibility " + .visibility + ", owner " + .owner.type + ", default branch " + .default_branch + ", admin " + (.permissions.admin|tostring)' > "$W/repo.txt" 2>&1 ||
	{ cat "$W/repo.txt"; fail "GET repos/$repo"; }
say "$(cat "$W/repo.txt")"
grep -q 'admin true' "$W/repo.txt" || fail "the logged-in account has no admin rights on $repo"
visibility=$(sed -E 's/^visibility ([a-z]+),.*/\1/' "$W/repo.txt")

state=unknown
if gh api --method GET "repos/$repo/branches/main/protection" > "$W/protection-before.json" 2> "$W/protection-before.err"; then
	state=protected
elif grep -qi 'Branch not protected' "$W/protection-before.json" "$W/protection-before.err"; then
	state=unprotected
elif grep -qiE 'Upgrade to GitHub Pro|make this repository public' "$W/protection-before.json" "$W/protection-before.err"; then
	state=unavailable
else
	cat "$W/protection-before.err"; fail "GET repos/$repo/branches/main/protection"
fi
say "main: $state"

"$PY" .github/governance/required_checks.py --payload > "$W/protection.json" || fail "required_checks.py --payload"
"$PY" .github/governance/required_checks.py --check "$W/protection.json" | tail -n 1 || fail "the payload differs from the workflows"
n=$(grep -c '"context"' "$W/protection.json")
say "payload: $W/protection.json: $n required checks, strict, enforce_admins, pull request with 0 approvals, linear history, no force push, no deletion, conversations resolved"

if [ "$state" = unavailable ]; then
	say "PATH B: protected branches are not available for this $visibility repository on its plan (D37)."
	say "  main is guarded by the pre-push hook and by the main-guard job of .github/workflows/governance.yml;"
	say "  path A applies when the repository is public (evolvec/vecDSL) or on GitHub Pro."
	if [ "$apply" = 1 ]; then bash .github/governance/install_hooks.sh || fail "install_hooks.sh"; fi
	say "done (path B)"
	exit 0
fi
if [ "$apply" = 0 ]; then
	say "read only: nothing changed. Path A applies with --apply."
	exit 0
fi

gh api --method PUT "repos/$repo/branches/main/protection" -H "Accept: application/vnd.github+json" \
	--input "$W/protection.json" > "$W/protection-put.json" 2> "$W/protection-put.err" ||
	{ cat "$W/protection-put.err"; fail "PUT repos/$repo/branches/main/protection"; }
say "PUT protection: done"
gh api --method PATCH "repos/$repo" -F allow_merge_commit=false -F allow_squash_merge=false -F allow_rebase_merge=true \
	-F delete_branch_on_merge=true -F allow_update_branch=true \
	--jq '"merge commit " + (.allow_merge_commit|tostring) + ", squash " + (.allow_squash_merge|tostring) + ", rebase " + (.allow_rebase_merge|tostring) + ", delete branch on merge " + (.delete_branch_on_merge|tostring)' \
	> "$W/settings.txt" 2>&1 || { cat "$W/settings.txt"; fail "PATCH repos/$repo (merge settings)"; }
say "merge settings: $(cat "$W/settings.txt")"
if [ "$visibility" = public ]; then
	gh api --method PUT "repos/$repo/private-vulnerability-reporting" > "$W/pvr.txt" 2>&1 &&
		say "private vulnerability reporting: enabled" || say "private vulnerability reporting: not enabled ($(head -c 200 "$W/pvr.txt"))"
	printf '%s\n' '{"security_and_analysis":{"secret_scanning":{"status":"enabled"},"secret_scanning_push_protection":{"status":"enabled"}}}' > "$W/security.json"
	gh api --method PATCH "repos/$repo" --input "$W/security.json" --jq '"secret scanning " + .security_and_analysis.secret_scanning.status + ", push protection " + .security_and_analysis.secret_scanning_push_protection.status' > "$W/security.txt" 2>&1 &&
		say "$(cat "$W/security.txt")" || say "secret scanning: not changed ($(head -c 200 "$W/security.txt"))"
fi

gh api --method GET "repos/$repo/branches/main/protection" \
	--jq '"strict " + (.required_status_checks.strict|tostring) + ", checks " + (.required_status_checks.checks|length|tostring) + ", enforce_admins " + (.enforce_admins.enabled|tostring) + ", linear " + (.required_linear_history.enabled|tostring) + ", force pushes " + (.allow_force_pushes.enabled|tostring) + ", deletions " + (.allow_deletions.enabled|tostring) + ", approvals " + (.required_pull_request_reviews.required_approving_review_count|tostring) + ", conversations " + (.required_conversation_resolution.enabled|tostring)' \
	> "$W/protection-after.txt" 2>&1 || { cat "$W/protection-after.txt"; fail "GET after PUT"; }
say "GitHub holds: $(cat "$W/protection-after.txt")"
bash .github/governance/install_hooks.sh || fail "install_hooks.sh"
say "done (path A)"
