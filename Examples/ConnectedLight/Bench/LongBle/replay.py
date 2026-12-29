"""Replay both USB streams through the live command decisions and the isolated HOLD checker."""
from pathlib import Path
from statistics import median
import argparse
import json
from hashlib import sha256
import re
from trial import HERE, IDENTITY, READY, exercise, TrialError, check, public
import session


def replay(text):
    rows = iter(text.splitlines())
    started = clock = beacons = deadline = last_ready = 0
    hello = paired = False
    holds, durations = [], []

    def arm(seconds):
        nonlocal deadline
        deadline = clock + seconds * 1000

    def row():
        nonlocal clock
        pieces = next(rows, "").split(" ", 2)
        check(len(pieces) == 3 and pieces[0].isdigit(), "missing timestamp or role")
        stamp, who, line = pieces
        check(clock <= int(stamp) <= min(deadline, 325000) and line == public(line), "invalid time or private data")
        clock = int(stamp)
        return who, line

    def send(cmd):
        nonlocal hello, started
        check(row() == (">S3", cmd), "command differs from trial")
        hello = cmd == "HELLO"
        started = clock

    def events():
        nonlocal paired, beacons, last_ready
        while True:
            role, line = row()
            check(role in ("C6", "S3"), "unexpected command or termination")
            if clock < 1250:
                yield role, line
                continue
            if role == "S3":
                if hello:
                    check(line.startswith(IDENTITY), "wrong HELLO result")
                    session.observation(line)
                elif started or beacons:
                    holds.append(line)
                    if line == "END PASS":
                        elapsed = clock - started
                        check(29000 <= elapsed <= 50000, "HOLD duration")
                        durations.append(elapsed)
            elif line.startswith("LIGHT local "):
                check(not paired, "missing readiness")
                paired = True
            elif line.startswith("WIFI READY"):
                check(paired or not beacons, "missing local tag")
                if paired:
                    check(not last_ready or 250 <= clock - last_ready <= 1800, "C6 announcement gap")
                    last_ready = clock
                    beacons += 1
                paired = False
            elif beacons:
                check(re.fullmatch(r"LIGHT BLE (connected|left) session=\d+", line), "unexpected C6 row")
            yield role, line

    peer = exercise(events(), send, arm, lambda: clock)
    check(row() == ("TEST", "PASS holds=6") and next(rows, None) is None, "wrong ending")
    check(len(durations) == 6 and beacons > 6, "missing holds or readiness observations")
    check(len(holds) > 1 and holds[1] == "READ percent=0 on=0 disconnects=0 cutoffs=0 expiries=0 last_age_ms=0",
          "expected an unused timing C6")
    session.summarize(holds, 6, hold=True, fragment=True)
    active = [int(session.fields(line)["roundtrip_us"]) for line in holds
              if line.startswith("WRITE ") and " percent=60 " in line]
    print(f"Nonzero writes {len(active)}, ATT min/median/max us {min(active)}/{median(active):g}/{max(active)}")
    print(f"HOLD durations in ms {durations}, readiness pairs {beacons}, elapsed {clock} ms")
    return peer, durations


def timing(text, durations):
    counters = {"edges": 12, "expired_on": 0, "expired_zero": 0, "web_cutoffs": 0, "ble_writes": 1806}
    fields = counters.keys() | {"tick_gap_us", "ble_gap_us", "last_on_us", "longest_on_us", "lit_tick_us", "gap_at"}
    data = json.loads(text)
    check(isinstance(data, dict) and data.keys() == fields and all(type(n) is int for n in data.values()), "invalid timing data")
    check(counters.items() <= data.items(), "timing counters disagree with six complete holds")
    check(0 < data["lit_tick_us"] <= data["tick_gap_us"] and
          0 < data["ble_gap_us"] < 250000 and 2 <= data["gap_at"] <= 301, "invalid timing gaps")
    check(29_000_000 <= data["last_on_us"] <= durations[-1] * 1000 and
          data["last_on_us"] <= data["longest_on_us"] <= max(durations) * 1000, "invalid lit duration")
    print(f'C6 max same-session gap {data["ble_gap_us"]} us at seq {data["gap_at"]}, '
          f'max lit tick interval {data["lit_tick_us"]} us')
    return data


