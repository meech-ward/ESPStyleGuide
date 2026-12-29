"""Preserve and replay one complete endurance trial with the three known images."""
import argparse
import json
from pathlib import Path
import re
import sys

import ble
import panel
from report import HERE, report, require

sys.path.insert(0, str(HERE.parents[1] / "Bench"))
import bench
from Delivery import packet

FILES = ("01.txt", "server.txt", "readings.csv", "panel.txt", "console.txt", "identities.txt")
IMAGES = HERE / "results/images.txt"


def verify(folder):
    monitor, display, console = re.findall(r"^  ELF sha256=([0-9a-f]{64})$", IMAGES.read_text(), re.M)
    identities = (folder / "identities.txt").read_text()
    require(re.fullmatch(rf"WIFI READY target=esp32c6 app=air_display elf={display}\n"
                         rf"ID profile=sense elf_sha256={console} reset=\d+ target=RoomAir linked=0 sdk=v6\.1\.1\n",
                         identities), "unexpected panel or console identification")
    lines = (folder / "01.txt").read_text().splitlines()
    safe = {"TIME OK", "ROOM HTTP status=0 port=80", "WIFI source=ok", "WIFI drop=ESP_OK", "WIFI lease"}
    for line in lines[1:]:
        require(line in safe or bench.JOURNAL.fullmatch(line) or
                (bench.ROOM_ROW.fullmatch(line) and not line.startswith("WIFI ip=")),
                "unrecognized or private monitor row")
    result = report(folder, 12)
    boot = result["delivery"]["boots"][0]
    require(boot["elf"] == monitor, "wrong monitor firmware")
    first = f"ARCHIVE boot={boot['boot']} seq=1 effect="
    require((folder / "server.txt").read_text().startswith(first + "stored\n" + first + "repeat\n"),
            "expected a repeat of the first commit")
    require(lines[-1].startswith("STORE released ") and " depth=0 " in lines[-1], "missing final release")
    return dict(monitor=result, display=panel.check(folder, 12), ble=ble.check(folder, 12))


def pack(folder, path):
    return packet.pack(folder, path, FILES, verify)


def replay(path):
    return packet.replay(path, FILES, verify)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--pack", type=Path, metavar="EXPORT", help="pack an already sanitized export once")
    options.add_argument("--check", type=Path, metavar="SUMMARY", help="compare recomputed results")
    args = parser.parse_args()
    result = pack(args.pack, args.archive) if args.pack else replay(args.archive)
    if args.check:
        require(result == json.loads(args.check.read_text()), "endurance results differ")
        print(f"Verified twelve hours, {result['monitor']['delivery']['readings']} readings, panel and BLE.")
    else:
        print(json.dumps(result, indent=2))
