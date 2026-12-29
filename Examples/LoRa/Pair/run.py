"""Operate two already flashed, identified Wio boards over the USB bench."""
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


def reset(board, folder):
    # Keep the boot preamble private. Require an actual reset and the exact build.
    result = subprocess.run(board.console("--reset", "--seconds", "3"), capture_output=True,
                            text=True, timeout=25)
    lines = result.stdout.splitlines()
    boots = [i for i, line in enumerate(lines) if line.startswith("entry 0x")]
    if result.returncode or len(boots) != 1:
        raise ValueError(f"{board.chip} needs one clean boot")
    rows = lines[boots[0] + 1:]
    expected = f"PAIR ready chip={board.chip} hz=907800000 dbm=-9 elf={board.elf}"
    if rows != [expected]:
        failure = next((line for line in rows if line.startswith("PAIR failed ")), "check boot and ELF")
        raise ValueError(f"{board.chip} failed startup, {failure}")
    (folder / f"{board.chip}.txt").write_text(expected + "\n", encoding="ascii")


def command(board, folder, line, started=None, interrupt=False):
    until = "^PAIR deliver seq=2 reply=1 " if interrupt else "^PAIR (end |failed |rejected)"
    args = board.console("--seconds", "16", "--send", line, "--until", until)
    path = folder / f"{board.chip}.txt"
    with path.open("a", encoding="ascii") as capture, subprocess.Popen(
            args, stdout=subprocess.PIPE, text=True) as process:
        for row in process.stdout:
            if not row.startswith("PAIR "):
                raise ValueError(f"Unexpected {board.chip} output")
            capture.write(row)
            if started and row == f"PAIR begin {line}\n":
                started.set()
    if process.returncode:
        raise ValueError(f"{board.chip} console failed")
    if interrupt:
        # Capture ends after reply 2. More replies can pass while USB reopens.
        reboot = folder / "reboot"
        reboot.mkdir()
        reset(board, reboot)
        command(board, reboot, "CHECK")
    return path.read_text(encoding="ascii").splitlines()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["check", "normal", "drop", "mismatch", "interrupt"])
    parser.add_argument("output", type=Path, help="new private directory for application rows")
    parser.add_argument("--sender", choices=["s3", "c6"])
    parser.add_argument("--us-antennas", action="store_true",
                        help="Both boards in US with appropriate antennas and separation. Enables TX.")
    args = parser.parse_args()
    transmit = args.mode != "check"
    if transmit and not (args.sender and args.us_antennas):
        parser.error("Sending requires --sender and --us-antennas")
    if not transmit and (args.sender or args.us_antennas):
        parser.error("Use check alone to test both receivers")
    s3 = select("sense", "s3-b2b", "WIO_S3_ID")
    c6 = select("c6", "c6-header", "WIO_C6_ID")
    if s3.tag == c6.tag:
        parser.error("Choose two different boards")
    folder = args.output
    folder.mkdir(mode=0o700, parents=True)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda board: reset(board, folder), [s3, c6]))
        if not transmit:
            for board in [s3, c6]:
                rows = command(board, folder, "CHECK")
                replay.verify_check(rows, board.chip, board.elf)
            print("Both receivers completed the no-transmit check")
            return
        sender, listener = (s3, c6) if args.sender == "s3" else (c6, s3)
        run = 1 + secrets.randbelow(0xfffffffe)
        other = run + 1 if args.mode == "mismatch" else run
        verb = "DROP" if args.mode == "drop" else "LISTEN"
        started = threading.Event()
        interrupt = args.mode == "interrupt"
        listening = pool.submit(command, listener, folder, f"{verb} {other:08x}", started, interrupt)
        if not started.wait(timeout=5):
            raise ValueError("Listener did not start in time. No send command issued.")
        sent = command(sender, folder, f"SEND {run:08x}")
        received = listening.result()
    reboot = replay.read(folder / "reboot" / f"{listener.chip}.txt") if interrupt else None
    replay.verify_pair(args.mode, sent, received, sender.elf, listener.elf, reboot)
    print(f"{sender.chip} to {listener.chip} passed {args.mode}")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        sys.exit(str(error))
