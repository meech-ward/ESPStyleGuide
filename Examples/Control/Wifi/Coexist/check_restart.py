"""Reconcile two sender boots with one BLE watch, one display and one SQLite database."""
from contextlib import closing
import csv
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory

from replay_run import HERE, SENSE, PANEL, FLASH, require, sensor_trial
from replay import capture, ROW

SENDER = FLASH + "b6bdd021473238d1d58e4fc70fff0337ae35958b04c9ad27f1bc85f0701dd2c7"
BEFORE, AFTER = "6b3cdd80c19c0362", "5a2e57be8be89701"


def database(files, path):
    for name, boot, count in [("first", BEFORE, 2), ("second", AFTER, 3)]:
        firmware, *lines = files[name]
        require(firmware == SENDER and f"START first=1 count={count} boot={boot}" in lines,
                "Sender did not start a new sequence")
        sensor_trial.trial(None, path, count, False, boot, iter(lines))

    with closing(sqlite3.connect(path)) as db:
        rows = db.execute("SELECT boot,seq,ppm,temp_mc,rh_milli,time_ms FROM samples ORDER BY rowid")
        result = [[c[0] for c in rows.description], *[list(map(str, row)) for row in rows]]
    require(len(result) == 6 and result == list(csv.reader(files["samples"])), "Boot-scoped rows differ")
    return {(boot, int(seq)): f"ppm={ppm} temp_mc={temp} rh_milli={rh}"
            for boot, seq, ppm, temp, rh, _ in result[1:]}


def watch(files, values):
    events = iter(files["ble"])

    def expect(*lines):
        for line in lines:
            require(next(events, "") == line, f"Expected {line}")

    def connect(attempt):
        expect(f"SCAN attempt={attempt}", f"CONNECTED attempt={attempt}", f"SUBSCRIBED attempt={attempt}",
               f"AIR attempt={attempt} transport=read state=WAITING boot=00000000 "
               "seq=0 ppm=0 temp_mc=0 rh_milli=0 age_ms=0 error=0")

    def receive(attempt, boot, seq, kind="notify", state="LIVE"):
        prefix = (f"AIR attempt={attempt} transport={kind} state={state} boot={boot[-8:]} "
                  f"seq={seq} {values[boot, seq]}")
        event = re.fullmatch(prefix + r" age_ms=(\d+) error=0", next(events, ""))
        require(event and (int(event[1]) >= 12_000) == (state == "STALE"), f"Bad BLE {kind} at {seq}")

    expect(SENSE, "WATCH name=a17c0001")
    connect(1)
    receive(1, BEFORE, 1)
    receive(1, BEFORE, 2)
    expect("DISCONNECTED attempt=1 reason=520", "RETRY attempt=1 stage=stream code=520 delay_ms=250")
    receive(1, BEFORE, 2, "link", "OFFLINE")
    expect("SCAN attempt=2", "RETRY attempt=2 stage=scan code=13 delay_ms=500")
    connect(3)
    for seq in range(1, 4):
        receive(3, AFTER, seq)
    receive(3, AFTER, 3, "timer", "STALE")
    require(next(events, None) is None, "Extra subscriber events")
    require(files["stop"] == [SENSE, "DISCONNECTED attempt=3 reason=534",
            "STOPPED phase=idle attempts=3 links=2 subscriptions=2 reads=2 notifications=5 "
            "drops=0 ignored=0 stack=3600"], "Subscriber did not stop cleanly")

    end = files["sender-stop"]
    require(len(end) == 9 and end[0] == SENDER and end[1].startswith("WIFI status=ESP_OK ") and
            end[2:4] == ["BLE subscribe session=1 enabled=0", "BLE disconnected session=1 reason=531 "
                         "updates=3 reads=1 queued=3 skipped=0 superseded=0 failed=0 stack=3628"] and
            all(re.fullmatch(r"I \(\d+\) NimBLE: .*", line) for line in end[4:8]) and
            end[-1] == "BLE advertise name=a17c0001 status=0", "Missing publisher disconnect")


