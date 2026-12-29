"""Replay C6 display states. Headless captures also check host-rendered frames."""
import argparse
import re
import subprocess
from pathlib import Path

from fixture import steps


PANEL_READY = "DISPLAY ready mode=spi port=8110 strip=4800"
ROW = re.compile(
    r"DISPLAY state=([A-Z ]+) seq=(\d+) age_s=(\d+) page=(\d+) draw_us=(\d+) "
    r"hash=([a-f0-9]{8}) stack=(\d+) worker=(\d+) heap=\d+ dma=\d+ poll=(\d+)")
FAILURE = re.compile(
    r"assert failed|ESP_ERROR_CHECK failed|DISPLAY halted|Guru Meditation|\bpanic\b|\babort\b|"
    r"Rebooting|Brownout detector|"
    r"ESP-ROM:|rst:0x|Backtrace:|watchdog got triggered|Traceback \(most recent call",
    re.IGNORECASE)


def capture(text, first=1, *, panel=False, empty_heartbeats=()):
    """Keep all frames for hash checks and one primary observation per HTTP poll."""
    rows, frames = [], []
    previous_stack = None
    ready = False
    idle = False
    for line in text.splitlines():
        if FAILURE.search(line) or (rows and line.startswith(("WIFI READY ", "DISPLAY ready "))):
            raise ValueError("Device failure or restart in capture")
        if panel and ("spi=disabled" in line or "mode=headless" in line):
            raise ValueError("Panel fell back to headless mode")
        if panel and line.startswith("DISPLAY ready"):
            if ready or line != PANEL_READY:
                raise ValueError(f"Unexpected panel startup {line!r}")
            ready = True
            continue
        if not line.startswith("DISPLAY state="):
            continue
        match = ROW.fullmatch(line)
        if not match:
            raise ValueError(f"Malformed display row {line!r}")
        state, seq, age, page, draw_us, fingerprint, stack, worker, poll = match.groups()
        seq, age, poll = int(seq), int(age), int(poll)
        # SPI logs zero in place of a fingerprint, including idle heartbeats.
        if panel and (not ready or fingerprint != "00000000" or int(draw_us) == 0):
            raise ValueError(f"Expected an SPI panel draw after startup at poll {poll}")
        if page != "0":
            raise ValueError("Expected an untapped CO2 page")
        # Each counter is the minimum free stack of a task that lives until reset.
        current_stack = (int(stack), int(worker))
        if min(current_stack) == 0 or (previous_stack and any(
                new > old for new, old in zip(current_stack, previous_stack))):
            raise ValueError(f"Invalid stack high-water marks at poll {poll}")
        previous_stack = current_stack

        if not poll:
            if panel and rows:
                raise ValueError("Panel returned to poll zero during fixture")
            if state not in ("SET SOURCE", "WAITING") or seq or age:
                raise ValueError("Unexpected reading without a source poll")
            idle = bool(rows)
            continue
        next_poll = first + len(rows)
        row = (state, seq, age, fingerprint)
        if idle or poll < first or poll not in (next_poll - 1, next_poll):
            raise ValueError(f"Expected consecutive polls from {first}, got {poll} before {next_poll}")
        if poll == next_poll:
            rows.append(row)
        else:
            # A heartbeat can age a sample or cross LIVE -> STALE while
            # waiting for the next HTTP response. It cannot replace it.
            _, (old, last, seconds, _) = frames[-1]
            wanted = "STALE" if old == "LIVE" and age >= 12 else old
            # With no sample, the 1.5 s console heartbeat has no age to advance.
            # Only accept that repeat at explicitly documented empty polls.
            empty = poll in empty_heartbeats and state in ("WAITING", "OFFLINE") and not (seq or age or seconds)
            if seq != last or (age <= seconds and not empty) or state != wanted:
                raise ValueError(f"Contradictory heartbeat at poll {poll}")
        frames.append((poll, row))
    if not rows:
        raise ValueError("Missing display observations")
    return rows, frames


