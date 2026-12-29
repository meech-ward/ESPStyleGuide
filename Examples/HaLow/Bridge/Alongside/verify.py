"""Replay the six partial UART exchanges and check their timing against video."""
from collections import deque
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
HALOW = HERE.parents[1]
sys.path.insert(1, str(HALOW))
from Bridge.Video import replay as video
from Uart.replay import ROLES, SIZES, reply_us, require, take


# These checks describe the failures in this archive, not a target for new runs.
REPLIES = {"pre-sta": 5, "pre-ap": 0, "busy-sta": 0, "busy-ap": 0, "post-ap": 4, "post-sta": 12}


def lines(text):
    require(text.endswith("\n") and all(c == "\n" or " " <= c <= "~" for c in text),
            "Incomplete or non-ASCII log")
    return deque(text.splitlines())


def wire(text, name, elf):
    rows = lines(text)
    require(re.fullmatch("[0-9a-f]{64}", elf), "Bad image")
    phase, ping = name.split("-")
    echo = "ap" if ping == "sta" else "sta"

    def prompts():
        for role in ROLES:
            take(rows, f"{role} UART READY rx=4 tx=5 baud=115200 elf={elf}")

    prompts()
    for role in ROLES:
        take(rows, role + r" profile version=1\.6\.4\.3-28977 bw=2MHz channels=9080,9160,9240"
             + " key=WPA-PSK power=6 mcs=255")
    take(rows, "pair connected freq=9080")
    prompts()
    run = take(rows, f"pair run=([0-9a-f]{{8}}) ping={ping} faults=0")[1]
    require(int(run, 16), "Zero trial ID")
    take(rows, f"{echo} WIRE start role=ECHO run={run}")
    take(rows, f"{ping} WIRE start role=PING run={run}")

    # Opposite consoles can interleave. The first nonzero end stops BOTH reads.
    consoles = {role: deque() for role in ROLES}
    while rows and " WIRE end " not in rows[0]:
        row = take(rows, r"(ap|sta) WIRE (.+)")
        consoles[row[1]].append(row[2])
    sender, receiver = consoles[ping], consoles[echo]
    for seq in range(1, REPLIES[name] + 1):
        size = SIZES[(seq - 1) % len(SIZES)]
        take(sender, f"accepted seq={seq} try=1 bytes={size}")
        reply_us(sender, seq)
        take(receiver, f"request seq={seq} bytes={size}")
        take(receiver, f"echoed seq={seq}")

    failed, error = ping, 263
    if phase == "busy":
        take(sender, "accepted seq=1 try=1 bytes=24")
        elapsed = int(take(sender, r"retry seq=1 us=([1-9]\d*)")[1])
        require(elapsed >= 1_000_000, "Premature retry")
        take(sender, "accepted seq=1 try=2 bytes=24")
        if ping == "sta":
            for event in ("request", "repeat"):
                take(receiver, f"{event} seq=1 bytes=24")
                take(receiver, "echoed seq=1")
    elif name == "pre-sta":
        failed, error = echo, 264
    else:
        take(sender, "wait stage=1 error=263")
    require(not sender and not receiver, "Extra activity before failure")
    end = take(rows, f"{failed} WIRE end error={error}" + r" stack=([1-9]\d*) min_free=([1-9]\d*)")
    require(int(end[1]) <= 6144, "Unexpected stack report")
    prompts()
    require(not rows, "Unexpected rows after cleanup")
    return run, failed, error


def timing(text, name, trace):
    rows = lines(text)
    phase, ping = name.split("-")
    times = []

    def stamp(message):
        us = int(take(rows, r"(\d+) " + message)[1])
        require(not times or us > times[-1], "Unordered coordinator events")
        times.append(us)
        return us

    require((phase == "busy") == (trace is not None), "Wrong load for trial")
    if trace is not None:
        require((trace["network"], trace["path"], trace["seconds"], trace["kib"], trace["credits"])
                == ("ethernet", "shared", 20, 40, 8) and "audio" not in trace, "Wrong video settings")
        stats = video.check(trace)
        launch = stamp("video launch")
        ack = stamp("video first ack")
    usb_start = stamp(f"usb launch ping={ping}")
    exit_us = stamp("usb exit status=1")
    if trace is not None:
        finish = stamp("video exit status=0")
        first, last = trace["commands"][0], trace["commands"][-1]
        require(ack - launch >= first[3] and finish - launch >= last[3], "Impossible video timing")
        # Network startup takes nonnegative time. Command 399 cannot be due
        # before 19.975 s from the coordinator launching the network job.
        earliest = last[0] * video.PERIOD + video.PHASE
        require(earliest == 19_975_000 and exit_us - launch < earliest, "Overlap not established")
    require(not rows, "Extra coordinator events")
    if trace is not None:
        return (f" frames={stats['accepted']} commands={stats['commands']}"
                f" command_p95_us={stats['command_us']['p95']} first_ack_us={ack - launch}"
                f" usb_start_us={usb_start - launch} usb_exit_us={exit_us - launch}")
    return ""


def verify():
    elf = json.loads((HALOW / "Uart/results/image.json").read_bytes())["elf"]
    seen = set()
    for name, count in REPLIES.items():
        run, role, error = wire((RESULTS / f"{name}.txt").read_bytes().decode("ascii"), name, elf)
        require(run not in seen, "Reused UART trial ID")
        seen.add(run)
        events = (RESULTS / f"{name}-events.txt").read_bytes().decode("ascii")
        trace = json.loads((RESULTS / f"{name}.json").read_bytes()) if name.startswith("busy-") else None
        details = timing(events, name, trace)
        yield f"{name} replies={count} stopped={role} error={error}{details}"


if __name__ == "__main__":
    try:
        print(*verify(), sep="\n")
    except (KeyError, OSError, TypeError, ValueError) as exc:
        sys.exit(f"Alongside replay failed: {exc}")
