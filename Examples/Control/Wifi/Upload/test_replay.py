"""Damage the evidence before its digest is checked."""
import re

from replay import RUNS, check, load


def reject(mode, evidence, key, replacement):
    if replacement == evidence[key]:
        raise AssertionError("unused mutation")
    try:
        check(mode, {**evidence, key: replacement})
    except (RuntimeError, ValueError):
        return
    raise AssertionError(f"{mode} accepted a changed {key}")


def run(mode):
    evidence = load(mode)
    check(mode, evidence)
    count = 0
    for key, text in evidence.items():
        lines = text.splitlines(keepends=True)
        for index, line in enumerate(lines):
            for new in ("", line * 2):
                changed = "".join(lines[:index] + [new] + lines[index+1:])
                reject(mode, evidence, key, changed)
                count += 1
    edits = [
        ("history", "stored=5", "stored=4"),
        ("history", r"temp_mc=-?\d+", "temp_mc=-33"),
        ("history", r"time_ms=\d+", "time_ms=1"),
        ("sense", r"rh_milli=\d+ age_ms=\d+ error=0", "rh_milli=3 age_ms=500 error=0"),
        ("sense", r"seq=4 ppm=\d+", "seq=4 ppm=2"),
        ("panel", "state=LIVE seq=3", "state=SENSOR seq=3"),
        ("panel", r"state=STALE seq=\d+ age_s=\d+", "state=STALE seq=12 age_s=1" if mode == "Slow" else "state=STALE seq=5 age_s=1"),
        ("peer", r"ppm=\d+", "ppm=7"),
        ("peer", "effect=new", "effect=repeat"),
        ("capture", r"seq=1 ppm=\d+ attempt=1", "seq=1 ppm=7 attempt=1"),
        ("capture", r"source=scd4x generation=2", "source=scd4x generation=3"),
        ("capture", r"\bminimum=\d+", "minimum=9"),
        ("capture", "USB C6 PAUSE", "USB C6 SOURCE"),
        ("capture", "COMMITTED seq=3", "COMMITTED seq=2"),
        ("capture", r"PROGRESS first=1 requested=5 offered=5", "PROGRESS first=1 requested=5 offered=4"),
    ]
    if mode == "Slow":
        edits = [e for e in edits if e[1] not in ("stored=5", "COMMITTED seq=3",
                                                    "PROGRESS first=1 requested=5 offered=5")]
        edits += [("history", "stored=10", "stored=11"),
                  ("history", "ROW seq=9", "ROW seq=7"),
                  ("capture", "ack=WITHHELD", "ack=REMOVED"),
                  ("capture", r"first_gaps=\[7, 8\]", "first_gaps=[8, 9]"),
                  ("capture", "offered=8 pending=6 dropped=2", "offered=8 pending=6 dropped=1"),
                  ("peer", "seq=8", "seq=7")]
    elif mode == "Retry":
        edits += [("capture", r"expiry_ms=\d+", "expiry_ms=900"),
                  ("capture", "result=size", "result=ack"),
                  ("peer", "effect=repeat", "effect=new")]
    elif mode == "Cancel":
        edits += [("capture", "HTTPS stale seq=2", "HTTPS stale seq=3"),
                  ("peer", "seq=4", "seq=3")]
    else:
        edits += [("capture", "full=1", "full=0"), ("peer", "seq=5", "seq=4")]
    for key, pattern, new in edits:
        changed = re.sub(pattern, new, evidence[key], count=1)
        if changed == evidence[key]:
            raise AssertionError(f"unused {mode} edit {pattern}")
        reject(mode, evidence, key, changed)
        count += 1
    print(mode, count, "archive mutations rejected without file hashes")


if __name__ == "__main__":
    for name in RUNS:
        run(name)
