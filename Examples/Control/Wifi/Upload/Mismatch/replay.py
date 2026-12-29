"""Reconcile two database snapshots with the C6, S3, display and Pi observations."""
from contextlib import closing, redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(1, str(HERE.parents[1]))
from exercise import Progress, drain, prepare, require, resume
from Recovery.replay import Events, FLASH, begin, display, sample, subscriber


BOOT = "8d2b8863e99fb250"
SENDER = "8a2d96fc092cf1bf1632d22f4a05dcaede173a11fd0dbe13e98149d0ed3b7b79"
SENSE = "079d0984eb4dbce072109f4ddc76d536b54612c02b6d26c64ae98f4f4cff3e3f"
PANEL = "b289143e368015d52f1c39c275ad2f68df4e532193eba6ce8212f55885f57ad8"
ARCHIVE = "73c6217c1be4d96991eea069ad47f244b0c04f4ed3be3df16aa479c53c0b4080"
INFO = (rf"INFO boot={BOOT} source=scd4x generation={{}} heap=\d+ min_heap=\d+ largest=\d+ "
        r"http_stack=\d+ sample_stack=\d+ monitor_stack=\d+ fifo_bytes=272 capacity=6")
PENDING = Progress(1, 5, 5, 3, 0, 0, 0)


def interruption(text, peer):
    require(peer.splitlines() == ["READY port=8443", "TLS unexpected_failure"], "Unexpected HTTPS history")
    events = Events(text)
    events.expect(FLASH + SENDER, "TIME OK", "WIFI scan_channel=11 rssi=-66", "WIFI ip=<IPv4>")
    stamps = []
    for event in (
        "RELAY READY", "PI USB C6 SOURCE", "C6 WIFI source=ok", "RELAY OK", "PI " + INFO.format(2),
        "PI UPLOAD accepted=0 full=0 skipped=0 sent=0 failed=0 stale=0 retries=0", "PI STARTED count=5",
        r"C6 I \(20903\) NimBLE: GATT procedure initiated: notify;",
        r"C6 I \(20903\) NimBLE: att_handle=16",
        r"C6 E \(20953\) esp-tls-mbedtls: mbedtls_ssl_handshake returned -0x2700",
        r"C6 E \(20953\) esp-tls: Failed to open new connection",
        "C6 WIFI source=ok", "RELAY FAILED fatal board diagnostic",
    ):
        stamp, = events.match(r"(\d+) " + event)
        stamps.append(int(stamp))
    require(stamps == sorted(stamps), "Relay clock moved backwards")
    events.expect("Deck rejected trial")
    events.finish()


def saved(text, count):
    events = Events(text)
    events.expect(f"ATTEMPT 1 {BOOT} 1 5 {count} 5 0 0")
    rows = {}
    for seq in range(1, count + 1):
        row = events.match(rf"SAVED {BOOT} {seq} ([1-9]\d*) (-?\d+) (\d+) (\d+)")
        rows[seq] = tuple(map(int, row))
        if seq > 1:
            require(rows[seq][-1] > rows[seq-1][-1], "Non-increasing sample time")
    events.finish()
    return rows


class Pending:
    """Model just the observed FIFO suffix. Keep its head until the receiver ACKs."""

    head = 3

    def __init__(self, rows):
        self.rows = rows

    def ask(self, command):
        require(command == "READ", command)
        if self.head == 6:
            return "EMPTY"
        ppm, temp, rh, ms = self.rows[self.head]
        return f"ITEM seq={self.head} ppm={ppm} temp_mc={temp} rh_milli={rh} time_ms={ms}"

    def expect(self, command, reply):
        require((command, reply) == (f"ACK {self.head}", "REMOVED"), "Out-of-order ACK")
        self.head += 1

    def status(self, command):
        require(command == "PROGRESS" and self.head == 6, "Incomplete drain")
        return dict(vars(PENDING), pending=0)


def reconcile(before, after):
    # Run the actual resume and commit paths. ID 3 is durable but still pending.
    with TemporaryDirectory() as temp:
        path = Path(temp) / "history.sqlite"
        prepare(path)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("INSERT INTO attempts VALUES (1,?,1,5,3,5,0,0)", (BOOT,))
            db.executemany("INSERT INTO samples VALUES (?,?,?,?,?,?)",
                           [(BOOT, seq, *row) for seq, row in before.items()])
        client = Pending(after)
        attempt = resume(client, path, BOOT, PENDING, None)
        report = StringIO()
        with redirect_stdout(report):
            drain(client, path, BOOT, 5, 2, attempt=attempt, first=1)
        with closing(sqlite3.connect(path)) as db:
            require(list(db.execute("SELECT * FROM attempts")) == [(1, BOOT, 1, 5, 5, 5, 0, 0)],
                    "Wrong attempt or pre-ACK row double-counted")
            require(list(db.execute("SELECT * FROM samples ORDER BY seq")) ==
                    [(BOOT, seq, *row) for seq, row in after.items()], "Recovered rows differ")
        return report.getvalue().strip()


def check(files):
    interruption(files["relay"], files["peer"])
    before, after = saved(files["history"], 3), saved(files["recovered"], 5)
    subscriber(files["sense"], SENSE, BOOT, after, watch=BOOT[-8:], faults=(), totals=(1, 2, 5))
    frames, _ = display(files["panel"], PANEL, fault_ages=None, initial_offline=True)
    require(frames == (39, [], [1, 11], [10]), "Missing display poll or timeout")
    events = Events(files["receiver"])
    events.match(INFO.format(3))
    events.expect("UPLOAD accepted=1 full=0 skipped=4 sent=0 failed=0 stale=1 retries=0",
                  "PROGRESS first=1 requested=5 offered=5 pending=3 dropped=0 running=0 error=0")
    begin(events, BOOT, 4)
    snapshots = {5: after[5][:3]}
    first = sample(events, BOOT, snapshots, 5, 0, " " + str({k: str(v) for k, v in vars(PENDING).items()}))
    events.expect(reconcile(before, after))
    require(12_000 <= first <= sample(events, BOOT, snapshots, 5, 0), "Latest age reset on resume")
    events.expect("PASS")
    events.finish()


def load():
    return {p.stem: p.read_text() for p in sorted(HERE.glob("*.txt"))}


def verify(files):
    check(files)
    data = "".join(f"{name}.txt\0{files[name]}" for name in sorted(files))
    require(sha256(data.encode()).hexdigest() == ARCHIVE, "Archived transcript changed")


if __name__ == "__main__":
    verify(load())
    print("TLS rejection. 0 HTTPS uploads. 2 removed, 3 pending. Resume deduplicated 3 and stored all 5.")
