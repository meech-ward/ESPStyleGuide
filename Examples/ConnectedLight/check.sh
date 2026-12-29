#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/light.XXXXXXXX")
trap 'rm -f "$tmp/check"; rmdir "$tmp"' EXIT
set -- -std=c++26 -O2 -fno-rtti -fno-exceptions -Wall -Wextra -Werror
if [[ ${SANITIZE:-0} == 1 ]]; then
    set -- "$@" -fsanitize=address,undefined -fno-omit-frame-pointer
fi
"${CXX:-c++}" "$@" check.cpp -o "$tmp/check"
"$tmp/check"
"${CXX:-c++}" "$@" -I../SocketClient/components/outbound/include sign_check.cpp -o "$tmp/check"
"$tmp/check"
./Grants/check.sh
./DeviceTest/check.sh
python3 -B replay.py
python3 -B test_replay.py
python3 -B replay_interrupt.py
python3 -B Bench/mock.py
python3 -B Bench/replay.py
python3 -B Bench/test_replay.py
python3 -B Bench/pressure_replay.py
python3 -B Bench/test_pressure.py
python3 -B Bench/LongBle/replay.py
python3 -B Bench/LongBle/test_trial.py
