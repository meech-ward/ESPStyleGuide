"""Check the on-device fault experiment. No hardware access or writes to the Pi database."""
import argparse
import ast
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path[1:1] = [str(HERE.parent), str(HERE.parents[2] / "AirStation/History")]
from exercise import prepare, require
from viewer.report import open_history, render, window


# The sender, display and subscriber identify their images separately.
FLASH = "FLASH verified elf="
BATCHES = ((1, 4, 2, 2, 0, 263), (3, 2, 0, 0, 0, 263), (3, 3, 3, 3, 0, 0))
SENDER = "1c4d468547336c3573b62e185c292dfc07db0b89bfd980ec02a2a3886f47453c"
PANEL = "edea83f855d9cea46fc12a58c1acd8fb16b0ea3e0e95f13d450a4be2ddcd9424"
RUNS = {
    "Run1": ("e825906d62837409", SENDER, PANEL,
             "d56ed69722fe9dbc00cadfe042e9a46b8f873f4cbe92c580ece6f2575b53d8fa"),
    "Run2": ("c10996aaf482682f", SENDER, PANEL,
             "079d0984eb4dbce072109f4ddc76d536b54612c02b6d26c64ae98f4f4cff3e3f"),
}


# Pin the entire normalized transcript in addition to checking its semantics.
# Fresh captures are allowed to have different timings and heap figures.
TRANSCRIPTS = {
    "Run1": "7a629046c3036dc7e3b218c08c694b6a93760c3ab1da4775187da80e9f36b247",
    "Run2": "1a59526777f8b6cb35e97450d22f72484414fd23949b1fb20662ac14573eb561",
}


class Events:
    """Consume complete lines in order, rejecting missing or extra events."""

    def __init__(self, text):
        self.lines = iter(text.splitlines())

    def expect(self, *lines):
        for expected in lines:
            actual = next(self.lines, None)
            require(actual == expected, f"Expected {expected!r}, got {actual!r}")

    def match(self, pattern):
        actual = next(self.lines, "")
        match = re.fullmatch(pattern, actual)
        require(match, f"Expected {pattern!r}, got {actual!r}")
        return match.groups()

    def finish(self):
        require(next(self.lines, None) is None, "Unexpected trailing event")


def begin(events, boot, generation):
    raw, = events.match(r"BEGIN (\{.*\})")
    info = ast.literal_eval(raw)
    require(info.get("boot") == boot and info.get("source") == "scd4x" and info.get("capacity") == "6"
            and info.get("generation") == str(generation), "Unexpected controller or boot")


def timing(events):
    timings = events.match(r"TIMING pause_ms=0 max_read_ms=(\d+\.\d+) max_save_ms=(\d+\.\d+) "
                           r"max_ack_ms=(\d+\.\d+) max_ack_interval_ms=(\d+\.\d+)")
    require(min(map(float, timings)) > 0, "Invalid receiver timing")


def sample(events, boot, snapshots, seq, error, progress=""):
    values = events.match(rf"SAMPLE boot={boot} seq={seq} ppm=(\d+) temp_mc=(-?\d+) "
                          rf"rh_milli=(\d+) age_ms=(\d+) error={error}" + re.escape(progress))
    ppm, temp, rh, ms = map(int, values)
    require(snapshots.setdefault(seq, (ppm, temp, rh)) == (ppm, temp, rh), "HTTP value changed")
    return ms


