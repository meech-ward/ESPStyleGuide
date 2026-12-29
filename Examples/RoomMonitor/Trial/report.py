"""Compare one Room Monitor boot with the round panel and optional BLE console."""
import argparse
from collections import Counter, defaultdict
import json
from math import ceil
from pathlib import Path
import re
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from Archive.reconcile import BOOT, SAMPLE, require

# AirDisplay's SPI trace records the sample used for the view, including
# historical values. A USB row can be a redraw of the same HTTP poll.
PANEL = re.compile(
    r"DISPLAY state=(SET SOURCE|WAITING|LIVE|STALE|OFFLINE|BAD DATA|SENSOR) "
    r"seq=(\d+) age_s=(\d+) page=[012] draw_us=[1-9]\d* hash=00000000 "
    r"stack=\d+ worker=\d+ heap=\d+ dma=\d+ poll=(\d+) "
    r"boot=([0-9a-f]{16}) ppm=(\d+) temp_mc=(-?\d+) rh_milli=(\d+)")
BLE = re.compile(r"BLE edit att=(\d+) service_us=(\d+)(?: stack=(\d+))?")
WEB = re.compile(r"WEB edit result=(saved|rejected|conflict|busy|failed|uncertain) service_us=(\d+)")
READ = re.compile(
    r"READ boot=([0-9a-f]{16}) revision=\d+ limit=-?\d+ default=[01] ppm=-?\d+ fault=[01] "
    r"warning=\w+ latest=\w+ storage_fault=[01] uncertain=[01] armed=[01] roundtrip_us=(\d+)")
SET = re.compile(r"SET ppm=(?P<ppm>\d+) att=(?P<att>\d+) roundtrip_us=(?P<duration>\d+)")
FAIL = re.compile(r"FAIL stage=([a-z_]+) status=-?\d+")


def stats(values):
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    return dict(n=n, min=ordered[0], median=median(ordered), p95=ordered[ceil(0.95 * n) - 1], max=ordered[-1])


def grouped(times):
    return {outcome: stats(durations) for outcome, durations in times.items()}


def monitor(lines):
    boot = None
    samples = {}
    previous_ms = -1
    ble, web = defaultdict(list), defaultdict(list)
    for n, line in enumerate(lines, 1):
        if line.startswith("ROOM boot="):
            match = BOOT.fullmatch(line)
            require(match and int(match[1], 16) and boot is None, f"bad boot or restart at monitor line {n}")
            boot = match[1]
        elif line.startswith("ROOM seq="):
            match = SAMPLE.fullmatch(line)
            require(boot and match, f"bad sample or missing boot at monitor line {n}")
            seq, ms, ppm, temp, rh = map(int, match.groups()[:5])
            require(seq and (not samples or seq == next(reversed(samples)) + 1) and ms > previous_ms,
                    f"missing or reordered sample at monitor line {n}")
            require(seq < 2**32 and ppm <= 65535 and -45000 <= temp <= 130000 and rh <= 100000,
                    f"out of range at monitor line {n}")
            samples[seq] = (ppm, temp, rh)
            previous_ms = ms
        elif line.startswith(("BLE edit ", "WEB edit ")):
            pattern, times = (BLE, ble) if line.startswith("BLE") else (WEB, web)
            match = pattern.fullmatch(line)
            require(boot and match, f"invalid edit at monitor line {n}")
            times[match[1]].append(int(match[2]))
    require(boot and samples, "need one monitor boot and at least one sample")
    return boot, samples, dict(ble_service_us_by_att=grouped(ble), web_service_us_by_result=grouped(web))


