"""Check the ten-minute Room Monitor hold, alongside Delivery/replay.py.

The pairs of elapsed milliseconds are estimates from adjacent conversion
timestamps in log order. The network and storage events lack timestamps of
their own. Load is occupied outbox slots. Operation times include scheduling.
"""
import argparse
from bisect import bisect_left
from collections import defaultdict, deque
import json
from pathlib import Path
import re
import sys

from replay import SEND, STORE, monitor, require

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "RoomMonitor"))
from Trial.report import BLE, PANEL, READ, SAMPLE, SET, panel, stats


def station(lines, sample_positions, times):
    leases = [i for i, line in enumerate(lines) if line == "WIFI lease"]
    drops = [i for i, line in enumerate(lines) if re.fullmatch(r"WIFI disconnected reason=8(?: rssi=-?\d+)?", line)]
    require(len(leases) == 2 and len(drops) == 1 and lines.count("WIFI drop=ESP_OK") == 1
            and sum(line.startswith("WIFI ") for line in lines) == 5,
            "expected a deliberate disconnect and a new lease")
    down, up = drops[0], leases[1]
    confirmation = lines.index("WIFI drop=ESP_OK")
    # The Wi-Fi event and the host command can print in either order.
    require(leases[0] < down < up and abs(confirmation - down) == 1, "misplaced disconnect")
    require(lines.count("ROOM HTTP status=0 port=80") == lines.count("WIFI source=ok") == 1
            and lines.index("ROOM HTTP status=0 port=80") < lines.index("WIFI source=ok") < down,
            "missing HTTP or archive setup")
    require(not any(line.startswith("SEND ") for line in lines[down:up]), "upload during hold")

    def before(index):
        return bisect_left(sample_positions, index)

    # These events have no timestamp. Bracket each using the conversion either
    # side in USB order. This includes rejoin time and assumes print order.
    def elapsed(start, end):
        a, b = before(start), before(end)
        require(0 < a < b < len(times), "missing neighboring conversions")
        return [times[b] - times[a + 1], times[b + 1] - times[a]]

    releases = {int(r[3]): (i, int(r[4])) for i, line in enumerate(lines)
                if (r := STORE.fullmatch(line)) and r[1] == "released"}
    first, last = before(down) + 1, before(up)
    require(first == 6 and releases[5][0] < min(down, confirmation) and releases[5][1] == 0 and releases[6][0] > up,
            "expected an empty queue after release 5 and recovery from 6")
    saved = [int(r[3]) for line in lines[down:up] if (r := STORE.fullmatch(line)) and r[1] == "saved"]
    require(saved == list(range(first, last + 1)), "missing durable saves while disconnected")
    outage = elapsed(down, up)
    require(outage[0] <= 600_000 <= outage[1], "conversion times do not bracket the 600-second hold")
    # The neighboring timestamps alone cannot distinguish a one-sample shift.
    require(len(saved) == 127, "expected the recorded 127 saves within the interruption")
    empty = next(seq for seq, (line, depth) in releases.items() if line > up and depth == 0)
    drain = releases[empty][0]

    def serialized_us(stop):
        # A new head cannot start until its predecessor is released. Saves
        # can overlap an upload, so exclude them from this lower bound.
        work = 0
        for line in lines[up + 1:stop + 1]:
            if send := SEND.fullmatch(line):
                work += int(send[4])
            elif (entry := STORE.fullmatch(line)) and entry[1] == "released":
                work += int(entry[5])
        require(work <= elapsed(up, stop)[1] * 1000, "serialized work exceeds the USB time bracket")
        return work

    return dict(offline_first=first, offline_last=last, saved_offline=len(saved),
                disconnect_to_lease_ms=outage, lease_to_last_offline_release_ms=elapsed(up, releases[last][0]),
                lease_to_empty_ms=elapsed(up, drain), first_empty_release=empty,
                serialized_to_last_offline_release_us=serialized_us(releases[last][0]),
                serialized_to_empty_us=serialized_us(drain),
                new_readings_while_draining=empty - last, released_while_draining=empty - first + 1)


