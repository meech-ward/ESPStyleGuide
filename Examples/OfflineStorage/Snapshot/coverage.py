"""Verify a closed archive against one consecutive run and summarize acquisition uptime."""
import argparse
import json
from pathlib import Path
import sqlite3
from statistics import median

from archive import ca_digest, decode, require, verify


def coverage(csv, database, expected, ca=None):
    raw = csv.read_bytes()
    digest = verify(database, raw)
    if ca is not None:
        require(ca_digest(ca) == digest, "Expected the original public CA")
    rows = list(decode(raw, digest))
    require(len(rows) == expected and expected >= 2, "Expected the known queue depth and at least two rows")
    intervals = []
    for before, after in zip(rows, rows[1:]):
        _, _, boot, sequence, ms, *_ = before
        require(after[2] == boot, "A single uptime span requires one boot")
        require(after[3] == sequence + 1, "Sequence gap in captured interval")
        require(after[4] > ms, "Expected increasing acquisition times")
        intervals.append(after[4] - ms)
    span = rows[-1][4] - rows[0][4]
    return dict(verified=len(rows), first_sequence=rows[0][3], last_sequence=rows[-1][3],
                span_ms=span, intervals=len(intervals), min_ms=min(intervals), median_ms=median(intervals),
                mean_ms=round(span / len(intervals), 2), max_ms=max(intervals))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("database", type=Path)
    parser.add_argument("--expect", type=int, required=True, help="independently known number of pending records")
    parser.add_argument("--ca", type=Path, help="check the original public CA against the archive")
    args = parser.parse_args()
    try:
        print(json.dumps(coverage(args.csv, args.database, args.expect, args.ca), indent=2))
    except (OSError, ValueError, sqlite3.Error) as error:
        raise SystemExit(f"Could not verify the run. {error}")
