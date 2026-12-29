#!/bin/sh
set -eu
cd "$(dirname "$0")"
binary=$(mktemp "${TMPDIR:-/tmp}/esp-control-wifi.XXXXXXXX")
trap 'unlink "$binary"' EXIT
"${CXX:-c++}" -std=c++26 -pthread -O2 -fno-exceptions -fno-rtti \
    -Wall -Wextra -Werror check.cpp -o "$binary"
"$binary"
python3 -B -W error - <<'PY'
from exercise import commit, fields, masked, require
from pathlib import Path
from tempfile import TemporaryDirectory
frame = masked("SET 1 0")
require(frame[:2] == bytes([0x81, 0x87]), frame)
mask = frame[2:6]
require(bytes(b ^ mask[i%4] for i,b in enumerate(frame[6:])) == b"SET 1 0", "mask")
item = fields("ITEM seq=1 ppm=500 temp_mc=25000 rh_milli=42000 time_ms=100", "ITEM")
with TemporaryDirectory() as directory:
    path = Path(directory) / "trial.sqlite"
    for boot, sample, status in (
        ("a", item, "inserted"), ("a", item, "duplicate"),
        ("a", dict(item, ppm="900"), "conflict"), ("a", item, "duplicate"),
        ("b", item, "inserted"), ("a", dict(item, seq="2"), "inserted")):
        require(commit(path, boot, sample) == status, status)
print("Control Wi-Fi receiver passed. Masking and SQLite retries.")
PY
python3 -B replay.py
python3 -B test_replay.py
python3 -B test_hold.py
python3 -B test_receipt.py
