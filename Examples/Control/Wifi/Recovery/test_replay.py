"""Demand observations from the sensor, both consumers and the actual receiver."""
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import replay


def edited(files, key, pattern, replacement):
    data, count = re.subn(pattern, replacement, files[key], count=1, flags=re.MULTILINE)
    if count != 1 or data == files[key]:
        raise AssertionError(f"Mutation did not apply to {key} {pattern}")
    return {**files, key: data}


def rejected(function, *args):
    try:
        function(*args)
    except (ValueError, RuntimeError):
        return
    raise AssertionError("Accepted a damaged capture")


CASES = [
    ("receiver", r"^COMMIT .*\n", ""),
    ("receiver", r"^BLOCKED .*\n", ""),
    ("receiver", r"^RETAINED 2 263 \d+", "RETAINED 2 263 0"),
    ("receiver", r"'pending': '2'", "'pending': '1'"),
    ("receiver", r"^HISTORY first=3 count=0 .*\n", ""),
    ("receiver", r"^ATTEMPT 3 2 .*\n", ""),
    ("receiver", r"^ATTEMPT 1 4 2 2 0 263", "ATTEMPT 1 4 2 2 0 0"),
    ("receiver", r"^SAVED 2 \d+", "SAVED 2 0"),
    ("receiver", r"^SAVED 4 .*\n", ""),
    ("receiver", r"^PASS same .*", ""),
    ("sender", r"^TEST read_failure=1 .*\n", ""),
    ("sender", r"^TEST reject_notification=4\n", ""),
    ("sender", r"^BLE notify_failed .*\n", ""),
    ("sender", r"^I .* notify;\n", ""),
    ("sense", r"^FLASH .*", replay.FLASH + "0" * 64),
    ("sense", r"^AIR .*state=SENSOR .*\n", ""),
    ("sense", r"state=SENSOR", "state=LIVE"),
    ("sense", r"seq=4 ppm=\d+", "seq=4 ppm=0"),
    ("sense", r"transport=timer (.*)age_ms=\d+", r"transport=timer \1age_ms=900"),
    ("sense", r"^AIR .*transport=read state=STALE .*\n", ""),
    ("sense", r"reads=2 notifications=7", "reads=1 notifications=7"),
    ("panel", r"rtc=ESP_OK", "rtc=ESP_ERR_NOT_FOUND"),
    ("panel", r"^DISPLAY .* poll=1\n", ""),
    ("panel", r"^DISPLAY state=SENSOR .*\n", ""),
    ("panel", r"^DISPLAY state=SENSOR (.*)age_s=\d+", r"DISPLAY state=SENSOR \1age_s=0"),
    ("panel", r"^DISPLAY state=SENSOR .*", lambda row: row[0] + "\n" + row[0]),
    ("panel", r"^DISPLAY state=STALE seq=5 age_s=\d+", "DISPLAY state=STALE seq=5 age_s=1"),
    ("history", r"Error 263", "Completed"),
]


if __name__ == "__main__":
    for name in replay.RUNS:
        data = replay.load(replay.HERE / name)
        replay.verify(data, name)
        cases = CASES.copy()
        if name == "Run1":
            cases.extend([
                ("panel", r"^W .*HTTP_CLIENT: .*\n", ""),
                ("panel", r"^DISPLAY state=OFFLINE .*\n", ""),
                ("panel", r"^DISPLAY state=SENSOR (.*poll=19)$", r"DISPLAY state=LIVE \1"),
                ("panel", r"^DISPLAY state=LIVE (.*poll=10)$", r"DISPLAY state=OFFLINE \1"),
            ])
        elif name == "Run2":
            cases.extend([
                ("sender", r"^BLE disconnected .*\n", ""),
                ("sender", r"failed=2", "failed=0"),
                ("sender", r"queued=7", "queued=5"),
                ("sender", r"reads=2", "reads=1"),
                ("panel", r"^DISPLAY state=SENSOR (.*poll=21)$", r"DISPLAY state=LIVE \1"),
                ("panel", r"age_s=12 (.*poll=39)$", r"age_s=13 \1"),
                ("sense", r"age_ms=12074", "age_ms=12023"),
                ("sense", r"^FLASH .*", replay.FLASH + replay.RUNS["Run1"][-1]),
            ])
        # Check the behavior itself, independently of the archive fingerprint.
        for case in cases:
            rejected(replay.check, edited(data, *case), name)
        rejected(replay.verify, edited(data, "receiver", r"'heap': '\d+'", "'heap': '123456'"), name)
        with TemporaryDirectory() as directory:
            empty = Path(directory) / "other.sqlite"
            replay.prepare(empty)
            rejected(replay.check, data, name, empty)
        print(f"{name} rejected {len(cases)} event and report changes, a resource edit and a different database.")
