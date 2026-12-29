"""Check the saved soak against the independent C6 transcript."""
from hashlib import sha256
from pathlib import Path
import re
from statistics import median

from soak import Plan, links, records, require

RESULTS = Path(__file__).resolve().parent / "results"
EARLY = "5134e7e680deb9e3e01bae7a88f3a2a0f64dcd9891e33ce28425b789d330ca0b"
STOCK = "0af1c8820e49bdaf3b298f4f65d95d295deaee91467126d7c118230d473aedb8"
NODELAY = "dbf18bfb6ba06b6fd8aee5da2f553b8f697f32cf729042dff6f3d9ff2b100910"
SHORT = Plan(sessions=101, warmup=20, every=5, messages=5, interval_ms=0)
PLAN = Plan(sessions=301, warmup=25, every=5, messages=20, interval_ms=20)


# The board clock and Pi clock use independent origins. Compare only the
# spread in the offsets of the two independently observed partial closes.
# Each entry has a plan, ELF, radio log time, four resource minima and spread.
RUNS = {
    "prefix": (PLAN, EARLY, 10464, (313652, 308292, 294912, 4848), 15105),
    "stock": (SHORT, STOCK, None, (313872, 308456, 294912, 4848), 9697),
    "fast": (SHORT, NODELAY, 10264, (313512, 306712, 294912, 4640), 9228),
    "fast2": (SHORT, NODELAY, 10074, (313508, 308056, 294912, 4640), 10877),
    "stock2": (SHORT, STOCK, 10234, (313880, 308548, 294912, 4848), 10471),
    "paced": (PLAN, STOCK, 9144, (313888, 308288, 294912, 4848), 13210),
}


# Post-warmup median, nearest-rank p95, longest reply, longest recovery
# (includes warmup), complete elapsed time. All durations are microseconds.
TIMES = {
    "stock": (48320, 57280, 232690, 443534, 61878600),
    "fast": (5183, 8474, 166145, 309006, 31471041),
    "fast2": (5210, 10035, 129181, 296514, 32114729),
    "stock2": (48866, 58934, 293983, 457613, 60146998),
    "paced": (48054, 59748, 809271, 504650, 529073055),
}


def board_capture(name, rows, text):
    plan, elf, radio, minima, spread = RUNS[name]
    lines = iter(text.splitlines())

    def expect(line):
        require(next(lines, None) == line, f"expected {line}")

    def match(pattern):
        line = next(lines, "")
        result = re.fullmatch(pattern, line)
        require(result, f"unexpected board event {line!r}")
        return tuple(map(int, result.groups()))

    expect("FLASH verified elf=" + elf)
    expect("WIFI source=ok")
    if radio is not None:
        expect(f"W ({radio}) wifi:<ba-add>idx:0, ifx:0, tid:0, TAHI:<radio>, TALO:<radio>, "
               "(ssn:1, win:64, cur_ssn:1), CONF:0xc0000005")
    samples = []
    offsets = []
    for i, row in enumerate(rows, 1):
        require(row.session == i, "not a fresh boot")
        expect(f"WS connected session={i}")
        if row.partial:
            at, = match(r"E \((\d+)\) transport_ws: Error read data\(-1\)")
            # Relative clocks. Only compare changes in spacing between events.
            offsets.append(at * 1000 - row.end_us)
        reason = "read" if row.partial else "close"
        replies = 1 + plan.messages + row.stale  # INFO, numbered traffic, any STALE.
        heap, low, largest, stack = match(
            rf"WS end attempt={i} session={i} reason={reason} replies={replies} delay_ms=250 "
            r"heap=(\d+) minimum=(\d+) largest=(\d+) stack=(\d+)")
        require(0 < low <= heap <= 512 * 1024 and 0 < largest <= heap and 0 < stack <= 6144, "board resources")
        require(low <= row.minimum and stack <= row.stack, "low water increased after INFO")
        if samples:
            require(row.minimum <= samples[-1][1] and row.stack <= samples[-1][3],
                    "low water increased between sessions")
        samples.append((heap, low, largest, stack))
    if name == "prefix":
        expect(f"WS connected session={len(rows)+1}")
    else:
        expect("# USB stop")
        expect("WIFI source=ok")
    expect(None)
    require(tuple(map(min, zip(*samples))) == minima, "changed board resource minima")
    require(max(offsets) - min(offsets) == spread, "changed interruption spacing")
    return minima


