"""Verify all three lab partition tables and record actual image sizes."""
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "Bench"))
sys.path.insert(0, str(Path(os.environ["IDF_PATH"]) / "components/partition_table"))
from bench import image, require
from gen_esp32part import PartitionTable


def inspect(profile):
    directory = HERE / ".build" / profile
    meta, parts = image(directory, "c6")
    app = parts["0x10000"]
    require(app[80:112].split(b"\0", 1)[0] == b"offline_compare", "Wrong project")
    table = PartitionTable.from_binary(parts["0x8000"])
    table.verify()
    slot = table.find_by_name("factory")
    require(slot and slot.offset == 0x10000 and len(app) <= slot.size, "Image does not fit")
    for label, kind, offset, size in (("room_cfg", 2, 0x310000, 0x6000), ("outbox", 0x40, 0x320000, 0x40000)):
        part = table.find_by_name(label)
        require(part and not part.encrypted and not part.readonly and
                (part.type, part.subtype, part.offset, part.size) == (1, kind, offset, size),
                f"Inspect partition {label}")
    report = json.loads(subprocess.check_output(
        [sys.executable, "-m", "esp_idf_size", "--format", "json2", directory / "offline_compare.map"]))
    used = next(row["used"] for row in report["layout"] if row["name"] == "DIRAM")
    return dict(elf=meta["elf"], app_bytes=len(app), static_diram=used, images=meta["parts"])


if __name__ == "__main__":
    print(json.dumps({p: inspect(p) for p in ("ram", "littlefs", "flash")}, indent=2))
