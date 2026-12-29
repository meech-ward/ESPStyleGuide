"""Reconcile a drained Room Monitor outbox across one or more boots, offline."""
import argparse
from collections import Counter, defaultdict, deque
import csv
from hashlib import sha256
import json
from pathlib import Path
import re


BOOT = re.compile(r"ROOM boot=([0-9a-f]{16}) storage=0 station=0 elf=([0-9a-f]{64})")
SAMPLE = re.compile(
    r"ROOM seq=(\d+) ms=(\d+) ppm=(\d+) temp_mc=(-?\d+) rh_milli=(\d+) "
    r"rev=(\d+) limit=(-?\d+) streak=([012]) archive=queued stack=(\d+) minimum=(\d+)")
READY = re.compile(r"STORE ready depth=(\d+) capacity=(\d+)")
KEY = r"boot=([0-9a-f]{16}) seq=(\d+)"
COST = r"us=(\d+) stack=(\d+)"
STORE = re.compile(rf"STORE (saved|released) {KEY} depth=(\d+) {COST}")
REJECTED = re.compile(rf"STORE rejected {KEY} reason=full")
RETRY = re.compile(rf"RETRY {KEY} waited_us=(\d+)")
SEND = re.compile(rf"SEND {KEY} result=(ack|transport|busy|retired|certificate|setup|refused|bad_reply) {COST}")
SERVER = re.compile(rf"ARCHIVE {KEY} effect=(stored|repeat|busy)")
LOSS = re.compile(r"WIFI disconnected reason=\d+(?: rssi=-?\d+)?")
STATUS = re.compile(r"WIFI status=ESP_OK rssi=-?\d+ heap=(\d+) stack=(\d+)")
OPEN_FAILED = re.compile(r"ARCHIVE open tls=-?\d+ flags=-?\d+")
CLIENT = re.compile(
    r"BLE (?:connected|down reason=\d+|edit att=\d+ service_us=\d+(?: stack=[1-9]\d*)?)"
    r"|WEB edit result=(?:saved|rejected|conflict|busy|failed|uncertain) service_us=\d+")
COLUMNS = "boot,sequence,time_ms,ppm,temp_mc,rh_milli".split(",")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_sample(row, previous, where):
    # Fields copied from the same snapshot as the reading, before it is offered.
    ms, ppm = int(row[2]), int(row[3])
    revision, limit, streak, stack, minimum = map(int, row.groups()[5:])
    require(0 < stack <= 5120 and minimum > 0 and (not previous or minimum <= int(previous[10])),
            f"invalid sampler resources at {where}")
    require(0 < revision < 2**32 and (limit == 0 or 400 <= limit <= 5000), f"invalid policy at {where}")
    high = limit and ppm >= limit
    expected = {1 if high else 0}
    if previous:
        old_revision, old_limit = int(previous[6]), int(previous[7])
        require(revision > old_revision or (revision == old_revision and limit == old_limit),
                f"inconsistent policy at {where}")
        if high and limit == old_limit and ms - int(previous[2]) < 12_000:
            expected = {min(2, int(previous[8]) + 1)}
            # Two edits between conversions could change the limit and change it back.
            if revision - old_revision >= 2:
                expected.add(1)
    require(streak in expected, f"wrong warning streak at {where}")


