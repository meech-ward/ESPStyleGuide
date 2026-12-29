#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
flags=(-std=c++26 -DNDEBUG -O2 -Wall -Wextra -Werror -fno-rtti -fno-exceptions)
if [[ ${SANITIZE:-0} == 1 ]]; then flags+=(-fsanitize=address,undefined -fno-omit-frame-pointer); fi
"${CXX:-c++}" "${flags[@]}" slots.cpp -o "$out/slots"
"$out/slots"
./CameraTest/check.sh
./SubscriberTest/check.sh
python3 -B test_viewer.py
python3 -B replay.py
python3 -B test_replay.py
python3 -B reconnect.py --replay results/reconnect.jsonl
python3 -B latency.py
