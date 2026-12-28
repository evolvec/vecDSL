#!/usr/bin/env bash
# Job "windows-core" of .github/workflows/windows.yml, first step (decision D35): the platform contract of
# docs/internals/platforms.md on the real operating system. Each section runs a rule's safe form and requires it to work here; on
# Windows it also runs the unsafe form once and prints what it did ("info"), so the premise of each lint rule is
# visible in the log of the platform it is about. Then bash -n of every shell script of the repository. Needs bash,
# Python 3.10 or later, Java 21 and curl; no network, no server. Runs the same way on Linux, macOS and Git Bash.
# shellcheck source=lib.sh
source "$(dirname "$0")/lib.sh"

windows=0
command -v cygpath > /dev/null 2>&1 && windows=1
echo "platform: $(uname -s), Git Bash: $windows, bash $BASH_VERSION, Python: $PYTHON ($("$PYTHON" -V 2>&1))"
smoke="$WORK/platform smoke"   # a space on purpose (rule P1c)
rm -rf "$smoke"
mkdir -p "$smoke"
isdir='import os, sys; print(os.path.isdir(sys.argv[1]))'

# P1a: a path handed to Windows Python under MSYS_NO_PATHCONV=1 is native
expect "P1a native path read by Python under MSYS_NO_PATHCONV=1" \
	"$(MSYS_NO_PATHCONV=1 "$PYTHON" -c "$isdir" "$(native "$ROOT/ci")" | tr -d '\r')" "True"
if [ "$windows" = 1 ]; then
	echo "info  P1a premise: the POSIX form $ROOT/ci read by Python under MSYS_NO_PATHCONV=1:" \
		"$(MSYS_NO_PATHCONV=1 "$PYTHON" -c "$isdir" "$ROOT/ci" | tr -d '\r')"  # platform-ok: PL1 shows the premise of the rule
fi

# P1a: the venv idiom of the ci scripts (a wrong one makes venvs under C:\c\Users\...), in a folder with a space
status=0
MSYS_NO_PATHCONV=1 "$PYTHON" -m venv --without-pip "$(native "$smoke/venv")" || status=$?
expect "P1a python -m venv \"\$(native ...)\" under MSYS_NO_PATHCONV=1 exit status" "$status" 0
if [ -x "$smoke/venv/Scripts/python.exe" ]; then vpy="$smoke/venv/Scripts/python.exe"; else vpy="$smoke/venv/bin/python"; fi
expect "P1a P5 the venv's interpreter where the scripts look for it" "$([ -x "$vpy" ] && echo found)" "found"
expect "P1c a venv in a folder with a space runs" "$("$vpy" -c 'print(6 * 7)' | tr -d '\r')" "42"

# P1c: a command line handed to the TCK runner, with a quoted interpreter path that holds a space
status=0
words=$(cd "$ROOT" && "$PYTHON" -c '
import sys
sys.path.insert(0, "vdbc-tck")
import run_tck
for windows in (False, True):
    print(run_tck.split_command(sys.argv[1], windows=windows))
' "\"$(native "$vpy")\" vdbc-tck/tools/python_adapter.py" 2>&1) || status=$?
expect "P1c run_tck.split_command exit status" "$status" 0
expect "P1c run_tck.split_command keeps a quoted path with a space as one word (POSIX, Windows)" \
	"$(grep -c "\['$(native "$vpy")', 'vdbc-tck/tools/python_adapter.py'\]" <<< "$words")" "2"

# P2: Python writes CRLF in text mode on Windows; the tools state newline=
"$PYTHON" -c '
import sys
open(sys.argv[1], "w", encoding="utf-8").write("a\n")                       # platform-ok: PL5 shows the premise
open(sys.argv[2], "w", encoding="utf-8", newline="\n").write("a\n")
' "$(native "$smoke/text-mode.txt")" "$(native "$smoke/newline.txt")"
expect "P2 a write with newline=\"\\n\" is LF here" "$(od -An -tx1 "$smoke/newline.txt" | tr -d ' \n')" "610a"
echo "info  P2 premise: a text-mode write without newline= gives bytes $(od -An -tx1 "$smoke/text-mode.txt" | tr -d ' \n')" \
	"(610a LF, 610d0a CRLF)"

# P2: bash rejects a script with CR line ends (why *.sh and *.env are eol=lf)
printf 'if true; then\r\n  echo ok\r\nfi\r\n' > "$smoke/crlf.sh"
status=0
bash "$smoke/crlf.sh" > /dev/null 2>&1 || status=$?
case "$(uname -s)" in
MINGW* | MSYS* | CYGWIN*)
	# Git for Windows' bash (5.2.37) runs a CRLF script; the linter's rule stays for Linux and CI
	echo "info  P2 premise: bash runs a CRLF script on this platform: $([ "$status" -ne 0 ] && echo refused || echo accepted)" ;;
*) expect "P2 bash refuses a CRLF script" "$([ "$status" -ne 0 ] && echo refused)" "refused" ;;
esac

