#!/bin/sh
set -eu

cd "$(dirname "$0")"
binary=$(mktemp "${TMPDIR:-/tmp}/esp-audio.XXXXXXXX")
trap 'unlink "$binary"' EXIT

"${CXX:-c++}" -std=c++26 -O2 -DNDEBUG -fno-exceptions -fno-rtti \
    -Wall -Wextra -Werror AudioBuffer.cpp -o "$binary"
"$binary"
