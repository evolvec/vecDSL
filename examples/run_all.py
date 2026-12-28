"""Run the Python examples and compare what they print with examples/expected. Use --write after a wanted change."""

import subprocess
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
write = "--write" in sys.argv[1:]
failed = 0
for script in sorted((here / "python").glob("*.py")):
    run = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, encoding="utf-8", check=False)
    expected = here / "expected" / f"{script.stem}.txt"
    if write and run.returncode == 0:
        expected.parent.mkdir(exist_ok=True)
        expected.write_text(run.stdout, encoding="utf-8", newline="\n")
    ok = run.returncode == 0 and expected.is_file() and run.stdout == expected.read_text(encoding="utf-8")
    failed += not ok
    print(f"{'ok' if ok else 'FAILED':7} {script.name}")
    if not ok:
        print(run.stdout + run.stderr)
print(f"{failed} failed" if failed else "all examples passed")
sys.exit(1 if failed else 0)
