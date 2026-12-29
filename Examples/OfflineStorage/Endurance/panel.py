"""Match the round panel's retained and recovered readings to a drained monitor boot."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path

from report import FRESH, HOUR, report
from Trial.report import PANEL, SAMPLE, panel, require


def extract(raw, boot, last):
    # The private capture can start before SOURCE or extend past the final drain.
    # Take one contiguous run of complete views. Never copy arbitrary USB output.
    selected = []
    ended = False
    for number, line in enumerate(raw, 1):
        require(not line.startswith("DISPLAY halted"), "display halted")
        if not line.startswith("DISPLAY state"):
            continue
        row = PANEL.fullmatch(line)
        require(row, f"incomplete display observation at line {number}")
        if row[5] != boot or int(row[2]) > last:
            ended |= bool(selected)
            continue
        require(not ended, "panel switched away and back inside the selected interval")
        selected.append(line)
    return selected


def check_hold(views, times, event):
    # The panel and monitor have independent clocks. Match by sequence instead
    # of assuming that the display had polled the trigger conversion already.
    trigger = event["after_seq"]
    last = trigger + event["offline_conversions"]
    before = next((i for i in reversed(range(len(views)))
                   if views[i][0] == "LIVE" and views[i][1] <= trigger), None)
    after = next((i for i, (state, seq, _) in enumerate(views) if state == "LIVE" and seq > trigger), None)
    require(before is not None and after is not None, f"missing live views around hold at {trigger}")
    retained, resumed = views[before][1], views[after][1]
    require(times[trigger] - times[retained] < FRESH and resumed >= last,
            f"live readings inconsistent with hold at {trigger}")
    gap = views[before + 1:after]
    require(any(state == "OFFLINE" and age * 1000 >= FRESH for state, _, age in gap),
            f"no aged offline reading during hold at {trigger}")
    require(all(seq == retained for _, seq, _ in gap), f"changed reading during hold at {trigger}")
    ages = [age for _, _, age in gap]
    # Allow one freshness interval at each edge for polling and USB ordering.
    # A lone late observation cannot demonstrate retention throughout a hold.
    require(ages[0] * 1000 <= times[trigger] - times[retained] + FRESH and
            abs(times[resumed] - times[retained] - ages[-1] * 1000) <= FRESH and
            all(0 <= (b - a) * 1000 <= FRESH for a, b in zip(ages, ages[1:])),
            f"incomplete age trace during hold at {trigger}")
    return dict(after_seq=trigger, retained_seq=retained, oldest_retained_s=ages[-1],
                rows_by_state=dict(Counter(state for state, _, _ in gap)),
                resumed_seq=resumed, first_empty_release=event["first_empty_release"])


def steady_polls(lines, events):
    # A redraw can repeat a poll. Count its first view only. Stay inside
    # live boundaries to exclude the planned loss and catch-up at each end.
    polls = []
    for line in lines:
        row = PANEL.fullmatch(line)
        n = int(row[4])
        if not polls or n != polls[-1][0]:
            polls.append((n, row[1], int(row[2])))
    counts = Counter()
    longest = recovered = gaps = windows = 0
    edges = [e["after_seq"] for e in events] + [polls[-1][2] + 1]
    for start, stop in zip([0] + [e["first_empty_release"] for e in events], edges):
        live = [i for i, (_, state, seq) in enumerate(polls) if state == "LIVE" and start < seq < stop]
        if len(live) < 2:
            continue
        windows += 1
        run = 0
        previous = None
        for n, state, _ in polls[live[0]:live[-1] + 1]:
            if previous is not None and n != previous + 1:
                gaps += 1
                run = 0
            if state == "LIVE" and run:
                recovered += 1
            run = run + 1 if state == "OFFLINE" else 0
            longest = max(longest, run)
            counts[state] += 1
            previous = n
    return dict(windows=windows, first_view_by_state=dict(counts), numbering_breaks=gaps,
                longest_consecutive_offline_polls=longest, offline_followed_by_live=recovered)


def missed_ranges(live, last):
    # Count sensor identities with no LIVE observation. A repeated redraw
    # and a repeated ppm value do not add or remove a sequence number.
    ranges = []
    previous = 0
    for seq in [*sorted(live), last + 1]:
        if seq > previous + 1:
            ranges.append([previous + 1, seq - 1])
        previous = seq
    return ranges


def check(folder, hours=None, source=None):
    run = report(folder, hours)
    boot = run["delivery"]["boots"][0]["boot"]
    samples, times = {}, {}
    for line in (folder / "01.txt").read_text().splitlines():
        if row := SAMPLE.fullmatch(line):
            seq, ms, ppm, temp, rh = map(int, row.groups()[:5])
            samples[seq] = ppm, temp, rh
            times[seq] = ms

    path = folder / "panel.txt"
    if source is not None:
        lines = extract(source.read_text(encoding="ascii", errors="replace").splitlines(), boot, max(samples))
        data = "".join(line + "\n" for line in lines).encode("ascii")
    else:
        data = path.read_bytes()
        lines = data.decode("ascii").splitlines()

    # Reuse the same value, redraw, age and poll-order checks as Room Monitor.
    summary = panel(lines, boot, samples, allow_other_boots=False)
    views = []
    live = set()
    for n, line in enumerate(lines, 1):
        row = PANEL.fullmatch(line)
        require(row and row[1] in ("LIVE", "STALE", "OFFLINE", "BAD DATA") and int(row[2]) in samples,
                f"expected a matched panel reading at line {n}")
        state, seq, age = row[1], int(row[2]), int(row[3])
        require(not views or seq >= views[-1][1], f"panel sequence regressed at line {n}")
        views.append((state, seq, age))
        if state == "LIVE":
            live.add(seq)

    holds = []
    for event in run["outages"]:
        if event["deliberate"]:
            span = event["disconnect_to_lease_ms"]
            require(span, "missing conversion after reconnect")
            if span[1] >= 600_000:
                holds.append(check_hold(views, times, event))
    require(holds, "expected a deliberate ten-minute hold")
    bins = Counter((times[seq] - times[1]) // HOUR for seq in live)
    counts = [bins[h] for h in range(hours or (run["span_ms"] // HOUR + 1))]
    require(not hours or all(counts), "missing live panel observations for a full hour")
    if source is not None:
        with path.open("xb") as output:
            output.write(data)
    return dict(boot=boot, capture_sha256=run["delivery"]["capture_sha256"],
                panel_sha256=sha256(data).hexdigest(), first_matched=summary["first_matched"],
                last_matched=summary["last_matched"], distinct_live=len(live), distinct_live_by_hour=counts,
                distinct_live_after_hours=len(live) - sum(counts),
                missing_live_ranges=missed_ranges(live, max(samples)),
                rows_by_state=summary["matched_rows_by_state"], skipped_poll_numbers=summary["skipped_poll_numbers"],
                poll_counter_restarts=summary["poll_counter_restarts"], holds=holds,
                between_outages=steady_polls(lines, run["outages"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="delivery export containing 01.txt and panel.txt")
    parser.add_argument("--hours", type=int, choices=[12], help="require the full scheduled trial")
    parser.add_argument("--extract", type=Path, help="extract panel.txt once from a private AIR_TRACE capture")
    args = parser.parse_args()
    try:
        print(json.dumps(check(args.folder, args.hours, args.extract), indent=2))
    except (ValueError, OSError, csv.Error) as error:
        raise SystemExit(f"Cannot verify display observations. {error}")
