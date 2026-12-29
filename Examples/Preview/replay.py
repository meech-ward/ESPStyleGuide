"""Reconcile metadata-only bench trials and print observed timings and memory."""
import argparse
import hashlib
import json
import math
from itertools import groupby
from pathlib import Path
from statistics import median

RESULTS = Path(__file__).with_name("results")


def pairwise(items):
    return zip(items, items[1:])


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def by(rows, **fields):
    return [r for r in rows if all(r.get(k) == v for k, v in fields.items())]


def one(rows, event):
    matching = by(rows, event=event)
    check(len(matching) == 1, event)
    return matching[0]


def collapsed(values):
    return [value for value, _ in groupby(values)]


def verify(rows, shared):
    phases = "init solo watch mixed pair full denial idle stall churn recovery".split()
    if shared:
        phases.extend(["reopen", "drain"])
    phases.append("end")
    check(collapsed(r["phase"] for r in rows) == phases, "workload order")
    check(rows[-1]["event"] == "done" and rows[0]["event"] == "stop", "incomplete run")
    check([r["i"] for r in rows] == list(range(1, len(rows) + 1)), "event missing")
    check(all(a["t"] <= b["t"] for a, b in pairwise(rows)), "time went backwards")
    events = [r["event"] for r in rows if r["event"] not in ("status", "reply")]
    check(events == ["stop", "watch", "batch", "fourth", "unavailable", "fail",
                     "unread", "unread", "unread", "stored", "stop", "done"], "commands")
    status = by(rows, event="status")
    start, end = status[0], status[-1]
    check(len({r["boot"] for r in status}) == 1, "Sense reset")
    for r in status:
        check(all(type(value) is int and value >= 0 for k, value in r.items()
                  if k not in ("phase", "event", "boot")), "counter type")
        check(not any(r[k] for k in ("camera", "camera_errors", "ble", "preview", "drops", "waiting")),
              "service or queue failure")
        check(r["seq"] == r["acquired"] == r["returned"] > 0, "driver buffer accounting")
        check(r["active"] <= min(2, r["connected"]) and r["connected"] <= 3, "leases")
        check(0 < r["minimum"] <= r["internal"] and 0 < r["largest"] <= r["internal"], "heap")
    counters = "ms seq hold_us subs notifications sent busy denied send_errors expired max_send_us".split()
    for a, b in pairwise(status):
        check(all(a[k] <= b[k] for k in counters) and a["minimum"] >= b["minimum"], "counter reset")
    check(start["connected"] == end["connected"] == 0 and end["sample"] == 0, "cleanup")
    check(abs(end["external"] - start["external"]) < 2048, "unrecovered PSRAM")
    for name, delta in dict(subs=1, busy=2, denied=1, expired=1, send_errors=3).items():
        check(end[name] - start[name] == delta, name)

    batch = one(rows, "batch")
    saved = one(rows, "stored")
    first = batch["first"]
    ids = list(range(first, first + 10))
    check(batch["count"] == saved["requested"] == saved["offered"] == 10 and
          saved["ids"] == ids and saved["first"] == first and
          not any(saved[k] for k in ("running", "pending", "error", "dropped")), "recorder")
    observed = collapsed(r["sample"] for r in status if batch["i"] < r["i"] < saved["i"])
    # The CCCD write can complete before the subscriber's initial read.
    # An empty snapshot may precede the previous batch's last sample.
    if observed and observed[0] == 0:
        observed.pop(0)
    check(observed in (ids, [first - 1] + ids), "BLE sequence")
    check(end["notifications"] - start["notifications"] >= len(ids), "BLE progress")

    frames = by(rows, result="jpeg")
    check(all(r["event"] == "reply" and 0 <= r["age_ms"] <= 500 and 0 < r["bytes"] <= 65536
              and start["seq"] <= r["seq"] <= end["seq"] for r in frames), "frame bounds")
    primary = by(rows, who="primary")
    check(all(r["result"] == "jpeg" for r in primary) and
          all(a["seq"] <= b["seq"] for a, b in pairwise(primary)), "healthy viewer")
    for phase in phases[1:phases.index("recovery") + 1]:
        replies = by(primary, phase=phase)
        check(len(replies) >= 2 and replies[-1]["seq"] > replies[0]["seq"], phase)
        check(by(status, phase=phase), "missing status")
    # Only the three intentionally stalled readers have unobserved replies.
    check(0 <= end["sent"] - start["sent"] - len(frames) <= 27, "sender count")
    check([r["result"] for r in by(rows, who="third")] == ["BUSY", "BUSY", "jpeg"], "capacity")
    waiting, refused = one(rows, "fourth"), one(rows, "unavailable")
    during = [r for r in rows if waiting["i"] < r["i"] < refused["i"]]
    check(by(during, event="status", connected=3, active=2) and by(during, who="primary"),
          "status and preview during fourth handshake")
    check(refused["reason"] == "TimeoutError", "fourth connection outcome")
    denial = by(rows, phase="denial", who="second")
    check([r["result"] for r in denial] == (["jpeg", "jpeg"] if shared else ["NO_MEMORY", "jpeg"]),
          "second viewer allocation")
    failure = one(by(rows, result="NO_MEMORY"), "reply")
    check(failure["phase"] == ("reopen" if shared else "denial"), "when allocation failed")
    after = [r for r in rows if r["i"] > failure["i"]]
    check(by(after, phase=failure["phase"], active=0 if shared else 1) and
          by(after, who=failure["who"], result="jpeg"), "same connection retry")

    idle = by(status, phase="idle")
    release = by(idle, active=1)[0]
    check(4500 < release["t"] - one(by(rows, who="idle"), "reply")["t"] < 6500
          and release["expired"] == start["expired"] + 1, "idle timeout")
    unread = by(rows, event="unread")
    for i, stall in enumerate(unread):
        until = unread[i + 1]["i"] if i < 2 else by(rows, phase="churn")[0]["i"]
        window = [r for r in rows if stall["i"] < r["i"] < until]
        check(stall["credits"] == 10 and by(window, who="primary") and
              by(window, active=1, connected=1, send_errors=start["send_errors"] + i + 1),
              "slow reader not released")
    cycles = by(status, phase="churn")
    check(len(by(rows, phase="churn", who="new", result="jpeg")) == 16 and
          collapsed(r["active"] for r in cycles) == [2, 1] * 16, "reopen cycles")
    cost = median(r["external"] for r in by(status, active=1)) - median(
        r["external"] for r in by(status, active=2))
    check(abs(cost) < 2048 if shared else 65536 <= cost < 70000, "second viewer allocation")
    return int(cost)


