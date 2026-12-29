"""Extract only an observed delivery interval from private room, Pi and SQLite logs."""
import argparse
from contextlib import closing
import csv
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from replay import BOOT, COLUMNS, SAMPLE, SERVER, replay, require

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "Bench"))
from bench import JOURNAL, ROOM_ROW


def split(lines):
    boots = {}
    current = None
    for number, line in enumerate(lines, 1):
        if row := BOOT.fullmatch(line):
            current = row[1]
            require(current not in boots, "duplicate boot")
            boots[current] = [line]
            continue
        require(current is not None, "expected boot header first")
        require(JOURNAL.fullmatch(line) or ROOM_ROW.fullmatch(line) or
                line in ("TIME OK", "ROOM HTTP status=0 port=80", "WIFI source=ok", "WIFI drop=ESP_OK"),
                f"unrecognized room row {number}")
        boots[current].append("WIFI lease" if line.startswith("WIFI ip=") else line)
    require(boots, "missing capture")
    return boots


def extract(monitor, server, database, output, *, preload=None, verify=replay):
    require(not output.exists(), "choose a new output directory")
    boots = split(monitor.read_text(encoding="ascii").splitlines())
    final = next(reversed(boots))
    identities = set(boots)
    if preload is not None:
        require(preload not in boots, "preload must have its own boot")
        identities.add(preload)
    # A recovered head can drain before this boot's first new conversion.
    last = max((int(row[1]) for line in boots[final] if (row := SAMPLE.fullmatch(line))), default=0)

    def included(boot, seq):
        # The last boot can continue running after capture closes at depth zero.
        return boot in identities and (boot != final or seq <= last)

    with TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp)
        for i, rows in enumerate(boots.values(), 1):
            (stage / f"{i:02}.txt").write_text("\n".join(rows) + "\n", encoding="ascii")
        with (stage / "server.txt").open("w", encoding="ascii") as events:
            for line in server.read_text().splitlines():
                if row := SERVER.fullmatch(line):
                    if included(row[1], int(row[2])):
                        print(line, file=events)
                elif any(boot in line for boot in identities):
                    raise ValueError("unexpected receiver event for captured boot")
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db, \
                (stage / "readings.csv").open("w", newline="", encoding="ascii") as data:
            writer = csv.writer(data, lineterminator="\n")
            writer.writerow(COLUMNS)
            for row in db.execute("SELECT boot,sequence,time_ms,ppm,temp_mc,rh_milli FROM readings ORDER BY rowid"):
                if included(*row[:2]):
                    writer.writerow(row)
        report = verify(stage)
        output.mkdir()
        for path in stage.iterdir():
            path.rename(output / path.name)
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("monitor", "server", "database", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    result = extract(**vars(args))
    print(f"Verified {result['readings']} readings from {len(result['boots'])} boots")
