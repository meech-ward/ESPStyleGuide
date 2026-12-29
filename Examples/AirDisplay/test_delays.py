"""Reconcile both Pi schedules with the C6 observations after the recovery change."""
from hashlib import sha256
from pathlib import Path
import re
import unittest

from delay_fixture import delays
from replay import capture, verify

root = Path(__file__).parent
image = "f4379cfeae5d70b92a4646fd0e094c3971ca100767328f0405fc0943b603df84"


def check_delays(text):
    rows, frames = capture(text, panel=True)
    server = [line for line in text.splitlines() if line.startswith("DELAY ")]
    if len(server) != 14 or len(rows) != 16 or len(frames) != 24:
        raise ValueError("Missing poll, delayed request or intervening redraw")
    if len(delays) != 7:
        raise ValueError("Recorded seven requests per cycle")
    for seq, (head, body, tail) in enumerate(delays * 2, 1):
        match = re.fullmatch(rf"DELAY seq={seq} header={head} body={body} tail={tail} "
                             r"elapsed_ms=(\d+) local=sent", server[seq-1])
        if not match or int(match[1]) < head + body + tail:
            raise ValueError(f"Missing Pi delay at request {seq}")

    expected = []
    for offset in (0, 7):
        expected.extend([("LIVE", offset+1, 0), ("OFFLINE", offset+1, 2),
                         ("LIVE", offset+3, 0), ("LIVE", offset+4, 1),
                         ("LIVE", offset+5, 0), ("LIVE", offset+6, 2),
                         ("LIVE", offset+7, 0)])
    expected.extend([("OFFLINE", 14, 1), ("OFFLINE", 14, 2)])
    if [row[:3] for row in rows] != expected:
        raise ValueError("Wrong state, ID or age after a delayed response")


class Recovery(unittest.TestCase):
    def recording(self, name, digest):
        data = (root / f"results-panel-{name}.txt").read_bytes()
        self.assertEqual(sha256(data).hexdigest(), digest)
        text = data.decode()
        self.assertEqual(re.findall("^FLASH verified elf=(.*)$", text, re.M), [image])
        return text

    def test_panel(self):
        text = self.recording("recovery", "5fddf78e40423ea0e209f43ce71d4d7aaef78c863b9b426dffbacb5bc1d2eda0")
        self.assertEqual(text.count("FIXTURE request="), 64)
        self.assertEqual(verify(text, panel=True, after=14), 78)
        for state, wrong in [("SENSOR seq=0", "SENSOR seq=1"), ("SENSOR seq=2", "LIVE seq=2")]:
            with self.subTest(state=state), self.assertRaises(ValueError):
                verify(text.replace(state, wrong, 1), panel=True, after=14)

    def test_delays(self):
        text = self.recording("delays", "6ca044e98ff5daaa051f081e5b6a4a58a3749cef71564b8ee5765fb446df30da")
        check_delays(text)
        for marker, wrong in [("header=1700", "header=800"), ("OFFLINE seq=1 ", "LIVE seq=2 "),
                              ("LIVE seq=6 age_s=2", "LIVE seq=6 age_s=0"), ("tail=1700", "tail=0")]:
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                check_delays(text.replace(marker, wrong, 1))
        lines = text.splitlines(keepends=True)
        for i, line in enumerate(lines):
            if line.startswith(("DELAY ", "DISPLAY state=")):
                with self.subTest(i=i), self.assertRaises(ValueError):
                    check_delays("".join(lines[:i] + lines[i+1:]))


if __name__ == "__main__":
    unittest.main()
