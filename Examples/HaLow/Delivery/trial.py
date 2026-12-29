"""USB-only test driver. SEED explicitly replaces this example's saved series."""
import argparse
from pathlib import Path
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Link"))
import pair


def exercise(ap, station, run, faults, offline_s=15):
    both = [ap, station]
    name = b"lab-" + secrets.token_hex(6).encode()
    password = secrets.token_hex(16).encode()
    deadline = pair.now() + 180_000_000

    def wait(boards, target, marker):
        while pair.now() < deadline:
            for board, row in pair.events(boards):
                if board is target and row.startswith(marker):
                    return row
        raise RuntimeError(f"{target.role} did not reach {marker}")

    def reboot(boards):
        for board in boards:
            board.reset()
        pair.wait_ready(boards)

    def prepare(board, expected, *, seed=False, inject=False):
        command = "SEED" if seed else "OPEN"
        mode = "faults" if inject else "clean"
        action = f"{command} {run} {mode}"
        pair.record(board.role, "TEST " + action)
        board.port.write(f"\n{action}\n".encode())
        row = wait([board], board, "LINK state ")
        if row != f"LINK state run={run} {expected}":
            raise RuntimeError("Unexpected persistent checkpoint")

    def start_ap():
        ap.join(name, password)
        wait(both, ap, "WIFI ip=192.0.2.1")

    def held(board, number):
        if wait(both, board, "LINK hold ") != f"LINK hold id={number}":
            raise RuntimeError("Unexpected fault boundary")
        wait(both, board, "LINK resources ")

    reboot(both)
    try:
        prepare(ap, "last=0 sum=0", seed=True, inject=faults)
        prepare(station, "first=1 used=8", seed=True, inject=faults)
        start_ap()
        station.join(name, password)
        if faults:
            held(ap, 4)
            reboot([ap])
            prepare(ap, "last=4 sum=42", inject=True)
            # Keep reading the live station during a deliberate outage.
            resume = pair.now() + offline_s * 1_000_000
            while pair.now() < resume:
                for _ in pair.events(both):
                    pass
            start_ap()

            held(station, 6)
            reboot([station])
            prepare(station, "first=6 used=8")
            station.join(name, password)

            held(ap, 8)
            reboot([station, ap])
            prepare(ap, "last=8 sum=196")
            prepare(station, "first=8 used=8")
            start_ap()
            station.join(name, password)

        wait(both, station, "LINK drained next=17")
        wait(both, station, "LINK resources ")
        pair.record("test", "verify")
        reboot([station, ap])
        prepare(ap, "last=16 sum=840")
        prepare(station, "first=17 used=0")
        pair.record("test", "complete")
    finally:
        # Reset individually even if a peer was unplugged.
        for board in (station, ap):
            try:
                board.reset()
            except Exception:
                pair.record(board.role, "RESET FAILED")
        pair.wait_ready(both)
        pair.record("test", "idle")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["clean", "faults"])
    parser.add_argument("ap_tag")
    parser.add_argument("ap_elf")
    parser.add_argument("station_tag")
    parser.add_argument("station_elf")
    parser.add_argument("--offline", type=int, choices=(15, 60), default=15,
                        help="Seconds to hold the AP offline in the faults case")
    args = parser.parse_args()
    pair.origin = pair.now()
    exercise(pair.Board("ap", args.ap_tag, args.ap_elf),
             pair.Board("station", args.station_tag, args.station_elf),
             secrets.randbelow(0xffffffff) + 1, args.mode == "faults", args.offline)
    pair.record("test", "done")