def fixture(text, rows, cycles, after, legacy=False, archived=False):
    # Keep expected state, ID, ppm and minimum age separate from the simulated
    # HTTP payload. A changed reply must not silently alter its own oracle.
    expected = {
        "empty": ("WAITING", 0, -1, 0),
        "new": ("LIVE", 1, 612, 0),
        "old": ("STALE", 1, 612, 13),
        "still-old": ("STALE", 1, 612, 13),
        "malformed": ("BAD DATA", 1, 612, 13),
        "conflict": ("BAD DATA", 1, 612, 13),
        "unavailable": ("OFFLINE", 1, 612, 13),
        "sensor-error": ("SENSOR", 0, -1, 0),
        "recovered": ("LIVE", 2, 770, 0),
        "sample-error": ("SENSOR", 2, 770, 2),
        "retry-same-reading": ("SENSOR", 2, 770, 3),
        "truncated": ("BAD DATA", 2, 770, 0),
        "after-truncation": ("LIVE", 3, 781, 0),
        "oversized": ("BAD DATA", 3, 781, 0),
        "after-oversize": ("LIVE", 4, 792, 0),
        "new-boot": ("LIVE", 1, 812, 0),
    }
    if [step[0] for step in steps] != list(expected):
        raise ValueError("Update the fixture expectations for these steps")
    if legacy or archived:
        expected["sensor-error"] = ("SENSOR", 1, 612, 13)
        expected["retry-same-reading"] = ("LIVE", 2, 770, 3)
    if legacy:
        del expected["sample-error"], expected["retry-same-reading"]
    names = list(expected)
    served = [line for line in text.splitlines() if line.startswith("FIXTURE request=")]
    requests = [f"FIXTURE request={i} state={name}" for i, name in enumerate(names * cycles, 1)]
    if cycles < 1 or (served and served != requests):
        raise ValueError("Check the fixture and number of cycles")
    count = len(expected) * cycles
    if len(rows) < count + after or after < 0:
        raise ValueError(f"Expected at least {count + after} polls, got {len(rows)}")
    schedule = list(expected.values()) * cycles + [("OFFLINE", 1, 812, 0)] * (len(rows) - count)
    for i, ((state, actual, age, _), (wanted, seq, ppm, minimum)) in enumerate(zip(rows, schedule)):
        if (state, actual) != (wanted, seq):
            raise ValueError(f"Poll {i + 1} expected {(wanted, seq)}, got {rows[i]}")
        if age < minimum:
            raise ValueError(f"Poll {i + 1} is too young")
        if not seq and age:
            raise ValueError(f"Poll {i + 1} without a sample must have zero age")
        if state == "LIVE" and age >= 12:
            raise ValueError(f"Poll {i + 1} live sample is stale")
        if i and seq and seq == rows[i - 1][1] and age < rows[i - 1][2]:
            raise ValueError(f"Poll {i + 1} refreshed an old sample")
        yield ppm


def station(text, rows):
    # Each generated acquisition starts its own 500..509 ppm ramp.
    ppm = {int(seq): int(value) for seq, value in
           re.findall(r"^SAMPLE boot=\w+ seq=(\d+) ppm=(\d+)", text, re.M)}
    batches = re.findall(r"^HISTORY first=(\d+) count=(\d+) stored=(\d+) gaps=(\d+)", text, re.M)
    if not batches or len(batches) != len(re.findall(r"^PASS$", text, re.M)):
        raise ValueError("Incomplete station acquisition")
    for first, count, stored, gaps in batches:
        if stored != count or gaps != "0":
            raise ValueError(f"History gap in batch {first}")
        for offset in range(int(count)):
            ppm[int(first) + offset] = 500 + offset // 2 % 10
    recovered = set()
    for i, (state, seq, age, _) in enumerate(rows):
        if seq not in ppm or state not in ("LIVE", "STALE", "OFFLINE"):
            raise ValueError(f"Unexpected poll {i + 1} with {rows[i]}")
        if state != "OFFLINE" and (state == "STALE") != (age >= 12):
            raise ValueError(f"Freshness mismatch on poll {i + 1}")
        if i:
            previous, last, seconds, _ = rows[i - 1]
            if seq < last or (seq == last and age < seconds) or (state == "OFFLINE" and seq != last):
                raise ValueError(f"Incorrect sample retention on poll {i + 1}")
            if state == "LIVE" and previous != state:
                recovered.add(previous)
        yield ppm[seq]
    if recovered != {"STALE", "OFFLINE"}:
        raise ValueError("Missing recovery from stale readings or transport interruption")
    if rows[-1][1] != max(ppm):
        raise ValueError("Missing last station reading")


