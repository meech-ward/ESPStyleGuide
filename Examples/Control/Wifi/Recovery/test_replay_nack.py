"""Exercise the baseline and NACK replay independently of transcript digests."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory

import replay_nack as trial
from replay import prepare
from test_replay import edited, rejected


CASES = [
    ("receiver", r"'generation': '\d+'", "'generation': '1'"),
    ("receiver", r"'pending': '0'", "'pending': '1'"),
    ("receiver", r"^HISTORY first=1 count=2", "HISTORY first=1 count=4"),
    ("receiver", r"^ATTEMPT 3 3 3", "ATTEMPT 3 3 2"),
    ("receiver", r"^SAVED 2 \d+", "SAVED 2 0"),
    ("receiver", r"^(SAVED 3 .*) \d+$", r"\1 28000"),
    ("sender", r"^FLASH .*", trial.FLASH + "0" * 64),
    ("sender", r"failed=0", "failed=1"),
    ("sender", r"queued=\d+", "queued=0"),
    ("sense", r"^FLASH .*", trial.FLASH + "0" * 64),
    ("sense", r"transport=notify state=LIVE", "transport=read state=LIVE"),
    ("sense", r"seq=4 ppm=\d+", "seq=4 ppm=0"),
    ("sense", r"transport=timer (.*)age_ms=\d+", r"transport=timer \1age_ms=999"),
    ("sense", r"notifications=\d+", "notifications=5"),
    ("sense", r"^STOPPED phase=idle attempts=\d+", "STOPPED phase=idle attempts=1"),
    ("panel", r"rtc=ESP_OK", "rtc=ESP_ERR_NOT_FOUND"),
    ("panel", r"state=LIVE seq=3", "state=LIVE seq=2"),
    ("panel", r"state=STALE seq=5 age_s=12", "state=STALE seq=5 age_s=11"),
]

FAULTS = [
    ("receiver", r"unproduced 2", "unproduced 0"),
    ("receiver", r"RETAINED 2 264", "RETAINED 2 0"),
    ("receiver", r"^ATTEMPT 1 4 2 2 0 264", "ATTEMPT 1 4 2 2 0 0"),
    ("sender", r"command=0xe4b8", "command=0x3f86"),
    ("sender", r"step=restore address=0x62", "step=restore address=0x63"),
    ("sender", r"step=retry address=0x62 result=0", "step=retry address=0x62 result=264"),
    ("sender", r"SAMPLER step=stop error=264", "SAMPLER step=stop error=0"),
    ("sender", r"BLE sensor error=264", "BLE sensor error=263"),
    ("sense", r"state=SENSOR", "state=LIVE"),
    ("sense", r"age_ms=2129", "age_ms=29"),
    ("panel", r"^DISPLAY state=SENSOR (.*poll=18)$", r"DISPLAY state=LIVE \1"),
]


def damaged_database(files, run):
    boot = trial.RUNS[run][0]
    rows, batches = trial.receiver(files["receiver"], boot, run == "Nack")
    with TemporaryDirectory() as directory:
        path = Path(directory) / "history.sqlite"
        prepare(path)
        with closing(sqlite3.connect(path)) as db:
            with db:
                db.executemany("INSERT INTO samples VALUES (?,?,?,?,?,?)",
                               [(boot, seq, *values) for seq, values in rows.items()])
                db.executemany("INSERT INTO attempts VALUES (?,?,?,?,?,?,?,?)",
                               [(index, boot, *values) for index, values in enumerate(batches, 1)])
            trial.verify(files, run, path)
            with db:
                db.execute("UPDATE samples SET time_ms=time_ms+1 WHERE seq=2")
            rejected(trial.check, files, run, path)
            with db:
                db.execute("UPDATE samples SET time_ms=time_ms-1 WHERE seq=2")
                db.execute("UPDATE attempts SET requested=requested+1 WHERE id=1")
            rejected(trial.check, files, run, path)


if __name__ == "__main__":
    for run in trial.RUNS:
        files = trial.load(trial.HERE / run, page=False)
        trial.verify(files, run)
        removed = 0
        for key, data in files.items():
            lines = data.splitlines(keepends=True)
            for index in range(len(lines)):
                changed = "".join(lines[:index] + lines[index + 1:])
                rejected(trial.check, {**files, key: changed}, run)
                removed += 1
        cases = CASES.copy()
        if run == "Nack":
            cases.extend(FAULTS)
            # Check each transaction and aggregate operation, including the successful stop retry.
            for row in re.findall(r"^NACK .*", files["sender"], re.MULTILINE):
                for field in ("result", "elapsed_us"):
                    cases.append(("sender", re.escape(row), re.sub(rf"{field}=\d+", f"{field}=1", row)))
        else:
            cases.append(("sender", "^BLE connected", "SAMPLER step=read error=264\nBLE connected"))
        for change in cases:
            rejected(trial.check, edited(files, *change), run)
        rejected(trial.verify, edited(files, "receiver", r"'heap': '\d+'", "'heap': '123456'"), run)
        damaged_database(files, run)
        print(f"{run} rejected {removed} line deletions, {len(cases)} event edits, "
              "a resource edit and two database changes.")
