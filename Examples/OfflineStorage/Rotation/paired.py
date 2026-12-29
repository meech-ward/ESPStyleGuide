"""Give each matched append window one vote and check sensitivity to clock tolerance."""
import argparse
from collections import Counter
from pathlib import Path
from statistics import median
from zipfile import ZipFile

import study
from Delivery import packet
from Delivery.replay import require

HERE = Path(__file__).resolve().parent
PPM = 1000


def direction(changes):
    higher = sum(d > 0 for d in changes)
    lower = sum(d < 0 for d in changes)
    return (f"higher/equal/lower={higher}/{changes.count(0)}/{lower} "
            f"median={median(changes):+.2f} range={min(changes):+.2f}..{max(changes):+.2f}")


def contrast(pairs):
    """Fail on an empty partner. Skipping independently would shift later pairs."""
    medians, peaks = [], []
    pooled = [[], []]
    rows = []
    for pair in pairs:
        for window in pair:
            require(window.calls, f"no calls for append {window.sequence}")
        a, b = ([c.rtt for c, _ in window.calls] for window in pair)
        pooled[0].extend(a)
        pooled[1].extend(b)
        medians.append(median(a) - median(b))
        peak_a, peak_b = max(a), max(b)
        peaks.append(peak_a - peak_b)

        # Tied maxima can have different overlap labels. Retain every label.
        labels = sorted({state for c, state in pair[0].calls if c.rtt == peak_a})
        count = f"{len(a)}/{len(b)}"
        rows.append(f"{pair[0].sequence:3}/{pair[1].sequence:<3}  {count:>5}  "
                    f"{median(a):8.1f} {median(b):8.1f} {medians[-1]:+8.1f}   "
                    f"{peak_a:6} {peak_b:6} {peaks[-1]:+7}  {','.join(labels)}")
    first, later = map(median, pooled)
    return [f"pooled medians {first:.1f} {later:.1f} difference={first-later:+.1f}",
            f"paired medians {direction(medians)}", f"paired peaks   {direction(peaks)}",
            "seqs     calls   median R median C    delta   peak R peak C   delta  peak R overlap", *rows]


def classifications(pairs):
    return {(w.sequence, call): label for pair in pairs for w in pair for call, label in w.calls}


def sensitivity(ppm, pairs, baseline):
    # Equal totals can conceal a different selection or opposing label changes.
    current = classifications(pairs)
    changed = sum(current[key] != baseline[key] for key in current.keys() & baseline.keys())
    counts = []
    for side in zip(*pairs):
        labels = Counter(label for w in side for _, label in w.calls)
        counts.append(f"{labels['overlap']}/{labels['uncertain']}/{labels['outside']}")
    width = max(w.uncertainty for pair in pairs for w in pair)
    return (f"{ppm:5} ppm  {counts[0]:>9}  {counts[1]:>9}  width={width:5}  "
            f"added={len(current.keys() - baseline.keys())} removed={len(baseline.keys() - current.keys())} "
            f"relabeled={changed}")


def report(run):
    lines = [f"boot={run.boot} source_sha256={run.digest}",
             f"RTT in us at {PPM} ppm. R = rotation. C = control. Differences are R minus C."]
    for name, (calls, stamps) in run.clients.items():
        samples = {ppm: study.windows(run.intervals, run.rotations, calls, stamps, ppm)
                   for ppm in (100, PPM, 10_000)}
        baseline = classifications(samples[PPM])
        lines.extend(["", name, *contrast(samples[PPM]),
                      "Counts R then C (overlap/uncertain/outside), widest boundary in us, changes vs 1000 ppm"])
        lines.extend(sensitivity(ppm, pairs, baseline) for ppm, pairs in samples.items())
    return "\n".join(lines) + "\n"


def replay():
    with ZipFile(HERE.parent / "Backlog/results/trial.zip") as source:
        monitor = source.read("01.txt")
    return packet.replay(HERE / "results/clients.zip", study.FILES,
                         lambda folder: report(study.observe(folder, monitor)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare with the recorded table")
    args = parser.parse_args()
    text = replay()
    if args.check:
        require(text == (HERE / "paired.txt").read_text(), "matched window report differs")
        print("Verified paired client windows and clock sensitivity.")
    else:
        print(text, end="")
