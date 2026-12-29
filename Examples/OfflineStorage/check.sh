#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ $# -gt 1 || ( $# == 1 && $1 != --littlefs ) ]]; then
    echo "Usage: ./check.sh [--littlefs]" >&2
    exit 2
fi
binary=$(mktemp "${TMPDIR:-/tmp}/offline-ram.XXXXXXXX")
trap 'unlink "$binary"' EXIT
flags=(-std=c++26 -O2 -Wall -Wextra -Werror -fno-exceptions -fno-rtti)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
fi
"${CXX:-c++}" "${flags[@]}" -ICommon Ram/check.cpp -o "$binary"
"$binary"
./FlashRing/check.sh
./Restart/check.sh
python3 -B -m unittest discover -s Restart -p 'test_*.py'
./Preload/check.sh
./Snapshot/check.sh
if [[ ${1:-} == --littlefs ]]; then
    ./LittleFs/check.sh
fi
python3 -B Pacing/test_report.py
for trial in Restart Pacing; do
    elf=$(sed -n 's/^  ELF sha256=//p' "$trial/results/images.txt")
    python3 -B "$trial/report.py" "$trial/results/capture.txt" --elf "$elf" --check "$trial/results/expected.json"
done
python3 -B Comparison/test_report.py
python3 -B Comparison/report.py
python3 -B Comparison/report.py Comparison/retest
python3 -B Delivery/test_replay.py
python3 -B Delivery/test_long.py
python3 -B Delivery/suite.py
python3 -B Delivery/views.py
./Burst/check.sh
python3 -B Repair/test_repair.py
python3 -B Repair/check.py Repair/results --check Repair/results/expected.json
python3 -B -m unittest discover -s Rotation -p 'test_*.py'
python3 -B -m unittest discover -s Backlog -p 'test_*.py'
python3 -B Backlog/trial.py Backlog/results/trial.zip --images Backlog/results/images.txt --check Backlog/results/expected.json
python3 -B Backlog/explore.py
python3 -B Rotation/study.py Rotation/results/clients.zip --backlog Backlog/results/trial.zip --check Rotation/results/expected.json
python3 -B Rotation/paired.py --check
python3 -B -m unittest discover -s Endurance -p 'test_*.py'
python3 -B Endurance/trial.py Endurance/results/trial.zip --check Endurance/results/expected.json
python3 -B Endurance/trends.py Endurance/results/trial.zip --check Endurance/results/trends.json
python3 -B Endurance/explore.py
