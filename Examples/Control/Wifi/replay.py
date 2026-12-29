"""Replay archived exercise.py sessions in order. No devices or SDK required."""
import ast
import json
from pathlib import Path
import re

from exercise import require


class Trace:
    """Consume every line in order, including the end of the last session."""

    def __init__(self, path):
        self.path = path
        self.rows = iter(enumerate(path.read_text().splitlines(), 1))

    def take(self, pattern):
        n, text = next(self.rows, (0, "<end of file>"))
        match = re.fullmatch(pattern, text)
        require(match, f"{self.path.name}:{n} expected {pattern}, got {text}")
        return match.groups()

    def expect(self, text):
        self.take(re.escape(text))

    def finish(self):
        extra = next(self.rows, None)
        require(extra is None, f"{self.path.name}: unexpected row {extra}")

    def flash(self, name, digest):
        self.expect("# " + name)
        self.expect("FLASH verified elf=" + digest)


def progress(first=0, requested=0, *, offered=None, dropped=0, pending=0, running=0, error=0):
    return dict(first=str(first), requested=str(requested),
                offered=str(requested if offered is None else offered), dropped=str(dropped),
                pending=str(pending), running=str(running), error=str(error))


def ppm(index):
    # The generated ramp starts over with each START.
    return 500 + index // 2 % 10


class Session:
    """One boot can span several exercise.py invocations and connections."""

    def __init__(self, trace, capacity=6, *, sensor=False, boot=None, legacy=False):
        self.trace = trace
        self.capacity = capacity
        self.reported_capacity = None if legacy else str(capacity)
        self.source = "scd4x" if sensor else "generated"
        self.boot = boot
        self.generation = 0
        self.last = progress()
        self.next_seq = 1
        self.minima = {}
        self.last_seen = None

    def info(self, run=None):
        prefix = "BEGIN" if run is None else f"END run={run}"
        raw, = self.trace.take(prefix + r" (\{.*\})")
        info = ast.literal_eval(raw)
        if self.boot is None:
            self.boot = info["boot"]
        require(re.fullmatch("[a-f0-9]{16}", self.boot) and
                info["boot"] == self.boot and info["source"] == self.source, info)
        # commands opens three connections, exercise_history two, then INFO one.
        self.generation += 1 if run is None else 6
        require(int(info["generation"]) == self.generation, info)
        require(info.get("capacity") == self.reported_capacity and
                int(info["fifo_bytes"]) == 80 + 32 * self.capacity, info)
        require(0 < int(info["min_heap"]) <= int(info["heap"]) and
                0 < int(info["largest"]) <= int(info["heap"]), info)
        # Free bytes fluctuate. Lifetime minima on these tasks cannot rise.
        for key in ("min_heap", "sample_stack", "http_stack", "monitor_stack"):
            value = int(info[key])
            require(0 < value <= self.minima.get(key, value), f"{key} reset in {info}")
            self.minima[key] = value

    def snapshot(self, *, with_progress=False, seq=None):
        state = self.last
        if seq is None:
            seq = self.next_seq - 1
        if seq:
            value = ppm(seq - int(state["first"]))
            pattern = (f"SAMPLE boot={self.boot} seq={seq} ppm={value} temp_mc=25000 "
                       r"rh_milli=42000 age_ms=(\d+) error=0")
        else:
            pattern = "EMPTY error=" + state["error"]
        parts = self.trace.take(pattern + (r" (\{.*\})" if with_progress else ""))
        if with_progress:
            require(ast.literal_eval(parts[-1]) == state, f"expected progress {state}, got {parts[-1]}")
        if seq:
            age = int(parts[0])
            if self.last_seen and seq == self.last_seen[0]:
                require(age >= self.last_seen[1], f"sample {seq} age moved backwards")
            self.last_seen = seq, age

    def begin(self):
        self.info()
        self.snapshot(with_progress=True)

    def history(self, count, *, stalled=False, missing=()):
        first = self.next_seq
        saved, gaps, ids = self.trace.take(
            rf"HISTORY first={first} count={count} stored=(\d+) gaps=(\d+) first_gaps=(\[.*\])")
        saved, gaps, ids = int(saved), int(gaps), ast.literal_eval(ids)
        self.next_seq += count
        require(saved + gaps == count, (saved, gaps, count))
        # These captures all start each batch with an empty FIFO. Only the first
        # 12 missing IDs are printed, even if a longer interruption loses more.
        require(len(ids) == min(gaps, 12) and ids == sorted(set(ids)), ids)
        if stalled:  # the deliberate pause filled the queue before the first ACK
            require(ids, "expected a stall")
            require(ids[0] == first + self.capacity and ids[-1] < self.next_seq, ids)
        else:
            require(gaps == len(missing) and ids == list(missing[:12]), ids)
        self.last = progress(first, count, dropped=gaps)
        return saved, ids

    def timing(self, pause):
        times = self.trace.take(
            rf"TIMING pause_ms={pause} max_read_ms=(\d+\.\d+) max_save_ms=(\d+\.\d+) "
            r"max_ack_ms=(\d+\.\d+) max_ack_interval_ms=(\d+\.\d+)")
        read, save, ack, interval = map(float, times)
        require(min(read, save, ack) > 0 and interval >= max(pause, save, ack), times)
        return read, save, ack, interval

    def drain(self, count, *, pause=0, timing=True):
        saved, gaps = self.history(count, stalled=pause > 0 and self.capacity == 6)
        if timing:
            times = self.timing(pause)
            if count == 1800:
                # These four recorded measurements are quoted in the README.
                require(times == (518.83, 86.87, 230.78, 655.53), times)
        self.snapshot()
        self.trace.expect("PASS")
        return saved, gaps

    def retries(self, runs):
        self.begin()
        kept = 0
        for run in range(1, runs + 1):
            median, maximum, expiry = self.trace.take(
                r"COMMANDS accepted=16 median_ms=(\d+\.\d+) max_ms=(\d+\.\d+) expiry_ms=(\d+)")
            require(0 < float(median) <= float(maximum) and 250 <= int(expiry) < 400,
                    (median, maximum, expiry))
            saved, _ = self.history(18, stalled=True)
            kept += saved
            self.history(6)
            self.trace.expect("RETRY duplicate=1 conflict=1 stale_ack=rejected latest=independent recovery=ok")
            self.info(run)
        self.trace.expect("PASS")
        return kept

    def unwired(self):
        for _ in range(3):
            self.begin()
            raw, = self.trace.take(r"MISSING (\{.*\}) EMPTY error=263")
            self.last = progress(1, 1, offered=0, error=263)
            require(ast.literal_eval(raw) == self.last, raw)
            self.trace.expect("PASS")


