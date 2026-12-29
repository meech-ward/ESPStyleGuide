from io import BytesIO
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib

import PIL
from PIL import Image, ImageDraw

import clip

# Match the station table independently of the exporter's sine generator.
CYCLE = (0, 1598, 3135, 4551, 5793, 6811, 7568, 8035,
         8192, 8035, 7568, 6811, 5793, 4551, 3135, 1598)
WAVE = CYCLE + tuple(-x for x in CYCLE)
BLOCKS = struct.pack("<32h", *WAVE) * 10, struct.pack("<16h", *WAVE[::2]) * 20


def pattern(size=(320, 240), defect=False, reverse=False, dim=None):
    image = Image.new("RGB", size)
    draw = ImageDraw.Draw(image)
    colors = ("white", "yellow", "cyan", "lime", "magenta", "red", "blue", "black")
    for i, color in enumerate(reversed(colors) if reverse else colors):
        draw.rectangle((40 * i, 0, 40 * i + 39, 239), fill=color)
    if defect:
        draw.rectangle((55, 200, 65, 210), fill="black")
    if dim:
        draw.rectangle(dim, fill=(210, 210, 210))
    data = BytesIO()
    image.save(data, format="JPEG", quality=85)
    return data.getvalue()


def fixture(fps=5, last=None, wrong_tone=False):
    jpeg = pattern()
    raw = bytearray()
    data = bytearray()
    for i in range(500):
        tone = BLOCKS[(i // 50 + int(wrong_tone and i == 499)) % 2]
        data += b"A\x02\x80" + tone
        raw += tone
        if i % (50 // fps) == 0:
            frame = last if last and i == 500 - 50 // fps else jpeg
            data += struct.pack(">cH", b"V", len(frame)) + frame
            raw += frame
    return bytes(data), zlib.crc32(raw)


class Clip(unittest.TestCase):
    def test_rates_and_exact_tones(self):
        for fps in (1, 2, 5, 10, 25):
            data, crc = fixture(fps)
            frames, audio = clip.verify(BytesIO(data), fps, crc)
            self.assertEqual(len(frames), 10 * fps)
            self.assertEqual(len(audio), 320000)
            self.assertEqual(audio, (BLOCKS[0] * 50 + BLOCKS[1] * 50) * 5)

    def test_boundaries_order_crc(self):
        data, crc = fixture()
        start = 643
        end = start + 3 + len(pattern())
        swapped = data[start:end] + data[:start] + data[end:]
        for raw in (data[:-1], data + b"x", swapped, b"A\x02\x81" + data[3:],
                    data[:start] + b"V\x40\x01" + data[start + 3:]):
            with self.assertRaises(ValueError):
                clip.verify(BytesIO(raw), 5, crc)
        for fps, digest in ((1, crc), (5, crc ^ 1), (3, crc)):
            with self.assertRaises(ValueError):
                clip.verify(BytesIO(data), fps, digest)

    def test_sensor_variation(self):
        # A 45-level excursion is possible at a transition. The same change
        # inside a stripe or a bigger change at an edge should fail.
        clip.check_bars(pattern(dim=(36, 0, 39, 15)))
        with self.assertRaisesRegex(ValueError, "Uneven brightness"):
            clip.check_bars(pattern(dim=(12, 0, 15, 15)))
        with self.assertRaisesRegex(ValueError, "Expected vertical"):
            clip.check_bars(pattern(dim=(40, 0, 43, 15)))

    def test_content_with_matching_crc(self):
        for final_frame in (pattern((400, 240)), pattern(defect=True), pattern(reverse=True),
                            pattern()[:-1], b"\xff\xd8\xff\xd9"):
            data, crc = fixture(last=final_frame)
            with self.assertRaises((ValueError, OSError)):
                clip.verify(BytesIO(data), 5, crc)
        data, crc = fixture(wrong_tone=True)
        with self.assertRaisesRegex(ValueError, "tone at block 499"):
            clip.verify(BytesIO(data), 5, crc)

    @unittest.skipUnless(shutil.which("ffprobe") and shutil.which("ffmpeg") and
                         tuple(map(int, PIL.__version__.split(".")[:2])) >= (10, 1),
                         "Export needs Pillow 10.1+, FFmpeg and ffprobe")
    def test_movie(self):
        data, crc = fixture()
        frames, audio = clip.verify(BytesIO(data), 5, crc)
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "test.mp4"
            clip.export(output, frames, audio, 5)
            with self.assertRaises(ValueError):
                clip.export(output, frames, audio, 5)
            tracks = json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(output)
            ]))["streams"]
            self.assertEqual([s["codec_name"] for s in tracks], ["h264", "aac"])
            self.assertEqual([float(s["duration"]) for s in tracks], [10, 10])
            self.assertEqual(int(tracks[0]["nb_frames"]), 50)
            self.assertEqual(int(tracks[1]["sample_rate"]), 16000)
            subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(output),
                            "-map", "0:v", "-map", "0:a", "-f", "null", "-"], check=True)


if __name__ == "__main__":
    unittest.main()
