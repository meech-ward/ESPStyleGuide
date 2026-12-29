#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
./host.sh
./simulation/check.sh
(cd results && shasum -a 256 -c SHA256SUMS)
python3 -B test_runs.py
./Cause/check.sh
