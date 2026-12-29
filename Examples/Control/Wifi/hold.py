"""Measure a sustained command on the dedicated Wi-Fi LED fixture."""
import argparse
import math
from statistics import median
import time

from exercise import Client, require


def hold(host, seconds):
    with Client(host) as peer:
        info = peer.status("INFO")
        initial = peer.status("STATE")
        require(initial["percent"] == "0" and initial["pin"] == "1", initial)
        print(f"HOLD boot={info['boot']} seconds={seconds} interval_ms=100 expired={initial['expired']}")
        start = time.monotonic()
        intervals, delays = [], []
        previous = None
        period = 0.100
        tick = 0
        while tick < seconds * 10:
            time.sleep(max(0, start + period * tick - time.monotonic()))
            before = time.monotonic()
            sequence = len(delays) + 1
            peer.expect(f"SET {sequence} 60", f"APPLIED seq={sequence} percent=60 pin=0")
            after = time.monotonic()
            duration = (after - before) * 1000
            delays.append(duration)
            if previous is not None:
                intervals.append((before - previous) * 1000)
            previous = before
            if sequence % 600 == 0 or duration >= 100:
                print(f"SET seq={sequence} tick={tick} roundtrip_ms={duration:.2f}")
            # Skip missed periods instead of sending a burst of make-up commands.
            tick = max(tick + 1, math.ceil((after - start) / period))
        sequence = len(delays) + 1
        peer.expect(f"SET {sequence} 0", f"APPLIED seq={sequence} percent=0 pin=1")
        state = peer.status("STATE")
        require(state["percent"] == "0" and state["pin"] == "1", state)
        require(peer.status("INFO")["boot"] == info["boot"], "restarted")
        expiries = int(state["expired"]) - int(initial["expired"])
        late = sum(t >= 250 for t in delays)
        print(f"SUMMARY accepted={len(delays)} skipped={seconds*10-len(delays)} "
              f"median_ms={median(delays):.2f} max_ms={max(delays):.2f} "
              f"max_interval_ms={max(intervals, default=0):.2f} late={late} "
              f"expiries={expiries} pin={state['pin']} released=1")
        require(expiries == 0 and late == 0, "hold exceeded the timing target")
        print("PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    parser.add_argument("--seconds", type=int, default=600)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 3600:
        parser.error("choose 1–3600 seconds")
    hold(args.host, args.seconds)