def window(text, peer, measured):
    rows = text.splitlines()
    check(len(rows) == 2 and rows[0].startswith("FINAL ") and rows[1].startswith("WINDOW "),
          "missing final state or timing")
    state = json.loads(rows[0][6:])
    expected = dict(peer=peer, owner="idle", session=0, current=0, percent=0, on=0, expiries=0,
                    last_ms=0, drops=6, cutoffs=0)
    check(isinstance(state, dict) and state.keys() == expected.keys() | {"minimum", "http_stack"} and
          all(type(value) is int for key, value in state.items() if key not in ("owner", "peer")) and
          expected.items() <= state.items(), "different boot or final state")
    check(0 < state["minimum"] <= 512 * 1024 and 0 < state["http_stack"] <= 6144, "invalid resources")
    check(json.loads(rows[1][7:]) == measured, "changed timing window")


def incomplete(text, error):
    """An earlier monitor missed the first C6 connection while USB was draining."""
    check(error.strip() == "TEST FAIL unexpected C6 departure", "unexpected failure")
    lines = [line.split(" ", 2) for line in text.splitlines()]
    check(all(len(parts) == 3 and parts[0].isdigit() for parts in lines), "incomplete row")
    stamps = [int(parts[0]) for parts in lines]
    check(stamps == sorted(stamps), "time reversed")
    commands = [line for _, role, line in lines if role == ">S3"]
    check(commands == ["HELLO", "HOLD d005ca02"], "changed commands")
    c6 = [line for _, role, line in lines if role == "C6"]
    pair = ["LIGHT local peer=d005ca02", READY]
    check(c6 == ["77", *pair, *pair, pair[0], "WIFLIGHT BLE connected session=1",
                 *(pair * 28), "LIGHT BLE left session=1"], "changed C6 failure")
    sense = [line for _, role, line in lines if role == "S3"]
    check(len(lines) == len(commands) + len(c6) + len(sense) and len(sense) >= 3
          and sense[0].startswith(IDENTITY)
          and sense[-2].startswith(IDENTITY) and sense[-1] == "END PASS", "wrong Sense")
    session.observation(sense[0])
    session.summarize(sense[1:], 1, hold=True, fragment=True)
    print("INCOMPLETE monitor stopped after HOLD 1 of 6. C6 connection row was truncated.")


def archive():
    files = {"failure.txt", "failure.err", "run2.txt", "probe.txt", "timing.json", "window.txt"}
    for record in (HERE / "results.sha256").read_text().splitlines():
        digest, filename = record.split("  ")
        check(filename in files and sha256((HERE / filename).read_bytes()).hexdigest() == digest,
              "archived evidence changed")
        files.remove(filename)
    check(not files, "missing archive digest")
    incomplete((HERE / "failure.txt").read_text(), (HERE / "failure.err").read_text())
    peer, durations = replay((HERE / "run2.txt").read_text())
    measured = timing((HERE / "timing.json").read_text(), durations)
    window((HERE / "window.txt").read_text(), peer, measured)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", nargs="?", type=Path)
    parser.add_argument("--timing", type=Path, help="C6 /timing JSON from the same boot after provisioning")
    parser.add_argument("--window", type=Path, help="FINAL and WINDOW lines from the same boot")
    args = parser.parse_args()
    if (args.window and not args.timing) or (args.timing and not args.capture):
        parser.error("--window requires --timing and --timing requires a capture")
    try:
        if not args.capture:
            archive()
        else:
            peer, durations = replay(args.capture.read_text())
            if args.timing:
                measured = timing(args.timing.read_text(), durations)
                if args.window:
                    window(args.window.read_text(), peer, measured)
    except (TrialError, ValueError) as error:
        raise SystemExit(str(error))
