"""Damage known-good records and ensure the display replay notices."""
from pathlib import Path
import re
from statistics import median
import os
import unittest

from replay import verify


renderer = os.environ.get("AIR_DISPLAY_RENDERER")
root = Path(__file__).parent


class PanelReplay(unittest.TestCase):
    """Simulate SPI log syntax using the recorded headless fixture sequence."""

    def test_panel_archives(self):
        digest = "7fcc663f99294183afdb0a3399cf5ba4f9bf56cfd0a57e29964fd0047d1d9f1f"
        for name in ("results-panel.txt", "results-panel-station.txt"):
            text = (root / name).read_text()
            self.assertEqual(re.findall(r"^FLASH verified elf=(.*)$", text, re.M), [digest])
            self.assertEqual(re.findall(r"^DISPLAY startup (.*)$", text, re.M),
                             ["touch=ESP_ERR_NOT_FOUND rtc=ESP_OK draw_us=54233"])
        text = (root / "results-panel.txt").read_text()
        self.assertEqual(text.count("FIXTURE request="), 64)
        self.assertEqual(verify(text, panel=True, after=14, archived=True), 78)
        times = [int(v) for v in re.findall(r"^DISPLAY state=.* draw_us=(\d+)", text, re.M)]
        self.assertEqual(len(times), 78)
        self.assertEqual((min(times[:64]), median(times[:64]), max(times[:64])),
                         (54376, 57881, 74254))

    def test_updated_sensor_contract(self):
        text = (root / "results-panel.txt").read_text()
        with self.assertRaises(ValueError):
            verify(text, panel=True, after=14)
        text = re.sub(r"state=SENSOR seq=1 age_s=\d+", "state=SENSOR seq=0 age_s=0", text)
        text = re.sub(r"state=LIVE seq=2 age_s=3 ", "state=SENSOR seq=2 age_s=3 ", text)
        self.assertEqual(verify(text, panel=True, after=14), 78)

    def test_demo_boots(self):
        rows = [line for line in (root / "results-panel-demo.txt").read_text().splitlines()
                if not line.startswith("# ")]
        self.assertEqual(len(rows), 7)
        digest = "ebb7aa2439973296f85b528f2a7bcbad1a038ffd1f977316b1b711cb805efccb"
        self.assertEqual(rows[0], "FLASH verified elf=" + digest)
        for n in (1, 2, 3):
            self.assertEqual(rows[2*n-1], f"BOOT {n}")
            self.assertRegex(rows[2*n], r"^DEMO touch=ESP_ERR_NOT_FOUND rtc=ESP_OK "
                             r"co2_us=[1-9]\d* temp_us=[1-9]\d* rh_us=[1-9]\d* "
                             rf"taps=0 page=0 elf={digest}$")

    def test_panel(self):
        ready = "DISPLAY ready mode=spi port=8110 strip=4800"
        original = (root / "results-sample-error.txt").read_text()
        states = original[original.index("DISPLAY state="):]
        states = re.sub(r"hash=\w+", "hash=00000000", states)
        waiting = states.splitlines()[0].replace("poll=1", "poll=0")
        idle = waiting.replace("WAITING", "SET SOURCE")
        text = "\n".join([ready, idle, waiting, states])
        self.assertEqual(verify(text, panel=True, after=14, archived=True), 78)
        self.assertEqual(verify(ready + "\n" + states, panel=True, after=14, archived=True), 78)
        row = re.search(r"^DISPLAY state=SENSOR seq=2 .* poll=10$", states, re.M)[0]
        for name, old, new in [
            ("missing ready", ready, ""),
            ("wrong port", ready, ready.replace("8110", "80")),
            ("wrong strip", ready, ready.replace("4800", "2400")),
            ("duplicate startup", ready, ready + "\n" + ready),
            ("headless", ready, ready.replace("spi", "headless")),
            ("probe failure", ready, "DISPLAY touch_probe=ESP_FAIL spi=disabled\n" + ready),
            ("idle before startup", ready, idle + "\n" + ready),
            ("bad idle hash", idle, idle.replace("00000000", "a2d405f0")),
            ("invalid idle sample", idle, idle.replace("seq=0", "seq=1")),
            ("mode change", row, row + "\n" + ready.replace("spi", "headless")),
            ("missing poll", row, ""),
            ("duplicate poll", row, row + "\n" + row),
            ("back to idle", row, row + "\n" + idle),
            ("wrong state", row, row.replace("SENSOR", "LIVE")),
            ("wrong sequence", row, row.replace("seq=2", "seq=3")),
            ("wrong age", row, row.replace("age_s=2", "age_s=0")),
            ("wrong page", row, row.replace("page=0", "page=1")),
            ("wrong hash", row, row.replace("00000000", "4c8aba81")),
            ("no draw", row, re.sub(r"draw_us=\d+", "draw_us=0", row)),
            ("halted", row, row + "\nDISPLAY halted error=ESP_ERR_TIMEOUT"),
            ("aborted", row, row + "\nabort() was called"),
            ("panic", row, row + "\nKernel panic"),
        ]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                verify(text.replace(old, new, 1), panel=True, after=14, archived=True)
        with self.assertRaises(ValueError):
            verify(text.rsplit("\n", 2)[0], panel=True, after=14, archived=True)


@unittest.skipUnless(renderer, "Run check.sh to compile the host renderer")
class DisplayReplay(unittest.TestCase):
    def test_fixture_identity(self):
        text = (root / "results-sample-error.txt").read_text()
        self.assertEqual(re.findall(r"^FLASH verified elf=(.*)$", text, re.M),
                         ["00675deca5df8a0239135cd3c17896381e9f060a39b72d7a0a1ba22c0da4ef5d"])
        self.assertEqual(text.count("FIXTURE request="), 64)

    def test_fixture_damage(self):
        text = (root / "results-sample-error.txt").read_text()
        self.assertEqual(verify(text, renderer, after=14, archived=True), 78)
        row = re.search(r"^DISPLAY state=SENSOR seq=2 .* poll=10$", text, re.M)[0]
        changed = re.sub(r"hash=\w+", "hash=deadbeef", row)
        for name, replacement in (
                ("missing", ""),
                ("extra copy", row + "\n" + row),
                ("contradictory", row + "\n" + changed.replace("SENSOR", "OFFLINE")),
                ("damaged hash", changed),
                ("wrong state", row.replace("SENSOR", "LIVE")),
                ("lost age", re.sub(r"age_s=\d+", "age_s=0", row)),
                ("restart", row + "\nRebooting..."),
                ("panic", row + "\nGuru Meditation Error: Core 0 panic'ed"),
                ("stack reset", re.sub(r"stack=\d+", "stack=12", row)),
                ("bad line", row + "\nDISPLAY state=LIVE seq=2 poll=10"),
                ("renumbering", row.replace("poll=10", "poll=1"))):
            with self.subTest(name=name), self.assertRaises(ValueError):
                verify(text.replace(row, replacement), renderer, after=14, archived=True)

    def test_heartbeat(self):
        text = (root / "results-station.txt").read_text()
        self.assertEqual(verify(text, renderer, paired=True), 52)
        heartbeat = re.findall(r"^DISPLAY .* poll=36$", text, re.M)[1]
        bad_hash = re.sub(r"hash=\w+", "hash=deadbeef", heartbeat)
        with self.assertRaisesRegex(ValueError, "Poll 36 expected"):
            verify(text.replace(heartbeat, bad_hash), renderer, paired=True)


if __name__ == "__main__":
    unittest.main()
