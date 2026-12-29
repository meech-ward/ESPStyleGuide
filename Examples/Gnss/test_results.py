"""Recompute the S3 Plus bench observations without UART access or an SDK."""

from pathlib import Path

from replay import check_boot, live, replay, require, sample

ROOT = Path(__file__).resolve().parent


def image(mode):
    expected = f".build/{mode}/plus/esp32s3/gnss.elf"
    entries = (line.split() for line in (ROOT / "images.sha256").read_text().splitlines())
    digest, = [value for value, path in entries if path == expected]
    return digest


def saved(name):
    return (ROOT / "results" / name).read_text(encoding="ascii").splitlines()


def gap_run(name, state, reports):
    lines = saved(name)
    elapsed, fixes = replay(lines, image("gap"), "plus")
    start = lines.index("GNSS gap begin")
    stop = lines.index("GNSS gap end")
    fifth = sample(lines[start - 1])
    pause = sample(lines[start + 1])
    reset = sample(lines[stop + 1])
    fresh = sample(lines[stop + 2])
    last = sample(lines[-1])
    expected_fixes = reports if state == "fix" else 0
    require(fifth[1] == pause[1] == fresh[1] == last[1] == state, f"Different GGA state in {name}")
    require(fifth[3][:2] == (5, 5 if state == "fix" else 0) and fifth[3] == pause[3],
            f"Expected exactly five reports before pause in {name}")
    require(fresh[3][0] == 1 and last[3][0] == reports and fixes == expected_fixes,
            f"Different post-flush counts in {name}")
    require(pause[0] - fifth[0] == 50 and elapsed == 2950, f"Different expiry time in {name}")
    return reset[0] - pause[0], reset[2] - pause[2], fresh[0] - reset[0]


# Pause to flush (ms), UART bytes received in that interval, flush to first GGA (ms).
for name, expected in (("gap2.txt", (4520, 1702, 430)), ("gap3.txt", (4510, 1710, 440)),
                       ("gap4.txt", (4520, 1726, 430))):
    require(gap_run(name, "no_fix", 12) == expected, f"Different gap measurements in {name}")
require(gap_run("sky.txt", "fix", 14) == (4520, 2920, 430), "Different gap measurements in sky.txt")
print("GNSS Plus gaps passed. Three runs recovered 12 no-fix reports each, one recovered 14 fixes.")

summary = live(saved("live1.txt"), image("live"), "plus", min_seconds=90)
require(summary == dict(duration_ms=98940, state="fix", bytes=56730, reports=99, fixes=99, repeats=0,
                        rejected=0, other=1021, stack=2888, acquisitions=1, losses=0,
                        first_fix_row_ms=897, last_fix_row_ms=99837),
        "Different live measurements in live1.txt")
print("GNSS Plus live passed. 99 fixes, 98,940 ms after first GGA, 2,888 bytes minimum free stack.")


def interrupted(lines):
    """Verify this observation separately from the continuous-traffic acceptance test."""
    elf = image("live")
    check_boot(lines, elf, "plus")
    rows = [sample(line) for line in lines[1:]]
    require(len(rows) == 239 and rows[0] == (48, "waiting", 0, (0, 0, 0, 0, 0), 2952),
            "Wrong long capture start or row count")
    require(rows[-1] == (239847, "fix", 143446, (206, 206, 1, 0, 2405), 2888),
            "Wrong long capture end or totals")
    changes = []
    for previous, row in zip(rows, rows[1:]):
        ms, state, received, counts, stack = row
        reports, fixes, _, rejected, _ = counts
        delta = ms - previous[0]
        data = received - previous[2]
        require(0 < delta <= 1500 and (delta >= 1000 or state != previous[1]),
                "Missing or mistimed long capture row")
        require(stack == 2888 and reports == fixes and rejected == 0, "Unexpected long capture counters")
        require(data >= 0 and all(a <= b for a, b in zip(previous[3], counts)), "Counters moved backwards")
        require(data or counts == previous[3], "Parsed new sentences without bytes")
        if state != previous[1]:
            changes.append((ms, state))
            if state == "fix":
                require(fixes > previous[3][1], "Recovered without a fresh fix")
        if state == "timeout":
            require(reports == previous[3][0], "Accepted a report during a timeout")

    require(changes == [(557, "fix"), (158307, "timeout"), (159677, "fix"),
                        (204057, "timeout"), (204167, "fix")], "Different fix and timeout transitions")
    # Every status in both windows, from the last visible increase to recovery.
    # Times are status observations, not the individual GGA receipt times.
    windows = [(ms, data, counts[0], counts[2], counts[4]) for ms, _, data, counts, _ in rows
               if 155907 <= ms <= 159677 or 201657 <= ms <= 204167]
    require(windows == [
        # ms, bytes, accepted fixes, repeated fixes, other sentences
        (155907, 96870, 142, 0, 1622),
        (156907, 96870, 142, 0, 1622),
        (157907, 96870, 142, 0, 1622),
        (158307, 96870, 142, 0, 1622),
        (159317, 97586, 142, 1, 1634),
        (159677, 97706, 143, 1, 1634),
        (201657, 123410, 178, 1, 2067),
        (202657, 123442, 178, 1, 2069),
        (203657, 123442, 178, 1, 2069),
        (204057, 123442, 178, 1, 2069),
        (204167, 123562, 179, 1, 2069),
    ], "Different interrupted-input observations")
    try:
        live(lines, elf, "plus", min_seconds=220)
    except ValueError as error:
        require(str(error) == "Receiver timed out", "Unexpected failure in continuous replay")
    else:
        raise ValueError("An interrupted capture passed the continuous check")


interrupted(saved("long-live.txt"))
print("GNSS Plus recorded two timeouts. The live check rejected this run. Fixes returned after 1370 and 110 ms.")

alongside = live(saved("alongside.txt"), image("live"), "plus", min_seconds=220)
require(alongside == dict(duration_ms=239200, state="fix", bytes=162169, reports=240, fixes=240,
                          repeats=0, rejected=0, other=2640, stack=2888, acquisitions=1, losses=0,
                          first_fix_row_ms=677, last_fix_row_ms=239877),
        "Different live measurements in alongside.txt")
print("GNSS alongside LoRa passed. 240 fixes, no expiry, 2,888 bytes minimum free stack.")