def readings(boot, text):
    events = Events(text)
    events.expect(f"START boot={boot} requested=4", "COMMIT seq=1 disconnect_before_ack",
                  "FAILED Progress(first=1, requested=4, offered=2, pending=2, dropped=0, running=0, error=263)",
                  "BLOCKED until drained")
    snapshots = {}
    age = 0

    for index, batch in enumerate(BATCHES):
        begin(events, boot, index + 3)
        first, requested, stored, offered, dropped, error = batch
        previous = BATCHES[max(0, index - 1)]
        progress = dict(first=str(previous[0]), requested=str(previous[1]), offered=str(previous[3]),
                        pending="2" if index == 0 else "0", dropped="0", running="0", error="263")
        ms = sample(events, boot, snapshots, 2, 263, f" {progress}")
        require(ms >= age, "HTTP fault refreshed the sample")
        age = ms
        events.expect(f"HISTORY first={first} count={offered} stored={stored} gaps={dropped} first_gaps=[]")
        if error:
            events.expect(f"Sensor error {error} after {offered} of {requested} readings. "
                          f"Stored {stored}, dropped {dropped}, unproduced {requested - offered}.")
            retained, = events.match(r"RETAINED 2 263 (\d+)")
            require(int(retained) >= age, "Age moved backwards during retry")
            age = int(retained)
    timing(events)
    sample(events, boot, snapshots, 5, 0)
    events.expect("PASS")
    rows = saved(events, BATCHES, snapshots)
    events.expect("PASS same boot, two failures, five readings, four unproduced")
    events.finish()
    return rows


def saved(events, batches, snapshots):
    for batch in batches:
        events.expect("ATTEMPT " + " ".join(map(str, batch)))
    rows = {}
    previous = 0
    for seq in range(1, 6):
        fields = events.match(rf"SAVED {seq} (\d+) (-?\d+) (\d+) (\d+)")
        ppm, temp, rh, stamp = map(int, fields)
        require(0 <= ppm <= 65535 and -45000 <= temp <= 130000 and 0 <= rh <= 100000
                and previous < stamp, "Invalid reading or timestamp")
        previous = stamp
        require(snapshots.get(seq, (ppm, temp, rh)) == (ppm, temp, rh), "HTTP disagrees with SQLite")
        rows[seq] = (ppm, temp, rh, stamp)
    return rows


def history(boot, rows, page, database, batches=BATCHES):
    samples = [(boot, seq, *data) for seq, data in rows.items()]
    attempts = [(number, boot, *batch) for number, batch in enumerate(batches, 1)]
    with TemporaryDirectory() as directory:
        if database is None:
            database = Path(directory) / "history.sqlite"
            prepare(database)
            with closing(sqlite3.connect(database)) as db, db:
                db.executemany("INSERT INTO samples VALUES (?,?,?,?,?,?)", samples)
                db.executemany("INSERT INTO attempts VALUES (?,?,?,?,?,?,?,?)", attempts)
        with closing(open_history(database)) as db:
            db.execute("BEGIN")
            require(list(db.execute("SELECT * FROM attempts ORDER BY id")) == attempts,
                    "SQLite attempts differ from the receiver")
            require(list(db.execute("SELECT * FROM samples ORDER BY seq")) == samples,
                    "SQLite samples differ from the receiver")
            if page is not None:
                require(render(window(db, boot, 1, 5, 3), "scd4x") == page, "Stale or inconsistent history page")


def notify(events, last):
    started, = events.match(r"I \((\d+)\) NimBLE: GATT procedure initiated: notify;")
    sent, = events.match(r"I \((\d+)\) NimBLE: att_handle=16")
    require(last < int(started) <= int(sent), "Unexpected notify order")
    return int(sent)


def publisher(text, digest, *, counters):
    events = Events(text)
    events.expect(FLASH + digest, "BLE connected session=1", "BLE subscribe session=1 enabled=1")
    last = 0
    for submission in range(1, 8):
        if submission in (3, 4):
            events.expect(f"TEST read_failure={submission - 2} after=2",
                          "SAMPLER step=read error=263", "BLE sensor error=263")
        if submission in (2, 3):
            events.expect(f"TEST reject_notification={2 * submission - 2}",
                          "BLE notify_failed session=1 status=6 retry=0")
        last = notify(events, last)
    if counters:
        events.expect("BLE subscribe session=1 enabled=0",
                      "BLE disconnected session=1 reason=531 updates=7 reads=2 queued=7 "
                      "skipped=0 superseded=0 failed=2 stack=3612")
    events.expect("BLE advertise name=a17c0001 status=0")
    events.finish()


