"""Ask each firmware's compiler about std::atomic_uint using the app's actual flags."""
import json
from pathlib import Path
import shlex
import subprocess
import sys

if len(sys.argv) < 2:
    raise SystemExit("Usage: python3 Examples/Bench/atomics.py BUILD_DIR ...")

for build in map(Path, sys.argv[1:]):
    commands = json.loads((build / "compile_commands.json").read_text())
    app = next(item for item in commands if item["file"].endswith("/main/main.cpp"))
    cmd = shlex.split(app["command"])
    flags = cmd[:cmd.index("-o")]
    # First verify the property is available. Then identify which assertion
    # holds. A compiler invocation failure must never count as a negative.
    def test(predicate):
        cpp = '#include <atomic>\nstatic_assert(' + predicate + ', "BENCH_ASSERT");\n'
        return subprocess.run(flags + ["-x", "c++", "-fsyntax-only", "-"], input=cpp,
                              text=True, cwd=app["directory"], capture_output=True)

    prop = "std::atomic_uint::is_always_lock_free"
    yes, no = test(prop), test("!" + prop)
    good, bad = (yes, no) if yes.returncode == 0 else (no, yes)
    if good.returncode or not bad.returncode or "BENCH_ASSERT" not in bad.stderr:
        raise SystemExit("Indeterminate probe\n" + yes.stderr + no.stderr)
    print(build, Path(cmd[0]).name, prop, yes.returncode == 0)
