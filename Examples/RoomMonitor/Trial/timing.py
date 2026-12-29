"""Measure completed HTTP polls, separately from redraws and repeated sensor values."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

if __package__:
    from .report import PANEL, require, stats
else:
    from report import PANEL, require, stats

POLL = re.compile(r"POLL n=(\d+) timeout_ms=(\d+) elapsed_ms=(\d+) result=(ok|OFFLINE|BAD DATA)")


def compare(lines):
    completed = {}
    views = {}
    for line in lines:
        if line.startswith("POLL "):
            row = POLL.fullmatch(line)
            require(row, "invalid poll")
            number, timeout, elapsed = map(int, row.groups()[:3])
            require(number == len(completed) + 1, "missing or repeated poll")
            require(timeout == (1200, 2000, 2000, 1200)[(number - 1) % 4], "unexpected timeout")
            completed[number] = timeout, elapsed, row[4]
        elif line.startswith("DISPLAY state="):
            row = PANEL.fullmatch(line)
            require(row, "use the timing profile on the fitted panel")
            number = int(row[4])
            if number:
                require(number in completed, "display preceded the fetch")
                views.setdefault(number, row[1])
    # A timer redraw can print the old view before the next update is consumed.
    # Require a corresponding first view for every poll used in the comparison.
    count = len(completed) // 4 * 4
    require(count, "capture at least one block")
    result = {"compared": count, "extra_polls": len(completed) - count}
    for setting in (1200, 2000):
        successes, failures = [], Counter()
        for n in range(1, count + 1):
            timeout, elapsed, outcome = completed[n]
            if timeout != setting:
                continue
            require(n in views, f"no view for poll {n}")
            if outcome == "ok":
                require(views[n] in ("WAITING", "LIVE", "STALE", "SENSOR"), f"unexpected view at {n}")
                successes.append(elapsed)
            else:
                require(views[n] == outcome, f"wrong failure state at {n}")
                failures[outcome] += 1
        result[str(setting)] = dict(success_ms=stats(successes), failures=dict(failures),
                                    success_over_1200_ms=sum(x > 1200 for x in successes))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.log.read_text().splitlines()), indent=2))
