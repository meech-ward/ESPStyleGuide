"""Run one finite timer test on an identified board. No flash or radio operations."""
import argparse
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from Bench import bench
import replay


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=("c6", "sense", "plus"))
    parser.add_argument("mode", choices=("run", "reverse", "damage"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--retrieve", type=Path, help="ask SHOW again after a missed report, without resetting")
    parser.add_argument("--iram", action="store_true", help="use the S3 kit IRAM comparison build")
    args = parser.parse_args()
    if args.iram and args.profile != "sense":
        parser.error("The IRAM comparison uses the 8 MB S3")
    tag = os.environ["BOARD_ID"]
    if not re.fullmatch("[a-f0-9]{16}", tag):
        raise ValueError("Set BOARD_ID from the private bench inventory")
    chip, _ = bench.PROFILES[args.profile]
    builds = ROOT / ".build"
    if args.iram:
        builds = builds / "iram"
    image, _ = bench.image(builds / args.profile / chip, args.profile)
    header = f"WAKE image chip={chip} elf={image['elf']}"
    command = f"{args.mode.upper()} {1 + secrets.randbelow(0xffffffff):08x}"

    def console(*options):
        argv = [sys.executable, "-B", str(ROOT.parent / "Bench/bench.py"),
                "--host", os.environ["USB_HOST"], "--id", tag, "--profile", args.profile,
                "console", "--seconds", "4", *options]
        result = subprocess.run(argv, text=True, capture_output=True, timeout=22)
        if result.returncode:
            if "BrokenPipeError" in result.stderr:
                raise ValueError("USB control request failed with a broken pipe")
            raise ValueError("USB reader failed or reached its deadline")
        return result.stdout.splitlines()

    def idle():
        rows = console("--reset", "--until", "^WAKE idle$")
        entries = [i for i, row in enumerate(rows) if row.startswith("entry 0x")]
        if len(entries) != 1 or rows[entries[0] + 1:] != [header, "WAKE idle"]:
            raise ValueError("Need one clean boot of the selected timer image")
        return rows[-2:]

    with args.output.open("x", encoding="ascii") as log:
        def record(rows):
            for row in rows:
                if not row.startswith("WAKE "):
                    raise ValueError("Unexpected device output")
                print(row, file=log, flush=True)

        if args.retrieve:
            # Preserve the failed capture. Never stitch two partial reports together.
            boot = args.retrieve.read_text(encoding="ascii").splitlines()[:3]
            if (len(boot) != 3 or boot[:2] != [header, "WAKE idle"] or
                    not re.fullmatch(f"WAKE armed {args.mode.upper()} (?!00000000)[a-f0-9]{{8}}", boot[2])):
                raise ValueError("Need the matching boot header and armed command")
            record(boot)
        else:
            record(idle())
            armed = console("--send", command, "--until", "^WAKE (armed|rejected)")
            if armed != [f"WAKE armed {command}"]:
                raise ValueError("Board did not arm the requested test")
            record(armed)
            # USB can disconnect repeatedly. Close the old port and look it up
            # again by board identity only once the entire schedule should be over.
            time.sleep(4 if args.mode == "damage" else 11)
        reply = console("--send", "SHOW", "--until", "^WAKE (idle|stopped |end )")
        record(reply)
        replay.verify(args.output.read_text().splitlines(), chip, image["elf"], args.mode)
        print(f"{args.profile} {args.mode} passed")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, subprocess.TimeoutExpired, ValueError) as error:
        sys.exit(str(error))
