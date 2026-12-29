#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
binary=$(mktemp "${TMPDIR:-/tmp}/air-ble.XXXXXXXX")
trap 'unlink "$binary"' EXIT
"${CXX:-c++}" -std=c++26 -Wall -Wextra -Werror -O2 -fno-rtti -fno-exceptions check.cpp -o "$binary"
"$binary"
./CentralTest/check.sh
python3 -B replay.py
python3 -B replay_stop.py
python3 -B test_replay.py
