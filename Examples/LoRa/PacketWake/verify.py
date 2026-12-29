"""Check a C6 sender and sleeping S3 listener, including every IRQ and the final timeout."""
import argparse
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "Pair"))
import run as pair

read = pair.replay.read
PACKETS = {"auto": 8, "normal": 8, "drop": 9, "mismatch": 3}


def verify(mode, sender, listener, sender_elf, listener_elf):
    """Return elapsed microseconds for the packet wakes followed by the timeout."""
    if mode not in PACKETS:
        raise ValueError("Unknown packet wake mode")
    rows = iter(listener)
    if (pair.replay.ready(iter(sender), sender_elf) != "esp32c6" or
            pair.replay.ready(rows, listener_elf) != "esp32s3"):
        raise ValueError("Expected the C6 sender and S3 listener")
    verb = {"auto": "AUTO LISTEN", "drop": "DROP"}.get(mode, "LISTEN")
    run = pair.replay.command(rows, verb)
    rf = "auto" if mode == "auto" else "active"
    if next(rows, None) != f"WAKE report run={run} rf={rf}":
        raise ValueError("Expected the report for the armed listener")

    def event(index, irq, minimum, maximum):
        match = re.fullmatch(rf"WAKE event={index} irq={irq} elapsed_us=([1-9][0-9]{{0,6}})",
                             next(rows, ""))
        if not match or not minimum <= int(match[1]) <= maximum:
            raise ValueError(f"Check IRQ and sleep time at event {index}")
        return int(match[1])

    # Consume the wake rows in place so a valid pair log cannot hide a missing IRQ.
    original = listener[:2]
    if mode == "auto":
        original[1] = f"PAIR begin LISTEN {run}"
    times = []
    for index in range(1, PACKETS[mode] + 1):
        times.append(event(index, "0002", 1, 5_000_000 if index == 1 else 1_500_000))
        action = next(rows, "")
        if mode == "mismatch":
            if action != "WAKE ignored seq=1":
                raise ValueError(f"Expected the other run to be ignored at event {index}")
        else:
            original.append(action)
    times.append(event(PACKETS[mode] + 1, "0200", 1_100_000, 1_300_000))
    original.extend(rows)
    pair.replay.verify_pair("normal" if mode == "auto" else mode,
                            sender, original, sender_elf, listener_elf)
    return times


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=PACKETS)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--sender-elf", required=True)
    parser.add_argument("--listener-elf", required=True)
    args = parser.parse_args()
    try:
        times = verify(args.mode, read(args.folder / "esp32c6.txt"), read(args.folder / "esp32s3.txt"),
                       args.sender_elf, args.listener_elf)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"{args.mode} packets_us={times[:-1]} timeout_us={times[-1]}")
