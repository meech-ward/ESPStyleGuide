#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
./host.sh
python3 -B Loopback/check.py
python3 -B NvsTest/replay.py
python3 -B NvsTest/Floor/replay.py
(cd results && shasum -a 256 -c SHA256SUMS)
python3 -B test_replay.py
python3 -B replay.py results/clean.txt --images results/images.json --outage 0
python3 -B replay.py results/faults.txt --images results/images.json --outage 15
python3 -B replay.py results/minute.txt --images results/images.json --outage 60
python3 -B replay.py results/capped.txt --images results/scan-images.json --outage 60
python3 -B replay.py results/capped2.txt --images results/scan-images.json --outage 60
python3 -B replay.py results/minute2.txt --images results/images.json --outage 60
