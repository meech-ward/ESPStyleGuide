"""Start one identified S3 listener and one C6 sender. Request the report after sleep."""
import argparse
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

from verify import PACKETS, ROOT, pair, read, verify


def boards():
    c6 = pair.select("c6", "c6-header", "WIO_C6_ID")
    tag = os.environ["WIO_S3_ID"]
    if not re.fullmatch(r"[0-9a-f]{16}", tag) or tag == c6.tag:
        raise ValueError("Select a different board for WIO_S3_ID")
    build = ROOT / ".build" / "s3-b2b" / "esp32s3"
    image, _ = pair.bench.image(build, "sense")
    if pair.bench.digest((build / "wio_packet_wake.elf").read_bytes()) != image["elf"]:
        raise ValueError("Expected the packet wake listener image")
    return c6, pair.Board("sense", tag, "esp32s3", image["elf"])


def console(board, command, until):
    args = board.console("--seconds", "4", "--send", command, "--until", until)
    try:
        result = subprocess.run(args, text=True, capture_output=True, timeout=25)
    except subprocess.TimeoutExpired as error:
        return False, (error.stdout or b"").decode("ascii", "replace").splitlines()
    return result.returncode == 0, result.stdout.splitlines()


def show(listener, folder, mode, sender_elf, sent):
    # A damaged row can still be followed by a valid end marker. Check each
    # complete reply against the original launch before appending any of it.
    path = folder / "esp32s3.txt"
    prefix = read(path)
    for attempt in range(1, 4):
        ok, rows = console(listener, "SHOW", "^PAIR (end|failed|rejected)")
        problem = "USB read failed"
        if ok:
            try:
                times = verify(mode, sent, prefix + rows, sender_elf, listener.elf)
            except ValueError as error:
                problem = str(error)
            else:
                with path.open("a", encoding="ascii") as log:
                    for row in rows:
                        print(row, file=log)
                return times
        failed = folder / f"show-{attempt}.txt"
        with failed.open("x", encoding="ascii", errors="replace") as log:
            for row in rows:
                if row.startswith(("PAIR ", "WAKE ")):
                    print(row, file=log)
        if any(row.startswith(("PAIR failed", "PAIR rejected")) for row in rows):
            raise ValueError(f"Listener reported failure, see {failed.name}")
    raise ValueError(f"No verified report after three SHOW attempts. {problem}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=PACKETS)
    parser.add_argument("output", type=Path, help="new private directory for application rows")
    parser.add_argument("--us-antennas", action="store_true", required=True,
                        help="Both boards in US with appropriate antennas and separation. Enables TX.")
    args = parser.parse_args()
    sender, listener = boards()
    folder = args.output
    folder.mkdir(mode=0o700, parents=True)
    pair.reset(sender, folder)
    pair.reset(listener, folder)

    send = 1 + secrets.randbelow(0xfffffffe)
    run = f"{send + 1 if args.mode == 'mismatch' else send:08x}"
    verb = {"auto": "AUTO LISTEN", "drop": "DROP"}.get(args.mode, "LISTEN")
    command = f"{verb} {run}"
    ok, begin = console(listener, command, "^PAIR begin ")
    if not ok or begin != [f"PAIR begin {command}"]:
        raise ValueError("Listener did not confirm the command. No send issued.")
    path = folder / "esp32s3.txt"
    with path.open("a", encoding="ascii") as log:
        print(begin[0], file=log)
    time.sleep(0.55)
    sent = pair.command(sender, folder, f"SEND {send:08x}")
    time.sleep(5)
    times = show(listener, folder, args.mode, sender.elf, sent)
    print(f"{args.mode} packets_us={times[:-1]} timeout_us={times[-1]}")


if __name__ == "__main__":
    try:
        main()
    except subprocess.TimeoutExpired:
        sys.exit("USB bench timed out")
    except (KeyError, OSError, ValueError) as error:
        sys.exit(str(error))
