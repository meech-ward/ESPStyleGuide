"""Recompute the receiver repair trial from the sanitized two-boot export."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Delivery"))
from replay import LOSS, RETRY, SEND, STORE, replay, require


def verify(folder):
    result = replay(folder)
    old, current = result["boots"]
    require(old["elf"] == current["elf"] and old["saved"] == old["depth"] == current["recovered"] == 4,
            "expected four restored samples on the same image")
    require(old["sends"] == {"certificate": 1} and old["released"] == 0, "expected certificate rejection")
    rows = (folder / "02.txt").read_text().splitlines()
    attempts = [(pos, row) for pos, line in enumerate(rows) if (row := SEND.fullmatch(line))]
    probes = [(pos, row) for pos, line in enumerate(rows) if (row := RETRY.fullmatch(line))]
    require(len(probes) == 1 and len(attempts) >= 2, "expected one completed wait")
    pos, probe = probes[0]
    (refused, first), (success, second) = attempts[:2]
    require(refused < pos < success and first[3] == "refused" and second[3] == "ack",
            "expected refusal then receipt")
    for row in (first, probe, second):
        require(row[1] == old["boot"] and int(row[2]) == 1, "wrong held sample")
    losses = [i for i, line in enumerate(rows) if LOSS.fullmatch(line)]
    leases = [i for i, line in enumerate(rows) if line == "WIFI lease"]
    require(len(losses) == 1 and len(leases) == 2 and leases[0] < refused < success < losses[0] < leases[1]
            and rows.count("WIFI drop=ESP_OK") == 1, "expected repair before deliberate disconnect")
    saved = sum(line.startswith("STORE saved ") for line in rows[refused:pos])
    require(saved > 0, "missing sampling during hold")
    released = [row for line in rows[leases[1]:] if (row := STORE.fullmatch(line)) and row[1] == "released"]
    require(released and released[-1][2] == current["boot"] and int(released[-1][3]) >= 26
            and released[-1][4] == "0", "did not resume after DROP")
    return dict(waited_us=int(probe[3]), saved_while_held=saved, delivery=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--check", type=Path, help="compare with a saved report")
    args = parser.parse_args()
    result = verify(args.folder)
    if args.check:
        require(result == json.loads(args.check.read_text()), "changed repair trial")
        print("Verified receiver recovery, retained readings and reconnect.")
    else:
        print(json.dumps(result, indent=2))
