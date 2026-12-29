"""Check an AP dump. Optionally render at nominal timing with an offline dashboard.

python3 clip.py capture.bin [replay.mp4] --fps 5 --crc DECIMAL
Use the CRC from the matching MEDIA END row. Requires Pillow, plus Pillow 10.1+
and FFmpeg with libx264 and AAC for export. The input has no arrival timestamps.
"""

import argparse
from io import BytesIO
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFont, ImageStat

RATES = (1, 2, 5, 10, 25)
TONES = tuple(struct.pack("<320h", *(round(8192 * math.sin(i * math.tau / period))
                                     for i in range(320))) for period in (32, 16))


def record(source, kind, maximum):
    header = source.read(3)
    if len(header) != 3 or header[:1] != kind:
        raise ValueError(f"Expected {kind.decode()} record")
    length = int.from_bytes(header[1:], "big")
    if not 0 < length <= maximum:
        raise ValueError("Invalid record length")
    payload = source.read(length)
    if len(payload) != length:
        raise ValueError("Truncated payload")
    return payload


def check_bars(jpeg):
    if not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
        raise ValueError("Missing JPEG boundary")
    with Image.open(BytesIO(jpeg), formats=["JPEG"]) as frame:
        if frame.size != (320, 240) or frame.mode != "RGB":
            raise ValueError("Expected QVGA color frame")
        # Check all rows, including the transitions between stripes. The sensor
        # pattern is vertical, so the center row should match throughout.
        middle = frame.crop((0, 120, 320, 121)).resize(frame.size, Image.Resampling.NEAREST)
        # In the 5 fps OV2640 dump, the largest channel difference was 49
        # near an edge, 22 inside a bar and at most 1.12 averaged over a frame.
        drift = ImageChops.difference(frame, middle)
        stats = ImageStat.Stat(drift)
        if max(stats.mean) > 3 or any(peak > 64 for _, peak in stats.extrema):
            raise ValueError("Expected vertical test bars")
        # Keep tighter limits away from JPEG ringing at transitions.
        names = ("white", "yellow", "cyan", "lime", "magenta", "red", "blue", "black")
        for index, name in enumerate(names):
            x = 40 * index
            interior = (x + 6, 0, x + 34, 240)
            if any(peak > 32 for _, peak in drift.crop(interior).getextrema()):
                raise ValueError(f"Uneven brightness in test bar {index + 1}")
            colors = frame.crop(interior).getextrema()
            for expected, (low, high) in zip(ImageColor.getrgb(name), colors):
                if low < expected - 100 or high > expected + 100:
                    raise ValueError(f"Unexpected color in test bar {index + 1}")


def verify(source, fps, expected_crc):
    if fps not in RATES:
        raise ValueError("Unsupported video rate")
    audio = bytearray()
    frames = []
    crc = 0
    for block in range(500):
        pcm = record(source, b"A", 640)
        if pcm != TONES[block // 50 % 2]:
            raise ValueError(f"Unexpected tone at block {block}")
        audio.extend(pcm)
        crc = zlib.crc32(pcm, crc)
        if block % (50 // fps) == 0:
            jpeg = record(source, b"V", 16384)
            frames.append(jpeg)
            crc = zlib.crc32(jpeg, crc)
    if source.read(1) or crc != expected_crc:
        raise ValueError("Trailing data or CRC mismatch")
    for jpeg in set(frames):
        check_bars(jpeg)
    return frames, audio


def render(frames, audio, fps):
    # The left panel contains only received pixels at 2x magnification.
    label, value, title = (ImageFont.load_default(size=s) for s in (16, 36, 43))
    canvas = Image.new("RGB", (960, 540), "#0c1724")
    draw = ImageDraw.Draw(canvas)
    paper, mint, gold, muted = "#f4f8fa", "#76ead2", "#ffd08a", "#a2b8cc"
    draw.text((704, 36), "HaLow", paper, font=title, anchor="lt")
    draw.text((704, 96), "OFFLINE REPLAY", mint, font=label, anchor="lt")
    draw.line((704, 134, 930, 134), "#33475d", 2)
    draw.text((704, 161), "OV2640    320 x 240", muted, font=label, anchor="lt")
    draw.text((704, 238), f"FRAMES    {fps} FPS", muted, font=label, anchor="lt")
    draw.text((704, 301), "GENERATED TONE", muted, font=label, anchor="lt")
    draw.text((704, 460), "PLAYBACK", muted, font=label, anchor="lt")
    for index, jpeg in enumerate(frames):
        image = canvas.copy()
        with Image.open(BytesIO(jpeg)) as frame:
            image.paste(frame.resize((640, 480), Image.Resampling.NEAREST), (30, 30))
        pen = ImageDraw.Draw(image)
        pen.text((704, 192), f"{index + 1:03d} / {len(frames):03d}", paper, font=value, anchor="lt")
        hz = 500 if index // fps % 2 == 0 else 1000
        pen.text((704, 333), f"{hz} Hz", gold, font=value, anchor="lt")
        samples = struct.unpack_from("<160h", audio, index * 32000 // fps)
        pen.line([(704 + 226 * i / 159, 404 - sample / 440)
                  for i, sample in enumerate(samples)], gold, 2)
        pen.text((930, 460), f"{index / fps:05.2f} s", paper, font=label, anchor="rt")
        pen.line((704, 500, 930, 500), "#33475d", 6)
        pen.line((704, 500, 704 + 226 * (index + 1) / len(frames), 500), mint, 6)
        yield image.tobytes()


def export(output, frames, audio, fps):
    if output.suffix.lower() != ".mp4" or output.exists():
        raise ValueError("Choose a new .mp4 path")
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        pcm = Path(directory) / "tone.pcm"
        movie = Path(directory) / "clip.mp4"
        pcm.write_bytes(audio)
        command = ["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                   "-s", "960x540", "-r", str(fps), "-i", "-",
                   "-f", "s16le", "-ar", "16000", "-ac", "1", "-i", str(pcm),
                   "-c:v", "libx264", "-crf", "15", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", str(movie)]
        with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
            for pixels in render(frames, audio, fps):
                encoder.stdin.write(pixels)
            encoder.stdin.close()
            if encoder.wait():
                raise ValueError("FFmpeg encode failed")
        os.link(movie, output)  # Publish only the finished clip, never overwrite a capture.


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--fps", type=int, choices=RATES, required=True)
    parser.add_argument("--crc", type=int, required=True)
    args = parser.parse_args()
    try:
        with args.capture.open("rb") as source:
            frames, audio = verify(source, args.fps, args.crc)
        if args.output:
            export(args.output, frames, audio, args.fps)
        print(f"verified frames={len(frames)} distinct_jpegs={len(set(frames))} "
              f"audio_samples={len(audio) // 2} crc={args.crc}")
    except (ValueError, OSError) as error:
        parser.error(str(error))