# P3: curl writes to /dev/null only by redirection
page=$(native "$ROOT/ci/README.md")
case "$page" in /*) url="file://$page" ;; *) url="file:///$page" ;; esac
url=${url// /%20}
status=0
curl -fsS "$url" > /dev/null || status=$?
expect "P3 curl ... > /dev/null exit status" "$status" 0
if [ "$windows" = 1 ]; then
	status=0
	curl -fsS -o /dev/null "$url" 2> /dev/null || status=$?  # platform-ok: PL2 shows the premise of the rule
	echo "info  P3 premise: curl -o /dev/null exit status $status (curl.exe opens /dev/null as a file)"
fi

# P3: an apostrophe inside a ${NAME?message} leaves bash waiting for a quote
printf '%s\n' 'echo "${PLATFORM_SMOKE_UNSET:?export the password used by the script}"' > "$smoke/message-ok.sh"
printf '%s\n' "echo \"\${PLATFORM_SMOKE_UNSET:?export the script's password}\"" > "$smoke/message-bad.sh"  # platform-ok: PL6 the bad form, on purpose
expect "P3 bash -n of a message without an apostrophe" "$(bash -n "$smoke/message-ok.sh" 2>&1 && echo parsed)" "parsed"
status=0
bash -n "$smoke/message-bad.sh" > /dev/null 2>&1 || status=$?
expect "P3 bash -n refuses the apostrophe inside \${NAME:?...}" "$([ "$status" -ne 0 ] && echo refused)" "refused"

# P4: a tree with a read-only file (the JDK's classes.jsa) is removed by rmtree with onexc/onerror
status=0
removed=$("$PYTHON" -c '
import os, shutil, stat, sys
from pathlib import Path
root = Path(sys.argv[1]) / "stage"
for attempt in ("plain", "helper"):
    (root / "runtime" / "server").mkdir(parents=True, exist_ok=True)
    jsa = root / "runtime" / "server" / "classes.jsa"
    jsa.write_bytes(b"x")
    os.chmod(jsa, stat.S_IREAD)
    if attempt == "plain":
        try:
            shutil.rmtree(root)                                              # platform-ok: PL3 shows the premise
            print("info  P4 premise: plain rmtree removed the read-only file")
        except OSError as error:
            print(f"info  P4 premise: plain rmtree failed: {type(error).__name__}")
            os.chmod(jsa, stat.S_IWRITE | stat.S_IREAD)
            shutil.rmtree(root)                                              # platform-ok: PL3 after clearing the flag
        continue
    def clear(function, path, _):
        os.chmod(path, stat.S_IWRITE)
        function(path)
    shutil.rmtree(root, **({"onexc": clear} if sys.version_info >= (3, 12) else {"onerror": clear}))
    print("removed" if not root.exists() else "left")
' "$(native "$smoke")" 2>&1) || status=$?
grep '^info' <<< "$removed" || true
expect "P4 rmtree with onexc/onerror removes a read-only file" "$(tail -n 1 <<< "$removed" | tr -d '\r')" "removed"

# P5: the JVM library folder of the platform
java_home=$(java -XshowSettings:properties -version 2>&1 | sed -n 's/^ *java.home = //p' | tr -d '\r')
[ "$windows" = 1 ] && java_home=$(cygpath -u "$java_home")
if [ "$windows" = 1 ]; then jvm="$java_home/bin/server"; else jvm="$java_home/lib/server"; fi
expect "P5 the JVM folder of this platform ($([ "$windows" = 1 ] && echo bin/server || echo lib/server))" \
	"$([ -d "$jvm" ] && echo present)" "present"

# P5: Python is resolved by lib.sh (the Microsoft Store stub of python3 is skipped)
expect "P5 \$PYTHON is Python 3.10 or later" "$("$PYTHON" -c 'import sys; print(sys.version_info >= (3, 10))' | tr -d '\r')" "True"
if [ "$windows" = 1 ] && command -v python3 > /dev/null 2>&1; then
	echo "info  P5 python3 on the PATH: $(command -v python3) ($(python3 -V 2>&1 | head -n 1 | tr -d '\r'))"  # platform-ok: PL9 shows the premise
fi

# P1d: the longest repository path, against MAX_PATH with this checkout folder
longest=$("$PYTHON" -c '
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import lint_scripts
print(max(len(p) for p in lint_scripts.repo_files(Path(sys.argv[2]))))
' "$(native "$ROOT/ci")" "$(native "$ROOT")" | tr -d '\r')
root_len=$(native "$ROOT" | awk '{ print length($0) }')
expect "P1d the longest repository path is 150 characters or less" "$([ "$longest" -le 150 ] && echo yes)" "yes"
echo "info  P1d longest path $longest characters, checkout folder $root_len, together $((longest + root_len + 1)) of 260"

# bash -n of every shell script of the repository
bad=0
count=0
while IFS= read -r script; do
	count=$((count + 1))
	if ! bash -n "$ROOT/$script" 2> "$smoke/bash-n.txt"; then
		bad=$((bad + 1))
		echo "FAIL  bash -n $script: $(head -n 1 "$smoke/bash-n.txt")"
	fi
done < <(cd "$ROOT" && { git ls-files '*.sh' 2> /dev/null || find . -name '*.sh' -not -path '*/node_modules/*' \
	-not -path './.git/*' -not -path './ci/.work/*' | sed 's|^\./||'; } | LC_ALL=C sort)
expect "bash -n of $count shell scripts: scripts with a syntax error" "$bad" 0

finish