def soak(text, rows):
    # This recording deliberately preserves a failed acquisition. Reconcile the
    # failure with the exported SQLite ranges before checking the display.
    stored = set()
    for first, last, count in re.findall(r"^SQLITE first=(\d+) last=(\d+) count=(\d+)", text, re.M):
        batch = range(int(first), int(last) + 1)
        if len(batch) != int(count) or stored.intersection(batch):
            raise ValueError("Invalid stored range")
        stored.update(batch)
    lost = sorted(set(range(581, 2381)) - stored)
    report = f"HISTORY first=581 count=1800 stored=1793 gaps=7 first_gaps={lost}"
    if (len(stored) != 1793 or len(lost) != 7 or report not in text or
            "RuntimeError: unexpected loss" not in text):
        raise ValueError("SQLite and receiver evidence disagree")
    seen = {row[1] for row in rows}
    if len(seen) != 143 or seen.intersection(lost) != {1525}:
        raise ValueError("Unexpected latest readings during history loss")
    last = 580
    for index, (state, seq, age, _) in enumerate(rows, 55):
        if not last <= seq <= 2380 or seq < 581 or state != ("STALE" if age >= 12 else "LIVE"):
            raise ValueError(f"Invalid observation at poll {index}")
        last = seq
        yield 500 + (seq - 581) // 2 % 10
    if rows[-1][:3] != ("STALE", 2380, 12):
        raise ValueError("Missing final stale reading")

    # These are idle heartbeats, not further requests or distinct renderings.
    idle = [(int(heap), int(dma)) for heap, dma in re.findall(
        r"^DISPLAY state=SET SOURCE seq=0 age_s=0 page=0 draw_us=\d+ hash=a2d405f0 "
        r"stack=\d+ worker=\d+ heap=(\d+) dma=(\d+) poll=0$", text, re.M)]
    if (len(idle) != 98 or idle[0] != (292832, 270336) or
            idle[1:68] != [(295080, 270336)] * 67 or idle[81:] != [(298500, 278528)] * 17):
        raise ValueError("Unexpected heap release after polling stopped")


def burst_run(rows):
    # The first 72 samples came from three distinct 24-item batches.
    # Generation of the 500..509 ppm ramp restarts on each START.
    last = 0
    for state, seq, age, _ in rows:
        if not (last <= seq <= 1872 and state == "LIVE" and age < 12):
            raise ValueError(f"Unexpected display snapshot at {seq}")
        last = seq
        offset = (seq - 1) % 24 if seq <= 72 else seq - 73
        yield 500 + offset // 2 % 10
    if last != 1872:
        raise ValueError("Missing final reading")


def verify(text, renderer=None, cycles=4, after=0, paired=False, failed_soak=False, burst=False,
           legacy=False, *, panel=False, archived=False):
    if panel and (paired or failed_soak or burst or legacy):
        raise ValueError("SPI replay requires the current fixture")
    first = 63 if burst else 55 if failed_soak else 1
    rows, frames = capture(text, first, panel=panel)
    if burst:
        values = burst_run(rows)
    elif failed_soak:
        values = soak(text, rows)
    elif paired:
        values = station(text, rows)
    else:
        values = fixture(text, rows, cycles, after, legacy, archived)
    # Consume the entire generator, including final recovery checks.
    samples = list(values)
    if len(samples) != len(rows):
        raise ValueError("Incomplete expected observations")
    if panel:
        return len(rows)
    if not renderer:
        raise ValueError("Headless replay requires a renderer")
    requests = "".join(f"{age} {samples[poll-first]} {state}\n"
                       for poll, (state, _, age, _) in frames)
    hashes = subprocess.check_output([renderer, "--hashes"], text=True, input=requests).splitlines()
    if len(hashes) != len(frames):
        raise ValueError("Incorrect number of host frames")
    for host, (poll, (_, _, _, device)) in zip(hashes, frames):
        if host != device:
            raise ValueError(f"Poll {poll} expected {host}, got {device}")
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--renderer", help="required for headless captures")
    parser.add_argument("--cycles", type=int, default=4)
    parser.add_argument("--after", type=int, default=0)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--station", action="store_true")
    mode.add_argument("--failed-soak", action="store_true")
    mode.add_argument("--burst", action="store_true")
    mode.add_argument("--legacy-fixture", action="store_true", help="archived 14-step fixture")
    mode.add_argument("--panel", action="store_true", help="SPI fixture state and poll checks only")
    parser.add_argument("--archived-16", action="store_true", help="original 16-step fixture with retained empty error")
    parser.add_argument("--polls", type=int)
    args = parser.parse_args()
    if not args.panel and not args.renderer:
        parser.error("headless replay requires --renderer")
    matches = verify(args.capture.read_text(), args.renderer, args.cycles, args.after,
                     args.station, args.failed_soak, args.burst, args.legacy_fixture, panel=args.panel,
                     archived=args.archived_16)
    if args.polls is not None and matches != args.polls:
        raise ValueError(f"Expected {args.polls} polls, got {matches}")
    if args.panel:
        print(f"SPI state replay passed for {args.capture.name}. {matches} polls. Pixels unverified.")
    else:
        print(f"Display replay passed for {args.capture.name}. {matches} polls and matching host frames.")
    if args.failed_soak:
        print("Confirmed the failed history run with seven gaps and subsequent idle heap recovery.")
