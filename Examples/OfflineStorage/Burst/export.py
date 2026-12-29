"""Export the six sample fields of a private, completed Burst database."""
import argparse
from contextlib import closing
import csv
from pathlib import Path
import sqlite3
import sys


def export(path, stream):
    fields = "boot,sequence,time_ms,ppm,temp_mc,rh_milli"
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("Failed SQLite check")
        rows = db.execute(f"SELECT {fields} FROM readings ORDER BY rowid").fetchall()
    if len(rows) != 192:
        raise ValueError("Use the completed, single-trial database")
    output = csv.writer(stream, lineterminator="\n")
    output.writerow(fields.split(","))
    output.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    export(parser.parse_args().database, sys.stdout)
