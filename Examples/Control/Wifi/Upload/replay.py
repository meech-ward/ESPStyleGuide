"""Reconcile the independent C6, HTTPS, SQLite, panel and GATT observations."""
from hashlib import sha256
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
sys.path.insert(0, str(HERE.parent))
from exercise import require
from Recovery.replay import Events, FLASH, display, subscriber

PANEL = "b289143e368015d52f1c39c275ad2f68df4e532193eba6ce8212f55885f57ad8"
SENSE = "079d0984eb4dbce072109f4ddc76d536b54612c02b6d26c64ae98f4f4cff3e3f"
RUNS = {
    "Slow": ("84baa436c72851813a410c1f9ed4d623e5f43947d8cff10180f5f1bd08b20b8a", "cf17ad498fff260a", 5),
    "Stall": ("a58a3f7dfba4debc1c18d6b4c6977911b210aa13ce4ef9c15fe4c19f4ce8feeb", "1164174e0f41e3c0", 4),
    "Cancel": ("3a7fefb6543d735ce446839a330edc5ab9a472b95b7913abc3242c75a04adb93", "6e66f0aaeab122a7", 3),
    "Retry": ("7287df272484c701a4bcba8721c7e3169df436f482679ac25c1962c953e1dfcc", "293c1c286dd98c33", 2),
}
# Fields below describe the lab protocols independently of the service implementations.
FLOWS = {
    "Slow": [(seq, "ack") for seq in range(1, 13)],
    "Retry": [(1, "ack"), (2, "busy"), (2, "ack"), (3, "timeout"), (3, "repeat"), (4, "size"), (5, "ack")],
    "Cancel": [(1, "ack"), (2, "timeout"), (4, "ack"), (5, "ack")],
    "Stall": [(1, "ack"), (2, "ack"), (3, "ack"), (5, "ack")],
}
FINAL = {
    "Retry": ("5 0 0 4 1 0 2", "confirmed=4 unconfirmed=1"),
    "Cancel": ("4 0 1 3 0 1 0", "confirmed=3 unconfirmed=1 skipped=1"),
    "Stall": ("4 1 0 4 0 0 0", "confirmed=4 unconfirmed=0 full=1"),
}


def upload(values):
    keys = "accepted full skipped sent failed stale retries".split()
    require(len(values.split()) == len(keys), "missing counters")
    return "UPLOAD " + " ".join(f"{k}={v}" for k, v in zip(keys, values.split()))


def relay(text, elf):
    lines = text.splitlines()
    require(lines[:3] == [FLASH + elf, "TIME OK", "WIFI ip=<IPv4>"], "different firmware or setup")
    require(len(lines) > 5 and lines[3].endswith(" RELAY READY") and lines[-1].endswith(" RELAY CLOSED"), "incomplete relay")
    pi, board, active, before = [], [], None, -1
    previous = ""
    for number, row in enumerate(lines[3:], 3):
        ms, source, message = row.split(" ", 2)
        require(ms.isdigit() and int(ms) >= before, "clock reversal")
        before = int(ms)
        if source == "RELAY":
            if message == "OK":
                require(active == "confirmed", "relay OK without response")
                active = None
            elif message == "READY":
                require(not previous, "relay restarted")
            else:
                require(number == len(lines)-1 and message == "CLOSED" and not active, "unexpected relay exit")
        elif source == "PI":
            require(not active, "unacknowledged source change")
            if message.startswith("USB "):
                active = "requested"
            pi.append(message)
        elif source == "C6":
            if message == "WIFI source=ok":
                require(active == "requested", "unexpected USB response")
                active = "confirmed"
            else:
                board.append(message)
        else:
            raise ValueError(f"unexpected source {source}")
        previous = message
    return Events("\n".join(pi)), board


def storage(text, boot, slow):
    db = Events(text)
    db.expect(f"BATCH boot={boot} first=1 requested=12 stored=10 offered=12 dropped=2 error=0" if slow else
              f"BATCH boot={boot} first=1 requested=5 stored=5 offered=5 dropped=0 error=0")
    rows = {}
    last = 0
    for seq in range(1, 13 if slow else 6):
        if seq in (7, 8):
            continue
        values = db.match(rf"ROW seq={seq} ppm=(\d+) temp_mc=(-?\d+) rh_milli=(\d+) time_ms=(\d+)")
        rows[seq] = tuple(map(int, values))
        require(1 <= rows[seq][0] <= 65535 and 0 <= rows[seq][2] <= 100000 and
                rows[seq][-1] > last, "invalid saved reading")
        last = rows[seq][-1]
    db.finish()
    return rows


