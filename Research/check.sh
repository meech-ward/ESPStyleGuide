#!/usr/bin/env bash
# Host probes only. No ESP-IDF checkout, serial ports or wireless peripherals.
set -euo pipefail
cd "$(dirname "$0")"
scratch=$(mktemp -d "${TMPDIR:-/tmp}/research.XXXXXXXX")
trap 'rm -r "$scratch"' EXIT
flags=(-std=c++26 -Wall -Wextra -Werror -fno-exceptions -fno-rtti -O2)
probe() {
    "${CXX:-c++}" "${flags[@]}" "$@" -o "$scratch/probe"
    "$scratch/probe"
}
./Modern/check.sh
./Latest/check.sh
./Viewer/check.sh
probe LongRead/host.cpp
probe -pthread Reconcile/check.cpp
probe -IWarning/app -DJSON_CAPACITY=320 Warning/format.cpp
probe -IWarning/app-debounce -DJSON_CAPACITY=384 -DTWO_READINGS Warning/format.cpp
python3 -B Board/test_analyze.py
python3 -B Board/analyze.py --runs 3 Board/results-{size,selective,speed}.txt