def report(path, boot, first, count, gaps, recovery=None):
    payload = re.search(r'<script type="application/json" id="history">(.+?)</script>', path.read_text())
    require(payload, "missing history payload")
    data = json.loads(payload[1])
    require(data["boot"] == boot and data["first"] == first and data["source"] == "generated"
            and data["recovery"] == recovery and len(data["rows"]) == count, "wrong window")
    previous = -1
    missing = []
    for seq, row in enumerate(data["rows"], first):
        if row is None:
            missing.append(seq)
        else:
            start = recovery if recovery and seq >= recovery else first
            require(row[:3] == [ppm(seq - start), 25000, 42000] and row[3] > previous,
                    f"bad sample {seq}")
            previous = row[3]
    require(missing == gaps, "incorrect gaps in report")


def c6(log):
    board = Session(log, legacy=True)
    log.expect("# 01")
    kept = board.retries(1)
    log.expect("# 10")
    require(kept + board.retries(10) == 116, "C6 stalled total")
    log.expect("# drop")
    board.begin()
    acquiring, = log.take(r"ACQUIRING (\{.*\})")
    require(ast.literal_eval(acquiring) == progress(265, 60, offered=0, running=1), acquiring)
    log.expect("PASS")
    log.expect("WIFI disconnected reason=8")
    log.expect("WIFI drop=ESP_OK")
    board.info()
    # PROGRESS was read before /latest. One new offer occurred in between.
    board.last = progress(265, 60, offered=50, pending=6, dropped=44, running=1)
    board.snapshot(with_progress=True, seq=315)
    board.history(60, missing=range(271, 316))
    board.snapshot()
    log.expect("PASS")
    board.begin()
    board.drain(150, timing=False)
    log.expect("# missing")
    Session(log, sensor=True, legacy=True).unwired()
    log.finish()
    return board.boot


def plus(log):
    board = Session(log, legacy=True)
    require(board.retries(10) == 99, "Plus stalled total")
    log.expect("")
    log.expect("# Six reconnect probes, network addresses omitted")
    for trial in range(1, 7):
        log.expect(f"TRIAL {trial}")
        log.expect("WIFI drop=ESP_OK")
        log.take(r"WIFI disconnected reason=8 rssi=-\d+")
        board.info()
        log.expect("PASS")
    log.finish()
    return board.boot


def capacity_trials(log, retry):
    for capacity, totals in [(6, [19, 18, 19]), (16, [24, 24, 24, 1800])]:
        boot, = log.take(rf"PROFILE slots={capacity} boot=([a-f0-9]{{16}})")
        board = Session(log, capacity, boot=boot, legacy=capacity == 6)
        batches = []
        for i, total in enumerate(totals):
            count = 24 if i < 3 else 1800
            ids, = log.take(rf"SQLITE first={1+i*24} count={count} checked={total} missing=(\[.*\])")
            batches.append((count, total, ast.literal_eval(ids)))
        for count, total, ids in batches:
            board.begin()
            saved = board.drain(count, pause=1000 if count == 24 else 0)
            require(saved == (total, ids), f"SQLite and receiver disagree: {saved}")
    log.finish()
    # The retry log follows immediately on the same 16-slot boot.
    board.trace = retry
    require(board.retries(2) == 32, "expected two 16-slot overflows")
    retry.finish()
    return board.boot


PLUS = "2809055d68e07a1a835dba916097584ac3ddaec97962d1609d50f87611079099"


