"""Compare explicit S3 READs against the C6 log without assuming synchronized clocks."""
import argparse
from bisect import bisect_right
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

from report import HOUR, LOSS, SAMPLE, report, require, stats

READ = re.compile(r"READ boot=([0-9a-f]{16}) revision=(\d+) limit=(-?\d+) default=[01] ppm=(\d+) fault=0 "
                  r"warning=(disabled|normal|pending|active) latest=none storage_fault=0 uncertain=0 "
                  r"armed=([01]) roundtrip_us=([1-9]\d*)")


def commands(rows, boot, size, *, in_progress=False):
    source = iter(rows)
    end = 0
    for line in source:
        start = re.fullmatch(r"COMMAND (READ|DISCONNECT) after=(\d+)", line)
        require(start and end <= int(start[2]) <= size, "unordered S3 command")
        begin = int(start[2])
        response = None
        for event in source:
            if done := re.fullmatch(r"END (PASS|FAIL) after=(\d+)", event):
                end = int(done[2])
                require(begin <= end <= size, "unordered S3 completion")
                if start[1] == "DISCONNECT":
                    require(not response and done[1] == "PASS" and next(source, None) is None, "bad disconnect")
                    return
                require((done[1] == "PASS") == bool(response), "inconsistent S3 verdict")
                yield begin, end, response
                break
            if value := READ.fullmatch(event):
                require(value[1] == boot and response is None, "wrong peer or duplicate response")
                if value[6] == "1":  # A reconnect can also produce an unarmed, automatic read.
                    response = value
            else:
                require(re.fullmatch(r"DOWN reason=\d+|CONNECTED target=RoomAir|FAIL stage=\w+ status=-?\d+",
                                     event), "unexpected console row")
        else:
            raise ValueError("incomplete S3 command")
    require(in_progress, "expected final disconnect")


def compare(monitor, console, boot, hours=None, *, in_progress=False):
    require(not hours or not in_progress, "completed trial requires the final disconnect")
    positions, times, states, offline = [], [], [], []
    down = None
    for n, line in enumerate(monitor, 1):
        if row := SAMPLE.fullmatch(line):
            positions.append(n)
            times.append(int(row[2]))
            warning = ("normal", "pending", "active")[int(row[8])] if int(row[7]) else "disabled"
            states.append((row[6], row[7], row[3], warning))
        elif LOSS.fullmatch(line) and down is None:
            down = n
        elif line == "WIFI lease" and down is not None:
            offline.append((down, n))
            down = None

    sent = failed = crossed = 0
    per_hour = Counter()
    spans, timings, offline_us = [], [], [[] for _ in offline]
    for begin, end, reply in commands(console, boot, len(monitor), in_progress=in_progress):
        sent += 1
        first = bisect_right(positions, begin) - 1
        last = bisect_right(positions, end) - 1
        require(first >= 0, "read before first conversion")
        if reply is None:
            failed += 1
            continue
        # BLE carries no sample number. Match the state at the start of the
        # bracket or any conversion the host observed before the reply.
        require(reply.group(2, 3, 4, 5) in states[first:last+1], "BLE state outside its USB bracket")
        crossed += first != last
        elapsed = times[first] - times[0]
        per_hour[elapsed // HOUR] += 1
        spans.append(elapsed)
        duration = int(reply[7])
        timings.append(duration)
        for i, (lost, lease) in enumerate(offline):
            if lost <= begin <= end < lease:
                offline_us[i].append(duration)

    require(timings, "no successful S3 reads")
    counts = [per_hour[i] for i in range(hours or max(per_hour) + 1)]
    require(not hours or all(counts), "missing S3 reads for a full hour")
    return dict(requests=sent, failed=failed, successes_by_hour=counts, crossed_conversion=crossed,
                longest_gap_between_read_windows_ms=max((b-a for a, b in zip(spans, spans[1:])), default=None),
                roundtrip_us=stats(timings), during_wifi_loss_us=[stats(values) for values in offline_us],
                monitor_link_events=dict(Counter(line for line in monitor if line.startswith("BLE "))))


def observations(result, lines, rows, hours=None, *, in_progress=False):
    summary = compare(lines, rows, result["delivery"]["boots"][0]["boot"], hours, in_progress=in_progress)
    require(len(summary["during_wifi_loss_us"]) == len(result["outages"]), "outage counts differ")
    for event, timing in zip(result["outages"], summary["during_wifi_loss_us"]):
        if event["deliberate"] and event["disconnect_to_lease_ms"][1] >= 600_000:
            require(timing, "no BLE read during the long hold")
    return summary


def check(folder, hours=None):
    result = report(folder, hours)
    log = (folder / "console.txt").read_bytes()
    summary = observations(result, (folder / "01.txt").read_text().splitlines(),
                           log.decode("ascii").splitlines(), hours)
    return dict(capture_sha256=result["delivery"]["capture_sha256"], console_sha256=sha256(log).hexdigest(),
                **summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--hours", type=int, choices=[12])
    args = parser.parse_args()
    try:
        print(json.dumps(check(args.folder, args.hours), indent=2))
    except (ValueError, OSError) as error:
        raise SystemExit(f"Cannot verify BLE observations. {error}")
