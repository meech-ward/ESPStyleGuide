#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d "${TMPDIR:-/tmp}/socket-client.XXXXXXXX")
trap 'rm -rf "$out"' EXIT
set -- -std=c++26 -Wall -Wextra -Werror -O2 -fno-exceptions -fno-rtti -Icomponents/outbound/include
if [ "${SANITIZE:-0}" = 1 ]; then
    set -- "$@" -fsanitize=address,undefined -fno-omit-frame-pointer
fi
"${CXX:-c++}" "$@" check.cpp -o "$out/check"
"$out/check"
"${CXX:-c++}" "$@" -ITransportTest/Fakes -I../components/bench_wifi TransportTest/check.cpp components/outbound/outbound.cpp -o "$out/transport"
"$out/transport" > "$out/report"
grep -F 'SocketClient transport checks passed.' "$out/report"
python3 -B test_peer.py
python3 -B test_soak.py
python3 -B replay_soak.py
python3 -B replay.py
python3 -B test_replay.py
