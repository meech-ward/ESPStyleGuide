#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p .build
binary=$(mktemp "$PWD/.build/check.XXXXXXXX")
trap 'unlink "$binary"' EXIT
set -- -std=c++26 -O2 -DNDEBUG -Wall -Wextra -Werror -fno-exceptions -fno-rtti
if [[ ${SANITIZE:-0} == 1 ]]; then
    set -- "$@" -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer
fi
"${CXX:-c++}" "$@" -DROOM_DESTINATION=0x456789abcdef0123ULL \
    -Imain -I../FlashRing/Tests -I../FlashRing -I../Common \
    Tests/check.cpp ../FlashRing/flash_ring.cpp -o "$binary"
"$binary"
