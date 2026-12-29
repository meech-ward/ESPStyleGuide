"""Validate a VER1 capture against the requested outcome without opening hardware."""
import argparse
from collections import Counter, deque
import json
from pathlib import Path
import re
from statistics import median

ROLES = ("ap", "sta")
SIZES = (24, 48, 64, 96, 128)
LONG = (24, 64, 128, 256, 512)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def take(rows, pattern):
    require(rows, "Missing " + pattern)
    line = rows.popleft()
    m = re.fullmatch(pattern, line, re.ASCII)
    require(m, f"Expected {pattern}, got {line}")
    return m


def check(text, elf, mcs, case, initiator="sta", faults=False, interrupt=False, ignored_request=None):
    require(re.fullmatch("[0-9a-f]{64}", elf), "Invalid image")
    require(text.endswith("\n"), "Truncated capture")
    rows = deque(text.splitlines())

    def boot(roles=ROLES):
        for role in roles:
            take(rows, f"{role} UART READY rx=4 tx=5 baud=115200 elf={elf}")

    def profile():
        for role in ROLES:
            take(rows, role + r" profile version=1\.6\.4\.3-28977 bw=2MHz channels=9080,9160,9240"
                 + " key=WPA-PSK power=6" + ("" if mcs is None else f" mcs={mcs}"))

    def connected():
        return take(rows, "pair connected freq=(9080|9160|9240)")[1]

    boot()
    profile()
    freq = connected()
    if case == "resume":
        require(initiator == "sta" and not faults and not interrupt and ignored_request is None,
                "Unexpected setup options")
        profile()
        result = "associated"
    elif case in ("cut", "diagnostic"):
        require(initiator == "sta" and not faults and not interrupt and ignored_request is None,
                "Unexpected cut options")
        boot(("sta",))
        result = cut(rows, case == "diagnostic")
        boot(("sta",))
        take(rows, "pair disconnected")
        result += f" rejoined={connected()}"
        profile()
    elif case == "sweep":
        require(not interrupt and not faults and ignored_request is None, "Unexpected sweep options")
        counts = Counter()
        for cycle in range(1, 11):
            for size in (*LONG[:-1], 480, 512):
                for role in ROLES:
                    row = take(rows, f"{role} cycle={cycle} bytes={size} accepted=1 matched=([01])")
                    counts[size] += int(row[1])
        require(connected() == freq, "Frequency changed")
        result = f"matched={sum(counts.values())}/120 by_size={dict(counts)}"
    else:
        require(case in ("wire", "long", "station-stop") and initiator in ROLES, "Invalid run")
        if case == "station-stop":
            require(not interrupt and not faults and ignored_request is None, "Expected ordinary trial")
        if interrupt:
            take(rows, "pair disconnected")
            take(rows, "pair disconnected")
            freq = connected()
            profile()
        boot()
        run = take(rows, f"pair run=([0-9a-f]{{8}}) ping={initiator} faults={int(faults)}")[1]
        require(int(run, 16), "Zero run")
        peer = "ap" if initiator == "sta" else "sta"
        take(rows, f"{peer} WIRE start role={'DROP' if faults else 'ECHO'} run={run}")
        take(rows, f"{initiator} WIRE start role=PING run={run}")
        # USB scheduling may reorder the two consoles. Keep each one's order.
        ends = {role: deque() for role in ROLES}
        while rows and rows[0].startswith(("ap WIRE ", "sta WIRE ")):
            # trial.py stops reading BOTH consoles at the first nonzero end.
            if case == "station-stop" and rows[0].startswith("sta WIRE end "):
                break
            role, line = rows.popleft().split(" WIRE ")
            ends[role].append(line)
        if case == "station-stop":
            result = station_stop(ends[initiator], ends[peer], initiator)
            usage = take(rows, r"sta WIRE end error=264 stack=([1-9]\d*) min_free=([1-9]\d*)")
            require(int(usage[1]) <= 6144, "Bad stack reading")
        else:
            result = wire(ends[initiator], ends[peer], faults, LONG if case == "long" else SIZES,
                          ignored_request)
    boot()
    if case != "station-stop":
        take(rows, "pair idle")
    require(not rows, "Extra rows")
    return f"freq={freq} {result}"


def cut(rows, diagnostic):
    run = take(rows, r"cut run=([0-9a-f]{8})")[1]
    require(int(run, 16), "Zero run")
    take(rows, f"sta WIRE start role=PING run={run}")
    take(rows, "sta WIRE accepted seq=1 try=1 bytes=24")
    received = int(take(rows, r"cut received seq=1 bytes=24 us=([1-9]\d*)")[1])
    offline = int(take(rows, r"cut ap_offline us=([1-9]\d*)")[1])
    require(received < offline < 1_000_000, "AP cut outside first attempt")
    if diagnostic:
        take(rows, "sta WIRE diagnostic partial=1")
    usage = take(rows, r"sta WIRE end error=264 stack=([1-9]\d*) min_free=([1-9]\d*)")
    require(int(usage[1]) <= 6144, "Invalid stack reading")
    stopped = int(take(rows, r"cut stopped us=([1-9]\d*)")[1])
    require(offline < stopped < 2_000_000, "Station did not stop promptly")
    return f"received_us={received} offline_us={offline} stopped_us={stopped}"


