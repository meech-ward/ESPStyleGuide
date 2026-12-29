"""Reconstruct two ten-second runs from verified payloads and AP arrival times.

python3 playout.py first.json first.bin second.json second.bin comparison.mp4

Time zero is receipt of audio block zero in each run. Playback begins 200 ms
later. The playback clock advances in 20 ms steps, independent of the camera rate.
Requires Pillow 10.1+ and FFmpeg with libx264 and AAC.
"""

import argparse
from bisect import bisect_right
from dataclasses import dataclass
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFont

import clip

BUFFER_US = 200_000
STEP_US = 20_000


@dataclass
class Trial:
    label: str
    fps: int
    frames: list[bytes]
    pcm: bytearray
    late: list[bool]
    shown: list[int]  # One-based image numbers, zero while waiting for the first image.


def schedule(trace):
    if not isinstance(trace, dict) or not {"label", "fps", "audio_us", "video_us", "crc"} <= trace.keys():
        raise ValueError("Incomplete arrival trace")
    label, fps, crc = trace["label"], trace["fps"], trace["crc"]
    if not isinstance(label, str) or not label.isascii() or not label.isprintable() or not label.strip() or len(label) > 32:
        raise ValueError("Expected a short, printable label")
    if type(fps) is not int or fps not in clip.RATES or type(crc) is not int or not 0 <= crc < 2**32:
        raise ValueError("Invalid rate or CRC")
    audio, video = trace["audio_us"], trace["video_us"]
    for times, count in ((audio, 500), (video, 10 * fps)):
        if (not isinstance(times, list) or len(times) != count or
                any(type(t) is not int or not 0 <= t < 2**32 for t in times) or times != sorted(times)):
            raise ValueError("Invalid arrival times")
    stride = 50 // fps
    # This TCP stream delivers a JPEG between the corresponding audio block and the next.
    if audio[0] != 0 or any(not audio[j * stride] <= t <= audio[j * stride + 1]
                            for j, t in enumerate(video)):
        raise ValueError("Arrival times disagree with wire order")

    late, shown = [], []
    for i, arrival in enumerate(audio):
        deadline = BUFFER_US + STEP_US * i
        late.append(arrival > deadline)
        # Never show a future frame early. A late one can still be useful
        # until a newer image is both available and due.
        due = i // stride + 1
        shown.append(min(due, bisect_right(video, deadline)))
    return late, shown


def load(metadata, capture):
    trace = json.loads(metadata.read_bytes())
    late, shown = schedule(trace)
    with capture.open("rb") as source:
        frames, pcm = clip.verify(source, trace["fps"], trace["crc"])
    for block, missed in enumerate(late):
        if missed:
            pcm[block * 640:(block + 1) * 640] = bytes(640)
    return Trial(trace["label"], trace["fps"], frames, pcm, late, shown)


def render(trial, number):
    small, medium, large = (ImageFont.load_default(size=s) for s in (14, 19, 27))
    paper, mint, coral, muted = "#f4f8fa", "#76ead2", "#ff826d", "#a2b8cc"
    canvas = Image.new("RGB", (640, 360), "#0c1724")
    pen = ImageDraw.Draw(canvas)
    pen.text((20, 17), "HaLow   /   OFFLINE RECONSTRUCTION", mint, font=small, anchor="lt")
    pen.text((620, 17), f"200 ms PLAYOUT     {number} / 2", paper, font=small, anchor="rt")
    pen.rectangle((20, 48, 339, 287), "#03080a")
    title = large if large.getlength(trial.label) <= 255 else medium
    if title.getlength(trial.label) > 255:
        raise ValueError("Label too long for the display")
    pen.text((364, 48), trial.label, paper, font=title, anchor="lt")
    pen.text((364, 90), f"{trial.fps} fps camera   /   16 kHz tone", muted, font=small, anchor="lt")
    pen.line((364, 115, 620, 115), "#33475d", 2)
    pen.text((364, 238), f"{sum(trial.late)} of 500 audio blocks late", muted, font=small, anchor="lt")
    pen.text((364, 271), "PLAYBACK", muted, font=small, anchor="lt")
    pen.text((20, 330), "AUDIO   /   20 ms per block", muted, font=small, anchor="lt")
    pen.text((465, 330), "On time", mint, font=small, anchor="lt")
    pen.text((620, 330), "Late = silent", coral, font=small, anchor="rt")
    for i, missed in enumerate(trial.late):
        pen.rectangle((20 + i * 6 // 5, 306, 19 + (i + 1) * 6 // 5, 316), coral if missed else mint)

    previous = 0
    for i, (missed, frame) in enumerate(zip(trial.late, trial.shown)):
        if frame != previous:
            with Image.open(BytesIO(trial.frames[frame - 1])) as received:
                canvas.paste(received, (20, 48))
            previous = frame
        current = canvas.copy()
        draw = ImageDraw.Draw(current)
        due = i * trial.fps // 50 + 1
        state = "Waiting" if frame == 0 else "Held" if frame < due else "Current"
        draw.text((364, 137), f"Frame {frame:03d} / {len(trial.frames):03d}", paper, font=medium, anchor="lt")
        draw.text((620, 137), state, mint if frame == due else coral, font=medium, anchor="rt")
        tone = "500 Hz" if i // 50 % 2 == 0 else "1000 Hz"
        draw.text((364, 188), "Late   /   Silence" if missed else tone,
                  coral if missed else mint, font=large, anchor="lt")
        draw.text((620, 266), f"{i / 50:05.2f} s", paper, font=medium, anchor="rt")
        x = 20 + i * 6 // 5
        draw.line((x, 301, x, 321), paper, 2)
        yield current.tobytes()


def export(trials, output):
    if output.suffix.lower() != ".mp4" or output.exists():
        raise ValueError("Choose a new .mp4 path")
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        pcm = Path(directory) / "playback.pcm"
        movie = Path(directory) / "playback.mp4"
        pcm.write_bytes(b"".join(trial.pcm for trial in trials))
        command = ["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                   "-s", "640x360", "-r", "50", "-i", "-",
                   "-f", "s16le", "-ar", "16000", "-ac", "1", "-i", str(pcm),
                   "-c:v", "libx264", "-preset", "veryfast", "-threads", "2", "-crf", "16",
                   "-pix_fmt", "yuv420p", "-af", "volume=0.4", "-c:a", "aac", "-b:a", "64k",
                   "-movflags", "+faststart", str(movie)]
        with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
            for number, trial in enumerate(trials, 1):
                for pixels in render(trial, number):
                    encoder.stdin.write(pixels)
            encoder.stdin.close()
            if encoder.wait():
                raise ValueError("FFmpeg encode failed")
        os.link(movie, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("first_trace", "first_capture", "second_trace", "second_capture", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        trials = [load(args.first_trace, args.first_capture), load(args.second_trace, args.second_capture)]
        export(trials, args.output)
        for trial in trials:
            seen = len(set(trial.shown) - {0})
            print(f"{trial.label} silent_ms={20 * sum(trial.late)} "
                  f"shown={seen}/{len(trial.frames)} blank_ms={20 * trial.shown.count(0)}")
    except (ValueError, OSError) as error:
        parser.error(str(error))
