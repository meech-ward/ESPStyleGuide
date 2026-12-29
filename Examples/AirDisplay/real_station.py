"""Replay a round display capture against one SCD4x receiver history window."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from replay import ROW
from validate_station import STARTUP


def read_history(text, boot):
    """Read report.window JSON or report.render HTML without executing the page."""
    html = text.lstrip().startswith("<")
    if html:
        scripts = re.findall(r'<script type="application/json" id="history">(.*?)</script>', text, re.S)
        if len(scripts) != 1:
            raise ValueError("Expected one embedded history window")
        text = scripts[0]
    data = json.loads(text)
    if not isinstance(data, dict) or data.get("boot") != boot:
        raise ValueError("Receiver history does not match the annotated source boot")
    if (html or "source" in data) and data.get("source") != "scd4x":
        raise ValueError("Expected SCD4x history")
    first, rows = data.get("first"), data.get("rows")
    if (type(first) is not int or first < 1 or not isinstance(rows, list) or
            not 1 <= len(rows) <= 10_000 or first + len(rows) > 2**32):
        raise ValueError("Invalid receiver sequence window")
    end = first + len(rows)
    recovery = data.get("recovery")
    if "recovery" not in data or (recovery is not None and
                                  (type(recovery) is not int or not first < recovery < end)):
        raise ValueError("Invalid recovery boundary")

    gaps = set()
    previous_ms = -1
    for seq, row in enumerate(rows, first):
        if row is None:
            gaps.add(seq)
            continue
        if not isinstance(row, list) or len(row) != 4 or any(type(n) is not int for n in row):
            raise ValueError(f"Incomplete history reading {seq}")
        ppm, temp_mc, rh_milli, ms = row
        if not (0 <= ppm <= 65535 and -45000 <= temp_mc <= 130000 and
                0 <= rh_milli <= 100000 and previous_ms < ms < 2**53):
            raise ValueError(f"Invalid reading or source timestamp at {seq}")
        previous_ms = ms
    if previous_ms < 0:
        raise ValueError("No stored samples in the receiver window")
    return range(first, end), gaps


def validate(capture, history):
    lines = iter(capture.splitlines())
    header = next(lines, "")
    boot = None
    while header.startswith("#"):
        if header.startswith("# source_boot"):
            source = re.fullmatch(r"# source_boot=([0-9a-f]{16})", header)
            if boot or not source:
                raise ValueError("Expected one source boot annotation")
            boot = source[1]
        header = next(lines, "")
    if not boot or not re.fullmatch(r"FLASH verified elf=[0-9a-f]{64}", header):
        raise ValueError("Expected a source boot annotation and verified display firmware")
    if next(lines, "") != "DISPLAY ready mode=spi port=80 strip=4800":
        raise ValueError("Expected the port 80 SPI panel")
    startup = STARTUP.fullmatch(next(lines, ""))
    if not startup:
        raise ValueError("Missing startup probes and initial draw")
    window, gaps = read_history(history, boot)

    polls = Counter()
    seen, live = set(), set()
    last_poll = last_seq = last_age = 0
    last_state = last_page = stack = None
    taps = 0
    stale_id = recovered = None
    for line in lines:
        match = ROW.fullmatch(line)
        if not match:
            raise ValueError(f"Unexpected display event {line!r}")
        state, seq, age, page, draw, fingerprint, main, worker, poll = match.groups()
        seq, age, page, poll = map(int, (seq, age, page, poll))
        if fingerprint != "00000000" or not int(draw) or age > 86400:
            raise ValueError(f"Invalid SPI observation at poll {poll}")
        current = (int(main), int(worker))
        if min(current) == 0 or (stack and (current[0] > stack[0] or current[1] > stack[1])):
            raise ValueError(f"Stack high-water mark reset at poll {poll}")
        stack = current
        if page not in (0, 1, 2):
            raise ValueError(f"Invalid page at poll {poll}")
        if last_page is not None and page != last_page:
            if page != (last_page + 1) % 3:
                raise ValueError(f"Unexpected page transition at poll {poll}")
            taps += 1
        last_page = page

        if poll not in (last_poll, last_poll + 1):
            raise ValueError(f"Poll {poll} out of order after {last_poll}")
        if not poll:
            if state not in ("SET SOURCE", "WAITING") or seq or age:
                raise ValueError("Unexpected sample before polling")
            continue
        if seq < last_seq or (seq == last_seq and age < last_age):
            raise ValueError(f"Sequence or retained age went backwards at poll {poll}")
        if poll == last_poll:
            # Taps and timer redraws can advance the page or age. Only the
            # worker's next poll can supply a new sample or a network error.
            expected = "STALE" if last_state == "LIVE" and age >= 12 else last_state
            if seq != last_seq or state != expected:
                raise ValueError(f"Contradictory redraw at poll {poll}")
        else:
            polls[state] += 1
        if not seq:
            if state not in ("WAITING", "OFFLINE") or age:
                raise ValueError(f"Invalid empty display at poll {poll}")
        elif seq not in window:
            raise ValueError(f"Sequence {seq} outside receiver window")
        elif state == "OFFLINE":
            if seq != last_seq:
                raise ValueError(f"Lost the last sample while offline at poll {poll}")
        elif state != ("STALE" if age >= 12 else "LIVE"):
            raise ValueError(f"Invalid state for age {age} at poll {poll}")
        else:
            # /latest bypasses the receiver FIFO. It can show an ID missing
            # from SQLite, but it cannot supply that reading's stored values.
            seen.add(seq)
            if state == "LIVE":
                live.add(seq)
                if stale_id is not None and seq > stale_id and recovered is None:
                    recovered = seq
            elif seq in live:
                stale_id = seq
        last_poll, last_state, last_seq, last_age = poll, state, seq, age

    if recovered is None:
        raise ValueError("Missing LIVE to STALE transition and recovery with a newer reading")
    if last_state != "STALE" or last_seq != window[-1] or last_seq not in live:
        raise ValueError("The newest reading must be observed live and then stale")
    return dict(boot=boot, polls=last_poll, states=dict(polls), page_changes=taps,
                recovered=recovered, newest=last_seq, age_s=last_age,
                history_missing=sorted(gaps), display_missing=sorted(set(window) - seen),
                gaps_seen=sorted(gaps & seen))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--history", type=Path, required=True, help="report.py HTML or window JSON")
    args = parser.parse_args()
    result = validate(args.capture.read_text(), args.history.read_text())
    print("SPI state replay passed. Source boot from capture annotation. Pixels unverified.")
    print(json.dumps(result, sort_keys=True))
