#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
scratch=$(mktemp -d)
trap 'rm -f "$scratch"/{ap.o,station.o,fixture}; rmdir "$scratch"' EXIT
compiler=("${CXX:-c++}" -std=c++26 -O2 -Wall -Wextra -Werror -fno-exceptions -fno-rtti -I. -pthread)
if [[ ${SANITIZE:-0} == 1 ]]; then
    compiler+=(-fsanitize=address,undefined -fno-omit-frame-pointer)
fi
"${compiler[@]}" -DCONFIG_HALOW_AP_MODE=1 -c ../stream.cpp -o "$scratch/ap.o"
"${compiler[@]}" -c ../stream.cpp -o "$scratch/station.o"
"${compiler[@]}" fixture.cpp "$scratch"/{ap.o,station.o} -lz -o "$scratch/fixture"
python3 -B test_stream.py "$scratch/fixture"
