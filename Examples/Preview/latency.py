"""Plot the healthy viewer's actual replies during stalls, one row per run."""
import math
import sys

from replay import RESULTS, by, check, read


def chart():
    rows = ['''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 490" role="img" aria-labelledby="title desc">
<title id="title">Healthy viewer latency while the second viewer stops reading</title>
<desc id="desc">Each dot is a timed request on the Sense. With a 150 ms send budget, the three maxima were 182, 132 and 113 ms. With 50 ms they were 98, 83 and 78 ms.</desc>
<style>
text {font: 16px system-ui, sans-serif; fill: #1c3345; font-variant-numeric: tabular-nums}
.title {font-size: 24px; font-weight: 650}
.muted {font-size: 15px; fill: #455f70}
.head {font-size: 15px; font-weight: 650}
</style>
<rect width="1000" height="490" rx="16" fill="#f5f8fa"/>
<text x="30" y="41" class="title">How long did the healthy viewer wait?</text>
<text x="30" y="72" class="muted">Each dot represents one completed request while the second viewer stopped reading.</text>
<text x="30" y="116" class="head">Send budget</text>
<text x="150" y="116" class="head">Run</text>
<text x="825" y="116" class="head" text-anchor="end">Calls</text>
<text x="900" y="116" class="head" text-anchor="end">p95</text>
<text x="970" y="116" class="head" text-anchor="end">Max</text>
<path d="M30 285H970" stroke="#becfd9"/>''']
    for tick in range(0, 201, 50):
        x = 221 + tick * 2.5
        rows.append(f'<path d="M{x} 130V438" stroke="#d1dee5"/>')
        rows.append(f'<text x="{x}" y="116" text-anchor="middle" class="muted">{tick} ms</text>')
    for group, (budget, profile, ink) in enumerate([(150, "shared", "#b1460b"), (50, "fast", "#006d67")]):
        center = 202 + group * 164
        rows.append(f'<text x="30" y="{center+6}" class="head" style="fill:{ink}">{budget} ms</text>')
        for i in range(1, 4):
            source = read(RESULTS / f"{profile}{i}.jsonl")
            times = sorted(r["dt"] for r in by(source, phase="stall", who="primary"))
            check(times[-1] <= 200, "increase axis limit")
            y = center + (i - 2) * 48
            rows.append(f'<g fill="{ink}"><text x="160" y="{y+5}">{i}</text>')
            for j, time in enumerate(times):
                # Stagger nearby points vertically. Only the x coordinate encodes time.
                cy = y + (j % 5 - 2) * 5
                rows.append(f'<circle cx="{221 + time * 2.5:.1f}" cy="{cy}" r="3.7" opacity=".78"/>')
            for x, value in [(825, len(times)), (900, times[math.ceil(len(times) * .95) - 1]), (970, times[-1])]:
                rows.append(f'<text x="{x}" y="{y+5}" text-anchor="end">{value}</text>')
            rows.append('</g>')
    rows.append('''<text x="30" y="467" class="muted">Round trip in milliseconds · Shared buffer · Three stalls per run · XIAO ESP32-S3 Sense</text>
</svg>''')
    return "\n".join(rows) + "\n"


if __name__ == "__main__":
    path = RESULTS / "latency.svg"
    if sys.argv[1:] == ["--write"]:
        path.write_text(chart())
    else:
        check(path.read_text() == chart(), "regenerate results/latency.svg with latency.py --write")
