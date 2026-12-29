"""Run a simulated trial through all three observers and the portable archive."""
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from test_ble import read, disconnect
from test_panel import scheduled_views
from test_report import synthetic
from trial import FILES, IMAGES, pack, replay


def fixture(folder):
    synthetic(folder)
    monitor, panel, console = re.findall(r"^  ELF sha256=([0-9a-f]{64})$", IMAGES.read_text(), re.M)
    (folder / "identities.txt").write_text(
        f"WIFI READY target=esp32c6 app=air_display elf={panel}\n"
        f"ID profile=sense elf_sha256={console} reset=1 target=RoomAir linked=0 sdk=v6.1.1\n")
    path = folder / "01.txt"
    lines = path.read_text().replace("1" * 64, monitor).splitlines()
    index = next(i for i, row in enumerate(lines) if row.startswith("SEND "))
    lines.insert(index, lines[index].replace("result=ack", "result=transport"))
    path.write_text("\n".join(lines) + "\n")
    server = folder / "server.txt"
    events = server.read_text().splitlines()
    events.insert(1, events[0].replace("stored", "repeat"))
    server.write_text("\n".join(events) + "\n")
    (folder / "panel.txt").write_text("\n".join(scheduled_views()) + "\n")
    reads = [line for n, row in enumerate(lines, 1) if row == "WIFI drop=ESP_OK" for line in read(n+3, n+3)]
    (folder / "console.txt").write_text("\n".join(reads + disconnect(len(lines))) + "\n")


class Trial(unittest.TestCase):
    def test_transfer(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fixture(folder)
            (folder / "private.log").write_text("excluded")
            path = folder / "trial.zip"
            result = pack(folder, path)
            self.assertEqual(result["monitor"]["delivery"]["readings"], 8641)
            self.assertEqual(replay(path), result)
            with ZipFile(path) as archive:
                self.assertEqual(archive.namelist(), list(FILES))
            monitor = folder / "01.txt"
            monitor.write_text(monitor.read_text().replace("WIFI lease", "WIFI ip=192.0.2.2", 1))
            with self.assertRaisesRegex(ValueError, "private monitor row"):
                pack(folder, folder / "leak.zip")
            self.assertFalse((folder / "leak.zip").exists())


if __name__ == "__main__":
    unittest.main()
