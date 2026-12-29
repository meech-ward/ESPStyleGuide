"""Check faults that need two receiver sessions or two different observers."""
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest

from check_paired import HERE, SENDER, reconcile


class PairedTest(unittest.TestCase):
    def test_mismatched_observations(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            data = copytree(HERE / "scd40", root / "scd40")
            viewer = root / "viewer"
            viewer.mkdir()
            for name in ("scd40.html", "scd40-followup.html"):
                (viewer / name).write_bytes((HERE / "viewer" / name).read_bytes())

            # Each edit can look plausible if a consumer checks only its own log.
            reconcile(data, viewer)
            for path, original, replacement in (
                    (data / "recovery.txt", "seq=22 ppm=897", "seq=22 ppm=898"),
                    (data / "recovery.txt", "dropped=4", "dropped=3"),
                    (data / "drop.txt", SENDER, "1" * 64),
                    (data / "drop-usb.txt", "WIFI drop=ESP_OK", "WIFI drop=ESP_FAIL"),
                    (data / "drop-panel.txt", "state=OFFLINE seq=88", "state=OFFLINE seq=89"),
                    (data / "drop-panel.txt", "select() timeout", "reboot"),
                    (data / "display.txt", "# source_boot=", "# missing="),
                    (viewer / "scd40.html", "null,null,null,null", "null,null,null"),
                    (viewer / "scd40-followup.html", '"first":29', '"first":30')):
                with self.subTest(file=path.name, value=original):
                    text = path.read_text()
                    self.assertIn(original, text)
                    path.write_text(text.replace(original, replacement, 1))
                    try:
                        with self.assertRaises((ValueError, RuntimeError)):
                            reconcile(data, viewer)
                    finally:
                        path.write_text(text)


if __name__ == "__main__":
    unittest.main()
