"""Check a complete PAIR status block or a matched pair of reference runs."""
import argparse
from pathlib import Path
import re


def row(rows, pattern):
    match = re.fullmatch("PAIR " + pattern, next(rows, ""))
    if not match:
        raise ValueError(f"Expected PAIR {pattern}")
    return match


def ready(rows, elf):
    start = row(rows, r"ready chip=(esp32c6|esp32s3) hz=907800000 dbm=-9 elf=([0-9a-f]{64})")
    if start[2] != elf:
        raise ValueError("Expected the full ELF SHA-256 from the selected build")
    return start[1]


def end(rows):
    stack = row(rows, r"end stack=([1-9][0-9]{0,3})")
    if int(stack[1]) > 4096 or next(rows, None) is not None:
        raise ValueError("Invalid stack headroom or extra rows")


def verify_check(lines, chip, elf):
    rows = iter(lines)
    if ready(rows, elf) != chip:
        raise ValueError("Wrong chip")
    elapsed = row(rows, r"check ms=([1-9][0-9]{2}) packet=0")
    if not 290 <= int(elapsed[1]) <= 400:
        raise ValueError("Expected a 300 ms receive timeout")
    end(rows)


def command(rows, role):
    run = row(rows, rf"begin {role} ([0-9a-f]{{8}})")[1]
    if run == "00000000":
        raise ValueError("Zero run identifier")
    return run


def missed(rows, seq, attempt):
    elapsed = row(rows, rf"missed seq={seq} try={attempt} ms=([1-9][0-9]{{2}})")
    # Elapsed time includes transmit and the 350 ms ACK wait.
    if not 350 <= int(elapsed[1]) <= 700:
        raise ValueError("Unexpected ACK timeout")


def signal(rows, event, ack=False):
    timing = r" ms=([1-9][0-9]{1,2})" if ack else ""
    match = row(rows, event + timing + r" rssi=(0|-[1-9][0-9]{0,2}) snr=(0|-?[1-9][0-9]?)")
    rssi, snr = map(int, match.groups()[-2:])
    # SX126x driver derives these from unsigned half-dB and signed quarter-dB bytes.
    if not -128 <= rssi <= 0 or not -32 <= snr <= 32:
        raise ValueError("Invalid radio signal measurements")
    if ack and not 50 <= int(match[1]) <= 700:
        raise ValueError("Unexpected ACK time")


def verify_pair(mode, sender, listener, sender_elf, listener_elf, reboot=None):
    if (mode == "interrupt") != (reboot is not None):
        raise ValueError("Only an interruption requires the new receiver boot")
    if mode not in ("normal", "drop", "mismatch", "interrupt"):
        raise ValueError("Unknown experiment")
    tx, rx = iter(sender), iter(listener)
    sender_chip, listener_chip = ready(tx, sender_elf), ready(rx, listener_elf)
    if sender_chip == listener_chip or sender_elf == listener_elf:
        raise ValueError("Expected distinct C6 and S3 images")
    drop = mode == "drop"
    same = command(tx, "SEND") == command(rx, "DROP" if drop else "LISTEN")
    if mode == "interrupt":
        verify_check(reboot, listener_chip, listener_elf)
        for seq in (1, 2):
            signal(rx, f"deliver seq={seq} reply=1")
        if next(rx, None) is not None:
            raise ValueError("Expected the listener prefix through delivery 2")
        # The sender may have seen additional ACKs during the reset request.
        stop = len(sender) - 6
        if not 3 <= stop <= 8:
            raise ValueError("Expected two or more ACKs, then an unfinished batch")
        for seq in range(1, stop):
            signal(tx, f"ack seq={seq} try=1", ack=True)
        for attempt in range(1, 4):
            missed(tx, stop, attempt)
        row(tx, f"unconfirmed seq={stop} sent={stop + 2}")
        end(tx)
        return
    if mode == "mismatch":
        if same:
            raise ValueError("Mismatch requires different run identifiers")
        for attempt in range(1, 4):
            missed(tx, 1, attempt)
        row(tx, "unconfirmed seq=1 sent=3")
        row(rx, "received total=0 repeats=0 replies=0 ignored=3")
    else:
        if not same:
            raise ValueError("Expected matching run identifiers")
        for seq in range(1, 9):
            suppress = drop and seq == 8
            signal(rx, f"deliver seq={seq} reply={int(not suppress)}")
            if suppress:
                missed(tx, 8, 1)
                signal(rx, "repeat seq=8 reply=1")
            signal(tx, f"ack seq={seq} try={2 if suppress else 1}", ack=True)
        row(tx, f"confirmed total=8 sent={9 if drop else 8}")
        row(rx, f"received total=8 repeats={int(drop)} replies=8 ignored=0")
    end(tx)
    end(rx)


def read(path):
    return path.read_text(encoding="ascii").removesuffix("\n").split("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    check = modes.add_parser("check")
    check.add_argument("capture", type=Path)
    check.add_argument("--chip", required=True, choices=["esp32c6", "esp32s3"])
    check.add_argument("--elf", required=True)
    pair = modes.add_parser("normal", aliases=["drop", "mismatch", "interrupt"])
    pair.add_argument("--reboot", type=Path)
    for name in ("sender", "listener"):
        pair.add_argument(name, type=Path)
        pair.add_argument(f"--{name}-elf", required=True)
    args = parser.parse_args()
    try:
        if args.mode == "check":
            verify_check(read(args.capture), args.chip, args.elf)
        else:
            verify_pair(args.mode, read(args.sender), read(args.listener),
                        args.sender_elf, args.listener_elf, read(args.reboot) if args.reboot else None)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"PAIR {args.mode} passed")
