"""Check a 72-request station_fixture.py transcript paired with untapped SPI display logs."""
import argparse
from pathlib import Path
import re

from replay import PANEL_READY, capture


REQUEST = re.compile(r"STATION request=(\d+) status=(\d+) state=([A-Z]+) seq=(\d+) "
                     r"age_ms=(\d+) boot=([0-9a-f]{16}|-)")
STARTUP = re.compile(r"DISPLAY startup touch=(ESP_[A-Z0-9_]+) rtc=(ESP_[A-Z0-9_]+) draw_us=[1-9]\d*")


def station(lines):
    """Validate the Pi's phases independently of the display's account."""
    last_seq = last_age = 0
    for n in range(1, 73):
        line = next(lines, "")
        if n == 1 and line == "STATION ready port=8110 polls=72":
            line = next(lines, "")
        match = REQUEST.fullmatch(line)
        if not match or int(match[1]) != n:
            raise ValueError(f"Expected station request {n}")
        _, code, state, seq, age, boot = match.groups()
        seq, age = int(seq), int(age)
        if 49 <= n <= 52:
            if (seq, age, boot) != (0, 0, "-"):
                raise ValueError(f"Expected an empty station at request {n}")
            wanted = "WAITING"
        else:
            expected_boot = "0123456789abcdef" if n < 49 else "feedfacecafebeef"
            if boot != expected_boot:
                raise ValueError(f"Wrong station boot at request {n}")
            if n in (1, 37, 53):
                if (seq, age) != (last_seq + 1, 0):
                    raise ValueError(f"Wrong first sample at request {n}")
            else:
                # Convert each (ID, age) pair back to time on the same clock.
                elapsed = (seq - last_seq) * 5000 + age - last_age
                if not 0 < elapsed < 120000:
                    raise ValueError(f"Inconsistent station clock at request {n}")
            if 16 <= n <= 36:
                if seq != last_seq:
                    raise ValueError(f"Expected a retained sample at request {n}")
            elif age >= 5000:
                raise ValueError(f"Missing a scheduled conversion at request {n}")
            if 16 <= n <= 20:
                wanted = "SENSOR"
            elif 33 <= n <= 36:
                wanted = "OFFLINE"
            else:
                wanted = "STALE" if age >= 12000 else "LIVE"
        if state != wanted or code != ("503" if wanted == "OFFLINE" else "200"):
            raise ValueError(f"Unexpected station response at request {n}")
        yield state, seq, age
        last_seq, last_age = seq, age


def validate(text):
    lines = iter(line for line in text.splitlines() if not line.startswith("# "))
    if not re.fullmatch(r"FLASH verified elf=[a-f0-9]{64}", next(lines, "")):
        raise ValueError("Missing verified image")
    expected = list(station(lines))
    if "STALE" not in {state for state, _, _ in expected}:
        raise ValueError("Station never reached the stale threshold")
    if next(lines, "") != PANEL_READY:
        raise ValueError("Expected SPI ready after the 72 station responses")
    startup = STARTUP.fullmatch(next(lines, ""))
    if not startup or any(not line.startswith("DISPLAY state=") for line in lines):
        raise ValueError("Expected one startup report followed by display observations")
    rows, frames = capture(text, panel=True)
    if len(rows) < len(expected):
        raise ValueError(f"Only {len(rows)} panel polls for {len(expected)} requests")

    previous_seq = previous_age = 0
    for poll, (state, seq, age, _) in frames:
        if poll <= len(expected):
            wanted, sample, ms = expected[poll - 1]
        else:  # Once the fixture exits, only the last sample can remain.
            wanted, sample, ms = "OFFLINE", expected[-1][1], expected[-1][2]
        if seq != sample or (seq == 0 and age) or age < ms // 1000:
            raise ValueError(f"Wrong sample or age at poll {poll}")
        if seq == previous_seq and age < previous_age:
            raise ValueError(f"Retained reading got younger at poll {poll}")
        # Request time counts toward age. Near the threshold the C6 can
        # already report STALE while the Pi still labels the response LIVE.
        if wanted == "LIVE" and age >= 12 and 21 <= poll <= 32:
            wanted = "STALE"
        if state != wanted or (state == "LIVE" and age >= 12):
            raise ValueError(f"Poll {poll} expected {wanted}, got {state}")
        previous_seq, previous_age = seq, age
    return len(rows), startup[1], startup[2]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    polls, touch, rtc = validate(parser.parse_args().capture.read_text())
    print(f"Station replay passed. 72 requests, {polls} SPI polls, touch={touch} rtc={rtc}. Pixels unverified.")
