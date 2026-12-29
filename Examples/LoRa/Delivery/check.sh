#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p .build
binary=$(mktemp .build/test.XXXXXXXX)
trap 'unlink "$binary"' EXIT
flags=(-std=c++26 -O2 -Wall -Wextra -Werror -DNDEBUG -fno-exceptions -fno-rtti)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
fi
"${CXX:-c++}" "${flags[@]}" -I../../HaLow/Delivery test_command.cpp ../../HaLow/Delivery/delivery.cpp -o "$binary"
"$binary"
python3 -B test_source.py
python3 -B test_replay.py
python3 -B test_run.py
(cd results && shasum -a 256 -c SHA256SUMS)
shasum -a 256 -c additional.sha256
python3 -B test_results.py
python3 -B refusal.py results/c6-both refused
