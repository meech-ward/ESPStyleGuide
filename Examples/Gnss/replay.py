"""Check a GNSS gap or live capture offline. No board or serial access."""

import argparse
from pathlib import Path
import re


RX_PIN = {"c6": 17, "sense": 44, "plus": 44}
ROW = re.compile(
    r"GNSS ms=(\d+) state=(waiting|no_fix|estimated|fix|timeout) bytes=(\d+) errors=0 "
    r"reports=(\d+) fixes=(\d+) repeats=(\d+) rejected=(\d+) other=(\d+) stack=(\d+)"
)
REPORT = {"fix", "no_fix", "estimated"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sample(line):
    match = ROW.fullmatch(line)
    require(match, "Expected a complete status row with zero UART errors")
    ms, state, *values = match.groups()
    received, reports, fixes, repeats, rejected, other, stack = map(int, values)
    require(stack > 0 and fixes <= reports and reports + other <= received, "Invalid counters")
    require(state not in REPORT or reports, "Reported a state before a GGA")
    require(state != "fix" or fixes, "Claimed a fix with no valid fix")
    require(state not in {"no_fix", "estimated"} or fixes < reports, "Missing a non-fix report")
    require(state != "waiting" or not reports, "Waiting after a GGA")
    return int(ms), state, received, (reports, fixes, repeats, rejected, other), stack


def check_boot(lines, elf, profile):
    require(profile in RX_PIN, "Unknown board profile")
    require(re.fullmatch("[0-9a-f]{64}", elf), "Use the full expected ELF SHA-256")
    expected = f"GNSS ready rx={RX_PIN[profile]} baud=9600 elf={elf}"
    require(lines and lines[0] == expected, "Wrong boot, RX pin or image")


def live(lines, elf, profile="c6", min_seconds=30):
    """Require a continuous stream of fresh reports. Fix times are status-row observations."""
    check_boot(lines, elf, profile)
    require(min_seconds > 0 and len(lines) > 1, "Need a positive duration and live status rows")
    previous = None
    first_report = last_report = None
    first_fix = last_fix = None
    acquisitions = losses = 0
    carried = backlog = 0
    for line in lines[1:]:
        ms, state, received, counts, stack = sample(line)
        require(state != "timeout", "Receiver timed out")
        if previous is None:
            # The firmware logs the very first UART read, at most 256 bytes.
            require(received <= 256 and stack <= 4096, "Missing first read or impossible stack")
            started = ms
            old_state, delta_ms, data, changes = "waiting", ms, received, counts
        else:
            old_ms, old_state, old_received, old_counts, old_stack = previous
            delta_ms = ms - old_ms
            require(0 < delta_ms <= 1500 and (delta_ms >= 1000 or state != old_state),
                    "Missing or mistimed status row")
            require(stack <= old_stack, "Stack watermark increased")
            data = received - old_received
            changes = tuple(new - old for new, old in zip(counts, old_counts))
        previous = ms, state, received, counts, stack

        reports, fixes, repeats, rejected, other = changes
        require(data >= 0 and min(changes) >= 0 and fixes <= reports, "Inconsistent counter change")
        require(not repeats or counts[1], "Repeat before any fix")
        # 9600 8N1 admits under one byte/ms. Allow a buffered UART burst.
        backlog = max(0, backlog + data - delta_ms)
        require(backlog <= 2048 + 256 + 128, "Byte count exceeds UART budget")
        # Shortest accepted GGA is 26 bytes. Fixes require at least 25 more.
        # One unfinished line (up to 128 bytes) can cross a status boundary.
        minimum = 26 * reports + 25 * fixes + 51 * repeats + 11 * other + rejected
        carried = min(128, carried + data - minimum)
        require(carried >= 0 and (data or not (reports or repeats or other)), "Missing sentence bytes")
        if reports:
            require(fixes if state == "fix" else reports > fixes, "Latest state contradicts new reports")
            if first_report is None:
                first_report = ms
                first_count = counts[0]
            last_report = ms
        else:
            require(state == old_state, "State changed without a report")
            since = started if last_report is None else last_report
            require(ms - since < 3000, "No fresh GGA for three seconds")

        if state == "fix":
            if old_state != "fix":
                acquisitions += 1
            if first_fix is None:
                first_fix = ms
            if fixes:
                last_fix = ms
        elif old_state == "fix":
            losses += 1

    require(first_report is not None, "No GGA reports")
    duration = ms - first_report
    require(duration >= min_seconds * 1000, "Too little coverage after the first report")
    # A nominal 1 Hz feed can straddle status rows or lose an occasional sentence.
    require((counts[0] - first_count) * 1250 >= duration, "Fewer than 0.8 GGA reports per second")
    return dict(duration_ms=duration, state=state, bytes=received, reports=counts[0], fixes=counts[1],
                repeats=counts[2], rejected=counts[3], other=counts[4], stack=stack,
                acquisitions=acquisitions, losses=losses, first_fix_row_ms=first_fix, last_fix_row_ms=last_fix)


def replay(lines, elf, profile="c6"):
    check_boot(lines, elf, profile)
    begin, end = "GNSS gap begin", "GNSS gap end"
    require(lines.count(begin) == lines.count(end) == 1, "Expected exactly one gap")
    start, stop = lines.index(begin), lines.index(end)
    require(1 < start < stop - 1 < len(lines) - 2, "Missing phase")
    before = [sample(line) for line in lines[1:start]]
    gap = [sample(line) for line in lines[start + 1:stop]]
    after = [sample(line) for line in lines[stop + 1:]]

    rows = before + gap + after
    for a, b in zip(rows, rows[1:]):
        require(0 < b[0] - a[0] <= 1_500 and b[2] >= a[2], "Clock or byte count discontinuity")
    for group in (before + gap, after):
        for a, b in zip(group, group[1:]):
            require(all(x <= y for x, y in zip(a[3], b[3])), "Counter moved backwards")
            reports, fixes = b[3][0] - a[3][0], b[3][1] - a[3][1]
            require(fixes <= reports, "Fixes advanced without enough new reports")
            if b[1] in REPORT and b[1] != a[1]:
                require(fixes if b[1] == "fix" else reports > fixes, "State changed without a report")

    first = gap[0]
    require(first[1] in REPORT and first[3][0] >= 5, "Expected five reports before silence")
    require(all(row[3] == first[3] for row in gap), "Parser consumed a paused chunk")
    require(gap[-1][2] > first[2], "No UART traffic observed while discarding input")
    states = [row[1] for row in gap]
    require("timeout" in states, "Missing timeout")
    index = states.index("timeout")
    require(all(s == first[1] for s in states[:index]) and set(states[index:]) == {"timeout"},
            "Unexpected state during silence")
    elapsed = gap[index][0] - first[0]
    require(2_500 <= elapsed <= 3_500, "Timeout outside the 1 Hz bench window")
    require(4_500 <= after[0][0] - first[0] <= 5_000, "Wrong pause duration")
    require(after[0][1] == "waiting" and not any(after[0][3]), "Parser did not start clean")
    require(after[-1][1] in REPORT and after[-1][3][0] >= 5 and after[-1][2] > after[0][2],
            "Need five new reports and a current result")
    return elapsed, after[-1][3][1]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--elf", required=True)
    parser.add_argument("--profile", choices=RX_PIN, default="c6", help="Expected XIAO board (default c6)")
    parser.add_argument("--live", action="store_true", help="Check continuous traffic instead of a forced gap")
    parser.add_argument("--min-seconds", type=int, help="Live coverage after the first GGA (default 30)")
    args = parser.parse_args()
    if args.min_seconds is not None and not args.live:
        parser.error("--min-seconds requires --live")
    try:
        lines = args.capture.read_text().splitlines()
        if args.live:
            seconds = args.min_seconds if args.min_seconds is not None else 30
            summary = live(lines, args.elf, args.profile, seconds)
            print("GNSS live", *(f"{key}={value}" for key, value in summary.items()))
        else:
            delay, fixes = replay(lines, args.elf, args.profile)
            print(f"Gap recovered, timeout observed {delay} ms after pause, {fixes} fresh fixes after reset.")
    except ValueError as error:
        parser.error(str(error))
