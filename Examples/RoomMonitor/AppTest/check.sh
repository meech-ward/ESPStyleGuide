#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
sensor=../../Control/Wifi
bus=$sensor/SamplerTest/Fakes
driver=${SCD4X_DIR:-../managed_components/jef-sure__scd4x}
if [[ ! -f "$driver/src/scd4x.c" ]]; then
    echo "Build RoomMonitor or set SCD4X_DIR to its jef-sure/scd4x 0.3.0 component" >&2
    exit 1
fi
out=$(mktemp -d "${TMPDIR:-/tmp}/room-app.XXXXXXXX")
trap 'rm -rf "$out"' EXIT
touch "$out"/{bench_wifi,esp_app_desc,esp_heap_caps,esp_random}.h
set -- -O2 -Wall -Wextra -Werror -I"$bus" -I../../AirStation/DriverTest/Fakes -I"$driver/include"
if [[ ${SANITIZE:-0} == 1 ]]; then
    set -- "$@" -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer
fi
"${CC:-cc}" -std=gnu23 "$@" -include "$bus/allocations.h" -c "$driver/src/scd4x.c" -o "$out/driver.o"
"${CXX:-c++}" -std=c++26 "$@" -fno-exceptions -fno-rtti -pthread -I../main -I"$sensor/main" \
    -I../../components/air_reading/include -I../../HttpsSample/main -I"$out" -include fake.hpp \
    check.cpp ../main/main.cpp "$bus/bus.cpp" "$sensor/main/sample.cpp" ../../AirDisplay/main/gauge.cpp \
    "$out/driver.o" -o "$out/app"
for scenario in station memory ble join archive unprovisioned combined; do
    "$out/app" "$scenario" | tee "$out/log"
    cat "$out/log" >> "$out/trace"
    grep -q '^APP PASS' "$out/log"
done
grep -Eq '^ROOM seq=1 .* rev=1 limit=400 streak=1 archive=no_source ' "$out/log"
grep -Eq '^ROOM seq=2 .* rev=2 limit=450 streak=1 archive=queued ' "$out/log"
grep -Eq '^ROOM seq=3 .* rev=2 limit=450 streak=2 archive=full ' "$out/log"
grep -Eq '^ROOM seq=4 .* rev=2 limit=450 streak=1 archive=queued ' "$out/log"
grep -Eq '^ROOM seq=5 .* rev=2 limit=450 streak=2 archive=queued ' "$out/log"
# The SQLite and USB capture tests replay this exact trace.
diff -u ../results/app.txt "$out/trace"
