#!/bin/sh
set -eu
cd "$(dirname "$0")"
mode=${1:-}
temp=$(mktemp -d "${TMPDIR:-/tmp}/room-archive.XXXXXXXX")
trap 'rm -rf "$temp"' EXIT
mkdir -p "$temp/freertos" "$temp/lwip" "$temp/mbedtls"
for name in esp_err esp_http_client esp_timer esp_heap_caps bench_wifi freertos/FreeRTOS \
            freertos/queue freertos/task lwip/inet lwip/sockets mbedtls/x509; do
    touch "$temp/$name.h"
done
set -- -std=c++26 -O2 -DNDEBUG -fno-exceptions -fno-rtti -Wall -Wextra -Werror
if [ "${SANITIZE:-0}" = 1 ]; then
    set -- "$@" -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer
fi
build() {
    "${CXX:-c++}" "$@" -I"$temp" -I../main -I../../HttpsSample/main -include fake.hpp \
        check.cpp ../main/archive.cpp -o "$temp/check"
}
build "$@"
"$temp/check"
for policy in always empty; do
    if [ "$policy" = empty ]; then
        build "$@" -DROOM_RETRY_TRACE -DROOM_RETRY_IF_EMPTY
    else
        build "$@" -DROOM_RETRY_TRACE
    fi
    "$temp/check" > "$temp/$policy"
    grep -Fxq 'RETRY seq=8 wait_us=0 first_us=100 first=busy waiting=0 backoff_us=250000 second_us=200 result=ack' "$temp/$policy"
    grep -Fxq 'RETRY seq=9 wait_us=250200 first_us=200 first=ack waiting=0 backoff_us=0 second_us=0 result=ack' "$temp/$policy"
done
grep -Fxq 'RETRY seq=1 wait_us=0 first_us=100 first=transport waiting=4 backoff_us=250000 second_us=200 result=ack' "$temp/always"
grep -Fxq 'RETRY seq=1 wait_us=0 first_us=100 first=transport waiting=4 backoff_us=0 second_us=0 result=transport' "$temp/empty"
echo "Archive retry policies passed with simulated clock, waiting work and arrivals during backoff."
if [ "$mode" != --cpp ]; then
    python3 -B test_server.py
    python3 -B test_reconcile.py
    python3 -B durable_sdk.py
fi
