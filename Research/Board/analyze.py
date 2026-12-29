"""Replay an ESP Labs protocol 1 transcript offline with the Python standard library."""
import argparse
from collections import defaultdict, deque
from functools import lru_cache
from pathlib import Path
import re
from statistics import median
import sys

PREPARE = """NVS case=first_boot value=64 saved=0 error=0
NVS case=missing_key value=64 saved=0 error=0
NVS case=off value=0 saved=1 error=0
NVS case=saved_default value=64 saved=1 error=0
RAW mismatch=4354 byte=25
NVS case=wrong_type value=25 saved=0 error=4355
NVS case=committed value=173 saved=1 error=0
PREPARE PASS""".splitlines()

STORAGE = ("C", "IDF C++", "lab")
PARSERS = ("status", "direct", "guard", "chain")
CASES = (("open", 128, STORAGE), ("held", 256, STORAGE),
         ("valid", 12800, PARSERS), ("mixed", 13312, PARSERS))
TRIALS = range(1, 13)


@lru_cache(maxsize=12)
def digest(trial):
    value = 2166136261
    for i in range(24576):
        sample = (60000 + 257 * trial + i) & 65535
        value = ((value ^ sample) * 16777619) & 0xffffffff
    return value


class Transcript:
    def __init__(self, text):
        self.lines = deque(text.splitlines())
        self.line = 0
        self.times = defaultdict(list)
        self.memory = []
        self.runs = 0

    def expect(self, pattern):
        self.line += 1
        actual = self.lines.popleft() if self.lines else "<end of file>"
        match = re.fullmatch(pattern, actual)
        if not match:
            raise ValueError(f"line {self.line} expected {pattern!r}, got {actual!r}")
        return match.groups()

    def numbers(self, pattern):
        return tuple(map(int, self.expect(pattern)))

    def hello(self):
        return self.expect(
            r"ESPLABS protocol=1 sdk=(v\S+) chip=esp32s3 revision=(\d+) cores=2 mhz=240 "
            r"flash=16777216 core=0 gcc=(\S+) cpp=(\d+) reset=(\d+) "
            r"profile=(size|selective|speed) elf=([a-f0-9]{64})"
        )

    def read(self):
        before = self.hello()
        self.profile, self.elf = before[-2:]
        self.prepared = bool(self.lines and self.lines[0].startswith("NVS "))
        if self.prepared:
            for line in PREPARE:
                self.expect(line)
        self.restarted = bool(self.lines and self.lines[0] == "RESTARTING")
        if self.prepared or self.restarted:
            self.expect("RESTARTING")
            if self.hello() != (*before[:4], "3", *before[5:]):
                raise ValueError("Expected software restart on the same build")
        while self.lines:
            self.run()
            self.runs += 1
        if not self.runs:
            raise ValueError("No complete runs")
        return self

    def mem(self, stage):
        free, low, left, size = self.numbers(
            rf"MEM stage={stage} free=(\d+) minimum=(\d+) stack_left=(\d+) stack_size=(\d+)"
        )
        if not (0 < low <= free and 0 < left <= size):
            raise ValueError(f"Invalid memory counters at line {self.line}")
        self.memory.append((free, low, left, size))

    def run(self):
        self.expect("BEGIN")
        self.mem("start")
        self.expect("NVS case=persisted value=173 saved=1 error=0")
        for case, count, names in CASES:
            fields = "".join(rf" {key}_us=([1-9]\d*)" for key in "abcd"[:len(names)])
            for trial in TRIALS:
                times = self.numbers(f"BATCH case={case} trial={trial} count={count}" + fields)
                for name, us in zip(names, times):
                    self.times[case, name].append(us / count)
            if case == "held":
                self.mem("storage")
        for trial in TRIALS:
            first = "plain" if trial % 2 else "lab"
            times = self.numbers(
                rf"RING trial={trial} first={first} rounds=256 samples=24576 "
                rf"plain_us=([1-9]\d*) lab_us=([1-9]\d*) digest={digest(trial)}"
            )
            for name, us in zip(("plain", "lab"), times):
                self.times["ring", name].append(us / 24576)
        self.mem("compute")
        for case, gap, tail in (("normal", 0, 0), ("middle", 8, 0), ("tail", 0, 6)):
            lost = gap + tail
            local = "waiting" if tail else "finished"
            self.expect(f"DELIVERY case={case} produced=100 delivered={100-lost} "
                        f"interior={gap} tail={tail} refused={lost} local={local} "
                        "end=117 sender_core=1 reader_core=0")
        self.expect(r"TIMER stopped=([1-9]\d*) final=\1 idle=1")
        self.mem("finish")
        self.expect("END PASS")

    def report(self):
        print(f"{self.profile} · runs={self.runs} · {12*self.runs} trials per case · ELF {self.elf}")
        print(f"prepare={self.prepared} restart={self.restarted}")
        print("case     variant      median       min       max  per operation")
        for (case, name), values in self.times.items():
            unit, k = ("us", 1) if case in ("open", "held") else ("ns", 1000)
            print(f"{case:8} {name:9} {median(values)*k:9.3f} {min(values)*k:9.3f} "
                  f"{max(values)*k:9.3f}  {unit}")
        free, low, left, size = zip(*self.memory)
        print(f"Internal heap free {free[0]} -> {free[-1]} B, minimum {min(low)} B. "
              f"Main stack minimum left {min(left)} of {size[0]} B.")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("logs", type=Path, nargs="+")
    cli.add_argument("--runs", type=int, help="Require exactly this many runs per transcript")
    args = cli.parse_args()
    for path in args.logs:
        try:
            result = Transcript(path.read_text(encoding="ascii")).read()
            if args.runs is not None and result.runs != args.runs:
                raise ValueError(f"Expected {args.runs} runs, found {result.runs}")
            result.report()
        except (OSError, ValueError) as error:
            sys.exit(f"{path} failed. {error}")


if __name__ == "__main__":
    main()
