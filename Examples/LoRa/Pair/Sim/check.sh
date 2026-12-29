#!/usr/bin/env bash
# Optional host test. Compile the real bus and pinned Semtech C driver, no board.
set -euo pipefail
cd "$(dirname "$0")"
driver=../.build/sx126x_driver
if [[ ! -f "$driver/src/sx126x.c" ]]; then
    echo "Run the Pair build once to fetch sx126x_driver v2.5.0." >&2
    exit 1
fi
[[ $(git -C "$driver" rev-parse HEAD) == a10c5dfdf89788c6ac805e9fe98889de44175aa2 ]]
[[ -z $(git -C "$driver" status --porcelain) ]]

temp=$(mktemp -d ../.build/sim.XXXXXXXX)
trap 'rm -rf "$temp"' EXIT
# Supply the SDK declarations from idf.hpp while leaving bus.cpp intact.
mkdir -p "$temp/driver" "$temp/freertos"
touch "$temp"/{driver/{gpio,spi_master},esp_{err,check,rom_sys,timer},freertos/{FreeRTOS,task}}.h
flags=(-I"$driver/src" -O2)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
fi
"${CC:-cc}" "${flags[@]}" -c "$driver/src/sx126x.c" -o "$temp/driver.o"
for c6 in 0 1; do
    "${CXX:-c++}" "${flags[@]}" -std=c++26 -Wall -Wextra -Werror -fno-exceptions -fno-rtti \
        -I"$temp" -include idf.hpp -DCONFIG_IDF_TARGET_ESP32C6="$c6" -DCONFIG_IDF_TARGET_ESP32S3=$((1-c6)) \
        ../main/bus.cpp test_bus.cpp "$temp/driver.o" -o "$temp/test"
    "$temp/test"
done
