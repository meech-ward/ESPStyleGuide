"""Test persistent status delivery on two flashed and identified Wio boards."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parent
BENCH = ROOT.parents[1] / "Bench"
sys.path.insert(0, str(BENCH.parent))
from Bench import bench
import replay
import source


@dataclass(frozen=True)
class Board:
    profile: str
    tag: str
    chip: str
    elf: str

    def console(self, *options):
        return [sys.executable, "-Bu", str(BENCH / "bench.py"), "--host", os.environ["USB_HOST"],
                "--id", self.tag, "--profile", self.profile, "console", *options]


def select(profile, carrier, key):
    tag = os.environ[key]
    if not re.fullmatch(r"[0-9a-f]{16}", tag):
        raise ValueError(f"Check the USB digest in {key}")
    chip, _ = bench.PROFILES[profile]
    image, _ = bench.image(ROOT / ".build" / carrier / chip, profile)
    return Board(profile, tag, chip, image["elf"])


def reset(board, path):
    result = subprocess.run(board.console("--reset", "--seconds", "3"), capture_output=True,
                            text=True, timeout=25)
    lines = result.stdout.splitlines()
    boots = [i for i, line in enumerate(lines) if line.startswith("entry 0x")]
    expected = f"RCP ready chip={board.chip} elf={board.elf}"
    if result.returncode or len(boots) != 1 or lines[boots[0] + 1:] != [expected]:
        raise ValueError(f"{board.chip} needs a single clean boot with the expected image")
    path.write_text(expected + "\n", encoding="ascii")


def command(board, path, line, started=None):
    # Keep boot diagnostics private. After a cut require the new boot's own
    # reset reason. A cut request alone is insufficient evidence of a reboot.
    args = board.console("--seconds", "15", "--send", line,
                         "--until", "^RCP (end |failed |rejected|restarted )")
    cut = False
    restarted = False
    finished = False
    with path.open("a", encoding="ascii") as capture, subprocess.Popen(
            args, stdout=subprocess.PIPE, text=True) as process:
        for row in process.stdout:
            if cut:
                if row == "RCP restarted reason=software\n":
                    restarted = True
                elif row.startswith("RCP "):
                    raise ValueError(f"Unexpected {board.chip} reboot result")
                continue
            if not row.startswith("RCP "):
                raise ValueError(f"Unexpected {board.chip} output")
            capture.write(row)
            cut = row.startswith("RCP cut ")
            finished = row.startswith("RCP end ")
            if started and row.startswith("RCP state last="):
                started.set()
    if process.returncode or not (finished or restarted):
        raise ValueError(f"{board.chip} did not finish {line.split()[1]}")
    return restarted


def phase(pool, folder, name, mode, sender, receiver, run, bits):
    tx, rx = (folder / f"{name}-{side}.txt" for side in ("tx", "rx"))
    # Identify both images before either command can start a transmission.
    results = [pool.submit(reset, sender, tx), pool.submit(reset, receiver, rx)]
    for result in results:
        result.result()
    if name == "inspect":
        pending = pool.submit(command, receiver, rx, f"RX INSPECT {run}")
        command(sender, tx, f"TX INSPECT {run}")
        pending.result()
        return

    def action(side):
        if name == "resume":
            return "RESUME"
        return "CUT" if mode in (side, "both") else "SEED"

    started = threading.Event()
    pending = pool.submit(command, receiver, rx, f"RX {action('rx')} {run}", started)
    if not started.wait(timeout=6):
        raise ValueError("Receiver did not load its ledger. No send command issued.")
    suffix = " " + bits if name == "first" else ""
    tx_reset = command(sender, tx, f"TX {action('tx')} {run}{suffix}")
    rx_reset = pending.result()
    with (folder / "restarts.log").open("a", encoding="ascii") as journal:
        for side, restarted in (("rx", rx_reset), ("tx", tx_reset)):
            if restarted:
                journal.write(f"{side} RCP restarted reason=software\n")
            if restarted != (name == "first" and mode in (side, "both")):
                raise ValueError(f"Unexpected {side} restart count")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=replay.MODES)
    parser.add_argument("output", type=Path, help="new private directory for application rows")
    parser.add_argument("--sender", choices=["s3", "c6"], required=True)
    parser.add_argument("--us-antennas", action="store_true", required=True,
                        help="Both boards in US with appropriate antennas and separation. Enables TX.")
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--source", choices=["gap", "live", "recovery"])
    inputs.add_argument("--capture", type=Path, help="complete Plus gap status log")
    args = parser.parse_args()
    bits = source.gap_batch(args.capture) if args.capture else source.batch(args.source)
    s3 = select("sense", "s3-b2b", "WIO_S3_ID")
    c6 = select("c6", "c6-header", "WIO_C6_ID")
    if s3.tag == c6.tag:
        parser.error("Choose two different boards")
    sender, listener = (s3, c6) if args.sender == "s3" else (c6, s3)
    args.output.mkdir(mode=0o700, parents=True)
    run = f"{1 + secrets.randbelow(0xffffffff):08x}"
    phases = ("first", "inspect") if args.mode == "clean" else ("first", "resume", "inspect")
    with ThreadPoolExecutor(2) as pool:
        for name in phases:
            phase(pool, args.output, name, args.mode, sender, listener, run, bits)
    replay.verify(args.output, args.mode, sender.chip, sender.elf, listener.elf, bits)
    print(f"{sender.chip} to {listener.chip} passed {args.mode} with {bits}")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        sys.exit(str(error))
