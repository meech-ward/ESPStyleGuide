"""Offline size and identity check of the three completed lab builds."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "Bench"))
if not os.getenv("IDF_PATH"):
    raise SystemExit("Activate the workspace SDK to use the partition and size tools")
sys.path.insert(0, str(Path(os.environ["IDF_PATH"]) / "components/partition_table"))
from bench import digest, image, require
from gen_esp32part import PartitionTable


def check(directory, project, profile, ca=None):
    meta, parts = image(directory, profile, ca)
    app = parts["0x10000"]
    require(app[80:112].split(b"\0", 1)[0] == project.encode(), "Unexpected application name")
    table = PartitionTable.from_binary(parts["0x8000"])
    table.verify()
    slot = table.find_by_name("factory")
    require(slot and slot.offset == 0x10000 and len(app) <= slot.size, "Application does not fit")
    if project == "room_monitor":
        config = table.find_by_name("room_cfg")
        require(config and config.offset == 0x310000 and config.size == 0x6000 and
                config.type == 1 and config.subtype == 2 and not config.encrypted and not config.readonly, "Unexpected NVS layout")
        outbox = table.find_by_name("outbox")
        if directory.name.endswith(("-durable", "-durable-trace")):
            require(outbox and outbox.offset == 0x320000 and outbox.size == 0x40000 and
                    outbox.type == 1 and outbox.subtype == 0x40 and not outbox.encrypted and not outbox.readonly,
                    "Unexpected outbox layout")
        else:
            require(outbox is None, "Unexpected outbox in ordinary image")
        page = (HERE / "main/index.html").read_bytes()
        require(app.count(page + b"\0") == 1, "Dashboard in application differs from source")
        print(f"dashboard bytes={len(page)} sha256={digest(page)}")
        print(f"public_ca sha256={digest(ca.read_bytes())}")
    report = json.loads(subprocess.check_output(
        [sys.executable, "-m", "esp_idf_size", "--format", "json2", directory / (project + ".map")]))
    used = next(row["used"] for row in report["layout"] if row["name"] == "DIRAM")
    print(f"{project} profile={profile} factory={slot.size} free={slot.size - len(app)} static_diram={used}")
    print(f"  ELF sha256={meta['elf']}")
    for offset, (length, checksum) in sorted(meta["parts"].items(), key=lambda item: int(item[0], 16)):
        print(f"  offset={offset} bytes={length} sha256={checksum}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ca", type=Path, help="public CA used for this monitor build")
    profile = parser.add_mutually_exclusive_group()
    profile.add_argument("--panel-trace", action="store_true", help="check the instrumented round panel")
    profile.add_argument("--panel-reuse", action="store_true", help="compare HTTP connection reuse")
    profile.add_argument("--panel-timing", action="store_true", help="check the alternating timeout experiment")
    parser.add_argument("--monitor", choices=("retry-always", "retry-empty", "outage", "durable", "durable-trace"))
    args = parser.parse_args()
    target = "esp32c6" + (f"-{args.monitor}" if args.monitor else "")
    check(HERE / ".build" / target, "room_monitor", "c6", args.ca)
    panel = "esp32c6-panel"
    if args.panel_trace:
        panel += "-trace"
    if args.panel_reuse:
        panel += "-reuse"
    if args.panel_timing:
        panel += "-timing"
    check(HERE.parent / "AirDisplay/.build" / panel, "air_display", "c6")
    check(HERE / "Central/.build/esp32s3", "room_console", "sense")
