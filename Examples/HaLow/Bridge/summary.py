"""Validate one complete tagged.sh pair capture per file and summarize the group offline."""
import argparse
from pathlib import Path
from statistics import median

import replay
from run_pair import require


def fields(line):
    return dict(word.split("=", 1) for word in line.split() if "=" in word)


def summarize(paths, expected=None):
    require(paths, "No pair captures")
    require(expected is None or len(paths) == expected,
            f"Expected {expected} captures, got {len(paths)}")
    seen = {"UDP": set(), "TCP": set()}
    rtts = []
    rates = []
    total = 0
    for path in paths:
        try:
            text = path.read_bytes().decode("ascii")
            require(all(line.isprintable() for line in text.split("\n")), "Unexpected control character")
            # This runs the live UDP and TCP validators before we use any fields.
            replay.check(text, "pair")
            lines = text.splitlines()
            sender, receiver = map(fields, lines[-2:])
            for protocol, row in (("UDP", fields(lines[0])), ("TCP", sender)):
                run = int(row["run"])
                require(run not in seen[protocol], f"Duplicate {protocol} run {run}")
                seen[protocol].add(run)
            rtts.extend(int(fields(line)["elapsed_us"]) for line in lines if line.startswith("UDP REPLY "))
            elapsed = int(sender["elapsed_us"])
            require(elapsed > 0 and int(receiver["elapsed_us"]) > 0, "Zero TCP duration")
            payload = int(sender["bytes"])
            total += payload
            # One bit per microsecond is one decimal Mbit/s.
            rates.append(8 * payload / elapsed)
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from error

    rtts.sort()
    # Nearest rank is ceil(0.95 * N), indexed from 1.
    p95 = rtts[(95 * len(rtts) - 1) // 100]
    return (f"Pairs {len(paths)}\n"
            f"UDP {len(rtts)} replies, RTT median {median(rtts):.1f} us, p95 {p95} us, max {rtts[-1]} us\n"
            f"TCP {total} payload bytes, sender application Mbit/s "
            f"min {min(rates):.6f}, median {median(rates):.6f}, max {max(rates):.6f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, help="require exactly this many captures")
    parser.add_argument("captures", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        print(summarize(args.captures, args.count))
    except (OSError, ValueError) as error:
        parser.exit(1, f"Summary failed: {error}\n")


if __name__ == "__main__":
    main()
