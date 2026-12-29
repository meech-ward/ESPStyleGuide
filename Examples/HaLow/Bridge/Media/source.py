"""Generate an original audiovisual clock for a link test. No camera or microphone.

python3 source.py reference.mp4
Requires Pillow, NumPy, FFmpeg with libx264 and either Avenir Next + Menlo or
DejaVu Sans Bold + DejaVu Sans Mono. A beacon and a note start every 15 frames.
"""
import argparse
from math import cos, sin, tau
from pathlib import Path
import random
import subprocess
import tempfile
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H = 960, 540
FPS, RATE, SECONDS = 30, 48000, 12
FRAMES = SECONDS * FPS


def soundtrack(path):
    """Six bars at 120 bpm. All parts use the same half-second clock as the mast."""
    mix = np.zeros((RATE * SECONDS, 2))
    rng = np.random.default_rng(115)

    def add(at, samples, pan=0):
        start = round(at * RATE)
        dest = mix[start:start + len(samples)]
        dest += samples[:len(dest), None] * np.sqrt([1 - pan, 1 + pan])

    def note(at, pitch, level, decay, pan=0, attack=.005):
        t = np.arange(int(4 * decay * RATE)) / RATE
        x = tau * 440 * 2 ** ((pitch - 69) / 12) * t
        env = (1 - np.exp(-t / attack)) * np.exp(-t / decay)
        harmonics = .24 * np.sin(2 * x) + .125 * np.sin(3.003 * x)
        audio = level * env * (np.sin(x) + harmonics * np.exp(-6 * t))
        audio[-480:] *= np.linspace(1, 0, 480)
        add(at, audio, pan)
        add(at + .375, audio * .17, -pan)

    chords = [(38, 54, 57, 61, 64), (33, 52, 56, 59, 61), (35, 50, 54, 57, 61),
              (30, 49, 52, 57, 61), (31, 50, 54, 57, 59), (33, 52, 57, 59, 62)]
    melody = [69, 73, 76, 73, 71, 68, 64, 69, 66, 69, 73, 78,
              76, 73, 69, 64, 67, 71, 74, 78, 76, 71, 69, 62]
    for bar, chord in enumerate(chords):
        note(2 * bar, chord[0], .24, .91, attack=.021)
        for i, pitch in enumerate(chord[1:]):
            note(2 * bar + .026 * i, pitch, .084, 1.14, .27 * (i - 1.5), .1)
    for beat, pitch in enumerate(melody):
        at = beat / 2
        note(at, pitch, .21 if beat % 2 == 0 else .15, .365, .22 * sin(beat))
        t = np.arange(RATE // 4) / RATE
        add(at, .24 * np.sin(tau * (55 * t + 1.4 * (1 - np.exp(-52 * t)))) * np.exp(-24 * t))
        noise = np.diff(rng.normal(size=len(t) + 1))
        add(at + .25, .023 * noise * np.exp(-64 * t), .34)
    mix *= .76 / np.max(np.abs(mix))
    mix[-RATE // 2:] *= np.linspace(1, 0, RATE // 2)[:, None]
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((2, 2, RATE, 0, 'NONE', ''))
        stream.writeframes((32767 * mix).astype('<i2').tobytes())


def font(size, mono=False):
    try:
        return ImageFont.truetype('/System/Library/Fonts/' + ('Menlo' if mono else 'Avenir Next') + '.ttc',
                                  size * 2, index=int(mono))
    except OSError:
        return ImageFont.truetype('DejaVuSansMono.ttf' if mono else 'DejaVuSans-Bold.ttf', size * 2)


def sky():
    y, x = np.ogrid[:2 * H, :2 * W]
    stops = [(0, 21, 31, 76), (108, 81, 60, 128), (209, 202, 93, 131),
             (298, 253, 148, 104), (380, 255, 207, 147)]
    pos, *channels = zip(*stops)
    values = np.stack([np.interp(y / 2, pos, c) for c in channels], -1)
    distance = ((x / 2 - 617) ** 2 + (y / 2 - 232) ** 2)
    color = values + np.exp(-distance / 39000)[:, :, None] * [95, 51, 2]
    color += np.exp(-distance / 5000)[:, :, None] * [60, 33, 30]
    color[distance < 55 ** 2] = (255, 234, 171)
    return Image.fromarray(np.minimum(color, 255).astype('uint8'))


def ridge(seed, speed, baseline, peak, color, tree):
    """Pre-render a long mountain silhouette for a constant-speed camera pan."""
    width = W + speed * SECONDS + 2
    canvas = Image.new('RGBA', (2 * width, 2 * H))
    draw = ImageDraw.Draw(canvas)
    rng = np.random.default_rng(seed)
    x = np.arange(width)
    y = np.full(width, float(baseline))
    for scale, depth in [(170, peak), (70, 26), (24, 10), (6, 4), (2, 2)]:
        anchors = np.arange(0, width + scale, scale)
        y += np.interp(x, anchors, rng.uniform(-depth, depth, len(anchors)))
    y = y.astype(int)
    draw.polygon([(2 * i, 2 * h) for i, h in enumerate(y)] + [(2 * width, 2 * H), (0, 2 * H)], color)
    if tree:
        for i in range(0, width, max(2, tree // 6)):
            size = int(rng.uniform(.3, 1.2) * tree)
            top = int(y[i] - size)
            for f in range(4):
                r = int(size * (.15 + .065 * f))
                b = 2 * top + int(size * (.62 + .52 * f))
                draw.polygon([(i * 2, 2 * top + int(size * .39 * f)), (i * 2 + r, b), (i * 2 - r, b)], color)
    return canvas, speed


def frames():
    background = sky()
    layers = [ridge(11, 4, 278, 49, '#bf627a', 0), ridge(82, 8, 314, 54, '#854573', 0),
              ridge(44, 16, 345, 40, '#483266', 10), ridge(41, 28, 402, 35, '#26224c', 26),
              ridge(111, 57, 460, 28, '#101832', 64)]
    title, label, counter = font(49), font(13, True), font(25, True)
    rng = random.Random(4)
    stars = [(rng.randrange(2 * W), rng.randrange(290), rng.random()) for _ in range(84)]
    pale, mint, gold = '#fff8ed', '#6affda', '#ffd584'
    for n in range(FRAMES):
        t, phase = n / FPS, (n % 15) / 15
        img = background.copy()
        pen = ImageDraw.Draw(img, 'RGBA')
        for x, y, p in stars:
            a = int(110 + 75 * sin(t * 2 + 6 * p))
            pen.ellipse((x, y, x + 3, y + 3), (255, 230, 203, a))
        for b in range(5):
            x = 832 + 80 * t - 33 * abs(b - 2)
            y = 410 + 26 * b - 13 * t + 12 * sin(.7 * t + b)
            lift = 7 * sin(9 * t + b)
            pen.line([(x - 14, y - lift), (x, y + 4), (x + 14, y - lift)], '#43244d', 3)
        for layer, speed in layers:
            a = -round(2 * speed * t)
            img.paste(layer, (a, 0), layer)
        # A broadcasting mast on a near ridge. One expanding wave per note.
        x = 506 - round(11 * t)
        y = 401
        pen.polygon([(0, 725), (x - 150, 694), (x, 656), (x + 130, 695),
                     (945, 849), (1200, 913), (1920, 847), (1920, 1080), (0, 1080)], '#101832')
        for i in range(8):
            v, w = 5 + 5 * i, 10 + 5 * i
            h = y + i * 34
            for side in (-1, 1):
                pen.line([(x + side * v, h), (x + side * w, h + 34)], '#151936', 6)
                pen.line([(x + side * v, h), (x - side * w, h + 34)], '#151936', 3)
            if i in (1, 3):
                pen.line((x - 25, h, x + 25, h), '#151936', 5)
        for j in range(3):
            u = (j + phase) / 3
            r = 19 + 158 * u
            pen.ellipse((x-r, y-r, x+r, y+r), outline=(255, 246, 189, int(243 * (1-u))), width=4)
        r = 16 + 21 * (1 - phase) ** 3
        pen.ellipse((x-r, y-r, x+r, y+r), (255, 220, 112, 66))
        pen.ellipse((x-10, y-10, x+10, y+10), gold)
        pen.text((86, 72), 'HaLow', font=title, fill=pale, anchor='lt')
        pen.text((92, 194), 'AUDIO + VIDEO', font=label, fill=mint, anchor='lt')
        pen.text((1828, 85), f'{n // FPS:02d}:{n % FPS:02d}', font=counter, fill=pale, anchor='rt')
        pen.text((1828, 150), 'SEC / FRAME', font=label, fill=gold, anchor='rt')
        pen.text((92, 926), f'FRAME {n:03d} / 359', font=label, fill=pale, anchor='lt')
        pen.text((1828, 926), '30 FPS    48 kHz', font=label, fill=pale, anchor='rt')
        pen.line((92, 995, 1828, 995), '#474866', 3)
        cursor = 92 + round(1736 * n / (FRAMES - 1))
        pen.line((92, 995, cursor, 995), mint, 4)
        for b in range(25):
            x = 92 + round(1736 * b / 24)
            pen.line((x, 995, x, 995 - (17 if b % 2 == 0 else 9)), mint if x <= cursor else '#777992', 3)
        pen.ellipse((cursor - 9, 986, cursor + 9, 1004), mint)
        yield img.resize((W, H), Image.Resampling.BICUBIC)


def render(output):
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        wav = Path(scratch) / 'score.wav'
        soundtrack(wav)
        command = ['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                   '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-', '-i', str(wav),
                   '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '14', '-pix_fmt', 'yuv420p',
                   '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', str(output)]
        with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
            for frame in frames():
                encoder.stdin.write(frame.tobytes())
            encoder.stdin.close()
            if encoder.wait():
                raise RuntimeError("Video encoding failed")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    render(parser.parse_args().output)
