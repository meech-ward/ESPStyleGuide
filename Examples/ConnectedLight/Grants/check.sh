#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/grants.XXXXXXXX")
trap 'rm -f "$tmp/check"; rmdir "$tmp"' EXIT
flags=(-std=c++26 -O2 -fno-rtti -fno-exceptions -Wall -Wextra -Werror -DNDEBUG)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
fi
"${CXX:-c++}" "${flags[@]}" test.cpp -o "$tmp/check"
"$tmp/check"
