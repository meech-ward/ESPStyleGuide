"""Reconcile the three physical boards with the Pi's receiver across one sender boot."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3
from statistics import median
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
EXAMPLES = HERE.parents[2]
sys.path[:0] = [str(EXAMPLES / "AirDisplay"), str(HERE.parent), str(EXAMPLES / "AirStation/History")]
import flow
import sensor_trial
from exercise import fields, require
from real_station import validate
from viewer.report import window, render

BOOT = "093052a82ac46736"
FLASH = "FLASH verified elf="
SENDER = FLASH + "d78341171043fe64d640b95a7c00352bb3f40180b4d398d41220d0ee29600d63"
PANEL = FLASH + "41608f3c3e5306e02f45a83111fd5e3642dd773827ece1dfe500421375259653"
SENSE = FLASH + "35a75330489b854770d0efd4b2056203e0541814636477e5edebb27806b9c334"
GAPS = [25, 26, 27, 28]
COUNT = 94


def payload(row):
    return tuple(int(row[k]) for k in ("ppm", "temp_mc", "rh_milli"))


def receiver(files, path):
    values, stamps = {}, {}
    generation, previous = 1, (0,) * 7
    low = None
    for name, first, count in (("normal", 1, 12), ("wifi-loss", 13, 6), ("overflow", 19, 10),
                               ("ble-loss", 29, 6), ("steady", 35, 60)):
        identity, *lines = files[name].splitlines()
        require(identity == SENDER and f"START first={first} count={count} boot={BOOT}" in lines,
                f"Wrong sender or sequence in {name}")
        if name == "wifi-loss":
            flow.trial(None, path, count, BOOT, iter(lines))
        else:
            sensor_trial.trial(None, path, count, name == "overflow", BOOT, iter(lines))

        # The standard trials can be replayed separately. Here their boundaries
        # must match the preceding batch on this exact boot.
        progress = [tuple(map(int, fields(s, "PROGRESS").values())) for s in lines if s.startswith("PROGRESS ")]
        require(progress[0] == previous, f"Previous batch changed at {name}")
        previous = progress[-1]
        for line in lines:
            tag = line.split()[0]
            if tag == "INFO":
                info = fields(line, tag)
                current = int(info["generation"])
                require(current in (generation, generation + 1), "Controller lifetime discontinuity")
                generation = current
                marks = tuple(int(info[k]) for k in ("min_heap", "http_stack", "sample_stack", "monitor_stack"))
                require(low is None or all(a <= b for a, b in zip(marks, low)), "Watermark reset")
                low = marks
            if tag in ("ITEM", "SAMPLE"):
                data = fields(line, tag)
                seq = int(data["seq"])
                require(values.setdefault(seq, payload(data)) == payload(data), f"Value changed at {seq}")
                if tag == "ITEM":
                    stamp = int(data["time_ms"])
                    require(stamps.setdefault(seq, stamp) == stamp, f"Timestamp changed at {seq}")

    ids = set(range(1, COUNT + 1))
    require(set(values) == ids and set(stamps) == ids - set(GAPS), "Unexpected sample coverage")
    times = list(stamps.values())
    require(all(b > a for a, b in zip(times, times[1:])), "Source clock went backwards")
    # This replay checks the published measurements of a fixed capture.
    # Fresh trials have their own receiver and display acceptance checks.
    intervals = [stamps[n] - stamps[n - 1] for n in range(36, COUNT + 1)]
    require(stamps[COUNT] - stamps[1] == 466_210 and (min(intervals), max(intervals)) == (4629, 4930),
            "Recorded uptime span or steady intervals changed")
    require(low == (227_680, 4156, 4928, 2700), "Recorded sender heap or stack minima changed")
    with closing(sqlite3.connect(path)) as db:
        data = window(db, BOOT, 1, COUNT, 29)
        require(files["history"] == render(data, "scd4x"), "Replayed database differs from Pi export")
    return values, low


def subscriber(files, values):
    deliveries, ages, stale = {}, [], []
    for attempt, first, last in ((1, 1, 30), (2, 32, COUNT)):
        lines = iter(files[f"ble{attempt}"].splitlines())
        for wanted in (SENSE, f"WATCH name={BOOT[-8:]}", f"SCAN attempt={attempt}",
                       f"CONNECTED attempt={attempt}", f"SUBSCRIBED attempt={attempt}"):
            require(next(lines, None) == wanted, f"Missing {wanted}")
        if attempt == 1:
            require(next(lines, None) == "AIR attempt=1 transport=read state=WAITING boot=00000000 "
                    "seq=0 ppm=0 temp_mc=0 rh_milli=0 age_ms=0 error=0", "Not initially waiting")
        expected = first
        for line in lines:
            match = re.fullmatch(
                rf"AIR attempt={attempt} transport=(read|notify|timer) state=(LIVE|STALE) "
                rf"boot={BOOT[-8:]} seq=(\d+) ppm=(\d+) temp_mc=(-?\d+) rh_milli=(\d+) age_ms=(\d+) error=0", line)
            require(match, f"Unexpected subscriber event {line!r}")
            kind, state = match[1], match[2]
            seq, ppm, temp, rh, age = map(int, match.groups()[2:])
            require(values.get(seq) == (ppm, temp, rh), f"BLE payload disagrees at {seq}")
            if kind == "timer":
                require(state == "STALE" and age >= 12_000 and seq == expected - 1, "Unexpected BLE expiry")
                stale.append(seq)
            else:
                require(state == "LIVE" and age < 12_000 and seq == expected, "Unexpected BLE sequence or age")
                require(kind == ("read" if seq == 32 else "notify"), "Wrong recovery path")
                deliveries[seq] = kind
                if kind == "notify":
                    ages.append(age)
                else:
                    require(age == 1490, "Recovery read age changed")
                expected += 1
        require(expected == last + 1, "Missing subscriber tail")
    require(stale == [12, COUNT], f"BLE expiry sequence changed {stale}")
    require((len(ages), min(ages), median(ages), max(ages)) == (92, 8, 29, 49),
            "Recorded BLE notification count or age distribution changed")
    return deliveries, ages, stale


def comparison(values, observed, delivered, expired, panel):
    stale = {int(x) for x in re.findall(r"^DISPLAY state=STALE seq=(\d+) ", panel, re.M)}
    stages = ((12, "Baseline"), (18, "Wi-Fi drop"), (28, "Recorder paused"),
              (34, "BLE paused"), (COUNT, "Steady run"))
    rows = []
    for seq in range(1, COUNT + 1):
        ppm, temp, rh = values[seq]
        rows.append(dict(seq=seq, ppm=ppm, temp_mc=temp, rh_milli=rh, stored=seq not in GAPS,
                         display=seq not in observed["display_missing"], ble=delivered.get(seq),
                         ble_stale=seq in expired, display_stale=seq in stale,
                         stage=next(title for end, title in stages if seq <= end)))
    return rows


def interruptions(files):
    require(files["wifi-drop"].splitlines() == [
        SENDER, "WIFI disconnected reason=8 rssi=-65", "WIFI drop=ESP_OK", "WIFI ip=<lease>"],
        "Wi-Fi disconnect or rejoin missing")
    require("PROBE result=timeout elapsed_ms=3002\nCONNECT attempt=1 delay_ms=250 ready\n"
            in files["wifi-loss"], "Wrong Wi-Fi recovery")
    for n, count, queued, missed in ((1, 30, 30, 0), (2, COUNT, COUNT - 2, 2)):
        # Publisher counters cover the entire boot. Sense re-reads once per subscription.
        stop = files[f"stop{n}"].splitlines()
        require(len(stop) == 3 and stop[:2] == [SENSE, f"DISCONNECTED attempt={n} reason=534"] and
                re.fullmatch(rf"STOPPED phase=idle attempts={n} links={n} subscriptions={n} reads={n} "
                             rf"notifications={queued} drops=0 ignored=0 stack=3552", stop[2]),
                "Subscriber cancellation or peer counts changed")
        sender = files[f"sender-stop{n}"].splitlines()
        require(len(sender) == 9 and sender[0] == SENDER and
                re.fullmatch(r"WIFI status=ESP_OK rssi=-?\d+ heap=[1-9]\d* stack=[1-9]\d*", sender[1]) and
                sender[2] == f"BLE subscribe session={n} enabled=0" and
                re.fullmatch(rf"BLE disconnected session={n} reason=531 updates={count} reads={n} "
                             rf"queued={queued} skipped={missed} superseded=0 failed=0 stack=3616", sender[3])
                and sender[-1] == f"BLE advertise name={BOOT[-8:]} status=0", "Publisher counts or shutdown")
        settings = ["GAP procedure initiated: advertise;", "disc_mode=2",
                    "adv_channel_map=0 own_addr_type=0 adv_filter_policy=0 adv_itvl_min=80 adv_itvl_max=96", ""]
        for line, setting in zip(sender[4:8], settings):
            log = re.fullmatch(r"I \(\d+\) NimBLE: (.*)", line)
            require(log and log[1].strip() == setting, "Unexpected diagnostic during BLE restart")


def display(files):
    lines = files["panel"].splitlines()
    require(lines[:2] == ["# source_boot=" + BOOT, PANEL], "Wrong display or source boot")
    require(lines[2:4] == ["DISPLAY ready mode=spi port=80 strip=4800",
                           "DISPLAY startup touch=ESP_ERR_NOT_FOUND rtc=ESP_OK draw_us=54316"],
            "Recorded display startup changed")
    # Preserve the original SDK messages. The common display parser expects application events.
    errors = ["E (521245) esp-tls: [sock=54] select() timeout",
              "E (521245) transport_base: Failed to open a new connection: 32774",
              "E (521245) HTTP_CLIENT: Connection failed, sock < 0"]
    index = lines.index(errors[0])
    require(lines[index:index+3] == errors and
            lines[index+3].startswith("DISPLAY state=OFFLINE seq=13 age_s=2 ") and
            lines[index+3].endswith(" poll=65") and
            lines[index+4].startswith("DISPLAY state=LIVE seq=13 age_s=4 ") and
            lines[index+4].endswith(" poll=66"), "Unexpected HTTP timeout or panel recovery")
    del lines[index:index+3]
    index = lines.index("W (752785) HTTP_CLIENT: Connection timed out before data was ready!")
    require(lines[index+1].startswith("DISPLAY state=OFFLINE seq=59 age_s=6 ") and
            lines[index+1].endswith(" poll=248") and
            lines[index+2].startswith("DISPLAY state=LIVE seq=60 age_s=3 ") and
            lines[index+2].endswith(" poll=249"), "Unexpected steady-run interruption")
    del lines[index]
    observed = validate("\n".join(lines), files["history"])
    polls = [int(line.rsplit("poll=", 1)[1]) for line in lines[4:]]
    repeats = [a for a, b in zip(polls, polls[1:]) if a == b]
    require(polls[0] == 0 and observed["polls"] == 385 and repeats == [5, 52, 64, 218, 242, 247],
            "Missing or repeated panel frame")
    require(observed["states"] == {"WAITING": 5, "LIVE": 370, "STALE": 8, "OFFLINE": 2}
            and observed["page_changes"] == 0, "Recorded display states or page changed")
    require(observed["history_missing"] == observed["gaps_seen"] == GAPS and
            observed["states"].get("OFFLINE") == 2 and observed["recovered"] == 13 and
            not observed["display_missing"], "Panel coverage differs")
    return observed


def load():
    keys = ("normal", "wifi-loss", "overflow", "ble-loss", "steady", "ble1", "ble2",
            "wifi-drop", "stop1", "stop2", "sender-stop1", "sender-stop2", "panel")
    files = {key: (HERE / f"{key}.txt").read_text() for key in keys}
    files["history"] = (HERE / "history.html").read_text()
    return files


def check(files):
    with TemporaryDirectory() as directory:
        values, low = receiver(files, Path(directory) / "replay.sqlite")
    interruptions(files)
    observed = display(files)
    delivered, ages, expired = subscriber(files, values)
    rows = comparison(values, observed, delivered, expired, files["panel"])
    return rows, observed, low, ages


if __name__ == "__main__":
    import delivery
    rows, observed, low, ages = check(load())
    require((HERE / "delivery.html").read_text() == delivery.render(rows), "Stale comparison page")
    print(f"Coexistence replay passed. SQLite {sum(x['stored'] for x in rows)}/{COUNT}, "
          f"BLE {sum(bool(x['ble']) for x in rows)}/{COUNT}, HTTP {sum(x['display'] for x in rows)}/{COUNT}.")
    print(f"Panel {observed['polls']} polls, {observed['states']}. Minimum heap and stacks {low}. "
          f"Age in BLE notification payloads {min(ages)}–{max(ages)} ms.")
