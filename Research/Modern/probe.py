"""Compile checks with the actual IDF component's arguments and headers."""
import json
import shlex
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
for target in sys.argv[1:] or ["esp32c6", "esp32s3"]:
    database = root / ".build" / target / "compile_commands.json"
    commands = json.loads(database.read_text())
    entry = next(e for e in commands if Path(e["file"]) == root / "firmware/main/main.cpp")
    args = shlex.split(entry["command"])
    compiler = next(arg for arg in args if arg.endswith("g++"))
    version = subprocess.check_output([compiler, "-dumpfullversion"], text=True).strip()
    # IDF 6.1.1 puts some flags, including -fno-rtti, in @toolchain/cxxflags.
    expanded = []
    for arg in args:
        if arg.startswith("@"):
            response = Path(entry["directory"]) / arg[1:]
            expanded.extend(shlex.split(response.read_text()))
        else:
            expanded.append(arg)
    options = ("-DIDF_VER=", "-std=", "-O", "-fno-exceptions", "-fexceptions", "-fno-rtti", "-frtti")
    print(target, "GCC", version, *(s for s in expanded if s.startswith(options)), flush=True)
    preprocessor = args[:args.index("-o")] + ["-dM", "-E", "-x", "c++", "-"]
    macros = subprocess.check_output(preprocessor, cwd=entry["directory"], text=True,
                                     input="#include <version>\n")
    features = {"__cplusplus", "__cpp_lib_expected", "__cpp_lib_flat_map", "__cpp_lib_saturation_arithmetic"}
    for line in sorted(macros.splitlines()):
        if line.split()[1] in features:
            print(" ", line.removeprefix("#define "))
    args[args.index("-o") + 1] = str(database.parent / "check.o")
    args[args.index(entry["file"])] = str(root / "check.cpp")
    subprocess.run(args, cwd=entry["directory"], check=True)
    print(f"{target} compile-time assertions passed")
    nm = compiler[:-3] + "nm"
    symbols = subprocess.check_output(
        [nm, "-S", "-t", "d", str(database.parent / "check.o")], text=True
    )
    for line in symbols.splitlines():
        fields = line.split()
        if len(fields) == 4 and fields[-1].startswith("bytes_"):
            print(f"  {fields[-1]} {int(fields[1])}")
