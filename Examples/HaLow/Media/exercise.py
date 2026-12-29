"""Run on the Linux USB host. Resets both boards. See README for the US bench."""
import argparse
import os
from pathlib import Path
import secrets
import select
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Link"))
import pair

RATES = {1: b"1", 2: b"2", 5: b"5", 10: b"A", 25: b"B"}


def download(ap, count, path):
    """Consume exactly one binary span between console lines, including read-ahead."""
    if not path or not 320000 < count <= 4_418_250:
        raise ValueError("Unrequested or invalid AP recording")
    deadline = pair.now() + 32_000_000
    data = bytearray(ap.pending[:count])
    ap.pending = ap.pending[count:]
    while len(data) < count:
        if pair.now() >= deadline:
            raise TimeoutError("Incomplete AP recording")
        if select.select([ap.port], [], [], .25)[0]:
            data.extend(ap.port.read(min(8192, count - len(data))))
    with path.open("xb") as output:
        output.write(data)


def run(ap, station, rates, dump=None, restart=False, writes="S", udp=""):
    boards = [ap, station]
    name = b"media-" + secrets.token_hex(6).encode()
    key = secrets.token_hex(16).encode()
    for board in boards:
        board.reset()
    pair.wait_ready(boards)
    try:
        ap.join(name, key)
        deadline = pair.now() + 40_000_000
        command = b""
        schedule = list(rates)
        up = False
        statuses = set()
        interrupt = outage = None
        active = None
        exported = False
        while pair.now() < deadline:
            for board, row in pair.events(boards):
                if board is ap and row == "WIFI ip=192.0.2.1" and station.state == "ready":
                    station.join(name, key)
                if board is station and row.startswith("LINK up=0 "):
                    up = False
                if board is station and row == "WIFI ip=192.0.2.2":
                    up = True
                if board is ap and row in ("MEDIA listen=R", "MEDIA listen=L", "MEDIA listen=U", "MEDIA listen=V"):
                    pair.record("test", f"send fps={active}")
                    if row != f"MEDIA listen={command.decode()}":
                        raise ValueError("Wrong listener mode")
                    station.port.write(command if udp else writes.encode("ascii") + RATES[active])
                    if restart and len(schedule) == len(rates) - 2:
                        interrupt = pair.now() + 3_000_000
                if row.startswith("MEDIA export="):
                    if board is not ap or exported:
                        raise ValueError("Unexpected recording")
                    download(ap, int(row.split("=")[1]), dump)
                    exported = True
                if row.startswith("MEDIA status="):
                    if board in statuses or active is None:
                        raise ValueError("Unexpected status")
                    error = int(row.split()[1].split("=")[1])
                    if bool(error) != (outage is not None and board is station):
                        raise RuntimeError("Unexpected trial result")
                    statuses.add(board)
            if interrupt and pair.now() >= interrupt:
                ap.reset()
                interrupt = None
                outage = pair.now()
                deadline = outage + 60_000_000
            # Wait for a fresh prompt after the hold. A prompt queued just as
            # the timer expires can otherwise arrive after the JOIN command.
            if outage and ap.state == "ready" and station in statuses and not up and ap.last_ready - outage > 8_000_000:
                ap.join(name, key, "rejoin")
                statuses.add(ap)
                outage = None
            if not up or outage:
                continue
            if active is not None and len(statuses) < 2:
                continue
            if not schedule:
                if bool(dump) != exported:
                    raise RuntimeError("Missing AP recording")
                pair.record("test", "complete")
                return
            active = schedule.pop(0)
            statuses.clear()
            command = udp[len(rates) - len(schedule) - 1].encode() if udp else b"R" if dump else b"L"
            pair.record("test", f"listen mode={command.decode()}")
            ap.port.write(command)
            deadline = pair.now() + (70 if dump else 35) * 1_000_000
        raise TimeoutError("Exercise expired")
    finally:
        for board in reversed(boards):
            try:
                board.reset()
            except Exception:
                pair.record(board.role, "RESET FAILED")
        pair.wait_ready(boards)
        pair.record("test", "idle")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ap_tag")
    parser.add_argument("ap_elf")
    parser.add_argument("station_tag")
    parser.add_argument("station_elf")
    parser.add_argument("fps", type=int, nargs="*")
    parser.add_argument("--dump", type=Path, help="write one verified-pattern trial to a new binary file")
    parser.add_argument("--udp", metavar="ORDER", default="", help="5 fps runs, U consecutive, V spread")
    parser.add_argument("--writes", choices=list("SNJF"), default="S",
                        help="split, TCP_NODELAY, joined records or full writes")
    parser.add_argument("--restart", action="store_true", help="interrupt the second trial")
    args = parser.parse_args()
    if args.udp:
        if set(args.udp) - set("UV") or args.fps or args.dump or args.restart or args.writes != "S":
            parser.error("UDP takes a U/V schedule in place of TCP options and rates")
        args.fps = [5] * len(args.udp)
    if not args.fps or not set(args.fps) <= RATES.keys() or len(args.fps) > 25 or (args.dump and (len(args.fps) != 1 or args.dump.exists())):
        parser.error("Use 1–25 trials or one recording with a fresh output path")
    if args.restart and len(args.fps) < 3:
        parser.error("Need three or more trials for a restart")
    os.umask(0o077)
    pair.origin = pair.now()
    run(pair.Board("ap", args.ap_tag, args.ap_elf), pair.Board("station", args.station_tag, args.station_elf),
        args.fps, args.dump, args.restart, args.writes, args.udp)
    pair.record("test", "done")
