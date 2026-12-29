#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d "${TMPDIR:-/tmp}/https-sample.XXXXXXXX")
trap 'rm -rf "$out"' EXIT
set -- -std=c++26 -O2 -fno-exceptions -fno-rtti -Wall -Wextra -Werror
if [ "${SANITIZE:-0}" = 1 ]; then
    set -- "$@" -fsanitize=address,undefined -fno-omit-frame-pointer
fi
"${CXX:-c++}" "$@" check.cpp -o "$out/check"
"$out/check"
python3 -B test_server.py
python3 -B replay.py
python3 -B test_replay.py
