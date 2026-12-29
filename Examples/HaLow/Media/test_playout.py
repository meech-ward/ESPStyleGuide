import json
from pathlib import Path
import tempfile
import unittest

import PIL
from PIL import Image

import playout
from test_clip import fixture, pattern


def trace(crc=0):
    return dict(label="Default TCP", fps=5, crc=crc,
                audio_us=[i * 20_000 for i in range(500)],
                video_us=[i * 200_000 + 10_000 for i in range(50)])


def stall(timing, first_frame, until_us):
    for index in range(first_frame, 50):
        timing["video_us"][index] = max(until_us, timing["video_us"][index])
    for index in range(first_frame * 10 + 1, 500):
        timing["audio_us"][index] = max(until_us, timing["audio_us"][index])


class Playout(unittest.TestCase):
    def test_never_play_early(self):
        late, shown = playout.schedule(trace())
        self.assertEqual(sum(late), 0)
        self.assertEqual(shown, [i // 10 + 1 for i in range(500)])

    def test_deadline_and_late_video(self):
        timing = trace()
        stall(timing, 0, 220_000)
        late, shown = playout.schedule(timing)
        self.assertEqual(sum(late), 0)  # Block 1 arrives exactly on its deadline.
        self.assertEqual(shown[:3], [0, 1, 1])
        stall(timing, 0, 220_001)
        late, shown = playout.schedule(timing)
        self.assertEqual(late[:3], [False, True, False])
        self.assertEqual(shown[:3], [0, 0, 1])

    @unittest.skipUnless(tuple(map(int, PIL.__version__.split(".")[:2])) >= (10, 1),
                         "Rendering needs Pillow 10.1+")
    def test_blank_until_arrival(self):
        timing = trace()
        stall(timing, 0, 220_000)
        late, shown = playout.schedule(timing)
        trial = playout.Trial("Default TCP", 5, [pattern()] * 50, bytearray(), late, shown)
        ticks = playout.render(trial, 1)
        waiting = Image.frombytes("RGB", (640, 360), next(ticks))
        received = Image.frombytes("RGB", (640, 360), next(ticks))
        # Sample the leftmost white stripe at two successive 20 ms deadlines.
        self.assertLess(max(waiting.getpixel((40, 150))), 20)
        self.assertGreater(min(received.getpixel((40, 150))), 230)

    def test_skip_and_silence(self):
        raw, crc = fixture()
        timing = trace(crc)
        # The second and third JPEG arrive together when the third is due.
        stall(timing, 1, 600_000)
        with tempfile.TemporaryDirectory() as folder:
            dump, metadata = Path(folder) / "data", Path(folder) / "timing"
            dump.write_bytes(raw)
            metadata.write_text(json.dumps(timing))
            trial = playout.load(metadata, dump)
            self.assertEqual(trial.shown[:21], [1] * 20 + [3])
            self.assertEqual(sum(trial.late), 9)
            self.assertEqual(trial.pcm[11 * 640:20 * 640], bytes(9 * 640))
            self.assertEqual(trial.pcm[10 * 640:11 * 640], raw[3:643])
            self.assertEqual(trial.pcm[20 * 640:21 * 640], raw[3:643])
            timing["crc"] ^= 1
            metadata.write_text(json.dumps(timing))
            with self.assertRaisesRegex(ValueError, "CRC"):
                playout.load(metadata, dump)

    def test_bad_trace(self):
        good = trace()
        for field, value in (("audio_us", [1] + good["audio_us"][1:]),
                             ("audio_us", [0, True] + good["audio_us"][2:]),
                             ("video_us", good["video_us"][:-1]),
                             ("video_us", [21_000] + good["video_us"][1:]),
                             ("audio_us", good["audio_us"][:-1] + [0]),
                             ("audio_us", good["audio_us"][:-1] + [2**32]),
                             ("label", "bad\nlabel"), ("fps", 5.0), ("crc", -1)):
            with self.assertRaises(ValueError):
                playout.schedule({**good, field: value})


if __name__ == "__main__":
    unittest.main()
