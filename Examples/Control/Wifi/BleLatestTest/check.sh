#!/bin/sh
set -eu
cd "$(dirname "$0")"
binary=$(mktemp "${TMPDIR:-/tmp}/ble-latest.XXXXXXXX")
trap 'unlink "$binary"' EXIT
set -- -std=c++26 -Wall -Wextra -Werror -O2 -fno-rtti -fno-exceptions
if [ "${SANITIZE:-0}" = 1 ]; then
    set -- "$@" -fsanitize=address,undefined -fno-omit-frame-pointer
fi
"${CXX:-c++}" "$@" -IFakes -I../../../AirStation/DriverTest/Fakes -I../main \
    check.cpp ../main/ble_latest.cpp -o "$binary"
output=$("$binary")
printf '%s\n' "$output"
printf '%s\n' "$output" | grep -Fq 'updates=13 reads=6 queued=6 skipped=1 superseded=2 failed=9 '
