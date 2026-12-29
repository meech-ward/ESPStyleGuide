"""Optional receiver-clock diagnostic. Requires the receipt.patch firmware."""
import argparse
from pathlib import Path
import time

from exercise import Client, fields, require


def measure(host, seconds):
    with Client(host) as peer:
        boot = peer.status("INFO")["boot"]
        state = peer.status("STATE")
        require((state["percent"], state["pin"]) == ("0", "1"), state)
        print(f"START boot={boot} ticks={seconds * 10} expired={state['expired']}")
        print("seq,tick,sent_us,reply_us,rx_ms,expired,percent,pin")
        start = time.monotonic_ns()
        sequence, tick = 0, 0
        period = 100_000_000
        while True:
            stop = tick >= seconds * 10
            if not stop:
                time.sleep(max(0, start + period * tick - time.monotonic_ns()) / 1e9)
            sequence += 1
            value = 0 if stop else 60
            before = time.monotonic_ns() - start
            reply = peer.ask(f"SET {sequence} {value}")
            after = time.monotonic_ns() - start
            ack = fields(reply, "APPLIED")
            require(int(ack["seq"]) == sequence and int(ack["percent"]) == value and
                    int(ack["pin"]) == int(stop), reply)
            print(sequence, tick, before // 1000, after // 1000, ack["rx_ms"],
                  ack["expired"], value, ack["pin"], sep=",")
            if stop:
                break
            tick = max(tick + 1, (after + period - 1) // period)
        state = peer.status("STATE")
        require(peer.status("INFO")["boot"] == boot, "restarted")
        require(state["percent"] == "0" and state["pin"] == "1", state)
        print(f"END boot={boot} expired={state['expired']} pin=1")


def replay(stream):
    flash, first, header, *rows, last = stream.read().splitlines()
    require(flash.startswith("FLASH verified elf=") and len(flash.split("=")[1]) == 64, flash)
    start, end = fields(first, "START"), fields(last, "END")
    require(header == "seq,tick,sent_us,reply_us,rx_ms,expired,percent,pin", header)
    require(start["boot"] == end["boot"] and end["pin"] == "1", last)
    ticks = int(start["ticks"])
    initial = expired = int(start["expired"])
    rx, sent, reply, tick = None, 0, 0, -1
    gaps, delays, events = [], [], []
    for i, line in enumerate(rows, 1):
        prev_rx, prev_reply, prev_tick = rx, reply, tick
        seq, tick, sent, reply, rx, count, percent, pin = map(int, line.split(","))
        stop = i == len(rows)
        require(seq == i and sent >= prev_reply and reply > sent and tick > prev_tick, line)
        require((tick >= ticks) == stop and (percent, pin) == ((0, 1) if stop else (60, 0)), line)
        require(stop or sent >= tick * 100_000, line)
        # Microsecond truncation makes an exact period boundary ambiguous.
        require(max(prev_tick+1, (prev_reply+99_999)//100_000) <= tick <=
                max(prev_tick+1, prev_reply//100_000+1), line)
        delays.append(reply - sent)
        if prev_rx is None:
            require(count == expired and tick == 0, line)
        else:
            gap = rx - prev_rx
            require(gap >= 0 and count - expired in (0, 1), line)
            gaps.append(gap)
            if count != expired:
                require(gap >= 250, line)
                events.append(seq)
        expired = count
    require(expired == int(end["expired"]) and len(events) == expired - initial, last)
    print(f"Nonzero writes {len(rows)-1}, missed ticks {ticks-len(rows)+1}, released.")
    print(f"Round trips >=250 ms {sum(d >= 250000 for d in delays)}, max {max(delays)/1000:g} ms.")
    print(f"Receipt gaps >=250 ms {sum(g >= 250 for g in gaps)}, max {max(gaps)} ms.")
    print(f"Expiries {len(events)} before writes {events}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--host")
    mode.add_argument("--replay", type=Path)
    parser.add_argument("--seconds", type=int, default=180)
    args = parser.parse_args()
    if args.replay:
        with args.replay.open() as stream:
            replay(stream)
    else:
        require(1 <= args.seconds <= 600, "Choose 1 to 600 seconds")
        measure(args.host, args.seconds)