def subscriber(text, digest, boot, rows, *, watch="a17c0001", attempt=1,
               faults=(263, 263), totals=None, count=5):
    events = Events(text)
    events.expect(FLASH + digest, f"WATCH name={watch}", f"SCAN attempt={attempt}",
                  f"CONNECTED attempt={attempt}", f"SUBSCRIBED attempt={attempt}",
                  f"AIR attempt={attempt} transport=read state=WAITING boot=00000000 "
                  "seq=0 ppm=0 temp_mc=0 rh_milli=0 age_ms=0 error=0")
    ages = []
    require(count > 0 and (not faults or count == 5), "Unexpected BLE batch size")
    updates = [(seq, 0) for seq in range(1, count + 1)]
    updates[2:2] = [(2, error) for error in faults]
    for index, (seq, error) in enumerate(updates + [(count, 0), (count, 0)]):
        transport = "notify" if index < len(updates) else ("timer" if index == len(updates) else "read")
        state = "SENSOR" if error else ("STALE" if index >= len(updates) else "LIVE")
        ppm, temp, rh, _ = rows[seq]
        age, = events.match(rf"AIR attempt={attempt} transport={transport} state={state} boot={boot[-8:]} "
                            rf"seq={seq} ppm={ppm} temp_mc={temp} rh_milli={rh} "
                            rf"age_ms=(\d+) error={error}")
        ages.append(int(age))
        if state == "LIVE":
            require(int(age) < 12_000, "Fresh BLE row beyond deadline")
        if error:
            require(int(age) > ages[-2], "Fault reset the age")
    require(12_000 <= ages[-2] <= ages[-1], "GATT refresh reset the age")
    links, reads, notifications = (1, 2, len(updates)) if totals is None else totals
    events.expect(f"DISCONNECTED attempt={attempt} reason=534")
    events.match(rf"STOPPED phase=idle attempts={attempt} links={links} subscriptions={links} "
                 rf"reads={reads} notifications={notifications} drops=0 ignored=0 stack=[1-9]\d*")
    events.finish()
    return ages


def display(text, digest, *, fault_ages=(3, 13), initial_offline=False, count=5):
    events = Events(text)
    events.expect(FLASH + digest, "WIFI source=ok", "DISPLAY ready mode=spi port=80 strip=4800")
    events.match(r"DISPLAY startup touch=ESP_ERR_NOT_FOUND rtc=ESP_OK draw_us=[1-9]\d*")
    phases, timeouts, repeats = [], [], []
    fault_polls = set()
    polls = {}
    previous = None
    for line in events.lines:
        if line == "WIFI source=ok":
            events.match(r"DISPLAY state=SET SOURCE seq=0 age_s=0 page=0 draw_us=[1-9]\d* "
                         r"hash=00000000 stack=\d+ worker=\d+ heap=\d+ dma=\d+ poll=0")
            events.finish()
            break
        timeout = re.fullmatch(r"E \((\d+)\) esp-tls: \[sock=\d+\] select\(\) timeout", line)
        if timeout:
            events.expect(f"E ({timeout[1]}) transport_base: Failed to open a new connection: 32774",
                          f"E ({timeout[1]}) HTTP_CLIENT: Connection failed, sock < 0")
        warning = re.fullmatch(r"W \(\d+\) HTTP_CLIENT: Connection timed out before data was ready!", line)
        if timeout or warning:
            line = next(events.lines, "")
        frame = re.fullmatch(r"DISPLAY state=(\w+) seq=(\d+) age_s=(\d+) page=0 draw_us=[1-9]\d* "
                             r"hash=00000000 stack=[1-9]\d* worker=[1-9]\d* heap=[1-9]\d* "
                             r"dma=[1-9]\d* poll=(\d+)", line)
        require(frame, f"Unexpected panel output {line!r}")
        state = frame[1]
        seq, age, poll = map(int, frame.groups()[1:])
        polls[poll] = state, seq, age
        if previous:
            old, number, seconds, last = previous
            require(last <= poll <= last + 1 and (seq != number or age >= seconds),
                    "Panel missed a poll or refreshed an old reading")
            if poll == last:
                require((state, seq) == (old, number), "Unexpected change within a poll")
                repeats.append(poll)
        else:
            require(poll == 1 and (state == "OFFLINE") == initial_offline, "Unexpected first panel poll")
        require((state == "OFFLINE") == bool(timeout or warning), "Unpaired HTTP timeout")
        if state == "OFFLINE":
            if previous:
                require(seq == previous[1], "Offline changed reading")
            else:
                require(seq == age == 0, "First timeout retained a reading")
            timeouts.append(poll)
        else:
            if not phases or phases[-1] != (state, seq):
                phases.append((state, seq))
            if state == "SENSOR":
                fault_polls.add(poll)
            if state == "LIVE":
                require(age < 12, "Panel labeled an expired reading LIVE")
            if state == "STALE":
                require(age >= 12, "Panel expired early")
            if state == "WAITING":
                require(age == 0, "Empty reading aged")
        previous = state, seq, age, poll
    else:
        raise ValueError("Missing panel source reset")
    require(count > 0 and (not fault_ages or count == 5), "Unexpected panel batch size")
    expected = [("WAITING", 0)] + [("LIVE", seq) for seq in range(1, count + 1)]
    if fault_ages:
        expected.insert(3, ("SENSOR", 2))
        require(len(fault_polls) >= 2 and
                (polls[min(fault_polls)][2], polls[max(fault_polls)][2]) == fault_ages,
                "Reported age range during retry changed")
    require(phases == expected + [("STALE", count)],
            "Unexpected sequence of panel states")
    return (previous[3], sorted(fault_polls), timeouts, repeats), polls


