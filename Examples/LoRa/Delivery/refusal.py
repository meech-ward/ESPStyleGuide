"""Check stale and wrong-role INSPECT requests without starting a radio exchange."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import subprocess
import sys

import run


def checks(path, role):
    ready, begin, state, end = path.read_text(encoding="ascii").splitlines()
    if not re.fullmatch(r"RCP ready chip=esp32(?:c6|s3) elf=[a-f0-9]{64}", ready):
        raise ValueError("Expected a verified application header")
    command = re.fullmatch(rf"RCP begin {role} INSPECT ([a-f0-9]{{8}})", begin)
    if not command or not re.fullmatch(r"RCP end stack=[1-9][0-9]{0,3}", end):
        raise ValueError("Use an inspection from a completed run")
    tag = command[1]
    wrong = "00000002" if tag == "00000001" else "00000001"
    other = "RX" if role == "TX" else "TX"
    reason = {"TX": "outbox", "RX": "ledger"}
    for requested, current in ((role, wrong), (other, tag), (role, tag)):
        line = f"{requested} INSPECT {current}"
        expected = [ready, "RCP begin " + line]
        if requested == role and current == tag:
            expected.extend([state, end])
        else:
            expected.append(f"RCP failed stage={reason[requested]} sdk=0")
        yield line, expected


def matches(rows, expected):
    # Stack headroom belongs to this boot. Compare durable state exactly.
    if not rows or not expected[-1].startswith("RCP end "):
        return rows == expected
    end = re.fullmatch(r"RCP end stack=([1-9][0-9]{0,3})", rows[-1])
    return rows[:-1] == expected[:-1] and end is not None and int(end[1]) <= 4096


def exercise(folder, board, side, original):
    path = folder / f"{side}.txt"
    with path.open("x", encoding="ascii") as capture:
        for line, expected in checks(original / f"inspect-{side}.txt", side.upper()):
            boot = folder / f"{side}.boot"
            run.reset(board, boot)
            if boot.read_text().splitlines() != expected[:1]:
                raise ValueError("Role assignment differs from the selected run")
            boot.unlink()
            args = board.console("--seconds", "4", "--send", line, "--until", "^RCP (end |failed )")
            result = subprocess.run(args, capture_output=True, text=True, timeout=20)
            if result.returncode or not matches(result.stdout.splitlines(), expected[1:]):
                raise ValueError(f"Unexpected reply on {side} to {line}")
            capture.write(expected[0] + "\n" + result.stdout)


def verify(folder, original):
    if {path.name for path in folder.iterdir()} != {"tx.txt", "rx.txt"}:
        raise ValueError("Expected two inspection logs")
    for side in ("tx", "rx"):
        expected = [row for _, rows in checks(original / f"inspect-{side}.txt", side.upper())
                    for row in rows]
        if not matches((folder / f"{side}.txt").read_text(encoding="ascii").splitlines(), expected):
            raise ValueError(f"Incorrect {side} refusal or changed saved state")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path, help="completed trial, still on the two boards")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--probe", choices=["s3", "c6"], help="reset boards and inspect, naming original sender")
    args = parser.parse_args()
    if args.probe:
        s3 = run.select("sense", "s3-b2b", "WIO_S3_ID")
        c6 = run.select("c6", "c6-header", "WIO_C6_ID")
        if s3.tag == c6.tag:
            parser.error("Choose two different boards")
        tx, rx = (s3, c6) if args.probe == "s3" else (c6, s3)
        args.folder.mkdir(mode=0o700, parents=True)
        with ThreadPoolExecutor(2) as pool:
            other = pool.submit(exercise, args.folder, tx, "tx", args.original)
            exercise(args.folder, rx, "rx", args.original)
            other.result()
    verify(args.folder, args.original)
    print("Both boards rejected the wrong run and role and returned the original state.")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        sys.exit(str(error))