def load(lines, samples, times, queue, window):
    storage = [row for line in lines if (row := STORE.fullmatch(line))]
    sends = [row for line in lines if (row := SEND.fullmatch(line))]
    gaps = {n: times[n] - times[n - 1] for n in range(2, len(times) + 1)}
    require(max(gaps.values()) < 2 * min(gaps.values()), "gap spans two observed conversion intervals")
    stacks = dict(sampler=min(int(row[10]) for row in samples.values()),
                  storage=min(int(row[6]) for row in storage), upload=min(int(row[5]) for row in sends))
    heap = min(int(row[11]) for row in samples.values())
    require(0 < stacks["sampler"] <= 5120 and 0 < stacks["storage"] <= 4096
            and 0 < stacks["upload"] <= 8192 and heap > 0, "invalid stack or heap sample")
    require(all(int(row[5]) > 0 for row in storage) and all(int(row[4]) > 0 for row in sends),
            "missing operation time")
    hold = range(window["offline_first"], window["offline_last"] + 1)

    def cost(kind, during_hold=None):
        durations = {int(row[3]): int(row[5]) for row in storage if row[1] == kind and
                     (during_hold is None or (int(row[3]) in hold) == during_hold)}
        return dict(**stats(list(durations.values())), slowest_seq=max(durations, key=durations.get))

    return dict(conversions=len(times), cadence_ms=stats(list(gaps.values())),
                longest_ending_at=max(gaps, key=gaps.get), minimum_stack_bytes=stacks,
                minimum_internal_heap_bytes=heap, peak_depth=queue["max_depth"], capacity=queue["capacity"],
                peak_percent=round(100 * queue["max_depth"] / queue["capacity"], 2),
                saved_us=cost("saved"), released_us=cost("released"),
                saved_during_hold_us=cost("saved", True), saved_outside_hold_us=cost("saved", False),
                sends=queue["sends"], send_us=stats([int(row[4]) for row in sends]))


def display(lines, boot, samples, window):
    rows = [PANEL.fullmatch(line) for line in lines]
    require(rows and all(r and r[5] == boot and r[1] in ("LIVE", "OFFLINE") and int(r[2]) in samples
                         for r in rows), "missing or mismatched display trace")
    readings = {seq: tuple(map(int, row.groups()[2:5])) for seq, row in samples.items()}
    summary = panel(lines, boot, readings, False)
    require(not summary["skipped_poll_numbers"] and not summary["poll_counter_restarts"], "panel poll gap")
    # A failed GET may also happen during normal use. Isolate the sustained
    # stretch by the oldest retained reading and require a live view either side.
    offline = [i for i, r in enumerate(rows) if r[1] == "OFFLINE"]
    require(offline, "missing offline panel")
    begin = end = max(offline, key=lambda i: int(rows[i][3]))
    while begin and rows[begin - 1][1] == "OFFLINE":
        begin -= 1
    while end + 1 < len(rows) and rows[end + 1][1] == "OFFLINE":
        end += 1
    require(begin and end + 1 < len(rows) and rows[begin - 1][1] == rows[end + 1][1] == "LIVE",
            "missing live views around the interruption")
    held = int(rows[begin - 1][2])
    resumed = int(rows[end + 1][2])
    ages = [int(r[3]) for r in rows[begin:end + 1]]
    require(held < window["offline_first"] and ages[0] < 12 and ages[-1] - ages[0] >= 600 and
            all(int(r[2]) == held for r in rows[begin:end + 1]), "panel did not retain the last value")
    # This trace showed every conversion from 132 through the final sample.
    # A different live-only client is free to skip intermediate readings.
    after = rows[end + 1:]
    live = {int(r[2]) for r in after if r[1] == "LIVE"}
    require(live == set(range(window["offline_last"], max(samples) + 1)), "missing live views after recovery")
    failed = {int(r[4]): int(r[2]) for r in after if r[1] == "OFFLINE"}
    return dict(retained_seq=held, oldest_retained_s=ages[-1], offline_age_span_s=ages[-1] - ages[0],
                resumed_seq=resumed, offline_rows=len(ages), distinct_live=summary["distinct_live"],
                non_hold_offline_rows=len(offline) - len(ages), polls_after_resume=len({r[4] for r in after}),
                offline_polls_after_resume=len(failed), retained_per_offline_poll_after_resume=list(failed.values()),
                last_matched=summary["last_matched"])