def monitor(lines, pending, readings, attempts, *, allow_full=False):
    header = BOOT.fullmatch(lines[0]) if lines else None
    require(header and int(header[1], 16), "expected one valid ROOM boot header first")
    boot, elf = header.groups()
    start = peak = len(pending)
    ready = READY.fullmatch(lines[1]) if len(lines) > 1 else None
    require(ready and int(ready[1]) == start, f"wrong recovered depth or missing readiness for {boot}")
    capacity = int(ready[2])
    require(0 < capacity and start <= capacity, f"invalid capacity for {boot}")
    stage, online = "clock", False
    head = "waiting"
    previous = longest = None
    conversions = saved = released = 0
    rejected = []
    results = Counter()
    for number, line in enumerate(lines[2:], 3):
        where = f"{boot} line {number}"
        offered = saved + len(rejected)
        if row := SAMPLE.fullmatch(line):
            seq, ms, ppm, temp, rh = map(int, row.groups()[:5])
            require(seq == conversions + 1 and (previous is None or ms > int(previous[2])),
                    f"missing or reordered reading at {where}")
            require(seq < 2**32 and ms < 2**63 and ppm <= 65535 and -45000 <= temp <= 130000 and rh <= 100000,
                    f"out-of-range reading at {where}")
            check_sample(row, previous, where)
            if previous is not None:
                longest = max(longest or 0, ms - int(previous[2]))
            previous = row
            readings[boot, seq] = ms, ppm, temp, rh
            conversions += 1
        elif allow_full and (row := REJECTED.fullmatch(line)):
            key = row[1], int(row[2])
            require(len(pending) == capacity and key == (boot, offered + 1) and offered <= conversions,
                    f"impossible full rejection at {where}")
            rejected.append(key)
        elif row := STORE.fullmatch(line):
            require(int(row[5]) > 0 and 0 < int(row[6]) <= 4096, f"invalid store cost at {where}")
            key = row[2], int(row[3])
            if row[1] == "saved":
                # An append can beat its sampler printf, but the sampler must
                # print that conversion before offering the next one.
                require(key == (boot, offered + 1) and offered <= conversions, f"unexpected append at {where}")
                pending.append(key)
                saved += 1
                peak = max(peak, len(pending))
            else:
                require(head == "ack" and pending and pending[0] == key, f"release without matching ACK at {where}")
                pending.popleft()
                head = "waiting"
                released += 1
            require(int(row[4]) == len(pending) <= capacity, f"wrong depth at {where}")
        elif row := RETRY.fullmatch(line):
            # At 100 Hz, the first delay may be almost one tick short.
            require(head == "blocked" and online and (row[1], int(row[2])) == pending[0]
                    and 59_990_000 <= int(row[3]) < 2**63, f"unexpected repair probe at {where}")
            head = "waiting"
        elif row := SEND.fullmatch(line):
            require(int(row[4]) > 0 and 0 < int(row[5]) <= 8192, f"invalid send cost at {where}")
            key = row[1], int(row[2])
            require(head in ("eligible", "open failed") and key == pending[0], f"unexpected attempt at {where}")
            require(head != "open failed" or row[3] in ("transport", "certificate", "retired"),
                    f"unexpected result after failed open at {where}")
            attempts[key].append("open failed" if head == "open failed" else row[3])
            results[row[3]] += 1
            if row[3] == "ack":
                head = "ack"
            elif row[3] in ("transport", "busy", "retired"):
                head = "waiting"
            else:
                head = "blocked"
        elif OPEN_FAILED.fullmatch(line):
            require(head == "eligible", f"unexpected open failure at {where}")
            head = "open failed"
        elif line == "TIME OK":
            require(stage == "clock", f"unexpected clock at {where}")
            stage = "join"
        elif line == "WIFI lease":
            require(stage != "clock", f"lease before clock at {where}")
            if stage == "join":
                stage = "http"
            online = True
        elif line == "ROOM HTTP status=0 port=80":
            require(stage == "http", f"unexpected HTTP startup at {where}")
            stage = "source"
        elif line == "WIFI source=ok":
            require(stage == "source", f"unexpected receiver selection at {where}")
            stage = "selected"
        elif LOSS.fullmatch(line):
            require(stage != "clock", f"disconnect before clock at {where}")
            online = False
            if head == "blocked":
                head = "waiting"
        elif line == "WIFI drop=ESP_OK":
            require(stage == "selected", f"unexpected drop at {where}")
        elif row := STATUS.fullmatch(line):
            require(int(row[1]) > 0 and 0 < int(row[2]) <= 4096, f"invalid STATUS at {where}")
        elif not CLIENT.fullmatch(line):
            raise ValueError(f"unexpected device event at {where}")

        # Once eligible, a PUT can still be in flight across a disconnect.
        # Only a completed attempt clears this possibility for the head.
        if pending and online and stage == "selected" and head == "waiting":
            head = "eligible"
    require(saved + len(rejected) == conversions, f"missing save or reading for boot {boot}")
    # Like a save, a rejection can print just before its own sampler row.
    # Only durable readings belong in the receiver comparison.
    for key in rejected:
        del readings[key]
    if head == "eligible":
        attempts[pending[0]].append("reset")
    return dict(boot=boot, elf=elf, capacity=capacity, recovered=start, saved=saved, released=released,
                depth=len(pending), max_depth=peak, sends=dict(results), longest_interval_ms=longest)


