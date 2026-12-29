"""Recompute the two passes from the archived raw timing rows."""
import json
from pathlib import Path

from replay import check, require


def matrix(folder):
    paths = set()
    for prefix in ("v", "mix"):
        for kib, credits, path in [(0, 8, "shared"), (12, 8, "shared"), (24, 8, "shared"),
                                   (40, 8, "shared"), (40, 8, "split"),
                                   (40, 1, "shared"), (40, 1, "split")]:
            if prefix == "mix" and kib == 0:
                continue
            for batch in "ab":
                name = f"{prefix}-{batch}-{kib}-{credits}-{path}"
                source = folder / (name + ".json")
                paths.add(source)
                trace = json.loads(source.read_bytes())
                require((trace["network"], trace["seconds"], trace["kib"], trace["credits"], trace["path"])
                        == ("ethernet", 8, kib, credits, path), "Capture in wrong cell")
                require(("audio" in trace) == (prefix == "mix"), "Wrong traffic mix")
                yield name, check(trace)
    require(paths == set(folder.glob("*.json")), "Unexpected capture")


if __name__ == "__main__":
    print("capture frames command_p95_us max_us over_100ms audio_missing played_20/40/80/160")
    for name, stats in matrix(Path(__file__).parent / "results"):
        cmd = stats["command_us"]
        audio = stats.get("audio")
        print(name, stats["accepted"], cmd["p95"], cmd["maximum"], cmd["over_100ms"],
              audio["missing"] if audio else "-",
              "/".join(str(v["played"]) for v in audio["playout_ms"].values()) if audio else "-")
