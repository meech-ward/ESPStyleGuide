#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
build="$PWD/.build/sense/esp32s3"
python3 -B ../../../tools/sdk.py esp32s3 "$build"
mkdir -p "$build"
echo CONFIG_ESPTOOLPY_FLASHSIZE_8MB=y > "$build/board.defaults"
idf.py -B "$build" -DIDF_TARGET=esp32s3 -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$PWD/../sdkconfig.defaults;$build/board.defaults" reconfigure
grep -qx CONFIG_ESPTOOLPY_FLASHSIZE_8MB=y "$build/sdkconfig"
grep -qx CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y "$build/sdkconfig"
grep -qx CONFIG_COMPILER_OPTIMIZATION_SIZE=y "$build/sdkconfig"
grep -qx '# CONFIG_PM_SLP_IRAM_OPT is not set' "$build/sdkconfig"
cmake --build "$build" --parallel 4
python3 -B ../../../tools/sdk.py flags "$build"
