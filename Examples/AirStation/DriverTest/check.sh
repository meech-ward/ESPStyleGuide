#!/bin/sh
set -eu

here=$(dirname "$0")
driver=${SCD4X_DIR:-"$here/../managed_components/jef-sure__scd4x"}
if [ ! -f "$driver/src/scd4x.c" ] || [ ! -f "$driver/include/scd4x.h" ]; then
    echo "Build AirStation once or set SCD4X_DIR to the extracted jef-sure/scd4x 0.3.0 component." >&2
    exit 1
fi

build=$(mktemp -d "${TMPDIR:-/tmp}/scd4x-replay.XXXXXXXX")
trap 'rm -f "$build/replay" "$build/deadline"; rmdir "$build"' EXIT
"${CC:-cc}" -std=gnu23 -O2 -Wall -Wextra -Werror -I"$here/Fakes" -I"$driver/include" \
    "$here/Replay.c" "$driver/src/scd4x.c" -o "$build/replay" -lm
"$build/replay"
"${CXX:-c++}" -std=c++26 -O2 -Wall -Wextra -Werror -fno-exceptions -fno-rtti \
    -I"$here/Fakes" -I"$driver/include" -I"$here/../../components/air_reading/include" \
    "$here/Deadline.cpp" -o "$build/deadline"
"$build/deadline"
