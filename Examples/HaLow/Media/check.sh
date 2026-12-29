#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
(cd results && shasum -a 256 -c SHA256SUMS)
./tests/camera/check.sh
./tests/check.sh
./tests/udp/check.sh
python3 -B test_replay.py
if python3 -B -c 'import PIL' 2>/dev/null; then
    python3 -B test_clip.py
    python3 -B test_playout.py
else
    echo "Pillow unavailable, skipping optional clip checks"
fi
