"""Replay one HELLO and three CHECK replies from the SenseCard USB console."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median

SDK = "v6.1.1"
ROW = re.compile(
    r"CARD n=([1-9][0-9]{0,9}) "
    r"(?:sectors=([1-9][0-9]{0,9}) sector_bytes=512 clock_khz=([1-9][0-9]{0,4})"
    r"|fault=(bus|driver|attach|clock|init|status|geometry|release) code=(-?[0-9]{1,10})) "
    r"us=([1-9][0-9]{0,18}) heap=([1-9][0-9]{0,9}) stack=([1-9][0-9]{0,3})")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def summary(values):
    return dict(min=min(values), median=median(values), max=max(values))


def analyze(raw, elf, expect):
    require(expect in ("card", "empty"), "declare the physical setup")
    require(re.fullmatch("[0-9a-f]{64}", elf), "expected the ELF SHA-256 in lowercase hex")
    # Keep the original bytes for the digest. Do not echo unknown USB output.
    require(raw.isascii() and raw.endswith(b"\n"), "non-ASCII or incomplete console reply")
    require(b"\r" not in raw or raw.count(b"\r\n") == raw.count(b"\n"), "mixed line endings")
    lines = raw.decode("ascii").replace("\r\n", "\n").removesuffix("\n").split("\n")
    for i, line in enumerate(lines, 1):
        require(not line.startswith(("ESP-ROM:", "rst:", "Rebooting", "CARD ready", "Guru Meditation",
                                     "abort()", "assert failed", "Brownout", "CORRUPT HEAP")),
                f"restart or fault at line {i}")
    require(len(lines) == 7, "expected HELLO and exactly three CHECK replies with END lines")
    require(lines[0] == f"CARD sdk={SDK} chip=esp32s3 flash=8388608 psram=8388608 elf={elf}",
            "check HELLO, SDK, S3, 8 MB flash and PSRAM, and expected ELF")

    first = geometry = None
    elapsed, heap, stack = [], [], []
    for index in range(3):
        line = 2 * index + 1
        row = ROW.fullmatch(lines[line])
        require(row, f"unexpected CHECK reply or invalid measurements at line {line + 1}")
        n = int(row[1])
        if not index:
            first = n
        require(n < 2**32 and n == first + index, f"reset or skipped CHECK at line {line + 1}")
        sectors, khz, fault, code = row.groups()[1:5]
        require(lines[line + 1] == ("END FAIL" if fault else "END PASS"),
                f"missing or contradictory END for CHECK {n}")
        if fault:
            # This slot uses no card-detect pin. A missing SPI response is
            # reported as ESP_ERR_TIMEOUT, not proof of an empty socket.
            require(expect == "empty" and fault == "init" and code == "263",
                    f"unexpected {fault} failure with code {code} at CHECK {n}")
        else:
            require(expect == "card", f"card responded in empty-slot trial at CHECK {n}")
            require(int(sectors) < 2**31 and int(khz) <= 20_000, f"invalid geometry at CHECK {n}")
            current = dict(sectors=int(sectors), sector_bytes=512, bytes=int(sectors) * 512,
                           clock_khz=int(khz))
            require(geometry is None or geometry == current, f"geometry or clock changed at CHECK {n}")
            geometry = current

        us, free, left = map(int, row.groups()[5:])
        require(us < 2**63 and free < 2**32 and left <= 6144, f"invalid counters at CHECK {n}")
        require(not stack or left <= stack[-1], f"stack low-water mark rose at CHECK {n}, check for reset")
        elapsed.append(us)
        heap.append(free)
        stack.append(left)

    return dict(sha256=sha256(raw).hexdigest(), sdk=SDK, elf=elf, setup=expect, first_n=first,
                checks=3, geometry=geometry, init_timeouts=3 if expect == "empty" else 0,
                elapsed_us=summary(elapsed), heap_bytes=summary(heap), stack_bytes=summary(stack))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--elf", required=True)
    parser.add_argument("--expect", required=True, choices=("card", "empty"))
    parser.add_argument("--check", type=Path, help="compare every field and the original capture digest")
    args = parser.parse_args()
    try:
        result = analyze(args.log.read_bytes(), args.elf, args.expect)
        if args.check:
            expected = json.loads(args.check.read_text())
            require(json.dumps(result, sort_keys=True) == json.dumps(expected, sort_keys=True),
                    "report or capture digest changed")
            print(f"Verified three SenseCard checks for the {args.expect} setup.")
        else:
            print(json.dumps(result, indent=2))
    except (ValueError, OSError) as error:
        raise SystemExit(f"SenseCard trial inconclusive. {error}")
