#!/bin/sh
set -eu
cd "$(dirname "$0")"
temp=$(mktemp -d "${TMPDIR:-/tmp}/room-web.XXXXXXXX")
trap 'rm -rf "$temp"' EXIT
mkdir -p "$temp/freertos" "$temp/lwip"
for name in esp_err esp_heap_caps esp_http_server esp_timer freertos/FreeRTOS freertos/task lwip/sockets; do
    touch "$temp/$name.h"
done
set -- -std=c++26 -O2 -DNDEBUG -fno-exceptions -fno-rtti -Wall -Wextra -Werror
if [ "${SANITIZE:-0}" = 1 ]; then
    set -- "$@" -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer
fi
"${CXX:-c++}" "$@" -I"$temp" -I../main -I../../Control/Wifi/main -include fake.hpp \
    check.cpp ../main/web.cpp -o "$temp/check"
"$temp/check"