def receiver(pi, rows, boot, mode):
    minima = []

    def info(generation=2):
        values = pi.match(rf"INFO boot={boot} source=scd4x generation={generation} heap=(\d+) min_heap=(\d+) "
                          r"largest=(\d+) http_stack=(\d+) sample_stack=(\d+) monitor_stack=(\d+) "
                          r"fifo_bytes=272 capacity=6")
        free, low, largest, *margins = map(int, values)
        require(free >= max(low, largest) and min(low, largest, *margins) > 0 and
                (not minima or low <= minima[-1]), "inconsistent resource report")
        minima.append(low)

    pi.expect("USB C6 SOURCE")
    info()
    if mode == "Slow":
        slow_receiver(pi, rows, boot, info)
        return minima, None, None
    pi.expect(upload("0 0 0 0 0 0 0"), "STARTED count=5")
    expiry = elapsed = None
    for seq, (ppm, temp, rh, ms) in rows.items():
        reading = f"seq={seq} ppm={ppm} temp_mc={temp} rh_milli={rh}"
        pi.expect(f"ITEM {reading} time_ms={ms}", f"COMMITTED seq={seq} ack=REMOVED")
        age, = pi.match(rf"SAMPLE boot={boot} {reading} age_ms=(\d+) error=0")
        require(int(age) < 12000, "stale HTTP sample")
        if mode == "Retry" and seq == 3:
            pi.expect(f"WAIT PUT seq=3 ppm={ppm} effect=new status=200 bytes=6 delay_s=6",
                      "APPLIED seq=1 percent=40 pin=0")
            expiry, = pi.match(r"STATE percent=0 pin=1 expired=1 expiry_ms=(\d+) released=0")
            info()
            pi.expect(upload("3 0 0 2 0 0 1"))
            elapsed, = pi.match(r"BEFORE_REPEAT elapsed_ms=(\d+)")
            require(250 <= int(expiry) < 400 and int(expiry) <= int(elapsed) < 3000, "expiry while blocked")
            pi.expect("REPEAT seq=3")
        elif mode == "Cancel" and seq == 2:
            pi.expect(f"WAIT PUT seq=2 ppm={ppm} effect=new status=200 bytes=6 delay_s=6",
                      "USB C6 PAUSE", upload("2 0 0 1 0 0 0"))
        elif mode == "Cancel" and seq == 3:
            pi.expect(upload("2 0 1 1 0 1 0"), "USB C6 SOURCE")
        elif mode == "Stall":
            if seq < 4:
                pi.expect(upload(f"{seq} 0 0 0 0 0 0"))
            elif seq == 4:
                pi.expect(upload("3 1 0 0 0 0 0"), "PENDING in_flight=1 waiting=2 full=1")
            else:
                # The worker had already sent 1 and 2. ACK 3 followed this query.
                pi.expect(upload("4 1 0 2 0 0 0"))
    counters, summary = FINAL[mode]
    pi.expect("PROGRESS first=1 requested=5 offered=5 pending=0 dropped=0 running=0 error=0", upload(counters))
    info()
    pi.expect("USB C6 PAUSE", "PASS committed=5 " + summary)
    pi.finish()
    return minima, expiry, elapsed


def slow_receiver(pi, rows, boot, info):
    pi.expect("STARTED count=12")
    for seq in range(1, 9):
        pi.expect(f"PROGRESS first=1 requested=12 offered={seq} pending={min(seq,6)} "
                  f"dropped={max(0,seq-6)} running=1 error=0")
        sample = pi.match(rf"SAMPLE boot={boot} seq={seq} ppm=(\d+) temp_mc=(-?\d+) "
                          r"rh_milli=(\d+) age_ms=(\d+) error=0")
        ppm, temp, rh, age = map(int, sample)
        require(age < 12000, "stale latest sample")
        if seq in (7, 8):
            # /latest supplies the missing values. It doesn't supply acquisition times.
            rows[seq] = (ppm, temp, rh, None)
        else:
            require(rows[seq][:3] == (ppm, temp, rh), "HTTP differed from SQLite")
        if seq == 1:
            pi.expect(f"ITEM seq=1 ppm={ppm} temp_mc={temp} rh_milli={rh} time_ms={rows[seq][-1]}",
                      "COMMITTED seq=1 ack=WITHHELD")
    pi.expect("DISCONNECT pending=6 dropped=2 head=1")
    info(3)
    pi.expect("RESUMED first=1 pending=6", "HISTORY first=1 count=12 stored=10 gaps=2 first_gaps=[7, 8]",
              upload("12 0 0 12 0 0 0"), "PROGRESS first=1 requested=12 offered=12 pending=0 dropped=2 running=0 error=0")
    info(3)
    ppm, temp, rh, _ = rows[12]
    age, = pi.match(rf"SAMPLE boot={boot} seq=12 ppm={ppm} temp_mc={temp} rh_milli={rh} age_ms=(\d+) error=0")
    require(int(age) < 12000, "old final reading")
    pi.expect("USB C6 PAUSE", "PASS committed=10 confirmed=12 missing=7,8")
    pi.finish()


