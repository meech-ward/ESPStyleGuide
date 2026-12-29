#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p .build
temp=$(mktemp -d .build/host.XXXXXXXX)
trap 'rm -rf "$temp"' EXIT
mkdir -p "$temp/freertos" "$temp/lwip" "$temp/mbedtls"
for name in esp_http_client esp_heap_caps esp_random bench_wifi freertos/FreeRTOS \
            freertos/task lwip/inet lwip/sockets mbedtls/x509; do
    touch "$temp/$name.h"
done
set -- -std=c++26 -O2 -UNDEBUG -fno-exceptions -fno-rtti -Wall -Wextra -Werror
if [ "${SANITIZE:-0}" = 1 ]; then
    set -- "$@" -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer
fi
"${CXX:-c++}" "$@" -I"$temp" -I../../../RoomMonitor/main -I../../../HttpsSample/main \
    -I../../../AirDisplay/Tests/Fakes check.cpp -o "$temp/check"
for trial in faults normal lost; do
    "$temp/check" "$trial" > "$temp/$trial"
done

# Check every emitted attempt against the same schedule as a device log.
# The identity and resource counters are placeholders only.
python3 -B - "$temp" <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, "..")
from report import monitor

for name, loss in (("normal", None), ("lost", 15)):
    elf = "0" * 64
    rows = (Path(sys.argv[1]) / name).read_text().splitlines()
    monitor([f"WIFI READY target=esp32c6 app=burst elf={elf}", *rows], elf, loss)
print("Burst host passed. Two 192-reading schedules, lost receipt and client fault checks.")
PY
