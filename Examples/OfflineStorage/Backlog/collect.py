"""Use the verified preload result to include its boot in the delivery export."""
import argparse
from pathlib import Path
import sys

from report import parse_preload, report

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Delivery"))
from export import extract


def collect(preload, monitor, server, database, output):
    rows = preload.read_text(encoding="ascii").splitlines()
    seed = parse_preload(rows)["boot"]

    def verify(stage):
        (stage / "preload.txt").write_text("\n".join(rows) + "\n", encoding="ascii")
        return report(stage, seed)

    extract(monitor, server, database, output, preload=seed, verify=verify)
    return seed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("preload", "monitor", "server", "database", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(f"Verified full drain. Replay with --seed {collect(**vars(args))}")
