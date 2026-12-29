#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
temp=$(mktemp -d "${TMPDIR:-/tmp}/room-durable.XXXXXXXX")
trap 'rm -rf "$temp"' EXIT
mkdir -p "$temp"/{freertos,lwip,mbedtls}
touch "$temp"/{esp_err,esp_http_client,esp_timer,bench_wifi,freertos/FreeRTOS,freertos/queue,freertos/task,lwip/inet,lwip/sockets,mbedtls/x509}.h
set -- -std=c++26 -O2 -DNDEBUG -fno-exceptions -fno-rtti -Wall -Wextra -Werror
if [[ ${SANITIZE:-0} == 1 ]]; then
    set -- "$@" -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer
fi
ring=../../OfflineStorage/FlashRing
"${CXX:-c++}" "$@" -I. -I"$temp" -I../main -I../../HttpsSample/main -I"$ring" -I"$ring/../Common" \
    -include fake.hpp -DROOM_DESTINATION=0x7001ULL check.cpp ../main/durable.cpp "$ring/flash_ring.cpp" -o "$temp/check"
run_durable_case() {
    local expected=$1
    shift
    "$temp/check" "$@" >"$temp/log" || { cat "$temp/log"; exit 1; }
    awk -v expected="$expected" '
        /^RETRY / {
            if ($0 != "RETRY boot=fedcba9876543210 seq=1 waited_us=60010000") exit 1
            ++seen
        }
        END { if (seen + 0 != expected) exit 1 }
    ' "$temp/log" || { echo "Unexpected retry evidence for $*" >&2; cat "$temp/log"; exit 1; }
}
for scenario in startup foreign full read-error append-error ack-intent ack-latch retry; do
    run_durable_case 0 "$scenario"
done
for issue in certificate refused bad_reply setup; do
    run_durable_case 1 "$issue" same
    run_durable_case 0 "$issue" route
done
run_durable_case 3 refused prolonged
run_durable_case 0 certificate link
run_durable_case 0 refused boundary
echo "Durable worker passed startup, destination, overflow, flash faults, ordered retries and receiver repair."
