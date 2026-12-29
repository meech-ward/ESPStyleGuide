#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
root=$(cd ../.. && pwd)
mkdir -p "$root/work/settings"
tmp=$(mktemp -d "$root/work/settings/host.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
export TMPDIR="$tmp"
"$root/ESPStorageLab/check.sh"
flags=(-std=c++26 -Wall -Wextra -Werror -fno-exceptions -fno-rtti -O2 -DNDEBUG)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer)
fi
"${CXX:-c++}" "${flags[@]}" -I"$root/ESPStorageLab/Tests/Fakes" \
    -I"$root/ESPStorageLab/components/brightness/include" check.cpp -o "$tmp/check"
"$tmp/check"
