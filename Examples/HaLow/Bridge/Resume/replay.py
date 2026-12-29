"""Replay ordered, per-process records for a successful transfer."""
import argparse
from collections import deque
from pathlib import Path
import re


CHUNK = 65536
SIZE = 64 * CHUNK
NUMBER = r"([1-9][0-9]*)"
OFFSET = r"(0|[1-9][0-9]*)"


def require(ok, why):
    if not ok:
        raise ValueError(why)


def check(trace, case):
    rows = deque(trace.split("\n"))
    require(rows.pop() == "" and case in ("clean", "loss", "outage"), "Missing case or final LF")

    def take(expected):
        match = rows and re.fullmatch(expected, rows.popleft())
        require(match, "Expected " + expected)
        return match

    def next_is(prefix):
        return rows and rows[0].startswith(prefix)

    network = take(f"RESUME case={case} network=(loopback|ethernet)")[1]
    ready = take(rf"RX READY id={NUMBER} port={NUMBER}")
    ident, port = ready.groups()
    require(int(ident) < 2**32 and 1024 <= int(port) < 65536, "Bad identity or port")
    require(network == "loopback" or port == "42226", "Wrong interface")
    # Linux and Darwin errno values for ECONNRESET, EPIPE, ETIMEDOUT,
    # ECONNREFUSED, ENETUNREACH and EHOSTUNREACH.
    loss = case == "loss"
    error = "(54|104)" if loss else "(32|51|54|60|61|65|101|104|110|111|113)"
    breaks = [SIZE // 4, SIZE // 2, SIZE]
    stored = 0
    sessions = deque()
    stops = []
    while True:
        if next_is("RX OPEN "):
            take(f"RX OPEN offset={stored}")
            start = stored
            while stored < SIZE and not next_is("RX RETRY "):
                stored += CHUNK
                if stored == SIZE:
                    take(f"RX VERIFIED bytes={SIZE}")
                take(f"RX COMMIT offset={stored}")
                if loss and stored in breaks[1:]:
                    take(f"RX OMIT offset={stored}")
                    break
            sessions.append((start, stored))
            if next_is("RX END "):
                break
        take(f"RX RETRY offset={stored} error={error}")
        stops.append(stored)
    require(stored == SIZE, "File incomplete")
    rx_us = int(take(f"RX END id={ident} elapsed_us={NUMBER} error=0")[1])

    take(f"TX START id={ident}")
    confirmed = offered = 0
    offsets = []
    repeats = []
    cut = False
    while True:
        opened = next_is("TX OPEN ")
        if opened:
            offset = int(take(f"TX OPEN confirmed={confirmed} offered={offered} offset={OFFSET}")[1])
            require(offset in (confirmed, offered), "Unverified checkpoint")
            confirmed = offset
            offsets.append(offset)
            while confirmed < SIZE and next_is("TX ACK "):
                confirmed += CHUNK
                offered = confirmed
                take(f"TX ACK offset={confirmed}")
            if loss and not cut and confirmed == breaks[0]:
                take(f"TX CUT offset={confirmed} partial={CHUNK // 2}")
                cut = True
        done = opened and next_is("TX END ")
        if not done:
            proposed = int(take(f"TX RETRY confirmed={confirmed} offered={OFFSET} error={error}")[1])
            can_send = opened and confirmed < SIZE and proposed == confirmed + CHUNK
            require(proposed == offered or can_send, "Unsent offset")
            offered = proposed
            repeats.append((confirmed, offered))
        if opened:
            # Compare the complete sessions in order. Refuse ambiguous traces
            # where a receiver opened but the checkpoint never reached TX.
            require(sessions, "Missing receiver session")
            start, end = sessions.popleft()
            require(start == offset and end in (confirmed, offered), "Peer offsets disagree")
        if done:
            break
    elapsed = int(take(f"TX END id={ident} elapsed_us={NUMBER} error=0")[1])
    require(not sessions and not rows and confirmed == SIZE, "Missing or extra data")
    require(rx_us < 75_000_000 and elapsed < 75_000_000, "Job expired")
    if loss:
        require(cut and stops == breaks and offsets == [0, *breaks] and repeats ==
                [(n if n == breaks[0] else n - CHUNK, n) for n in breaks], "Lost ACK scenario changed")
    elif case == "clean":
        require(not stops and not repeats and offsets == [0], "Unexpected new connection")
    else:
        require(stops and repeats and any(0 < n < SIZE for n in offsets[1:]), "No partial resume observed")
    return (f"verified={SIZE} sender_us={elapsed} receiver_us={rx_us} "
            f"sender_retries={len(repeats)} receiver_retries={len(stops)} offsets={offsets}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=("clean", "loss", "outage"))
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    try:
        print(check(args.capture.read_bytes().decode("ascii"), args.case))
    except (ValueError, OSError) as error:
        parser.exit(1, f"Replay failed: {error}\n")
