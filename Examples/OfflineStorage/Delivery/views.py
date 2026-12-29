"""Compare the recorded web observer summaries with the BLE edit and USB windows."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from check_long import SAMPLE, run
from replay import replay, require

POLL = re.compile(
    r"poll=(\d+) boot=([0-9a-f]{16}) panel=(\d+) ws=(\d+) rev=(\d+) warning=(normal|awaiting) "
    r"sent=(\d+) dropped=0 failed=1 min_heap=(\d+)")


def web(lines, boot, window, monitor):
    last = window["offline_last"]
    final = window["first_empty_release"]
    # Compare to USB order at successive conversion rows. The WebSocket
    # handler reads state and archive counters separately, so this is a
    # consistency check on this trace, not an atomic snapshot guarantee.
    bounds = {}
    releases = 0
    for line in monitor:
        if line.startswith("STORE released "):
            releases += 1
        elif sample := SAMPLE.fullmatch(line):
            bounds[int(sample[1])] = releases, int(sample[11]), int(sample[2])
    previous, sent, revision = 0, 0, 0
    first_sent = minimum = None
    first_poll, states = {}, set()
    require(len(lines) == 91, "expected ninety observations and a verdict")
    for index, text in enumerate(lines[:-1], 1):
        row = POLL.fullmatch(text)
        require(row and int(row[1]) == index and row[2] == boot, f"invalid web observation {index}")
        panel, ws, rev, released, heap = (int(row[i]) for i in (3, 4, 5, 7, 8))
        require(previous <= panel <= ws and last <= panel and ws <= final and ws + 1 in bounds,
                "unexpected web sequence")
        low, high_heap, _ = bounds[ws]
        high, low_heap, _ = bounds[ws + 1]
        require(sent <= released <= ws and low <= released <= high, "unexpected upload count")
        require(low_heap <= heap <= high_heap and (minimum is None or heap <= minimum), "unexpected heap minimum")
        if first_sent is None:
            first_sent = released
        minimum = heap
        # observe.py waits at least one second between requests. A panel
        # identity cannot stay current longer than its conversion interval.
        start = first_poll.setdefault(panel, index)
        require((index - start) * 1000 < bounds[panel + 1][2] - bounds[panel][2],
                "panel identity frozen across web polls")
        require(rev >= revision and (rev == 2 and ws <= 142 or rev == 3 and ws >= 142),
                "revision inconsistent with BLE edit")
        require(row[6] == ("awaiting" if rev == 3 and ws == 142 else "normal"), "wrong warning")
        previous, sent, revision = ws, released, rev
        states.add((rev, row[6]))
    require(first_sent < sent < final, "expected upload progress before the first empty release")
    require(states == {(2, "normal"), (3, "awaiting"), (3, "normal")}, "missing BLE edit transition")
    require(lines[-1] == f"PASS  90 matching HTTP, panel and WebSocket checks over {len(first_poll)} panel identities",
            "missing web observer verdict")
    return dict(polls=len(lines) - 1, first=min(first_poll), last=max(first_poll), distinct=len(first_poll),
                released_at_start=first_sent, released_at_end=sent)


def report(folder):
    results = run(folder)
    boot = replay(folder)["boots"][0]["boot"]
    results["web"] = web((folder / "web.txt").read_text().splitlines(), boot, results["station"],
                         (folder / "01.txt").read_text().splitlines())
    results["sha256"] = {name: sha256((folder / name).read_bytes()).hexdigest()
                         for name in ("console.txt", "panel.txt", "web.txt")}
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    directory = Path(__file__).resolve().parent / "results/long"
    result = report(directory)
    if args.show:
        print(json.dumps(result, indent=2))
    else:
        require(result == json.loads((directory / "views.json").read_text()), "changed observations")
        print("Verified the long hold, panel recovery, BLE changes and web observer results.")
