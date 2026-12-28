#!/usr/bin/env bash
# Uploads the files of a release to a registry, in an order in which no package comes before one that it needs. A file
# that the registry has already is left out, so the command can be repeated after an error or a limit.
#   bash ci/publish_first.sh pypi FOLDER     needs twine; asks for the API token, which is stored nowhere
#   bash ci/publish_first.sh npm FOLDER      after `npm login`; npm asks for the second factor
# FOLDER holds the files of the release: gh release download TAG --dir FOLDER. Only the maintainer runs this: for the
# first version of a package (RELEASING.md says why). publish.yml uses the npm part.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

[ $# -eq 2 ] || { echo "usage: bash ci/publish_first.sh pypi|npm FOLDER" >&2; exit 2; }
registry=$1
# names without a folder from here on: tar and npm read C:/... in another way
cd "$2" || exit 1
sha256sum --check --quiet SHA256SUMS || { echo "a file does not have its checksum: download again" >&2; exit 1; }
mapfile -t files < <("$PYTHON" "$(native "$ROOT/ci/release_files.py")" order "$registry" . | tr -d '\r')
[ "${#files[@]}" -gt 0 ] || { echo "no file for $registry in $2" >&2; exit 1; }

case $registry in
pypi)
	export TWINE_USERNAME=__token__ TWINE_NON_INTERACTIVE=1
	[ -n "${TWINE_PASSWORD:-}" ] || { read -rsp "API token of PyPI: " TWINE_PASSWORD && export TWINE_PASSWORD && echo; }
	declare -A project_files=()
	projects=()
	for file in "${files[@]}"; do
		project=${file%%-[0-9]*}
		[ -n "${project_files[$project]:-}" ] || projects+=("$project")
		project_files[$project]+="$file"$'\n'
	done
	for project in "${projects[@]}"; do
		mapfile -t of_project < <(printf '%s' "${project_files[$project]}")
		"$PYTHON" -m twine upload --disable-progress-bar --skip-existing "${of_project[@]}" ||
			{ echo "stopped at $project. After \"Too many new projects created\" run the same command 24 hours later" >&2; exit 1; }
	done
	;;
npm)
	for file in "${files[@]}"; do
		name=$(tar -xzOf "$file" package/package.json | node -p 'const p = JSON.parse(require("fs").readFileSync(0)); p.name + "@" + p.version')
		if [ "$(npm view "$name" version 2> /dev/null)" = "${name##*@}" ]; then
			echo "$name is there already"
		else
			npm publish --access public "./$file"
			echo "$name published"
		fi
	done
	;;
*)
	echo "unknown registry: $registry" >&2
	exit 2
	;;
esac
