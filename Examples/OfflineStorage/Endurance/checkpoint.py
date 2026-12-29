"""Check the most recent drained STATUS in private capture copies. Never pack a partial run."""
import argparse
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

import ble
import panel
from report import HERE, SAMPLE, STATUS, STORE, report, require

sys.path.insert(0, str(HERE.parent / "Delivery"))
from Delivery.export import extract


def complete(path):
    data = path.read_bytes()
    whole, _, tail = data.rpartition(b"\n")
    return whole.decode("ascii").splitlines(), len(tail)


def drained(rows):
    # If the sender is in another outage the live log may be far ahead.
    latest = boundary = 0
    for n, line in enumerate(rows):
        if n:
            require(not line.startswith("ROOM boot="), "monitor restarted")
        if sample := SAMPLE.fullmatch(line):
            latest = int(sample[1])
        if n and STATUS.fullmatch(line):
            event = STORE.fullmatch(rows[n - 1])
            if event and event[1] == "released" and int(event[3]) == latest and int(event[4]) == 0:
                boundary = n + 1
    require(boundary, "no complete status after an empty release")
    return boundary, latest


def through(rows, limit):
    # Commands are serialized. Keep only whole exchanges that fit the monitor prefix.
    boundary = last = 0
    for n, row in enumerate(rows, 1):
        if end := re.fullmatch(r"END (?:PASS|FAIL) after=(\d+)", row):
            if int(end[1]) > limit:
                break
            boundary, last = n, int(end[1])
    require(boundary, "no complete BLE exchanges in the drained interval")
    return rows[:boundary], last


def checkpoint(monitor, server, database, display, console):
    rows, sender_tail = complete(monitor)
    views, panel_tail = complete(display)
    commands, ble_tail = complete(console)
    boundary, latest = drained(rows)
    allowed, end = through(commands, boundary)
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        source, trace, out = folder / "monitor", folder / "display", folder / "export"
        source.write_text("\n".join(rows[:boundary]) + "\n")
        trace.write_text("\n".join(views) + "\n")
        extract(source, server, database, out)
        result = report(out)
        screen = panel.check(out, source=trace)
        lines = (out / "01.txt").read_text().splitlines()
        require(len(lines) == boundary, "export changed the monitor line count")
        reads = ble.observations(result, lines, allowed, in_progress=True)
        verified = result["delivery"]["readings"]
        last_live = max(int(row[2]) for line in (out / "panel.txt").read_text().splitlines()
                        if (row := panel.PANEL.fullmatch(line)) and row[1] == "LIVE")
        at_read = sum(bool(SAMPLE.fullmatch(line)) for line in lines[:end])
        return dict(scope="partial", verified_through=verified, latest_seen=latest, span_ms=result["span_ms"],
                    trailing_lines=dict(monitor=len(rows) - boundary, console=len(commands) - len(allowed)),
                    partial_line_bytes=dict(monitor=sender_tail, panel=panel_tail, console=ble_tail),
                    outages=len(result["outages"]), holds=screen["holds"], max_gap_ms=result["gap_ms"]["max"],
                    last_live=last_live, latest_at_last_ble_completion=at_read, reads=reads["requests"],
                    failed_reads=reads["failed"], effects=result["delivery"]["receiver"]["effects"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("monitor", "server", "database", "display", "console"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(checkpoint(**vars(args)), indent=2))
