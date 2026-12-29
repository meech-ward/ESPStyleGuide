"""Check one complete preload, monitor and timing-panel recording."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from report import REJECTED, SAMPLE, parse_preload, report, require
from Delivery import packet
from Trial.report import PANEL, panel
from Trial.timing import POLL, compare


FILES = ("preload.txt", "01.txt", "readings.csv", "server.txt", "panel.txt", "identity.txt")


def verify(folder, images):
    preloader, monitor, display, _ = re.findall(r"^  ELF sha256=([0-9a-f]{64})$", images, re.M)
    ca, = re.findall(r"^public_ca sha256=([0-9a-f]{64})$", images, re.M)
    destination = sha256(f"telemetry.test/{ca}".encode()).hexdigest()[:16]
    preload = parse_preload((folder / "preload.txt").read_text().splitlines())
    require(preload["destination"] == destination and preload["elf"] == preloader, "wrong preloader or recorder")
    result = report(folder, preload["boot"])
    live = result["delivery"]["boots"][0]
    require(live["elf"] == monitor, "unexpected monitor")
    require(result["empty_releases"] >= 7 and result["rejected_before_ack"] >= 12, "incomplete full trial")
    identity = (folder / "identity.txt").read_text()
    require(identity == f"WIFI READY target=esp32c6 app=air_display elf={display}\n", "unexpected panel")

    samples, refused = {}, set()
    for line in (folder / "01.txt").read_text().splitlines():
        if row := SAMPLE.fullmatch(line):
            samples[int(row[1])] = tuple(map(int, row.groups()[2:5]))
        elif row := REJECTED.fullmatch(line):
            refused.add(int(row[2]))
    data = (folder / "panel.txt").read_bytes()
    observations = data.decode("ascii").splitlines()
    require(all(PANEL.fullmatch(line) or POLL.fullmatch(line) for line in observations), "invalid display record")
    views = panel(observations, live["boot"], samples, False)
    require(not views["panel_ids_after"] and not views["panel_ids_before"], "panel outside capture")
    seen = {int(row[2]) for line in observations if (row := PANEL.fullmatch(line)) and row[1] == "LIVE"}
    require(seen & refused and seen - refused, "no live comparison across recovery")
    result["display"] = dict(sha256=sha256(data).hexdigest(), views=views, timing=compare(observations),
                             live_despite_rejection=sorted(seen & refused))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--images", type=Path, required=True, help="preloader then monitor, timing panel, console")
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--pack", type=Path, metavar="EXPORT")
    options.add_argument("--check", type=Path, metavar="SUMMARY")
    args = parser.parse_args()
    images = args.images.read_text()

    def check(folder):
        return verify(folder, images)

    result = (packet.pack(args.pack, args.archive, FILES, check) if args.pack
              else packet.replay(args.archive, FILES, check))
    if args.check:
        require(result == json.loads(args.check.read_text()), "backlog results differ")
        print(f"Verified full queue, {result['live_conversions']} live conversions and both display timeouts.")
    else:
        print(json.dumps(result, indent=2))