def prefix(peer_text):
    # The recording ended during session 279. The normal checker and
    # summary require all 301 sessions, including the peer's PASS line.
    lines = peer_text.splitlines()
    require(len(lines) == 279 and lines[0] == PLAN.header(), "wrong capture boundary")
    rows = links(PLAN, lines[1:])
    warmup = [t for row in rows[:PLAN.warmup] for t in row.rtts]
    measured = [t for row in rows[PLAN.warmup:] for t in row.rtts]
    require((median(warmup), max(warmup)) == (48055.5, 1570519), "warmup timings changed")
    require((median(measured), max(measured)) == (48029, 713457), "measured timings changed")
    heap = [r.heap for r in rows[PLAN.warmup:]]
    require((min(heap), max(heap)) == (315648, 315916), "changed measured heap")
    require(rows[-1].end_us == 495191125 and sum(r.stale for r in rows) == 55, "prefix totals")
    return rows


def check_prefix():
    peer = (RESULTS / "prefix-peer.txt").read_text()
    serial = (RESULTS / "prefix-board.txt").read_text()
    errors = (RESULTS / "prefix-capture.txt").read_text()
    require(errors == "".join(f"# {label} transport\nConnection to <host> closed by remote host.\n"
                              "client_loop: send disconnect: Broken pipe\n"
                              for label in ("peer", "board")), "missing capture failure")
    rows = prefix(peer)
    board_capture("prefix", rows, serial)
    print(f"INCOMPLETE sessions={len(rows)}/{PLAN.sessions} replies={len(rows)*PLAN.messages} "
          "recoveries=55 open_session=279")


def complete(name, peer, serial):
    plan, rows = records(peer)
    require(name != "prefix" and plan == RUNS[name][0], "wrong traffic plan")
    _, minimum, _, stack = board_capture(name, rows, serial)
    times = sorted(t for row in rows[plan.warmup:] for t in row.rtts)
    if name == "paced":
        heap = [row.heap for row in rows[plan.warmup:]]
        require((heap[0], heap[-1], min(heap), max(heap)) == (315880, 315900, 315632, 315908),
                "changed INFO heap samples after warmup")
    p95 = times[(95 * len(times) + 99) // 100 - 1]
    recovery = max(b.first_us - a.end_us for a, b in zip(rows, rows[1:]) if a.partial)
    require((median(times), p95, max(times), recovery, rows[-1].end_us) == TIMES[name],
            "recorded timings changed")
    return (f"{name} sessions={len(rows)} replies={len(rows)*plan.messages} "
            f"recoveries={sum(row.stale for row in rows)} median_us={median(times):.1f} "
            f"p95_us={p95} max_us={max(times)} recovery_max_us={recovery} "
            f"minimum={minimum} stack={stack}")


def verify_archive():
    checks = {f"results/{name}-{role}.txt" for name in RUNS for role in ("peer", "board")}
    checks.update(("results/prefix-capture.txt", "results/nodelay.patch", "results/socket-test.patch"))
    for row in (RESULTS / "soak.sha256").read_text().splitlines():
        digest, relative = row.split("  ")
        require(relative in checks, "unexpected recording")
        checks.remove(relative)
        require(sha256((RESULTS.parent / relative).read_bytes()).hexdigest() == digest, relative)
    require(not checks, "missing recording")


if __name__ == "__main__":
    verify_archive()
    check_prefix()
    for name in RUNS:
        if name != "prefix":
            print(complete(name, (RESULTS / f"{name}-peer.txt").read_text(),
                           (RESULTS / f"{name}-board.txt").read_text()))
