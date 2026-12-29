"""Reconcile the SCD40 trials, Pi SQLite reports and the round display's polls."""
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
EXAMPLES = HERE.parents[1]
sys.path[:0] = [str(EXAMPLES / "AirDisplay"), str(EXAMPLES / "Control/Wifi")]
import drop_trial
import sensor_trial
from exercise import fields, require
from real_station import ROW, validate
from viewer.report import render

SENDER = "1386fafdb68b73ef3bc985f2c5a1904afa400326f52485286c041b07b171680a"
PANEL = "a3164ed032ebb607a6a1fcab0121d5069ec27e26c407fbfe6877f20fd746adb5"


def sender_log(directory, name):
    flash, body = (directory / (name + ".txt")).read_text().split("\n", 1)
    require(flash == "FLASH verified elf=" + SENDER, "Wrong sender firmware")
    return body


def check_rejoin(capture, boot):
    # This USB excerpt starts with the last reading from the previous batch.
    lines = capture.splitlines()
    require(lines[:2] == ["# source_boot=" + boot, "FLASH verified elf=" + PANEL], "Panel identity")
    diagnostics = [
        "E (552106) esp-tls: [sock=54] select() timeout",
        "E (552106) transport_base: Failed to open a new connection: 32774",
        "E (552106) HTTP_CLIENT: Connection failed, sock < 0"]
    require(lines[11:14] == diagnostics, "Expected the captured HTTP timeout")
    previous = 88
    previous_age = 0
    polls = []
    for line in lines[2:11] + lines[14:]:
        match = ROW.fullmatch(line)
        require(match is not None, "Unexpected display event")
        state, seq, age, page, draw, fingerprint, main, worker, poll = match.groups()
        seq, age, poll = int(seq), int(age), int(poll)
        require(page == "0" and int(draw) and fingerprint == "00000000" and min(int(main), int(worker)),
                "Invalid panel draw")
        if poll < 389:
            require(seq == 88 and state == ("STALE" if poll < 388 else "OFFLINE"),
                    "Lost the last good reading during rejoin")
        else:
            require(89 <= seq <= 94 and state == ("LIVE" if poll < 414 else "STALE"),
                    "Missing recovery or final expiry")
        require(state == "OFFLINE" or (state == "STALE") == (age >= 12), "Invalid expiry")
        require(seq == previous + 1 or (seq == previous and age >= previous_age), "Sequence or age gap")
        previous, previous_age = seq, age
        polls.append(poll)
    # Heartbeats at 387, 388 and 404 repeated the most recent poll number.
    require(previous == 94 and polls == sorted([*range(380, 415), 387, 388, 404]),
            "Unexpected panel polls")


def reconcile(directory=HERE / "scd40", viewer=HERE / "viewer"):
    boot = None
    readings = [None] * 94
    snapshots = {}
    previous = None
    last_info = None
    for name, start, count in (("normal", 1, 12), ("outage", 13, 10), ("recovery", 23, 6),
                                ("soak", 29, 60), ("drop", 89, 6)):
        body = sender_log(directory, name)
        lines = body.splitlines()
        info = [fields(line, "INFO") for line in lines if line.startswith("INFO ")]
        boot = boot or info[0]["boot"]
        if name == "drop":
            drop_trial.replay(body, boot)
        else:
            sensor_trial.replay(body, boot)
            require(lines[0] == f"TRIAL count={count} outage={int(name == 'outage')}", "Wrong trial")
        require(f"START first={start} count={count} boot={boot}" in lines, "Unexpected sequence start")
        if last_info:
            require(int(info[0]["generation"]) == int(last_info["generation"]) + 1,
                    "Unexpected controller between trials")
            for field in ("min_heap", "http_stack", "sample_stack", "monitor_stack"):
                require(int(info[0][field]) <= int(last_info[field]), f"{field} reset between trials")
        last_info = info[-1]
        progress = [line for line in lines if line.startswith("PROGRESS ")]
        require(previous is None or previous == progress[0], "Inconsistent progress across trials")
        previous = progress[-1]
        for line in lines:
            if line.startswith("SAMPLE "):
                row = fields(line, "SAMPLE")
                seq = int(row["seq"])
                value = sensor_trial.reading(row, seq)
                require(snapshots.setdefault(seq, value) == value, "HTTP value changed for the same ID")
            if line.startswith("ITEM "):
                item = fields(line, "ITEM")
                index = int(item["seq"]) - 1
                readings[index] = [int(item[k]) for k in ("ppm", "temp_mc", "rh_milli", "time_ms")]

    require(set(range(1, 89)) <= snapshots.keys(), "Missing HTTP snapshot")
    require([n for n, row in enumerate(readings, 1) if row is None] == [19, 20, 21, 22],
            "Recorder gaps differ from the four dropped samples")
    times = [row[-1] for row in readings if row]
    require(all(b > a for a, b in zip(times, times[1:])), "Sender clock went backwards")
    for file, first, rows, recovery in (("scd40", 1, readings[:28], 23),
                                        ("scd40-followup", 29, readings[28:], None)):
        expected = {"boot": boot, "first": first, "recovery": recovery, "rows": rows}
        history = (viewer / (file + ".html")).read_text()
        require(history == render(expected, "scd4x"), f"{file} differs from replayed history")

    usb = sender_log(directory, "drop-usb")
    require(re.fullmatch(r"WIFI drop=ESP_OK\nWIFI disconnected reason=8 rssi=-?\d+\n"
                         r"WIFI ip=<lease>\n", usb), "Expected USB disconnect and new lease")
    capture = (directory / "display.txt").read_text()
    require(capture.splitlines().count("FLASH verified elf=" + PANEL) == 1, "Wrong panel image")
    result = validate(capture, (viewer / "scd40.html").read_text())
    require(result["recovered"] == 13 and result["newest"] == 28, "Unexpected recovery")
    require(result["gaps_seen"] == [19, 20, 21, 22] and not result["display_missing"],
            "Panel did not observe every reading")
    require(result["polls"] == 137 and result["states"] == {"WAITING": 9, "LIVE": 120, "STALE": 8}
            and result["page_changes"] == 0, "Panel state totals changed")
    check_rejoin((directory / "drop-panel.txt").read_text(), boot)
    return result


if __name__ == "__main__":
    print("SCD40 paired replay passed.", reconcile())
