"""Check the two USB timelines and the durable checkpoints of a delivery trial."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Link"))
from replay_pair import Pair, require


def check(text, images, outage):
    p = Pair(text, images)
    take, boot = p.take, p.boot
    a, s = "ap", "station"
    ap, ready_a = boot(a)
    sta, ready_s = boot(s)
    mode = "faults" if outage else "clean"
    start, match = take(a, rf"TEST SEED ([1-9]\d*) {mode}")
    run = int(match[1])
    require((ap, sta) == (1, 2) and start == max(ready_a, ready_s) + 1 and run <= 0xffffffff, "Boot order")
    p.started = start

    def total(i):
        return i * (i - 1) * 7 // 2

    def state(role, id):
        details = (f"last={id} sum={total(id)}" if role == a else
                   f"first={id} used={min(8, 17 - id)}")
        return take(role, f"LINK state run={run} {details}")[0]

    def reopen(role, id, after, mode="clean"):
        action, _ = take(role, f"TEST OPEN {run} {mode}")
        require(action == after + 1, "Unexpected reopen order")
        return state(role, id)

    def restart_both(after, received, pending):
        # USB from the two boards can interleave. The runner alone orders
        # resets and commands, and must see both prompts before opening.
        sta_reset, sta_ready = boot(s)
        ap_reset, ap_ready = boot(a)
        require((sta_reset, ap_reset) == (after + 1, after + 2), "Expected two resets")
        restored = reopen(a, received, max(sta_ready, ap_ready))
        return reopen(s, pending, restored)

    def join(role):
        action, _ = take(role, "TEST join")
        ip = 1 if role == a else 2
        ready, _ = take(role, rf"WIFI ip=192\.0\.2\.{ip}")
        return action, ready

    def resources(role):
        line, usage = take(role, r"LINK resources stack=([1-9]\d*) free=([1-9]\d*) minimum=([1-9]\d*)")
        stack, free, minimum = map(int, usage.groups())
        require(stack <= 8192 and minimum <= free, "Bad resource sample")
        return line

    def send(i, attempt):
        return take(s, f"LINK send id={i} attempt={attempt} sent=1")[0]

    first = state(a, 0)
    require(take(s, f"TEST SEED {run} {mode}")[0] == first + 1, "Station seed")
    take(s, "LINK pressure blocked=1024 capacity=8")
    initial = state(s, 1)
    start_ap, up = join(a)
    start_station, _ = join(s)
    require(start_ap == initial + 1 and start_station == up + 1, "Join order")

    sends = 0
    recovery_us = None
    for i in range(1, 17):
        send(i, 1)
        sends += 1
        take(a, f"LINK apply id={i} sum={total(i)}")
        if outage and i in (2, 4, 6, 8):
            if i == 2:
                take(a, "LINK drop id=2")
                send(2, 2)
            else:
                held = s if i == 6 else a
                take(held, f"LINK hold id={i}")
                stop = resources(held)
                if i == 4:
                    reset, prompt = boot(a)
                    restored = reopen(a, 4, prompt, "faults")
                    action, ready = join(a)
                    require(reset == stop + 1 and p.times[action] - p.times[restored] >= outage * 1_000_000,
                            "Receiver outage")
                    # The station can send while association loss is still pending.
                    attempt = 2
                    while send(i, attempt) < ready:
                        sends += 1
                        attempt += 1
                elif i == 6:
                    reset, prompt = boot(s)
                    require(reset == stop + 1, "Sender restart")
                    restored = reopen(s, 6, prompt)
                    require(join(s)[0] == restored + 1, "Sender rejoin")
                    send(i, 1)
                else:
                    restored = restart_both(stop, 8, 8)
                    action, ready = join(a)
                    require(action == restored + 1 and join(s)[0] == ready + 1, "Joint rejoin")
                    send(i, 1)
            sends += 1
            take(a, f"LINK duplicate id={i} sum={total(i)}")
        confirmed, _ = take(s, f"LINK confirmed id={i} used={min(8, 16 - i)}")
        if i == 4 and outage:
            recovery_us = p.times[confirmed] - p.times[ready]

    take(s, "LINK drained next=17")
    last = resources(s)
    verify, _ = take("test", "verify")
    require(verify == last + 1, "Verification reset")
    final = restart_both(verify, 16, 17)
    p.finish(final, 180)
    return sends, p.times[confirmed] - p.times[start_station], recovery_us


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--outage", type=int, choices=(0, 15, 60), required=True)
    args = parser.parse_args()
    try:
        sends, us, recovery = check(args.log.read_text(encoding="ascii"), json.loads(args.images.read_bytes()), args.outage)
    except (ValueError, KeyError, TypeError, OSError) as error:
        sys.exit(f"Rejected {args.log} — {error}")
    print(f"{args.log.name} sends={sends} applied=16 sum=840 pending=0 join_to_confirm_us={us}",
          f"ap_ready_to_confirm_us={recovery}")
