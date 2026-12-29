#!/bin/sh
set -eu
cd "$(dirname "$0")"
temp=$(mktemp -d "${TMPDIR:-/tmp}/esp-upload.XXXXXXXX")
trap 'rm -rf "$temp"' EXIT
cp ../main/main.cpp "$temp/control.cpp"
patch -s -f -F 0 -d "$temp" -p0 < compose.patch

# Compile the board worker against the declarations in fake.hpp. No SDK or CA needed.
mkdir -p "$temp/freertos" "$temp/lwip"
for name in esp_err esp_timer esp_heap_caps bench_wifi freertos/FreeRTOS freertos/queue freertos/task lwip/inet lwip/sockets; do
    touch "$temp/$name.h"
done
set -- -std=c++26 -O2 -fno-exceptions -fno-rtti -Wall -Wextra -Werror
if [ "${SANITIZE:-0}" = 1 ]; then
    set -- "$@" -fsanitize=address,undefined -fno-omit-frame-pointer
fi
"${CXX:-c++}" "$@" -I"$temp" -Imain -I../../../HttpsSample/main -include fake.hpp \
    check.cpp main/upload.cpp -o "$temp/check"
"$temp/check"

python3 -B test_mixed.py
python3 -B test_cancel.py
python3 -B test_stall.py
python3 -B test_history_peer.py
python3 -B Mismatch/replay.py
python3 -B Mismatch/test_replay.py
python3 -B replay.py
python3 -B test_replay.py
python3 -B report.py --check
