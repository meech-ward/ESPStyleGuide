"""Replay one CREATE DISPOSABLE reply. Never repeat the command on a timeout."""
import argparse
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import re
from statistics import median


def require(test, message):
    if not test:
        raise ValueError(message)


def latency(times):
    # Nearest-rank p95, first maximum. Keep time in microseconds.
    return dict(total=sum(times), median=median(times), p95=sorted(times)[ceil(0.95 * len(times)) - 1], max=max(times),
                worst_chunk=times.index(max(times)) + 1, at_least_20_ms=sum(t >= 20_000 for t in times))


def analyze(raw, elf, expect):
    require(re.fullmatch("[0-9a-f]{64}", elf), "expected the verified ELF digest")
    require(expect in ("complete", "exists"), "declare the intended outcome")
    require(raw.isascii() and raw.endswith(b"\n"), "invalid or partial reply")
    require(b"\r" not in raw or raw.count(b"\r\n") == raw.count(b"\n"), "mixed line endings")
    lines = raw.decode("ascii").replace("\r\n", "\n").removesuffix("\n").split("\n")
    require(lines[0] == f"FILE sdk=v6.1.1 chip=esp32s3 flash=8388608 psram=8388608 elf={elf}",
            "check SDK, chip, memory and ELF")
    complete = expect == "complete"
    require(len(lines) == (259 if complete else 3), "wrong length, check for reset or transfer fault")
    require(lines[-1] == ("END PASS" if complete else "END FAIL"), "unexpected verdict")

    prefix = ("FILE step=ok code=0 accepted=1048576 verified=1048576 sync_us=([0-9]{1,19})"
              if complete else "FILE step=create code=17 accepted=0 verified=0 sync_us=(-1)")
    result = re.fullmatch(prefix + r" close_errno=0 unmount=0 release=0 total_us=([1-9][0-9]{0,18})"
                          r" heap=([1-9][0-9]{0,9}) stack=([1-9][0-9]{0,3})", lines[-2])
    require(result, "unexpected result, byte counts or cleanup error")
    sync, total, heap, stack = map(int, result.groups())
    require(total < 2**63 and heap < 2**32 and stack <= 6144, "counters out of range")
    summary = dict(sha256=sha256(raw).hexdigest(), elf=elf, result=expect,
                   total_us=total, heap_bytes=heap, stack_bytes=stack)
    if complete:
        writes, reads = [], []
        for index, line in enumerate(lines[1:-2], 1):
            row = re.fullmatch(rf"FILE chunk={index} write_us=([1-9][0-9]{{0,18}}) read_us=([1-9][0-9]{{0,18}})", line)
            require(row, f"expected chunk {index} and both positive durations")
            writes.append(int(row[1]))
            reads.append(int(row[2]))
        require(0 < sync and sum(writes) + sync + sum(reads) <= total, "inconsistent call times")
        summary.update(bytes=1048576, write_us=latency(writes), read_us=latency(reads), sync_us=sync)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--elf", required=True)
    parser.add_argument("--expect", choices=("complete", "exists"), required=True)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    try:
        report = analyze(args.log.read_bytes(), args.elf, args.expect)
        if args.check:
            expected = json.loads(args.check.read_text())
            require(json.dumps(report, sort_keys=True) == json.dumps(expected, sort_keys=True),
                    "report or capture digest changed")
            print(f"Verified SenseCard file trial ({args.expect}).")
        else:
            print(json.dumps(report, indent=2))
    except (OSError, ValueError) as error:
        raise SystemExit(f"SenseCard file trial inconclusive. {error}")
