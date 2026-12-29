"""Compare radio client wait times across writes with and without an erase."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from typing import NamedTuple
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "RoomMonitor")]
from Delivery import packet
from Delivery.replay import BOOT, SAMPLE, STORE, require
from Rotation import console
from Rotation.align import correlate, overlap
from Rotation.trace import APPEND
from Trial.report import stats

FILES = ("writes", "stamps", "web", "console")
EDIT = re.compile(r"BLE edit att=(\d+) service_us=(\d+)")


class Call(NamedTuple):
    kind: str
    begin: int
    end: int
    rtt: int
    target: int = 0
    service: int = 0


def appends(monitor, rows):
    saved = {int(row[3]): int(row[5]) for line in monitor
             if (row := STORE.fullmatch(line)) and row[1] == "saved"}
    samples = {int(row[1]): int(row[2]) for line in monitor if (row := SAMPLE.fullmatch(line))}
    intervals = {}
    rotations = []
    last = 0
    for line in rows:
        row = APPEND.fullmatch(line)
        require(row, "invalid write trace")
        seq, start, end, erase = map(int, row.groups())
        require(end - start == saved.get(seq) and start > last and seq not in intervals
                and samples[seq] * 1000 <= start, "write disagrees with monitor")
        intervals[seq] = start, end
        if erase:
            rotations.append(seq)
        last = end
    require(list(saved) == list(intervals) and rotations, "missing write or rotation")
    require(rotations == list(saved)[list(saved).index(rotations[0]) % 63::63], "unexpected sector spacing")
    return intervals, rotations, samples


def web_calls(lines, boot, samples):
    calls, stamps = [], []
    failed = last = revision = 0
    for line in lines:
        require(re.fullmatch(r"\d+,\d+,[0-9a-f]{16},\d+,\d+,\d+,\d+", line), "invalid web row")
        a, b, peer, seq, uptime, age, rev = line.split(",")
        a, b, seq, uptime, age, rev = map(int, (a, b, seq, uptime, age, rev))
        require(b > a >= last, "unordered HTTP calls")
        last = b
        if peer == "0" * 16:
            require(not any((seq, uptime, age, rev)), "failed HTTP call with data")
            failed += 1
            continue
        require(peer == boot and rev >= revision and rev > 0, "changed peer or regressed revision")
        require((seq == 0 and age == 0) or samples.get(seq) == uptime - age, "unknown HTTP sample")
        revision = rev
        stamps.append((a, b, 1000 * uptime, 1000))
        calls.append(Call("GET", a, b, b - a))
    return calls, stamps, failed


def usb_stamps(lines):
    result = []
    for line in lines:
        require(re.fullmatch(r"\d+,\d+,\d+", line), "invalid timestamp row")
        a, b, device = map(int, line.split(","))
        require(a < b and (not result or (a >= result[-1][1] and device > result[-1][2])),
                "unordered clock observation")
        result.append((a, b, device, 1))
    return result


def ble_calls(lines, boot, monitor):
    edits = [tuple(map(int, row.groups())) for line in monitor if (row := EDIT.fullmatch(line))]
    calls = []
    index = last = failed = 0
    opened = armed = None
    commands = []
    for line in lines:
        if row := console.BEGIN.fullmatch(line):
            require(not opened and int(row["start_us"]) >= last, "overlapping commands")
            opened = row
            kind = row["command"]
            commands.append(kind)
            target = int(row["target"])
            require((kind in ("READ", "SET")) == bool(target), "bad target")
            if kind == "SET":
                require(armed == (target, row["ppm"]), "write without matching read")
            armed = None
            value = None
        elif row := console.END.fullmatch(line):
            require(opened, "unexpected END")
            a, last = int(opened["start_us"]), int(row["end_us"])
            require(last > a, "invalid command duration")
            if row["result"] == "FAIL":
                failed += 1
            elif kind in ("READ", "SET"):
                require(value and value.re == getattr(console, kind), "missing command result")
                service = 0
                if kind == "READ":
                    require(value["armed"] == "1", "unarmed read")
                    armed = (target, value["limit"])
                else:
                    require(value["ppm"] == opened["ppm"] and int(value["att"]) == 0,
                            "incorrect edit response")
                    require(index < len(edits) and edits[index][0] == 0, "missing C6 edit")
                    service = edits[index][1]
                    index += 1
                rtt = int(value["roundtrip_us"])
                require(0 < rtt <= (last - a) * 1.001 and service <= rtt, "invalid round trip")
                calls.append(Call(kind, a, last, rtt, target, service))
            opened = None
        elif row := console.READ.fullmatch(line):
            require(opened and row["boot"] == boot, "unexpected BLE peer")
            if row["armed"] == "1":
                require(value is None, "duplicate READ")
                value = row
        elif row := console.SET.fullmatch(line):
            require(opened and value is None, "duplicate SET")
            value = row
        else:
            require(console.OTHER.fullmatch(line), "unexpected console output")
    require(not opened and index == len(edits) and commands[0:1] == ["CONNECT"]
            and commands[-1:] == ["DISCONNECT"], "incomplete BLE trace")
    return calls, failed


class Window(NamedTuple):
    sequence: int
    uncertainty: int
    calls: list[tuple[Call, str]]


def windows(intervals, rotations, calls, stamps, ppm):
    def select(seq):
        bounds = correlate(*intervals[seq], stamps, slack_ppm=ppm)
        width = max(bounds[1] - bounds[0], bounds[3] - bounds[2])
        local = []
        for call in calls:
            if call.target and call.target != seq:
                continue
            # Select by start time in a fixed window, independently of
            # the duration. Long calls are likelier to overlap by chance.
            if bounds[0] - 500_000 <= call.begin <= bounds[1] + 500_000:
                local.append((call, overlap(call.begin, call.end, bounds)))
        return Window(seq, width, local)

    # Keep the two windows together even if one has no calls. The first
    # rotation taught the driver when to start, so exclude that first pair.
    pairs = [(select(seq), select(seq + 3)) for seq in rotations[1:] if seq + 3 in intervals]
    require(pairs, "expected at least one complete pair after learning the period")
    return pairs


def compare(intervals, rotations, calls, stamps, ppm):
    pairs = windows(intervals, rotations, calls, stamps, ppm)
    results = {}
    for pos, name in enumerate(("rotation", "control")):
        outcomes = Counter()
        timings, overlapping, peak, service, widths = [], [], [], [], []
        for pair in pairs:
            window = pair[pos]
            widths.append(window.uncertainty)
            local = []
            for call, state in window.calls:
                outcomes[state] += 1
                local.append(call.rtt)
                if call.kind == "SET":
                    service.append(call.service)
                if state == "overlap":
                    overlapping.append(call.rtt)
            if local:
                peak.append(max(local))
                timings.extend(local)
        results[name] = dict(pairs=len(pairs), windows_with_calls=len(peak), rtt_us=stats(timings),
                             peak_per_window_us=stats(peak), overlap_counts=dict(outcomes),
                             overlapping_rtt_us=stats(overlapping), edit_service_us=stats(service),
                             boundary_uncertainty_us=stats(widths))
    return results


class Capture(NamedTuple):
    boot: str
    digest: str
    intervals: dict[int, tuple[int, int]]
    rotations: list[int]
    clients: dict[str, tuple[list[Call], list]]
    failed_http: int
    failed_console: int


def observe(folder, data):
    monitor = data.decode("ascii").splitlines()
    boot = BOOT.fullmatch(monitor[0])[1]
    digest = sha256(data)

    def read(name):
        raw = (folder / name).read_bytes()
        digest.update(f"{name} {len(raw)}\n".encode())
        digest.update(raw)
        return raw.decode("ascii").splitlines()

    intervals, rotations, samples = appends(monitor, read("writes"))
    usb = usb_stamps(read("stamps"))
    web, http, web_failed = web_calls(read("web"), boot, samples)
    ble, ble_failed = ble_calls(read("console"), boot, monitor)
    clients = {"GET": (web, http)}
    for name in ("READ", "SET"):
        clients[name] = ([c for c in ble if c.kind == name], usb)
    return Capture(boot, digest.hexdigest(), intervals, rotations, clients, web_failed, ble_failed)


def verify(folder, data, ppm=1000):
    run = observe(folder, data)
    timings = {name: compare(run.intervals, run.rotations, calls, anchors, ppm)
               for name, (calls, anchors) in run.clients.items()}
    costs = defaultdict(list)
    for seq, (a, b) in run.intervals.items():
        costs["rotation" if seq in run.rotations else "ordinary"].append(b - a)
    return dict(boot=run.boot, sha256=run.digest, slack_ppm=ppm, rotations=run.rotations,
                append_us={key: stats(value) for key, value in costs.items()}, timing=timings,
                successful_calls={name: len(calls) for name, (calls, _) in run.clients.items() if calls},
                failed_http=run.failed_http, failed_console=run.failed_console)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--backlog", required=True, type=Path, help="verified Backlog capture")
    parser.add_argument("--ppm", type=int, default=1000)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--pack", type=Path)
    options.add_argument("--check", type=Path)
    args = parser.parse_args()
    with ZipFile(args.backlog) as source:
        data = source.read("01.txt")

    def check(folder):
        return verify(folder, data, args.ppm)

    result = (packet.pack(args.pack, args.archive, FILES, check) if args.pack
              else packet.replay(args.archive, FILES, check))
    if args.check:
        require(result == json.loads(args.check.read_text()), "rotation results differ")
        print(f"Verified {len(result['rotations'])} erases and three client timing series.")
    else:
        print(json.dumps(result, indent=2))