def panel(lines, boot, samples, allow_other_boots):
    rows, matched = Counter(), Counter()
    values, live = {}, set()
    first, last = min(samples), max(samples)
    previous = None
    gaps = repeats = resets = other = 0
    for n, line in enumerate(lines, 1):
        if line.startswith("DISPLAY ready "):
            require(line == "DISPLAY ready mode=spi port=80 strip=4800", "unexpected panel profile")
            previous = None
        if line.startswith("DISPLAY halted"):
            raise ValueError(f"display halted at line {n}")
        if not line.startswith("DISPLAY state="):
            continue
        row = PANEL.fullmatch(line)
        require(row, f"expected an SPI panel trace row with boot and values at line {n}")
        state, source = row[1], row[5]
        seq, age, poll = map(int, (row[2], row[3], row[4]))
        value = tuple(map(int, row.groups()[5:]))
        rows[state] += 1
        if seq:
            require(poll and int(source, 16) and state not in ("SET SOURCE", "WAITING") and age <= 86400,
                    f"invalid nonempty view at panel line {n}")
            require((state != "LIVE" or age < 12) and (state != "STALE" or age >= 12),
                    f"state contradicts age at panel line {n}")
        else:
            require(not (age or int(source, 16) or any(value)) and state not in ("LIVE", "STALE"),
                    f"invalid empty view at panel line {n}")

        if previous and poll:
            old_poll, old_state, old_seq, old_age, old_boot = previous
            expected = "STALE" if old_state == "LIVE" and age >= 12 else old_state
            if poll == 1 and (old_poll != 1 or (state, seq, source) != (expected, old_seq, old_boot)):
                resets += 1  # A replacement HTTP client starts at one, even after a single poll.
            elif poll == old_poll:
                require((state, seq, source) == (expected, old_seq, old_boot),
                        f"contradictory redraw at panel line {n}")
                repeats += 1
            else:
                require(poll > old_poll, f"poll counter regressed at panel line {n}")
                gaps += poll - old_poll - 1
                if poll == old_poll + 1 and state in ("OFFLINE", "BAD DATA"):
                    require((seq, source) == (old_seq, old_boot), f"changed retained sample at panel line {n}")
            if poll >= old_poll and seq and source == old_boot:
                require(seq > old_seq or (seq == old_seq and age >= old_age),
                        f"sample or age regressed at panel line {n}")
        previous = (poll, state, seq, age, source) if poll else None

        if not seq:
            continue
        if source != boot:
            require(allow_other_boots, f"another monitor boot at panel line {n}")
            other += 1
            continue
        require(values.setdefault(seq, value) == value, f"sample {seq} changed on the panel")
        if first <= seq <= last:
            require(samples[seq] == value, f"panel disagrees with monitor at sample {seq}")
            matched[state] += 1
            if state == "LIVE":
                live.add(seq)

    seen = samples.keys() & values.keys()
    require(seen, "no shared reading between monitor and panel")
    lo, hi = min(seen), max(seen)
    return dict(all_rows_by_state=dict(rows), same_poll_redraws=repeats, poll_counter_restarts=resets,
                skipped_poll_numbers=gaps, other_boot_rows=other,
                panel_ids_before=sorted(k for k in values if k < first),
                panel_ids_after=sorted(k for k in values if k > last),
                monitor_count_before=lo - first, monitor_count_after=last - hi,
                first_matched=lo, last_matched=hi, matched_rows_by_state=dict(matched),
                distinct_matched=len(seen), distinct_live=len(live),
                matched_never_live=sorted(seen - live), unseen_inside=sorted(set(range(lo, hi + 1)) - seen))


def central(lines, boot):
    reads, writes, failed = [], defaultdict(list), Counter()
    for n, line in enumerate(lines, 1):
        if line.startswith("READ boot="):
            match = READ.fullmatch(line)
            require(match and match[1] == boot, f"invalid read or wrong boot at console line {n}")
            reads.append(int(match[2]))
        elif line.startswith("SET ppm="):
            match = SET.fullmatch(line)
            require(match, f"invalid write at console line {n}")
            writes[match["att"]].append(int(match["duration"]))
        elif line.startswith("FAIL stage="):
            match = FAIL.fullmatch(line)
            require(match, f"invalid failure at console line {n}")
            failed[match[1]] += 1
    require(reads or writes or failed, "no BLE console activity")
    return dict(read_roundtrip_us=stats(reads), set_roundtrip_us_by_att=grouped(writes),
                failed_stages=dict(failed))


def report(sensor_lines, panel_lines, central_lines=None, allow_other_boots=False):
    boot, samples, timings = monitor(sensor_lines)
    summary = dict(boot=boot, first_seq=min(samples), last_seq=max(samples), **timings)
    if panel_lines is not None:
        summary["panel"] = panel(panel_lines, boot, samples, allow_other_boots)
    if central_lines is not None:
        summary["s3"] = central(central_lines, boot)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("monitor", type=Path)
    parser.add_argument("panel", type=Path, nargs="?", help="round panel USB log with AIR_TRACE")
    parser.add_argument("--central", type=Path, help="S3 USB log for this boot")
    parser.add_argument("--allow-other-boots", action="store_true",
                        help="count panel samples from other boots separately")
    args = parser.parse_args()
    try:
        print(json.dumps(report(args.monitor.read_text().splitlines(),
                                args.panel.read_text().splitlines() if args.panel else None,
                                args.central.read_text().splitlines() if args.central else None,
                                args.allow_other_boots), indent=2))
    except (ValueError, OSError) as exc:
        raise SystemExit(f"Cannot compare this trial: {exc}")
