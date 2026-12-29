#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
binary=$(mktemp "${TMPDIR:-/tmp}/esp-deadline.XXXXXXXX")
trap 'unlink "$binary"' EXIT
"${CXX:-c++}" -std=c++26 -Os -fno-exceptions -fno-rtti -Wall -Wextra -Werror test.cpp -o "$binary"

(cd .. && shasum -a 256 -c traces.sha256 > /dev/null)
awk -F '[= ]' '/^WAKE light / {print $6, $8, $10}' \
    ../results/{sense,iram}-{run,reverse}.txt | "$binary"

python3 -B test_replay.py
(cd results && shasum -a 256 -c SHA256SUMS)
elf=$(awk '$2==".build/sense/esp32s3/wake_deadline.elf" {print $1}' images.sha256)
for i in 1 2 3; do
    python3 -B replay.py "results/edge-$i.txt" --elf "$elf"
    python3 -B replay.py "results/mid-$i.txt" --elf "$elf" --mid
done
