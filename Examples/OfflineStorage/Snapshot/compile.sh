#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
flags=(-std=c++26 -O2 -DNDEBUG -Wall -Wextra -Werror -fno-exceptions -fno-rtti)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
fi
"${CXX:-c++}" "${flags[@]}" -I. -I../FlashRing/Tests -I../FlashRing -I../Common \
    "$@" partition.cpp ../FlashRing/flash_ring.cpp