def panel(lines):
    require(lines[:4] == [PANEL, "WIFI source=ok", "DISPLAY ready mode=spi port=80 strip=4800",
            "DISPLAY startup touch=ESP_ERR_NOT_FOUND rtc=ESP_OK draw_us=54316"], "Panel changed")
    # Each failed request has three SDK lines followed by the offline draw.
    events = iter(lines[4:])
    failed = []
    for line in events:
        if line.startswith("E "):
            start = re.fullmatch(r"E \((\d+)\) esp-tls: \[sock=54\] select\(\) timeout", line)
            require(start and next(events, "") == f"E ({start[1]}) transport_base: Failed to open a new connection: 32774"
                    and next(events, "") == f"E ({start[1]}) HTTP_CLIENT: Connection failed, sock < 0", "Timeout log")
            line = next(events, "")
            require(line.startswith("DISPLAY state=OFFLINE "), "Missing offline indication")
            failed.append(line.split()[-1])
        frame = ROW.fullmatch(line)
        require(frame and int(frame[5]) and frame[6] == "00000000", f"Unexpected panel event {line}")
    require(failed == ["poll=13", "poll=14", "poll=15", "poll=22"], "Unexpected timeout count")
    polls, frames = capture("\n".join(lines), empty_heartbeats=(21,))
    repeats = [a[0] for a, b in zip(frames, frames[1:]) if a[0] == b[0]]
    require(repeats == [12, 13, 14, 21, 27], "Wrong display heartbeat sequence")
    # A valid empty response is the boundary where the old measurement must disappear.
    phases = [(6, "WAITING", 0), (10, "LIVE", 1), (12, "LIVE", 2), (15, "OFFLINE", 2),
              (21, "WAITING", 0), (22, "OFFLINE", 0), (26, "LIVE", 1), (30, "LIVE", 2),
              (39, "LIVE", 3), (40, "STALE", 3)]
    require(len(polls) == 40, "Display poll count")
    previous, seconds = None, 0
    for poll, (state, seq, age, _) in frames:
        expected = next((name, index) for end, name, index in phases if poll <= end)
        require((state, seq) == expected and (seq or not age) and (state == "STALE") == (age >= 12)
                and (seq != previous or age >= seconds), f"Bad retention at poll {poll}")
        previous, seconds = seq, age


def check(files):
    require(files["reset"] == [SENDER, "Chip type:          ESP32-C6FH4 (QFN32) (revision v0.1)",
            "Detected flash size: 4MB", "Hard resetting via RTS pin..."], "Missing physical reset")
    with TemporaryDirectory() as temp:
        values = database(files, Path(temp) / "replay.sqlite")
    watch(files, values)
    panel(files["panel"])


if __name__ == "__main__":
    names = ("first", "second", "panel", "ble", "stop", "sender-stop", "reset", "samples")
    files = {key: (HERE / "Restart" / (key + (".csv" if key == "samples" else ".txt"))).read_text().splitlines()
             for key in names}
    check(files)
    for key, old, new in [("second", AFTER, BEFORE), ("ble", AFTER[-8:], BEFORE[-8:]),
                          ("ble", "SUBSCRIBED attempt=3", "WATCH name=a17c0001"),
                          ("panel", "state=OFFLINE seq=0", "state=OFFLINE seq=2"),
                          ("panel", "poll=21", "poll=20"),
                          ("samples", AFTER, BEFORE), ("reset", "Hard resetting", "No reset")]:
        changed = [s.replace(old, new) for s in files[key]]
        try:
            check({**files, key: changed})
        except (ValueError, RuntimeError):
            continue
        raise AssertionError(f"Accepted changed {key} {old}")
    print("Reboot replay passed. One watch, two boots, five distinct rows, seven damaged captures rejected.")
