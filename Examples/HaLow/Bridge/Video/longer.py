"""Replay separate 30-second mixed trials, reversing the VLAN arguments for each pair."""
from pathlib import Path
import json

from replay import check, require


def trials(folder):
    paths = set()
    for condition, size, credits in (("sustained", 24, 8), ("bounded", 24, 1), ("lighter", 12, 8)):
        for direction in ("forward", "reverse"):
            path = folder / f"{condition}-{direction}.json"
            paths.add(path)
            data = json.loads(path.read_bytes())
            require((data["network"], data["seconds"], data["kib"], data["credits"], data["path"])
                    == ("ethernet", 30, size, credits, "shared"), "Incorrect trial configuration")
            result = check(data)
            require(result["commands"] == 600 and result["audio"]["blocks"] == 1500, "Wrong window")
            yield path.stem, result
    require(paths == set(folder.glob("*.json")), "Unexpected trial")


if __name__ == "__main__":
    print("case frames cmd_p95_us max_us over_100ms missing played_at_80ms max_gap_ms")
    for name, stats in trials(Path(__file__).parent / "longer"):
        cmd, audio = stats["command_us"], stats["audio"]
        playout = audio["playout_ms"]["80"]
        print(name, stats["accepted"], cmd["p95"], cmd["maximum"], cmd["over_100ms"],
              audio["missing"], playout["played"], playout["longest_gap_ms"])
