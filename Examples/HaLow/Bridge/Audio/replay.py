"""Reconcile the two audio endpoints and model fixed playout deadlines offline."""
import argparse
import json
from pathlib import Path
from statistics import median

PERIOD = 20_000  # microseconds
SAMPLES = 320


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def distribution(data):
    if not data:
        return None
    ordered = sorted(data)
    return {"median": median(ordered), "p95": ordered[(95 * len(ordered) - 1) // 100], "max": ordered[-1]}


def playout(arrivals, delay_ms):
    # A block cannot arrive before its scheduled capture. A fixed deadline
    # therefore bounds the number of pending blocks by delay / period.
    delay = delay_ms * 1000
    played = late = streak = longest = 0
    for seq, stamp in enumerate(arrivals):
        if stamp is not None and stamp < seq * PERIOD + delay:
            played += 1
            streak = 0
        else:
            late += stamp is not None
            streak += 1
            longest = max(longest, streak)
    return {"played": played, "late": late, "gap_samples": (len(arrivals) - played) * SAMPLES,
            "longest_gap_ms": longest * PERIOD // 1000}


def start_lead(path):
    # A busy developer laptop can spend several seconds starting two interpreters.
    return 5_000_000 if path == "loopback" else 2_000_000


def require_ints(values):
    require(all(type(value) is int for value in values), "Expected integer observation")


def summarize(trace):
    run, count, pause = trace["run"], trace["count"], trace["pause_ms"]
    require_ints((trace["format"], run, count, pause))
    require(trace["format"] == 1 and trace["path"] in ("tagged", "loopback"), "Unexpected format")
    require(0 < run < 2**63 and 50 <= count <= 4500 and count % 50 == 0, "Bad run or block count")
    require(0 <= pause <= 500, "Unexpected receiver pause")
    tx, rx = trace["tx"], trace["rx"]
    for endpoint in (tx, rx):
        require_ints((endpoint["run"], endpoint["ready"], endpoint["stop"]))
        require(endpoint["run"] == run and -start_lead(trace["path"]) <= endpoint["ready"] < 0,
                "Bad run or start")
        require(isinstance(endpoint["events"], list), "Expected event list")
    require_ints((rx["rejected"],))
    end = count * PERIOD + 1_000_000
    require(len(tx["events"]) == count and len(rx["events"]) <= 2 * count, "Wrong event count")
    require(end <= rx["stop"] and rx["rejected"] >= 0, "Missing drain or negative rejection count")
    begin = resume = end
    if pause:
        begin, resume = rx["pause"]
        require_ints((begin, resume))
        require(count // 3 * PERIOD <= begin < end and begin + pause * 1000 <= resume <= rx["stop"],
                "Wrong receiver pause")
    else:
        require(rx["pause"] == [], "Unexpected pause")

    skipped = errors = 0
    previous = -1
    for seq, (stamp, status) in enumerate(tx["events"]):
        require_ints((stamp, status))
        require(previous <= stamp <= tx["stop"] and stamp >= seq * PERIOD, "Bad transmit time")
        require(status >= -1 and (status == -1) == (stamp >= (seq + 1) * PERIOD), "Bad send status")
        skipped += status == -1
        errors += status > 0
        previous = stamp

    arrivals = [None] * count
    lags = []
    reordered = duplicates = 0
    previous = highest = -1
    for seq, stamp in rx["events"]:
        require_ints((seq, stamp))
        require(0 <= seq < count and previous <= stamp < end, "Bad receive sequence or time")
        require(not begin < stamp < resume, "Receive inside the pause")
        sent, status = tx["events"][seq]
        require(status == 0 and stamp >= sent, "Delivery without a preceding send")
        previous = stamp
        if arrivals[seq] is not None:
            duplicates += 1
            continue
        reordered += seq < highest
        highest = max(highest, seq)
        arrivals[seq] = stamp
        lags.append(stamp - sent)

    # Absolute spacing error only for adjacent sequence numbers. Never turn
    # packet loss into a long interarrival sample or skip a trailing gap.
    jitter = [abs(b - a - PERIOD) for a, b in zip(arrivals, arrivals[1:])
              if a is not None and b is not None]
    sent = count - skipped - errors
    return {"offered": count, "sent": sent, "skipped": skipped, "send_errors": errors,
            "received": len(lags), "missing": sent - len(lags), "duplicates": duplicates,
            "reordered": reordered, "rejected": rx["rejected"], "pause_us": resume - begin,
            "read_lag_us": distribution(lags), "adjacent_pairs": len(jitter),
            "spacing_error_us": distribution(jitter),
            "playout_ms": {str(ms): playout(arrivals, ms) for ms in (20, 40, 80, 160)}}


def check(trace):
    stats = summarize(trace)
    require(json.dumps(stats, sort_keys=True) == json.dumps(trace["stats"], sort_keys=True),
            "Recorded summary disagrees with endpoint observations")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    try:
        stats = check(json.loads(args.capture.read_bytes()))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.exit(1, f"Audio replay failed: {exc}\n")
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
