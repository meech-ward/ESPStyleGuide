"""Replay all three active WebSocket interruptions against the independent observers."""
from contextlib import closing
import csv
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from exercise import fields, require
from flow import trial
import sensor_trial

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "AirDisplay"))
from replay import ROW, capture
from real_station import validate
sys.path.insert(0, str(HERE.parents[1] / 'AirStation/History'))
from viewer.report import window, render

BOOT = "45dfc61203306bfb"
SENDER = "FLASH verified elf=1386fafdb68b73ef3bc985f2c5a1904afa400326f52485286c041b07b171680a"
PANEL = "FLASH verified elf=a3164ed032ebb607a6a1fcab0121d5069ec27e26c407fbfe6877f20fd746adb5"


def panel(lines, first, start, end, offline, redraws):
    require(lines[:2] == ["# source_boot=" + BOOT, PANEL], "Wrong panel or source identity")
    for line in lines[2:]:
        row = ROW.fullmatch(line)
        require(row and int(row[5]) > 0 and row[6] == "00000000", "Expected a completed SPI draw")
    # The excerpts start after startup. Validate continuity and redraws with the display parser.
    polls, frames = capture("\n".join(lines[2:]), first=start)
    require(len(polls) == end - start + 1 and len(frames) == len(polls) + redraws, "Missing panel rows")
    previous, seconds = first - 1, 0
    seen = set()
    for poll, (state, seq, age, _) in frames:
        require(previous <= seq <= first + 5 and (seq != previous or age >= seconds), "Panel went backwards")
        if poll in offline:
            require(state == "OFFLINE" and seq == previous == (94 if first == 95 else first),
                    "Lost retained reading")
        else:
            require(state == ("LIVE" if age < 12 else "STALE"), "Wrong freshness")
            if state == "LIVE":
                seen.add(seq)
        previous, seconds = seq, age
    require(polls[0][:2] == ("STALE", first - 1) and polls[-1][:2] == ("STALE", first + 5),
            "Expected stale boundaries")
    recovered = 96 if first == 95 else first
    require(polls[offline[-1] + 1 - start][:2] == ("LIVE", recovered) and
            seen == set(range(recovered, first + 6)), "Wrong live recovery or display gap")


def check(directory=HERE / "Flow"):
    with TemporaryDirectory() as scratch:
        path = Path(scratch) / "replayed.sqlite"
        previous = None
        # First reading, first and last poll, offline polls, extra redraws, probe time in ms.
        cases = [(95, 583, 613, (587, 588), 3, 3002),
                 (101, 616, 651, (624,), 1, 3002),
                 (107, 652, 686, (659,), 1, 3000)]
        for number, (first, start, end, offline, redraws, delay) in enumerate(cases, 1):
            name = f"flow{number}"
            lines = (directory / f"{name}.txt").read_text().splitlines()
            require(lines[0] == SENDER, "Wrong sender image")
            trial(None, path, 6, BOOT, iter(lines[1:]))
            require(f"START first={first} count=6 boot={BOOT}" in lines and
                    f"PROBE result=timeout elapsed_ms={delay}" in lines and
                    "CONNECT attempt=1 delay_ms=250 ready" in lines, "Wrong reconnect evidence")
            snapshots = [fields(line, "SAMPLE") for line in lines if line.startswith("SAMPLE ")]
            if previous:
                for key in ("seq", "ppm", "temp_mc", "rh_milli"):
                    require(snapshots[0][key] == previous[key], "Changed measurement across batches")
            previous = snapshots[-1]
            usb = (directory / f"{name}-usb.txt").read_text().splitlines()
            # The event callback can print before the USB task reports DROP.
            events = ["WIFI drop=ESP_OK", f"WIFI disconnected reason=8 rssi={(-58, -62, -64)[number - 1]}"]
            require(usb == [SENDER, *(events if number == 2 else reversed(events)), "WIFI ip=<lease>"],
                    "Missing sender disconnect or lease")
            panel((directory / f"{name}-panel.txt").read_text().splitlines(), first, start, end, offline, redraws)
        with closing(sqlite3.connect(path)) as db:
            data = db.execute("SELECT boot,seq,ppm,temp_mc,rh_milli,time_ms FROM samples ORDER BY seq")
            rows = [[field[0] for field in data.description], *[list(map(str, row)) for row in data]]
        with (directory / "samples.csv").open(newline="") as saved:
            require(len(rows) == 19 and rows == list(csv.reader(saved)), "Pi SQLite export differs from replay")


def shared_snapshot(directory=HERE / "Flow"):
    boot = "a87ef09cd5e225db"
    panel_elf = "5df7b2d1db3d7c416ca68621427c41d144426957d47be3f41772234cb95b55d1"
    with TemporaryDirectory() as scratch:
        path = Path(scratch) / "final.sqlite"
        first = (directory / "final-first.txt").read_text().splitlines()
        next_batch = (directory / "final.txt").read_text().splitlines()
        require(first[0] == next_batch[0] == SENDER, "Wrong sensor build")
        sensor_trial.trial(None, path, 2, expected_boot=boot, rows=iter(first[1:]))
        trial(None, path, 6, boot, iter(next_batch[1:]))
        usb = (directory / "final-usb.txt").read_text().splitlines()
        require(usb == [SENDER, "WIFI disconnected reason=8 rssi=-62", "WIFI drop=ESP_OK",
                        "WIFI ip=<lease>"], "Missing radio disconnect")
        report = (directory / "final.html").read_text()
        with closing(sqlite3.connect(path)) as db:
            require(report == render(window(db, boot, 1, 8), "scd4x"), "Unexpected receiver report")
        display = (directory / "final-panel.txt").read_text()
        require("FLASH verified elf=" + panel_elf in display.splitlines(), "Wrong panel firmware")
        result = validate(display, report)
        require(result["display_missing"] == [3] and not result["history_missing"] and
                result["recovered"] == 4 and result["states"].get("OFFLINE") == 2 and
                result["polls"] == 54, "Unexpected display recovery")


if __name__ == "__main__":
    check()
    shared_snapshot()
    print("Active WebSocket replay passed. Four reconnects, 24/24 stored across interrupted batches.")