def load(path, *, page=True):
    files = {name: (path / f"{name}.txt").read_text() for name in ("receiver", "panel", "sense", "sender")}
    if page:
        files["history"] = (path / "history.html").read_text()
    return files


def check(files, run="Run1", database=None):
    boot, sender, panel, sense = RUNS[run]
    rows = readings(boot, files["receiver"])
    publisher(files["sender"], sender, counters=run != "Run1")
    ages = subscriber(files["sense"], sense, boot, rows)
    observed, polls = display(files["panel"], panel)
    history(boot, rows, files["history"], database)
    if run == "Run1":
        require(observed == (47, [12, 13, 14, 15, 16, 17, 19], [9, 18, 31, 35], [8, 17, 30, 34]),
                "Panel retry or timeout evidence changed")
        require([polls[n] for n in (10, 19, 20, 32, 36)] == [
            ("LIVE", 2, 0), ("SENSOR", 2, 13), ("LIVE", 3, 0), ("LIVE", 5, 7), ("STALE", 5, 13)
        ], "Unexpected recovery after timeout or sensor fault")
        require(ages == [38, 119, 2849, 7559, 49, 49, 39, 12039, 12099],
                "Recorded BLE ages changed")
        require(rows[3][-1] - rows[2][-1] == 13660, "Outage duration changed")
    elif run == "Run2":
        require(observed == (51, list(range(13, 22)), [], []), "Panel retry evidence changed")
        require([polls[n] for n in (22, 38, 39)] == [
            ("LIVE", 3, 1), ("LIVE", 5, 11), ("STALE", 5, 12)
        ], "Unexpected recovery or expiry on the panel")
        require(ages == [49, 109, 2869, 7684, 19, 19, 29, 12024, 12074],
                "Recorded BLE ages changed")
        require(rows[3][-1] - rows[2][-1] == 13710, "Outage duration changed")
    return observed, ages


def fingerprint(files):
    text = "\0".join(files[key] for key in ("receiver", "sender", "panel", "sense"))
    return sha256(text.encode()).hexdigest()


def verify(files, run, database=None):
    summaries = check(files, run, database)
    require(fingerprint(files) == TRANSCRIPTS[run], "Archived transcript changed")
    return summaries


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", choices=RUNS, help="otherwise check every archived trial")
    parser.add_argument("--db", type=Path, help="also check the original Pi SQLite file read-only")
    args = parser.parse_args()
    if args.db and not args.run:
        parser.error("Select the captured --run when supplying --db")
    for run in [args.run] if args.run else RUNS:
        observed, ages = verify(load(HERE / run), run, args.db)
        print(f"{run} passed. 5 saved, 4 unproduced, 2 faults. Panel SENSOR polls {observed[1]}, "
              f"timeouts {observed[2]}. BLE stale and resync ages {ages[-2:]} ms.")