def possible(attempts, events):
    # Align logs without assuming synchronized clocks. A timeout can mean
    # the request never arrived, or the receiver committed and lost its reply.
    positions = {0}
    for result in attempts:
        if result in ("open failed", "setup", "certificate", "refused"):
            continue
        if result in ("ack", "busy"):
            positions = {i + 1 for i in positions if i < len(events) and
                         (events[i] == "busy") == (result == "busy")}
        else:
            positions |= {i + 1 for i in positions if i < len(events)}
    return len(events) in positions


def receiver(rows, server, readings, attempts):
    require(next(rows, None) == COLUMNS, "unexpected SQLite export header")
    stored = set()
    for row in rows:
        require(len(row) == len(COLUMNS), "wrong SQLite column count")
        key = row[0], int(row[1])
        require(key not in stored and readings.get(key) == tuple(map(int, row[2:])),
                f"duplicate, changed or unknown SQLite reading {key}")
        stored.add(key)
    require(stored == readings.keys(), "SQLite missing readings")

    effects = defaultdict(list)
    last = None
    for line in server:
        row = SERVER.fullmatch(line)
        require(row, "unexpected receiver event")
        key = row[1], int(row[2])
        require(last == key or key not in effects, f"revisited old reading {key}")
        effects[key].append(row[3])
        last = key
    require(list(effects) == list(readings), "missing or out-of-order receiver identities")
    inferred = []
    for key, events in effects.items():
        commits = [event for event in events if event != "busy"]
        require(commits and commits[0] == "stored" and all(x == "repeat" for x in commits[1:]),
                f"wrong commit history for {key}")
        sends = attempts[key]
        require(possible(sends, events), f"receiver history contradicts sends for {key}")
        if "reset" in sends and not possible([s for s in sends if s != "reset"], events):
            inferred.append(list(key))
    return dict(stored=len(stored), effects=dict(Counter(e for group in effects.values() for e in group)),
                needs_interrupted_send=inferred)


def replay(folder):
    digest = sha256()

    def lines(path):
        data = path.read_bytes()
        digest.update(f"{path.name} {len(data)}\n".encode())
        digest.update(data)
        return data.decode("ascii").splitlines()

    files = sorted((p for p in folder.glob("*.txt") if p.stem.isdecimal()), key=lambda p: int(p.stem))
    require(files and all(p.name == f"{i:02}.txt" for i, p in enumerate(files, 1)), "expected 01.txt, 02.txt, ...")
    pending, readings, attempts = deque(), {}, defaultdict(list)
    boots = [monitor(lines(path), pending, readings, attempts) for path in files]
    require(len({b["boot"] for b in boots}) == len(boots), "duplicate boot")
    require(readings and not pending, "expected conversions and a drained final queue")
    result = receiver(csv.reader(lines(folder / "readings.csv")), lines(folder / "server.txt"), readings, attempts)
    sends = sum(sum(b["sends"].values()) for b in boots)
    return dict(capture_sha256=digest.hexdigest(), readings=len(readings), released=sum(b["released"] for b in boots),
                max_depth=max(b["max_depth"] for b in boots), sends=sends, retries=sends - len(readings),
                receiver=result, boots=boots)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--show", action="store_true", help="recompute the summary before saving expected.json")
    args = parser.parse_args()
    report = replay(args.folder)
    if args.show:
        print(json.dumps(report, indent=2))
        return
    require(report == json.loads((args.folder / "expected.json").read_text()), "capture or results changed")
    print(f"{args.folder.name} verified releases={report['released']} boots={len(report['boots'])} "
          f"completed_retries={report['retries']} peak_depth={report['max_depth']}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, csv.Error) as error:
        raise SystemExit(f"Cannot replay delivery: {error}")
