"""Run a bounded series against two flashed boards or replay BLE console logs."""

import argparse
import hashlib
from pathlib import Path
import re
from statistics import median
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def fields(line):
    return dict(item.split("=", 1) for item in line.split()[1:])


MARGINS = ("free", "min", "largest", "app_stack_left", "host_stack_left")
STATE = ("percent", "on", "disconnects", "cutoffs", "expiries", "last_age_ms")
LAYOUT = {
    "BLE": ("role", "id", "sdk", "elf", *MARGINS),
    "CONNECTED": ("scan_link_us", "discovery_us"),
    "WRITE": ("seq", "percent", "bytes", "att", "roundtrip_us"),
    "LED": STATE,
    "READ": STATE,
}


def observation(line):
    """Require complete rows, including metadata and timing on rejected writes."""
    kind, *tokens = line.split()
    require(kind in LAYOUT and len(tokens) == len(LAYOUT[kind]), "Malformed observation")
    for key, token in zip(LAYOUT[kind], tokens):
        require(token.startswith(key + "="), f"Expected {key}")
        if key not in ("role", "id", "sdk", "elf"):
            require(re.fullmatch(r"-?\d+" if key == "percent" else r"\d+", token[len(key)+1:]),
                    f"Malformed {key}")
    info = fields(line)
    if kind == "BLE":
        central = info["role"] == "central"
        require(info["role"] in ("central", "peripheral") and
                re.fullmatch("plus|sense" if central else "[0-9a-f]{8}|<boot-name>", info["id"]) and
                re.fullmatch(r"v\d+\.\d+[\w.+-]*", info["sdk"]) and
                re.fullmatch("[0-9a-f]{64}", info["elf"]), "Invalid BLE identity")
        free, low, largest, app, host = (int(info[key]) for key in MARGINS)
        require(0 < low <= free <= 512 * 1024 and 0 < largest <= free and
                0 < app <= 6144 and 0 < host <= 5120 and
                all(value % 4 == 0 for value in (free, low, largest, app, host)),
                "Invalid internal heap or stack margins")
    elif kind == "CONNECTED":
        # The bench waits 14 s for a link and up to four 3 s discovery replies.
        require(0 < int(info["scan_link_us"]) <= 14_000_000 and
                0 < int(info["discovery_us"]) <= 12_000_000, "Invalid connection timing")
    elif kind == "WRITE":
        require(0 < int(info["roundtrip_us"]) <= 3_000_000, "Invalid write timing")
    return info


def run(args):
    def console(profile, tag, command, until):
        request = [sys.executable, HERE.parents[1] / "Bench/bench.py", "--host", args.host,
                   "--profile", profile, "--id", tag, "console", "--seconds", "50" if args.hold else "35",
                   "--send", command, "--until", until]
        result = subprocess.run(request, text=True, stdout=subprocess.PIPE, timeout=70)
        print(result.stdout, end="", flush=True)
        require(result.returncode == 0, f"{profile} console failed")
        return result.stdout.splitlines()

    def identify(profile, tag, chip, role):
        expected = hashlib.sha256((HERE / ".build" / chip / "ble_control.elf").read_bytes()).hexdigest()
        output = console(profile, tag, "HELLO", "^LED " if role == "peripheral" else "^BLE ")
        rows = [observation(line) for line in output if line.startswith("BLE ")]
        require(len(rows) == 1 and rows[0]["elf"] == expected and rows[0]["role"] == role,
                f"{profile} role or firmware mismatch")
        if role == "central":
            require(rows[0]["id"] == profile, "Wrong central profile")
        yield from output
        return rows[0]["id"]

    profile, tag, build = (("sense", args.sense, "esp32s3-sense") if args.sense
                           else ("plus", args.plus, "esp32s3"))
    require(tag != args.c6, "Select separate boards")
    peer = yield from identify("c6", args.c6, "esp32c6", "peripheral")
    require(re.fullmatch("[a-f0-9]{8}", peer), "Missing peripheral name")
    yield from identify(profile, tag, build, "central")
    command = "HOLD" if args.hold else "CHECK"
    for _ in range(args.runs):
        yield from console(profile, tag, f"{command} {peer}", "^END ")
    after = yield from identify("c6", args.c6, "esp32c6", "peripheral")
    require(after == peer, "C6 rebooted")