def delivery(board, text, rows, mode):
    closed = 0
    tx, gatt = [], []
    for entry in board:
        if " NimBLE: " in entry:
            gatt.append(entry.rstrip())
        elif re.fullmatch(r"W \(\d+\) httpd_ws: httpd_ws_get_frame_type: Failed to read header byte "
                          r"\(socket FD invalid\), closing socket now", entry):
            require(entry == board[-1] or mode == "Slow", "early close")
            closed += 1
        else:
            tx.append(entry)
    ble = Events("\n".join(gatt))
    last = 0
    for seq in rows:
        tick, = ble.match(r"I \((\d+)\) NimBLE: GATT procedure initiated: notify;")
        handle, = ble.match(r"I \((\d+)\) NimBLE: att_handle=16")
        require(last < int(tick) <= int(handle), "GATT order")
        last = int(handle)
    ble.finish()
    client, peer = Events("\n".join(tx)), Events(text)
    peer.expect("READY port=8443")
    previous = 0
    measurements = []
    for seq, result in FLOWS[mode]:
        ppm = rows[seq][0]
        attempt = 2 if seq == previous else 1
        previous = seq
        status = 503 if result == "busy" else 200
        length = {"size": 128, "busy": 5}.get(result, 5 + len(str(seq)))
        effect = result if result in ("repeat", "busy") else "new"
        delay = 6 if result == "timeout" else 0
        peer.expect(f"PUT seq={seq} ppm={ppm} effect={effect} status={status} bytes={length} delay_s={delay}")
        outcome = "ack" if result == "repeat" else result
        error = 0
        if delay:
            client.match(r"W \(\d+\) HTTP_CLIENT: Connection timed out before data was ready!")
            status = length = 0
            error = -28679
        retry = int(mode == "Retry" and result in ("busy", "timeout"))
        measures = client.match(rf"HTTPS seq={seq} ppm={ppm} attempt={attempt} result={outcome} "
                                rf"status={status} length={length} header_error={error} tls=0 flags=0 "
                                rf"retry={retry} us=(\d+) minimum=(\d+) stack=(\d+)")
        us, heap, stack = map(int, measures)
        require(min(us, heap, stack) > 0 and (not delay or us >= 3000000), "bad transfer measurement")
        if measurements:
            require(heap <= measurements[-1][1] and stack <= measurements[-1][2], "low water marks rose")
        measurements.append((us, heap, stack))
        if mode == "Cancel" and seq == 2:
            client.expect("HTTPS stale seq=2")
    client.finish()
    peer.expect("PASS requests=12 stored=12 duplicate=0 refused=0" if mode == "Slow" else
                "PASS requests=7 stored=5 duplicate=1 refused=0" if mode == "Retry" else
                "PASS requests=4 stored=4 duplicate=0 refused=0")
    peer.finish()
    return measurements, closed


def load(mode):
    return {key: (RESULTS / mode / (key + ".txt")).read_text()
            for key in ("capture", "sense", "panel", "peer", "history")}


# Reported results from these specific runs. Check them separately from protocol semantics.
OBSERVED = {
    "Slow": ((72, [], [], []), 2, 183984, 4196, None, None, [674881, 627702, 679400, 674909, 720614, 677727, 628003, 856142, 796197, 750947, 817936, 757543]),
    "Stall": ((41, [], [], [6]), 1, 191044, 4192, None, None, [664997, 720053, 640947, 684621]),
    "Cancel": ((41, [], [], []), 1, 189700, 4196, None, None, [779702, 3622820, 715566, 802704]),
    "Retry": ((40, [], [3], [2]), 1, 189708, 4276, "251", "405",
              [856788, 795838, 677875, 3702975, 641190, 800037, 721593]),
}


def check(mode, files):
    elf, boot, attempt = RUNS[mode]
    rows = storage(files["history"], boot, mode == "Slow")
    pi, board = relay(files["capture"], elf)
    minima, expiry, elapsed = receiver(pi, rows, boot, mode)
    stats, closed = delivery(board, files["peer"], rows, mode)
    require(minima[-1] <= stats[-1][1], "different heap histories")
    ages = subscriber(files["sense"], SENSE, boot, rows, watch=boot[-8:], attempt=attempt,
                      faults=(), count=len(rows), totals=(attempt, attempt * 2, (attempt - 1) * 5 + len(rows)))
    panel, _ = display(files["panel"], PANEL, fault_ages=None, count=len(rows))
    times = [rows[k][-1] for k in sorted(rows) if rows[k][-1] is not None]
    gaps = [b - a for a, b in zip(times, times[1:])]
    observed = (panel, closed, minima[-1], stats[-1][2], expiry, elapsed, [x[0] for x in stats])
    require(OBSERVED.get(mode) == observed, f"{mode} changed observations {observed}")
    return dict(panel=panel, live_ms=ages[:len(rows)], gap_ms=gaps, minimum=minima[-1], stack=stats[-1][2],
                expiry=expiry, elapsed=elapsed, request_us=[x[0] for x in stats])


def verify_archive():
    expected = {f"{mode}/{key}.txt" for mode in RUNS for key in load(mode)}
    for row in (RESULTS / "SHA256SUMS").read_text().splitlines():
        digest, name = row.split("  ")
        require(name in expected and sha256((RESULTS / name).read_bytes()).hexdigest() == digest,
                f"Unexpected or changed recording {name}")
        expected.remove(name)
    require(not expected, "Missing archive hashes")


if __name__ == "__main__":
    verify_archive()
    for mode in RUNS:
        print(mode, check(mode, load(mode)))