def ble(lines, console, boot, samples, window):
    # Read replies carry ppm and revision but no sequence. Check them against
    # the monitor USB windows which the driver captured around each command.
    events = [(i, line) for i, line in enumerate(lines) if line.startswith("BLE ")]
    require(len(events) == 4 and events[0][1] == "BLE connected" and
            re.fullmatch(r"BLE down reason=\d+", events[-1][1]), "unexpected BLE link events")
    require(sum(line.startswith("ROOM seq=") for line in lines[:events[0][0]]) == 2 and
            sum(line.startswith("ROOM seq=") for line in lines[:events[-1][0]]) == 161,
            "BLE did not span the expected monitor interval")
    edits = []
    for pos, line in events[1:3]:
        row = BLE.fullmatch(line)
        require(row and row[1] == "0" and int(row[2]), "unsuccessful BLE service")
        edits.append((sum(s.startswith("ROOM seq=") for s in lines[:pos]), int(row[2])))
    require([seq for seq, _ in edits] == [9, 142], "wrong edit windows")
    for seq, sample in samples.items():
        expected = (1, 1000) if seq <= 9 else (2, 900) if seq <= 142 else (3, 1000)
        require((int(sample[6]), int(sample[7])) == expected and sample[8] == "0",
                f"wrong setting or warning at reading {seq}")

    plan = [(2, "CONNECT"), (2, "READ"), (9, "READ"), (9, "SET 900"), (9, "READ")]
    plan += [(n, "READ") for n in (17, 36, 55, 63, 64, 81, 96, 119, 128, 132, 134, 136, 138, 140, 142)]
    plan += [(142, "SET 1000"), (142, "READ"), (161, "READ"), (161, "DISCONNECT"), (161, "ID")]
    stream = iter(console)
    revision, limit, changed = 1, 1000, 0
    reads, writes = [], []
    for seq, command in plan:
        require(next(stream, "") == f"BEFORE seq={seq}" and next(stream, "") == f"COMMAND {command}",
                f"missing {command} at {seq}")
        line = next(stream, "")
        if command in ("READ", "CONNECT"):
            reply = READ.fullmatch(line)
            require(reply and reply[1] == boot and int(reply[2]) > 0, "wrong BLE peer or read time")
            value = dict(part.split("=") for part in line.split()[1:])
            require(value["ppm"] == samples[seq][3] and int(value["revision"]) == revision
                    and int(value["limit"]) == limit and int(value["armed"]) == (command == "READ")
                    and value["latest"] == ("saved" if changed else "none")
                    and value["warning"] == ("awaiting" if changed == seq else "normal")
                    and value["fault"] == value["default"] == value["storage_fault"] == value["uncertain"] == "0",
                    f"BLE read disagrees with monitor or edit history at {seq}")
            if command == "CONNECT":
                require(next(stream, "") == "CONNECTED target=RoomAir", "missing connection confirmation")
            reads.append((seq, int(reply[2])))
        elif command.startswith("SET "):
            reply = SET.fullmatch(line)
            require(reply and command == "SET " + reply["ppm"] and reply["att"] == "0"
                    and int(reply["duration"]) > 0, "incorrect BLE write or acknowledgement")
            revision, limit, changed = revision + 1, int(reply["ppm"]), seq
            writes.append(int(reply["duration"]))
        elif command == "DISCONNECT":
            require(re.fullmatch(r"DOWN reason=\d+", line), "missing BLE disconnect")
        else:
            require(line.startswith("ID profile=sense ") and " target=RoomAir linked=0 " in line,
                    "missing final idle console check")
        require(next(stream, "") == "END PASS" and next(stream, "") == f"AFTER seq={seq}",
                f"unsuccessful or unbracketed {command} at {seq}")
    require(next(stream, None) is None, "unexpected console activity")
    first, last, empty = window["offline_first"], window["offline_last"], window["first_empty_release"]
    require(first <= 9 < last < 142 < empty, "expected one offline edit and one during catchup")
    # A console bracket at the last pre-lease sample can straddle the lease.
    # Count only read windows entirely inside each phase.
    return dict(read_roundtrip_us=stats([us for _, us in reads]),
                offline_read_windows=[n for n, _ in reads if first <= n < last],
                catchup_read_windows=[n for n, _ in reads if last < n < empty],
                edit_service_us=[us for _, us in edits], edit_roundtrip_us=writes)


def check(lines, console, views):
    queue = monitor(lines, deque(), {}, defaultdict(list))
    require(queue["saved"] == queue["released"] == 165 and queue["capacity"] == 3969,
            "expected 165 saved and released readings and the trial outbox")
    samples, positions = {}, []
    for i, line in enumerate(lines):
        if row := SAMPLE.fullmatch(line):
            samples[int(row[1])] = row
            positions.append(i)
    times = {seq: int(row[2]) for seq, row in samples.items()}
    window = station(lines, positions, times)
    return dict(station=window, load=load(lines, samples, times, queue, window),
                ble=ble(lines, console, queue["boot"], samples, window),
                panel=display(views, queue["boot"], samples, window))


def run(folder):
    return check(*[(folder / name).read_text().splitlines() for name in ("01.txt", "console.txt", "panel.txt")])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    try:
        print(json.dumps(run(parser.parse_args().folder), indent=2))
    except (ValueError, OSError) as error:
        raise SystemExit(f"Cannot check this interruption: {error}")
