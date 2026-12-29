"""Compare free heap after recovery in the two halves of one verified trial."""
import argparse
import csv
from io import BytesIO
import json
from pathlib import Path
from zipfile import BadZipFile

import trial
from Delivery import packet
from report import HOUR, LOSS, SAMPLE, STATUS, STORE, require, stats
from run import Schedule


def pair(hour, earlier, later):
    common = earlier.keys() & later.keys()
    changes = [later[m] - earlier[m] for m in common]
    return dict(hours=[hour, hour + 6], earlier_only=len(earlier) - len(common),
                later_only=len(later) - len(common), lower=sum(d < 0 for d in changes),
                change_bytes=stats(changes))


def summarize(lines, monitor):
    recovered = [e["first_empty_release"] for e in monitor["outages"] if e["deliberate"]]
    expected, observed, crossed = [0] * 12, [0] * 12, [0] * 12
    minimum = [None] * 12
    slots = [{} for _ in range(12)]
    schedule = Schedule()
    pending = None
    for line in lines:
        # Reuse the capture driver's actual scheduling decision without opening a port.
        output = BytesIO()
        schedule(output, line)
        sample = SAMPLE.fullmatch(line)
        if sample:
            hour = schedule.elapsed // HOUR
            if hour < 12:
                minimum[hour] = int(sample[11])
        if output.getvalue() == b"\nSTATUS\n":
            hour, offset = divmod(schedule.elapsed, HOUR)
            expected[hour] += 1
            pending = hour, offset // 60_000, schedule.sequence
            interrupted = False
        elif row := STATUS.fullmatch(line):
            require(pending, "reply without scheduled STATUS")
            hour, minute, seq = pending
            observed[hour] += 1
            if interrupted:
                crossed[hour] += 1
            elif seq > recovered[hour]:
                require(minute not in slots[hour], "two polls in one minute")
                slots[hour][minute] = int(row[1])
            pending = None
        elif pending and (sample or STORE.fullmatch(line) or LOSS.fullmatch(line) or line == "WIFI lease"):
            interrupted = True

    live = monitor["live_heap_bytes"]
    require(schedule.done and expected == live["expected_by_hour"] and observed == live["paired_by_hour"],
            "capture schedule differs from the verified report")
    hours = [dict(hour=i + 1, expected=expected[i], missing=expected[i] - observed[i], crossed=crossed[i],
                  through_recovery=observed[i] - crossed[i] - len(slots[i]),
                  free_bytes=stats(list(slots[i].values())), last_internal_minimum_bytes=minimum[i])
             for i in range(12)]
    return dict(hours=hours, pairs=[pair(i + 1, slots[i], slots[i + 6]) for i in range(6)])


def verify(folder):
    monitor = trial.verify(folder)["monitor"]
    return summarize((folder / "01.txt").read_text().splitlines(), monitor)


def replay(archive):
    return packet.replay(archive, trial.FILES, verify)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--check", type=Path, help="compare with saved trends")
    args = parser.parse_args()
    try:
        result = replay(args.archive)
        if args.check:
            expected = json.loads(args.check.read_text())
            require(json.dumps(result, sort_keys=True) == json.dumps(expected, sort_keys=True),
                    "heap trends differ")
            print("Verified twelve hourly heap summaries and six paired comparisons.")
        else:
            print(json.dumps(result, indent=2))
    except (BadZipFile, OSError, ValueError, csv.Error) as error:
        raise SystemExit(f"Cannot verify heap trends. {error}")
