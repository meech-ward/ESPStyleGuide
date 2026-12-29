"""Reconcile link-phase cancellations with the next subscription on the same Sense."""
from pathlib import Path
from statistics import median
import re

from replay import require

TRACE = Path(__file__).with_name("results") / "link-stop.txt"
ELF = "079d0984eb4dbce072109f4ddc76d536b54612c02b6d26c64ae98f4f4cff3e3f"
NAME = "a17c0001"
# The last reading and counters carry over from Control/Wifi/Recovery/Run2.
PAYLOAD = "boot=f482682f seq=5 ppm=1048 temp_mc=22081 rh_milli=36454"


def stats(samples):
    return min(samples), median(samples), max(samples)


def check(text):
    lines = iter(text.splitlines())
    stamp = 0

    def row(pattern):
        nonlocal stamp
        raw = next(lines, "")
        match = re.fullmatch(r"(\d+) " + pattern, raw)
        require(match, f"Expected {pattern}, got {raw!r}")
        require(stamp <= int(match[1]) <= 60_000, f"Unexpected timestamp in {raw}")
        stamp = int(match[1])
        return match.groups()[1:]

    polls = 0

    def hello():
        nonlocal polls
        row(">C HELLO")
        polls += 1
        row(rf"C BLE role=central id=sense sdk=v6\.1\.1 elf={ELF} free=279472 min=(279456|279440) "
            r"largest=237568 app_stack_left=4440 host_stack_left=(3340|3180)")

    # One initial session saw seven notifications, an initial read and a
    # refresh at STALE. Only the second WATCH of each pair may advance them.
    attempt = 1
    recovered = 0

    def status(kind, phase):
        stage, = row(rf"C {kind} phase=({phase}) attempts={attempt} links={1 + recovered} "
                     rf"subscriptions={1 + recovered} reads={2 + recovered} notifications=7 "
                     r"drops=0 ignored=0 stack=3472")
        return stage

    def watch():
        nonlocal attempt
        attempt += 1
        row(f">C WATCH {NAME}")
        sent = stamp
        row(f"C WATCH name={NAME}")
        row(f"C SCAN attempt={attempt}")
        return sent

    hello()
    status("CENTRAL", "idle")
    cancels, resumes, ages = [], [], []
    for trial in range(1, 16):
        row(f"TEST TRY n={trial}")
        watch()
        while True:
            hello()
            row(rf"C AIR attempt={attempt} transport=status state=WAITING boot=00000000 "
                "seq=0 ppm=0 temp_mc=0 rh_milli=0 age_ms=0 error=0")
            if status("CENTRAL", "scan|link") == "link":
                break
        observed = stamp
        row(">C STOP")
        require(stamp == observed, "STOP did not immediately follow the link observation")
        status("STOPPED", "idle")
        cancels.append(stamp - observed)
        row(f"TEST STOP_CHECK phase=link hit=1 hits={trial}")

        sent = watch()
        row(f"C CONNECTED attempt={attempt}")
        row(f"C SUBSCRIBED attempt={attempt}")
        age, = row(rf"C AIR attempt={attempt} transport=read state=STALE {PAYLOAD} age_ms=(\d+) error=0")
        ages.append(int(age))
        require(12_000 < ages[-1] <= 65_535 and (len(ages) == 1 or ages[-2] < ages[-1]),
                "Quiet publisher's stale reading did not age")
        resumes.append(stamp - sent)
        recovered += 1
        row(">C STOP")
        row(f"C DISCONNECTED attempt={attempt} reason=534")
        status("STOPPED", "idle")

    hello()
    status("CENTRAL", "idle")
    row("TEST PASS trials=15 hits=15")
    require(next(lines, None) is None, "Unexpected events after PASS")
    require(stamp == 9800 and polls == 58, "Changed duration or number of polls")
    require((ages[0], ages[-1]) == (43_123, 52_243), "Changed age range")
    require(stats(cancels) == (3, 5, 6) and stats(resumes) == (459, 533, 741), "Changed timing summaries")
    return cancels, resumes


if __name__ == "__main__":
    stops, reads = check(TRACE.read_text())
    print(f"Sense passed {len(stops)} STOP trials. Min/median/max ms "
          f"for STOP {stats(stops)}, next WATCH to read {stats(reads)}.")
