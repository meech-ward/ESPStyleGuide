#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
binary=$(mktemp "${TMPDIR:-/tmp}/flash-ring.XXXXXXXX")
trap 'unlink "$binary"' EXIT
set -- -std=c++26 -O2 -DNDEBUG -Wall -Wextra -Werror -fno-exceptions -fno-rtti
if [[ ${SANITIZE:-0} == 1 ]]; then
    set -- "$@" -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer
fi
"${CXX:-c++}" "$@" -ITests -I. -I../Common Tests/check.cpp flash_ring.cpp -o "$binary"
"$binary"
