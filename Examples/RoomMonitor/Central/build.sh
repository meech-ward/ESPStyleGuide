#!/usr/bin/env bash
# Run after activating ESP-IDF. No board access.
set -eu
cd "$(dirname "$0")"
root=$(cd ../../.. && pwd)
out="$PWD/.build/esp32s3"
export IDF_COMPONENT_MANAGER=0
python3 "$root/tools/sdk.py" esp32s3 "$out"
idf.py -B "$out" -DIDF_TARGET=esp32s3 -DSDKCONFIG="$out/sdkconfig" reconfigure
grep -qx 'CONFIG_ESPTOOLPY_FLASHSIZE_8MB=y' "$out/sdkconfig"
grep -qx 'CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y' "$out/sdkconfig"
cmake --build "$out" --parallel 3
python3 "$root/tools/sdk.py" flags "$out"
(cd "$out" && shasum -a 256 room_console.{bin,elf})
