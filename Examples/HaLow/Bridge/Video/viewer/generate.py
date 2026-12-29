"""Refresh just the compact data in index.html. The page itself is the template."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(1, str(HERE.parent))
from replay import PERIOD, PHASE, require
from report import matrix

PAGE = HERE / "index.html"
RESULTS = HERE.parent / "results"
DEADLINES = (25, 50, 100, 250, 500)
DELAYS = (20, 40, 80, 160)


def late_commands(commands, deadline):
    return sum(peer - seq * PERIOD - PHASE > deadline * 1000 for seq, _, peer, _ in commands)


def summary(folder=RESULTS):
    runs = {}
    for name, stats in matrix(folder):
        trace = json.loads((folder / f"{name}.json").read_bytes())
        missed = {ms: late_commands(trace["commands"], ms) for ms in DEADLINES}
        age = stats["command_us"]
        require(stats["commands"] == 160 and missed[100] == age["over_100ms"], "Command mismatch")
        row = dict(frames=stats["accepted"], p95=f"{age['p95'] / 1000:.1f}", missed=missed)
        if "audio" in stats:
            audio = stats["audio"]
            require(audio["blocks"] == 400, "Unexpected audio duration")
            row["missing"] = audio["missing"]
            row["played"] = {}
            for delay in DELAYS:
                outcome = audio["playout_ms"][str(delay)]
                require(outcome["played"] + outcome["late"] + audio["missing"] == 400,
                        "Audio counts disagree")
                row["played"][delay] = outcome["played"]
        runs[name] = row
    return runs


def refresh(html):
    start = '<script type="application/json" id="runs">'
    require(html.count(start) == 1, "Expected one data block")
    before, _, body = html.partition(start)
    _, close, after = body.partition("</script>")
    require(close, "Unclosed data block")
    lines = [json.dumps(name) + ":" + json.dumps(row, separators=(",", ":"))
             for name, row in summary().items()]
    return before + start + "\n{\n" + ",\n".join(lines) + "\n}\n" + close + after


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    current = PAGE.read_text(encoding="utf-8")
    updated = refresh(current)
    if args.check:
        if current != updated:
            sys.exit("Stale viewer. Run python3 -B generate.py in the viewer folder.")
        print("Viewer matches both passes of all 13 configurations.")
    else:
        PAGE.write_text(updated, encoding="utf-8")
