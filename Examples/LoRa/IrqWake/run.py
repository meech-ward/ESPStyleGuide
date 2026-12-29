"""Run one finite, receive-only Wio/ESP interrupt experiment. No flash or transmit."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1]))
from Bench import bench
import replay


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("carrier", choices=replay.CARRIERS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--show", action="store_true", help="reread the previous result without a reset")
    args = parser.parse_args()
    tag = os.environ["BOARD_ID"]
    if not re.fullmatch("[0-9a-f]{16}", tag):
        raise ValueError("Set BOARD_ID from the private bench inventory")
    profile = "sense" if args.carrier == "s3-b2b" else "c6"
    chip, _ = bench.PROFILES[profile]
    image, _ = bench.image(ROOT / ".build" / args.carrier / chip, profile)
    elf = image["elf"]

    def console(*options):
        argv = [sys.executable, "-B", str(ROOT.parents[1] / "Bench/bench.py"),
                "--host", os.environ["USB_HOST"], "--id", tag, "--profile", profile,
                "console", "--seconds", "4", *options]
        result = subprocess.run(argv, text=True, capture_output=True, timeout=22)
        if result.returncode:
            raise ValueError("USB console unavailable")
        return result.stdout.splitlines()

    with args.output.open("x", encoding="ascii") as log:
        if not args.show:
            rows = console("--reset", "--until", "^IRQ idle ")
            entries = [i for i, row in enumerate(rows) if row.startswith("entry 0x")]
            hello = f"IRQ idle {replay.CARRIERS[args.carrier]} elf={elf}"
            if len(entries) != 1 or rows[entries[0] + 1:] != [hello]:
                raise ValueError("Need one clean boot with the expected image")
            if console("--send", "RUN", "--until", "^IRQ (armed|rejected)") != ["IRQ armed"]:
                raise ValueError("Receiver did not arm")
            time.sleep(6)

        rows = console("--send", "SHOW", "--until", "^IRQ (failed|end|rejected)")
        for row in rows:
            if not row.startswith("IRQ "):
                raise ValueError("Unexpected device output")
            print(row, file=log)
        times = replay.verify(rows, args.carrier, elf)
        print(f"{args.carrier} elapsed_us={times}")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        sys.exit(str(error))
