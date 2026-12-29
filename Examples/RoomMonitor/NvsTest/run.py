"""Replay the Reconcile write budgets against the live service, rebooting in a new process."""
from collections import Counter
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[3]
LAB = ROOT / "Research/Nvs"
OUT = ROOT / "work/room-build/nvs"
BUILD = OUT / "build"
NVS, SETTINGS, SIZE = 0x9000, 0x310000, 0x6000


def fields(line):
    return dict(pair.split("=") for pair in line.split()[1:])


def cases():
    # Use the prior SDK's actual setter status and restored values as references.
    for line in (LAB / "observed.txt").read_text().splitlines():
        row = fields(line)
        if row["highs"] == "2":
            follow = int(row["retry"]) or -1
            outcome = "saved" if row["setter"] == "0" else "uncertain"
            yield int(row["cut"]), -1, follow, row["setter"], row["boot"], outcome
            if follow == -1:  # Zero is a valid edit in RoomMonitor.
                yield int(row["cut"]), -1, 0, row["setter"], "0", outcome
    for line in (LAB / "interrupted.txt").read_text().splitlines():
        row = fields(line)
        follow = 1200 if row["mode"] == "warm" else -1
        outcome = "saved" if row["status"] == "0" else "failed" if row["setters"] == "0" else "uncertain"
        yield int(row["cut"]), int(row["second"]), follow, row["status"], row["boot"], outcome


def launch(image, trial):
    process = subprocess.run([BUILD / "reconcile_probe.elf"], cwd=image.parent,
                             env=dict(os.environ, ROOM_TRIAL=trial), text=True,
                             capture_output=True, timeout=15)
    rows = [line for line in process.stdout.splitlines() if line.startswith("NVS ")]
    if process.returncode or len(rows) != 1:
        raise SystemExit(f"Failed trial {trial}\n{process.stdout}\n{process.stderr}")
    return fields(rows[0])


def check(image, log):
    with image.open("wb") as f:
        f.write(b"\xff" * 0x400000)
        f.seek(0x8000)
        f.write((BUILD / "partition_table/partition-table.bin").read_bytes())
    if launch(image, "seed") != {"seeded": "1200"}:
        raise SystemExit("Missing seed")
    baseline = image.read_bytes()
    shared = baseline[NVS:NVS + SIZE]
    if shared == b"\xff" * SIZE:
        raise SystemExit("Missing shared NVS sentinel")

    def run(trial):
        result = launch(image, trial)
        with image.open("rb") as f:
            f.seek(NVS)
            if f.read(SIZE) != shared:
                raise SystemExit(f"Shared NVS changed in {trial}")
        return result

    def reboot(trial):
        with image.open("r+b") as f:
            f.seek(SETTINGS)
            f.write(baseline[SETTINGS:SETTINGS + SIZE])
        return run(trial), run("read")["restored"]

    for fault in ("type", "value"):
        repaired, restored = reboot(fault)
        if repaired["repaired"] != fault or restored != "888":
            raise SystemExit(f"Failed repair for {fault}")
        print(f"malformed={fault} status={repaired['status']} restored={restored}")

    summary = Counter()
    seen = set()
    first_outcome = {}
    for cut, second, follow, status, boot, expected in cases():
        trial = f"{cut} {second} {follow}"
        live, restored = reboot(trial)
        if second < 0:
            first_outcome[cut] = expected, status
        if (live["first"], live["code"]) != first_outcome[cut]:
            raise SystemExit(f"Unexpected first edit in trial {trial}")
        result = live["result"]
        line = (f"cut={cut} second={second} follow={follow} result={result} status={live['status']} "
                f"active={live['live']} revision={live['revision']} warning={live['warning']} "
                f"restored={restored}")
        print(line, file=log)
        if trial in seen or live["status"] != status or restored != boot or result != expected:
            raise SystemExit(f"Unexpected result {line}\nExpected status={status} restored={boot}")
        seen.add(trial)
        if second < 0 and follow == -1:
            print(line)
        if follow >= 0:
            summary["followup" if second < 0 else "third_edit"] += 1
        else:
            stage = "first" if second < 0 else "second"
            summary[f"{stage} {result} restored={restored}"] += 1
    if len(seen) != 522:
        raise SystemExit(f"Expected 522 different trials, found {len(seen)}")
    for key in sorted(summary):
        print(f"{key} trials={summary[key]}")
    print(f"Passed {len(seen)} write budgets and 2 malformed setting trials. Shared NVS unchanged.")


if __name__ == "__main__":
    with TemporaryDirectory(dir=BUILD.parent) as scratch, (OUT / "trials.txt").open("w") as log:
        check(Path(scratch) / "flash.bin", log)
