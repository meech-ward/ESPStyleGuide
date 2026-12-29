"""Reproduce the monitor's object code and report GCC's largest individual stack frames."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
BUILD = HERE / ".build/esp32c6"


def frames(entry, out):
    args = shlex.split(entry["command"])
    compiler = Path(args[0])
    if compiler.name != "riscv32-esp-elf-g++" or "-Os" not in args or "-std=gnu++26" not in args:
        raise SystemExit("Expected the C6 monitor's GCC size build")
    original = Path(entry["output"])
    probe = out / "probe.o"
    args[args.index("-o") + 1] = str(probe)
    subprocess.run([*args, "-fstack-usage"], cwd=entry["directory"], check=True)

    # GCC records its options in debug metadata. Compare everything else.
    objcopy = compiler.with_name("riscv32-esp-elf-objcopy")
    for src, dest in [(original, out / "built.o"), (probe, out / "checked.o")]:
        subprocess.run([objcopy, "--strip-debug", src, dest], check=True)
    if (out / "built.o").read_bytes() != (out / "checked.o").read_bytes():
        raise SystemExit(f"Rebuild before comparing {original.name}")
    rows = [line.split("\t") for line in probe.with_suffix(".su").read_text().splitlines()]
    if not rows or any(row[2] != "static" for row in rows):
        raise SystemExit(f"Check non-static or missing stack information in {original.name}")
    print(f"{original.name} matched after stripping debug metadata")
    for function, size, _ in sorted(rows, key=lambda row: -int(row[1]))[:3]:
        print(f"  {int(size):4d} bytes  {function}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--durable", action="store_true")
    modes.add_argument("--durable-trace", action="store_true")
    args = parser.parse_args()
    suffix = "-durable-trace" if args.durable_trace else "-durable" if args.durable else ""
    build = BUILD.with_name(BUILD.name + suffix)
    commands = json.loads((build / "compile_commands.json").read_text())
    excluded = "archive.cpp" if suffix else "durable.cpp"
    sources = [p for p in sorted((HERE / "main").glob("*.cpp")) if p.name != excluded]
    sources += [HERE.parent / "Control/Wifi/main/sample.cpp", HERE.parent / "HttpsSample/main/transfer.cpp"]
    if suffix:
        sources.append(HERE.parent / "OfflineStorage/FlashRing/flash_ring.cpp")
    with TemporaryDirectory() as directory:
        for source in sources:
            entry, = (row for row in commands if Path(row["file"]) == source)
            frames(entry, Path(directory))
