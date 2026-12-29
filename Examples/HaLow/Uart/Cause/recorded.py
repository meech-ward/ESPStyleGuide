"""Replay the two six-run trials and validate both complete and failed endings."""
from collections import deque
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from replay import ROLES, SIZES, check, reply_us, require, take


ARCHIVE = HERE / "results"
# Alternating initiator, station first. Count verified replies before the recorder stopped.
TRIALS = {
    "cause": [(10, "prompt"), (20, "done"), (4, "frame"), (20, "done"), (20, "done"), (4, "header")],
    "slower": [(9, "prompt"), (13, "frame"), (10, "prompt"), (13, "echo-prompt"), (13, "prompt"),
               (10, "echo-prompt")],
}


def replay(text, elf, ping, count, stop):
    require(text.endswith("\n") and "\r" not in text, "Incomplete capture")
    rows = deque(text.splitlines())
    echo = "ap" if ping == "sta" else "sta"

    def boot():
        for role in ROLES:
            take(rows, f"{role} UART READY rx=4 tx=5 baud=115200 elf={elf}")

    boot()
    for role in ROLES:
        take(rows, role + r" profile version=1\.6\.4\.3-28977 bw=2MHz channels=9080,9160,9240"
             " key=WPA-PSK power=6 mcs=255")
    take(rows, "pair connected freq=9080")
    boot()
    run = take(rows, rf"pair run=([0-9a-f]{{8}}) ping={ping} faults=0")[1]
    require(int(run, 16), "Missing run identity")
    if stop == "done":
        require(count == 20 and " WIRE retry " not in text, "Unexpected success shape")
        check(text, elf, 255, "wire", ping)
        return run

    take(rows, f"{echo} WIRE start role=ECHO run={run}")
    take(rows, f"{ping} WIRE start role=PING run={run}")
    sender, responder = deque(), deque()
    while rows and " WIRE " in rows[0] and " WIRE end " not in rows[0]:
        role, event = rows.popleft().split(" WIRE ")
        require(role in ROLES, "Unknown role")
        (sender if role == ping else responder).append(event)

    def size(seq):
        return SIZES[(seq - 1) % len(SIZES)]

    for seq in range(1, count + 1):
        take(sender, f"accepted seq={seq} try=1 bytes={size(seq)}")
        reply_us(sender, seq)
        take(responder, f"request seq={seq} bytes={size(seq)}")
        if stop != "frame" or seq != count:
            take(responder, f"echoed seq={seq}")

    seq = count + 1
    if stop != "prompt":
        take(sender, f"accepted seq={seq} try=1 bytes={size(seq)}")
    if stop in ("header", "echo-prompt"):
        take(responder, f"request seq={seq} bytes={size(seq)}")
    if stop == "header":
        take(responder, f"echoed seq={seq}")
        take(sender, "badheader stage=0 buffered=0 expected=0 pending=110 over_us=0")
    elif stop == "frame":
        take(responder, "unexpected stage=2 frame=1")
    elif stop == "echo-prompt":
        require(int(take(sender, rf"retry seq={seq} us=([1-9]\d*)")[1]) >= 1_000_000, "Early retry")
        take(responder, "wait stage=1 error=263")
    else:
        require(stop == "prompt", "Unknown failure")
        take(sender, "wait stage=1 error=263")
    require(not sender and not responder, "Extra event")
    failed = ping if stop in ("header", "prompt") else echo
    code = 263 if stop.endswith("prompt") else 264
    usage = take(rows, rf"{failed} WIRE end error={code} stack=([1-9]\d*) min_free=([1-9]\d*)")
    require(int(usage[1]) <= 6144, "Invalid stack reading")
    boot()
    require(not rows, "Unexpected data after stop")
    return run


def main():
    files = sorted([HERE / "cause.patch", *ARCHIVE.glob("*.json"), *ARCHIVE.glob("*.txt")])
    manifest = "".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.relative_to(HERE)}\n" for p in files)
    require((HERE / "SHA256SUMS").read_text() == manifest, "Changed patch, images or captures")
    seen = set()
    for group, cases in TRIALS.items():
        image = "image.json" if group == "cause" else "slower-image.json"
        profile = json.loads((ARCHIVE / image).read_bytes())
        require(profile["parts"]["0x10000"][0] == 173776, "Unexpected app size")
        for i, (count, stop) in enumerate(cases, 1):
            text = (ARCHIVE / f"{group}{i}.txt").read_bytes().decode("ascii")
            run = replay(text, profile["elf"], "sta" if i % 2 else "ap", count, stop)
            require(run not in seen, "Duplicate run")
            seen.add(run)
        print(group, "complete", sum(stop == "done" for _, stop in cases),
              "verified replies", sum(count for count, _ in cases))


if __name__ == "__main__":
    main()