def summarize(lines, expected, hold=False, width=5, *, fragment=False):
    # Keep reads and links in order with writes. A correct set of rows in the
    # wrong order can otherwise attest to a readback that preceded the write.
    pattern = ["CONNECTED", ("READ", 0)]
    if hold:
        for seq in range(1, 301):
            pattern.append((seq, 60, width, 0))
            if seq == 256:
                pattern.extend([(255, 0, width, 128), (1, 0, width, 128), ("READ", 60)])
        pattern.extend([("READ", 60), (301, 0, width, 0), ("READ", 0)])
    else:
        pattern.extend([
            (1, 80, 1, 13), (2, 60, width, 0), ("READ", 60), (2, 0, width, 128),
            (1, 0, width, 128), (3, 101, width, 129), ("READ", 60), (3, 0, width, 0),
            ("READ", 0), (4, -25, width, 0), ("READ", -25), (4, 80, width, 128),
            ("READ", 0), (5, 70, width, 0), "CONNECTED", ("READ", 0),
            (1, 10, width, 0), ("READ", 10), (2, 0, width, 0), ("READ", 0)])
    pattern.extend(["central", "END PASS"])
    wanted = [] if fragment else ["peripheral", ("LED", 0), "central"]
    wanted += pattern * expected
    if not fragment:
        wanted += ["peripheral", ("LED", 0)]

    accepted, ages, identities, summaries = [], [], {}, []
    offset = links = rejected = read_index = 0
    counters = None
    margins = {}
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if offset == len(wanted):
            summaries.append(line)
            continue
        if line.startswith("BLE "):
            info = observation(line)
            event = info["role"]
            identity = info["id"], info["sdk"], info["elf"]
            require(identities.setdefault(event, identity) == identity, "BLE identity changed")
            current = tuple(int(info[k]) for k in ("min", "app_stack_left", "host_stack_left"))
            previous = margins.get(event, current)
            require(all(a <= b for a, b in zip(current, previous)), "BLE minima increased")
            margins[event] = current
        elif line.startswith("WRITE "):
            info = observation(line)
            event = tuple(int(info[k]) for k in ("seq", "percent", "bytes", "att"))
            elapsed = int(info["roundtrip_us"])
            # A HOLD regression check on the central, independent of C6 expiry age.
            require(not hold or elapsed < 250_000, "HOLD response exceeded one command lifetime")
            if event[-1] == 0:
                accepted.append(elapsed)
            else:
                rejected += 1
        elif line.startswith(("READ ", "LED ")):
            row = {key: int(value) for key, value in observation(line).items()}
            event = line.split()[0], row["percent"]
            require(row["on"] == int(row["percent"] != 0), "LED pad mismatch")
            state = [row[k] for k in ("disconnects", "cutoffs", "expiries", "last_age_ms")]
            if counters is None:
                counters = state.copy()
                require(all(0 <= value < 256 for value in state[:3]), "Counter out of range")
                require(state[3] == 0 or 250 <= state[3] <= 280, "Invalid initial age")
            if event[0] == "READ":
                if not hold and read_index == 5:
                    require(250 <= state[3] <= 280, "Expiry outside test bounds")
                    ages.append(state[3])
                    counters[2] = (counters[2] + 1) % 256
                    counters[3] = state[3]
                if not hold and read_index == 6:
                    for key in (0, 1):
                        counters[key] = (counters[key] + 1) % 256
                read_index += 1
            require(state == counters, "Inconsistent counters or expiry age")
        elif line.startswith("CONNECTED "):
            event = "CONNECTED"
            links += 1
            observation(line)
        elif line == "END PASS":
            event = line
            read_index = 0
            require(counters is not None, "Missing readback")
            counters[0] = (counters[0] + 1) % 256
        else:
            raise SystemExit(f"Unexpected BLE row: {line}")
        require(event == wanted[offset], f"Expected {wanted[offset]}, saw {event}")
        offset += 1

    require(offset == len(wanted), "Incomplete BLE session")
    result = [
        f"Checks {expected}, connections {links}, accepted {len(accepted)}, rejected {rejected}",
        f"Accepted ATT response (us) min {min(accepted)}, median {median(accepted):g}, max {max(accepted)}",
        f"Expiry (ms) min {min(ages)}, max {max(ages)}" if ages else "Hold completed without expiry"]
    require(not summaries or summaries == result, "Mismatched BLE summary")
    print(*result, sep="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    live = sub.add_parser("run")
    central = live.add_mutually_exclusive_group(required=True)
    central.add_argument("--sense")
    central.add_argument("--plus")
    for key in ("host", "c6"):
        live.add_argument("--" + key, required=True)
    replay = sub.add_parser("replay")
    replay.add_argument("--legacy", action="store_true", help="original two-byte CHECK logs")
    replay.add_argument("files", nargs="+", type=Path)
    for mode in (live, replay):
        mode.add_argument("--hold", action="store_true")
        mode.add_argument("--runs", type=int, default=1)
    args = parser.parse_args()
    require(args.runs > 0, "Expected at least one check")
    lines = run(args) if args.mode == "run" else (
        line for path in args.files for line in path.read_text().splitlines())
    legacy = args.mode == "replay" and args.legacy
    require(not (legacy and args.hold), "Old images did not support HOLD")
    summarize(lines, args.runs, args.hold, 2 if legacy else 5)


if __name__ == "__main__":
    main()