def timing(rows):
    times = sorted(r["dt"] for r in rows)
    return f"{len(times)} requests, p95 {times[math.ceil(.95 * len(times)) - 1]}, max {max(times)} ms"


def report(runs):
    rows = [row for run in runs for row in run]
    status = by(rows, event="status")
    print("  saved", sum(len(r["ids"]) for r in by(rows, event="stored")),
          "frames", len(by(rows, result="jpeg")), "max copy age", max(r["age_ms"] for r in by(rows, result="jpeg")))
    print("  status", timing(status))
    for phase in ("solo", "mixed", "pair", "full", "denial", "idle", "stall", "churn", "recovery"):
        print(" ", phase, timing(by(rows, phase=phase, who="primary")))
    for name in ("hold_us", "max_send_us"):
        print(" ", name, max(r[name] for r in status))
    for name in ("minimum", "largest", "camera_stack", "ble_stack", "preview_stack", "status_stack"):
        print(" ", name, min(r[name] for r in status if r[name]))


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="*")
    parser.add_argument("--per-viewer", action="store_true")
    args = parser.parse_args()
    if args.files:
        groups = [("custom", not args.per_viewer, args.files)]
    else:
        groups = []
        for line in (RESULTS / "sha256.txt").read_text().splitlines():
            digest, path = line.split()
            check(hashlib.sha256((RESULTS / path).read_bytes()).hexdigest() == digest, path)
        for name in ["separate", "shared", "fast"]:
            groups.append((name, name != "separate", [RESULTS / f"{name}{i}.jsonl" for i in range(1, 4)]))
        groups.append(("current", True, [RESULTS / "current.jsonl"]))
    for name, shared, files in groups:
        runs = [read(path) for path in files]
        print(name, "median PSRAM deltas", [verify(rows, shared) for rows in runs])
        report(runs)


if __name__ == "__main__":
    main()
