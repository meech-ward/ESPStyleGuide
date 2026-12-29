"""Inspect the actual IDF objects, before linker relaxation or section removal."""
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys

build = Path(sys.argv[1])
commands = json.loads((build / "compile_commands.json").read_text())
for name in ("direct", "suspended"):
    source = Path(__file__).parent / "main" / f"{name}.cpp"
    entry, = (item for item in commands if Path(item["file"]) == source.resolve())
    args = shlex.split(entry["command"])
    optimization = [flag for flag in args if flag.startswith("-O")][-1]
    if optimization != "-Os":
        sys.exit(f"Unexpected {optimization} for {name}")
    prefix = next(arg.removesuffix("g++") for arg in args if arg.endswith("-g++"))
    sections = subprocess.check_output([prefix + "size", "-A", entry["output"]], text=True)
    totals = {}
    for section in ("text", "literal", "rodata"):
        rows = re.findall(rf"^\.{section}\S*\s+(\d+)", sections, flags=re.M)
        totals[section] = sum(map(int, rows))
    if not totals["text"]:
        sys.exit(f"Missing code for {name}")
    debug = subprocess.check_output([prefix + "readelf", "-wi", entry["output"]], text=True)
    owner, = re.findall(rf"DW_AT_name .*: {name.title()}\n.*DW_AT_byte_size\s+: (\d+)", debug)
    print(f"{name} -Os {totals} total={sum(totals.values())} owner={owner}")

# Read the constant passed by GCC's coroutine lowering to the allocator.
dump = (build / "suspended.optimized").read_text()
frame, = set(re.findall(r"retry::allocate_frame \((\d+)\)", dump))
print(f"Coroutine frame request={frame} bytes")
