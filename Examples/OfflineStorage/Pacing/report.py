"""Separate elapsed partition time from time inside the current task's delay calls."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median


def require(condition, message):
    if not condition:
        raise ValueError(message)


def summary(rows):
    return dict(calls=len(rows), delayed=sum(bool(calls) for _, _, calls, _ in rows),
                ticks=sum(ticks for _, _, _, ticks in rows),
                median_us=median(elapsed for elapsed, *_ in rows),
                max_us=max(elapsed for elapsed, *_ in rows),
                median_wait_us=median(wait for _, wait, *_ in rows),
                median_outside_wait_us=median(elapsed - wait for elapsed, wait, *_ in rows))


def analyze(raw, elf):
    lines = raw.decode("ascii").splitlines()
    require(len(lines) == 50 and re.fullmatch("[0-9a-f]{64}", elf)
            and lines[0] == f"PACE ready elf={elf}" and
            lines[-1] == "PACE done depth=0 bytes=2880 erases=0", "unexpected image or incomplete trial")
    events = dict(save=[], read_then_save=[], immediate_release=[], delayed_release=[])
    by_phase = {offset: {name: [] for name in events} for offset in range(0, 10000, 2500)}
    for i, line in enumerate(lines[1:-1]):
        mode = (i + i // 4) % 4
        phase = i // 4 % 4 * 2500
        header = f"PACE n={i + 1} phase_us={phase} read_first={mode & 1} wait_first={mode >> 1} "
        match = re.fullmatch(header + r"save=(\d+,\d+,\d+,\d+) release=(\d+,\d+,\d+,\d+)", line)
        require(match, f"wrong conditions at pair {i + 1}")
        for event, text in zip(("read_then_save" if mode & 1 else "save",
                                "delayed_release" if mode & 2 else "immediate_release"), match.groups()):
            elapsed, wait, calls, ticks = map(int, text.split(","))
            require(elapsed > 0 and wait <= elapsed and (not wait or calls) and ticks == calls,
                    f"inconsistent wait at pair {i + 1}")
            observation = (elapsed, wait, calls, ticks)
            events[event].append(observation)
            by_phase[phase][event].append(observation)
    # Only a delayed release has its own phase adjustment. The immediate
    # release inherits the time spent doing the preceding save.
    phases = [dict(offset_us=offset, operations={name: summary(rows) for name, rows in group.items()})
              for offset, group in by_phase.items()]
    return dict(elf=elf, sha256=sha256(raw).hexdigest(),
                operations={name: summary(rows) for name, rows in events.items()}, phases=phases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--elf", required=True)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    try:
        result = analyze(args.log.read_bytes(), args.elf)
        if args.check:
            expected = json.loads(args.check.read_text())
            require(json.dumps(result, sort_keys=True) == json.dumps(expected, sort_keys=True), "changed result")
            print("Verified 48 pairs of timed saves and releases.")
        else:
            print(json.dumps(result, indent=2))
    except (OSError, ValueError) as error:
        raise SystemExit(f"Could not replay pacing trial. {error}")
