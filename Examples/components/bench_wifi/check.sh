#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d "${TMPDIR:-/tmp}/bench-wifi.XXXXXXXX")
trap 'rm -rf "$out"' EXIT
mkdir -p "$out"/{driver,freertos,lwip}
touch "$out"/{driver/gpio,driver/usb_serial_jtag,driver/usb_serial_jtag_vfs,esp_app_desc,esp_check,esp_err,esp_event,esp_netif,esp_timer,esp_system,esp_wifi,freertos/FreeRTOS,freertos/event_groups,freertos/task,lwip/sockets,nvs_flash}.h
set -- -std=c++26 -O2 -DNDEBUG -fno-exceptions -fno-rtti -Wall -Wextra -Werror
if [[ ${SANITIZE:-0} == 1 ]]; then
    set -- "$@" -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer
fi
"${CXX:-c++}" "$@" -Iinclude -I"$out" -include EventTest/fake.hpp -DBENCH_OFFLINE_TRIAL \
    bench_wifi.cpp EventTest/check.cpp -o "$out/check"
for scenario in registration drop hold; do
    "$out/check" "$scenario" > "$out/log" || { cat "$out/log"; exit 1; }
    if [[ $scenario != registration ]]; then
        [[ $(grep -c '^WIFI ip=' "$out/log") == 3 ]]
    fi
done
echo 'Bench Wi-Fi passed registration, lease ordering and timed reconnects after DROP and HOLD.'
