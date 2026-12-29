"""Reconcile the C6 handoffs observed after timed USB resets."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

# Sample densely around the rotating append times in Comparison. Come back
# through the same delays in reverse so each delay gets an early and late trial.
SWEEP_MS = (0, 1, 2, 4, 10, 20, 30, 40, 45, 48, 49, 50, 51, 52, 53, 54, 55, 60, 80, 110)
DELAYS_MS = SWEEP_MS + SWEEP_MS[::-1]
RESET = "USB reset=USB_UART_HPSYS"
PRIMED = "CUT primed serial=64 depth=63 repair_bytes=4"
DONE = "CUT done depth=0"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checked(row, serial):
    match = re.fullmatch(
        rf"CUT checked serial={serial} state=(before|intent|reclaim|erased|installed|finished) "
        r"depth=(63|64) verified=\2 repair_bytes=(0|4) open_us=([1-9][0-9]*)", row)
    require(match, f"expected all records verified from serial {serial}")
    state, depth, repair, opened = match.groups()
    require(depth == "63" or state == "finished", "new record before completed handoff")
    require((repair == "4") == (state == "installed"), "unexpected repair size")
    return state, int(depth), int(opened)


def next_serial(serial, state):
    # NEXT always advances to a new sector after emptying the queue.
    return serial + (2 if state in ("installed", "finished") else 1)


def report(path, elf):
    require(re.fullmatch("[0-9a-f]{64}", elf), "invalid expected ELF digest")
    raw = Path(path).read_bytes()
    rows = iter(raw.decode("ascii").removesuffix("\n").split("\n"))

    def expect(line):
        require(next(rows, None) == line, f"expected {line}")

    def boot():
        expect(RESET)
        expect(f"CUT ready elf={elf}")

    boot()
    expect(PRIMED)
    serial = 64
    states = Counter()
    timings = []
    verified = 0
    for turn, delay in enumerate(DELAYS_MS, 1):
        marker = re.fullmatch(rf"HOST turn={turn} serial={serial} delay_ms={delay} elapsed_us=(0|[1-9][0-9]*)",
                              next(rows, ""))
        require(marker and int(marker[1]) >= delay * 1000, f"wrong reset schedule at turn {turn}")
        boot()
        state, depth, opened = checked(next(rows, ""), serial)
        states[state] += 1
        verified += depth
        timings.append(dict(serial=serial, delay_ms=delay, elapsed_us=int(marker[1]),
                            state=state, depth=depth, open_us=opened))
        if turn < len(DELAYS_MS):
            serial = next_serial(serial, state)
            expect(f"CUT armed serial={serial} depth=63")
    expect(DONE)
    require(next(rows, None) is None, "extra rows after final drain")
    return dict(capture_sha256=sha256(raw).hexdigest(), elf=elf, turns=len(timings), states=dict(states),
                verified=verified, extra_commits=verified - 63 * len(timings),
                max_open_us=max(t["open_us"] for t in timings), timings=timings)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--elf", required=True, help="verified C6 ELF SHA-256")
    parser.add_argument("--check", type=Path, help="compare the report and log digest with a saved result")
    args = parser.parse_args()
    try:
        result = report(args.log, args.elf)
        if args.check:
            expected = json.loads(args.check.read_text())
            require(json.dumps(result, sort_keys=True) == json.dumps(expected, sort_keys=True),
                    "changed report or raw log")
            print("Verified all scheduled USB resets, boot identities and FIFO checks.")
        else:
            print(json.dumps(result, indent=2))
    except (ValueError, OSError) as error:
        raise SystemExit(f"Cannot verify reset trial. {error}")
