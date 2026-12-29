"""Rebuild the public chart data only after replaying the full three-board capture."""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile

from report import SAMPLE, STORE, require
from trial import FILES, packet, verify


HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
PAGE = HERE / "explore.html"
START = '<script id="measurements" type="application/json">'
END = "</script>"


def series(rows, capacity, observed):
    # Group storage events after a conversion until the next USB conversion
    # marker. These are bins in print order. Releases have no device timestamp.
    total = old = capacity
    last_old = None
    bins = []
    for row in rows:
        if sample := SAMPLE.fullmatch(row):
            if bins:
                bins[-1].extend([old, total - old])
            require(int(sample[1]) == len(bins) + 1, "Unexpected conversion number")
            bins.append([int(sample[2])])
        elif event := STORE.fullmatch(row):
            require(bins, "An event preceded the first conversion")
            if event[1] == "released":
                old = max(0, old - 1)
            total = int(event[4])
            require(total >= old, "Old records lost")
            if not old and last_old is None:
                last_old = (len(bins), total)
    require(len(bins) == observed and bins and not total, "Incomplete trace")
    bins[-1].extend([old, total - old])
    require(last_old == (619, 607), "Recheck the last preloaded release annotation")
    require(next(i for i, (_, a, b) in enumerate(bins, 1) if not a + b) == 728,
            "Recheck the first empty annotation")
    return bins


def measurements():
    path = RESULTS / "trial.zip"
    images = (RESULTS / "images.txt").read_text()
    report = packet.replay(path, FILES, lambda folder: verify(folder, images))
    require(report == json.loads((RESULTS / "expected.json").read_text()), "Trial changed")
    with ZipFile(path) as source:
        rows = source.read("01.txt").decode("ascii").splitlines()
    bins = series(rows, report["synthetic"], report["live_conversions"])
    rejected = report["display"]["live_despite_rejection"]
    require(rejected == list(range(1, report["live_rejected"] + 1)), "Unexpected rejected range")
    require(report["display"]["views"]["distinct_live"] == len(bins), "Missing display values")
    require(len(bins) == 734 and len(rejected) == 12 and report["synthetic"] == 3969,
            "Check the chart against the intended run")
    return dict(bins=bins, capacity=report["synthetic"], rejected=len(rejected),
                span=report["span_ms"], oldReleaseSpan=report["release_ms"]["first_to_last_seed"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="replace only the measured series in the HTML")
    args = parser.parse_args()
    data = measurements()
    page = PAGE.read_text()
    prefix, block = page.split(START)
    previous, suffix = block.split(END, 1)
    encoded = json.dumps(data, separators=(",", ":"))
    if args.refresh:
        PAGE.write_text(prefix + START + encoded + END + suffix)
    else:
        require(previous == encoded, "Rebuild chart with --refresh and recheck its annotations")
    print("Verified the storage history after each of the 734 conversions.")
