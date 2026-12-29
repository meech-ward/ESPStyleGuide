"""Compare two linked images and show the static cost of each wrapper."""
import json
import shlex
import subprocess
import sys
from pathlib import Path

target = sys.argv[1]
tool = {"esp32c6": "riscv32-esp-elf-", "esp32s3": "xtensa-esp32s3-elf-"}[target]
build = Path(__file__).resolve().parent / ".build" / target


def run(name, *args):
    return subprocess.check_output([tool + name, *args], text=True)


def frames(path):
    for line in path.read_text().splitlines():
        print(" ", line.rsplit("/", 1)[-1])


print(target, "GCC", run("g++", "-dumpfullversion").strip())
for spec in json.loads((build / "compile_commands.json").read_text()):
    source = Path(spec["file"]).name
    if source in ("reference.c", "client.cpp", "lookup.cpp"):
        # IDF 6 stores architecture flags and the RTTI choice in response files.
        args = []
        for token in shlex.split(spec["command"]):
            if token.startswith("@"):
                response = Path(spec["directory"]) / token[1:]
                args.extend(shlex.split(response.read_text()))
            else:
                args.append(token)
        standard = [s for s in args if s.startswith("-std=")][-1]
        flags = [s for s in args if s.startswith(("-DIDF_VER=", "-O", "-fno-exceptions", "-fno-rtti", "-fstack-usage"))]
        print(source, standard, *flags)

for tag, symbol in (("control", "load_reference"), ("expected", "brightness::load(")):
    elf = build / (tag + ".elf")
    print(tag, (build / (tag + ".bin")).stat().st_size, "application bytes")
    symbols = {line.split(" T ", 1)[1] for line in run("nm", "-C", elf).splitlines() if " T " in line}
    for name in ("read_setting", "nvs_open", "nvs_close", "nvs_get_u8", "nvs_find_key", symbol):
        if not any(s == name or (name.endswith("(") and s.startswith(name)) for s in symbols):
            raise SystemExit(f"{name} missing in {tag}")
    if (tag == "expected") == ("load_reference" in symbols):
        raise SystemExit("Unexpected control symbol")
    if (tag == "expected") != any(s.startswith("brightness::load(") for s in symbols):
        raise SystemExit("Unexpected adapter symbol")
    sections = {line.split()[0]: int(line.split()[1])
                for line in run("size", "-A", elf).splitlines() if line.startswith(".")}
    for name in (".flash.text", ".flash.rodata", ".iram0.text", ".dram0.data", ".dram0.bss"):
        print(" ", name, sections[name])
    print("  DRAM data + bss", sections[".dram0.data"] + sections[".dram0.bss"])
    frames(build / (tag + ".su"))

for source in ("reference.c", "lookup.cpp"):
    obj, = (build / "esp-idf").rglob(source + ".obj")
    imports = [s.strip() for s in run("nm", "-uC", obj).splitlines()]
    print(source, "direct imports", ", ".join(imports))
    frames(obj.with_suffix(".su"))
