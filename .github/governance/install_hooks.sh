#!/usr/bin/env bash
# Installs the repository's git hooks for this clone (D37): git reads them from .github/governance/hooks.
#   bash .github/governance/install_hooks.sh            install
#   bash .github/governance/install_hooks.sh --check    report whether they are installed, change nothing
set -u
cd "$(git rev-parse --show-toplevel)" || exit 1
want=".github/governance/hooks"
have=$(git config --get core.hooksPath || true)
if [ "${1:-}" = "--check" ]; then
	if [ "$have" = "$want" ]; then echo "hooks: installed (core.hooksPath=$want)"; exit 0; fi
	echo "hooks: NOT installed (core.hooksPath=${have:-unset}); run: bash .github/governance/install_hooks.sh"
	exit 1
fi
[ -f "$want/pre-push" ] || { echo "hooks: $want/pre-push is missing: FAILED"; exit 1; }
if [ -n "$have" ] && [ "$have" != "$want" ]; then
	echo "hooks: core.hooksPath was $have; it becomes $want (the old value is printed here, nothing else changed)"
fi
git config core.hooksPath "$want" || { echo "hooks: git config failed: FAILED"; exit 1; }
chmod +x "$want/pre-push" 2>/dev/null || true
echo "hooks: installed (core.hooksPath=$want): pre-push refuses rewrites of main, merge commits and direct pushes"
