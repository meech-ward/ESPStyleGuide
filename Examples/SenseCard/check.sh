#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p .build
binary=$(mktemp .build/host.XXXXXXXX)
trap 'unlink "$binary"' EXIT
set -- -std=c++26 -O2 -UNDEBUG -fno-exceptions -fno-rtti -Wall -Wextra -Werror
if [ "${SANITIZE:-0}" = 1 ]; then
    set -- "$@" -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer
fi
"${CXX:-c++}" "$@" -ITests/Fakes check.cpp -o "$binary"
"$binary"
python3 -B test_report.py