def reply_us(sender, seq):
    us = int(take(sender, rf"reply seq={seq} us=([1-9]\d*)")[1])
    require(us <= 1_000_000, "Late response")
    return us


def station_stop(sender, receiver, initiator):
    # Both recorded shapes have N first-try replies and one more accepted write.
    replies = sum(line.startswith("reply ") for line in sender)
    require(1 <= replies < 20, "Expected a partial batch")
    for seq in range(1, replies + 2):
        size = SIZES[(seq - 1) % len(SIZES)]
        take(sender, f"accepted seq={seq} try=1 bytes={size}")
        if seq <= replies:
            reply_us(sender, seq)
        if initiator == "ap" and seq > replies:
            # The AP started its next request before the recorder stopped.
            break
        take(receiver, f"request seq={seq} bytes={size}")
        if initiator == "ap" and seq == replies:
            take(receiver, "wait stage=2 error=264")
        else:
            take(receiver, f"echoed seq={seq}")
    require(not sender and not receiver, "Extra rows before station stop")
    stage = f"ping seq={replies + 1}" if initiator == "sta" else f"echo seq={replies} stage=2"
    return f"failed=264 station={stage} replies={replies} accepted={replies + 1}"


def wire(sender, receiver, faults, sizes, ignored_request):
    require(ignored_request is None or 1 <= ignored_request <= 20, "Bad ignored sequence")
    times = []
    retries = []
    for seq in range(1, 21):
        size = sizes[(seq - 1) % len(SIZES)]
        take(sender, f"accepted seq={seq} try=1 bytes={size}")
        # Require explicit evidence of a rejected first frame. An unsolicited
        # ignore row in an ordinary trace must fail just like a missing row.
        if seq == ignored_request:
            take(receiver, f"ignored seq={seq} bytes={size}")
        take(receiver, f"request seq={seq} bytes={size}")
        dropped = faults and seq in (7, 20)
        if dropped:
            take(receiver, f"drop seq={seq}")
        retry = bool(sender and sender[0].startswith("retry "))
        require(not dropped or retry, "No retry for deliberately withheld response")
        require(seq != ignored_request or retry, "Rejected request without retry")
        if retry:
            retries.append(seq)
            require(int(take(sender, rf"retry seq={seq} us=([1-9]\d*)")[1]) >= 1_000_000,
                    "Early retry")
            take(sender, f"accepted seq={seq} try=2 bytes={size}")
            # A lost request leaves just one request on the receiver. If
            # only the response went missing it can see both attempts.
            if dropped:
                take(receiver, f"repeat seq={seq} bytes={size}")
        if faults and seq == 11:
            take(receiver, "stale seq=6")
            take(sender, "ignored seq=11 bytes=24")
        take(receiver, f"echoed seq={seq}")
        if retry and not dropped and receiver and receiver[0].startswith("repeat "):
            take(receiver, f"repeat seq={seq} bytes={size}")
            take(receiver, f"echoed seq={seq}")
        times.append(reply_us(sender, seq))
    stack = []
    for end in (sender, receiver):
        usage = take(end, r"end error=0 stack=([1-9]\d*) min_free=([1-9]\d*)")
        stack.append(int(usage[1]))
        require(not end and stack[-1] <= 6144, "Bad completion")
    return (f"replies=20 retries={retries} median_us={median(times)} "
            f"max_us={max(times)} stack_left={min(stack)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=("sweep", "wire", "long", "cut", "diagnostic",
                                         "resume", "station-stop"))
    parser.add_argument("log", type=Path)
    parser.add_argument("--image", type=Path, default=Path(__file__).parent / "results" / "image.json")
    parser.add_argument("--mcs", type=int, choices=(0, 255), required=True)
    parser.add_argument("--ping", choices=ROLES, default="sta")
    parser.add_argument("--faults", action="store_true")
    parser.add_argument("--interrupt", action="store_true")
    parser.add_argument("--ignored-request", type=int, metavar="SEQ",
                        help="expect one same-length frame rejected by the responder before retry")
    args = parser.parse_args()
    try:
        print(check(args.log.read_text(encoding="ascii"), json.loads(args.image.read_bytes())["elf"],
                    args.mcs, args.case, args.ping, args.faults, args.interrupt, args.ignored_request))
    except (ValueError, OSError, KeyError) as error:
        parser.error(str(error))