def current(log):
    log.flash("latest-sensor", "d8f9e4b7af221a4ecbb809d28ac5e64be342cbd85da496311217a28dc71ef922")
    Session(log, sensor=True).unwired()
    log.flash("latest-generated", "7f0897893a90dd08021ae563a67d2d842dde934fd372c3d1e707438fc589e507")
    board = Session(log)
    board.retries(3)
    board.begin()
    board.drain(120)
    for profile, digest, capacity, total in [
            ("final-plus", PLUS, 6, 54),
            ("final-plus-burst", "60c36a609e1f8cd9dfbafe2d0d59fc71cae5af212dedfd4e7a0133b1e9e5ca4c", 16, 72)]:
        log.flash(profile, digest)
        board = Session(log, capacity)
        kept = 0
        for _ in range(3):
            board.begin()
            kept += board.drain(24, pause=1000)[0]
        require(kept == total, f"wrong total for {profile}")
        board.retries(1)
    log.finish()


def observations(log, seq, *, shorter=False):
    for _ in range(3):
        for phase, pause in (("reader", 1500), ("sender", 400), ("sender", 1500)):
            delayed = phase == "sender" and pause == 1500
            close = f" closed={int(delayed)}" if shorter else ""
            elapsed, expiry = log.take(
                rf"OBS phase={phase} pause_ms={pause} seq={seq} snapshot_ms=(\d+\.\d+)"
                rf"{close} pin_after=1 expiry_ms=(\d+)")
            require(250 <= int(expiry) < 400, "LED expiry")
            # observe.py starts /latest 100 ms into each pause. These captured
            # requests waited on incomplete sends, up to the receive timeout.
            elapsed = float(elapsed)
            earliest = 0 if phase == "reader" else min(pause, 1000 if shorter else 2000) - 100
            require(elapsed > 0 and elapsed >= earliest and (elapsed >= 1200) == (delayed and not shorter),
                    f"unexpected {phase} snapshot latency {elapsed} ms")


def serialization(log):
    log.flash("Original Plus", PLUS)
    observations(log, 6)
    log.flash("Candidate Plus", "db3f7b8e29f2b611c76e9dda89f35c3bd79af2b84340ecab5f58dc5eb9311654")
    board = Session(log)
    board.retries(3)
    observations(log, 72)
    board.generation += 9  # one controller connection for each observation
    board.begin()
    board.drain(48)
    log.flash("One second receive timeout", "098bf42213e9cab4df444e9ca1ef41668a83747c3eeccdf2b11103d7480d349c")
    observations(log, 6, shorter=True)
    log.finish()


C6_FOLLOWUP = "28dfe2a2a8bf46272892ab8cae1a0ebda5320dd070ded019fb27b0f75e5bc207"


def followup_loss(log):
    log.flash("c6", C6_FOLLOWUP)
    board = Session(log)
    board.retries(3)
    board.begin()
    board.history(96, missing=[112, 113])
    times = board.timing(0)
    require(times == (700.53, 4.32, 15.46, 799.38), times)
    log.expect("RuntimeError: unexpected loss")
    log.finish()
    return board.boot


def followup(log, failed_boot):
    boots = {failed_boot}
    for profile, digest in [
            ("plus", "f031e04b0227b3f69d5d5e7fa4272eaa684be6ac0b80c3fc68fe47d9dddc2217"),
            ("c6", C6_FOLLOWUP)]:
        log.flash(profile, digest)
        board = Session(log)
        board.retries(3)
        board.begin()
        board.drain(96)
        require(board.boot not in boots, f"repeated boot in {profile} recording")
        boots.add(board.boot)
    log.flash("sensor", "1386fafdb68b73ef3bc985f2c5a1904afa400326f52485286c041b07b171680a")
    Session(log, sensor=True).unwired()
    log.finish()


def followup_burst(log):
    log.flash("plus-burst", "2bf25464f760f8218986566f48a421cebe56391b701e36db651d48db3f9adfe1")
    board = Session(log, 16)
    for _ in range(3):
        board.begin()
        board.drain(24, pause=1000)
    board.retries(1)
    log.finish()


def replay(root):
    viewer = root.parents[1] / "AirStation/History/viewer"
    c6_boot = c6(Trace(root / "results-c6.txt"))
    plus_boot = plus(Trace(root / "results-plus.txt"))
    burst_boot = capacity_trials(Trace(root / "results-queue.txt"), Trace(root / "results-burst-retry.txt"))
    report(viewer / "recovery.html", c6_boot, 265, 210, list(range(271, 316)), recovery=325)
    report(viewer / "six-slots.html", plus_boot, 581, 1800, [630, 631, 632, 633, 1227, 1524, 1525])
    report(viewer / "sixteen-slots.html", burst_boot, 73, 1800, [])
    current(Trace(root / "results-current.txt"))
    serialization(Trace(root / "results-serialization.txt"))
    failed_boot = followup_loss(Trace(root / "results-followup-loss.txt"))
    followup(Trace(root / "results-followup.txt"), failed_boot)
    followup_burst(Trace(root / "results-followup-burst.txt"))


if __name__ == "__main__":
    replay(Path(__file__).resolve().parent)
    print("Wi-Fi replay passed, including the recorded C6 loss (94/96 stored) and three SQLite reports.")
