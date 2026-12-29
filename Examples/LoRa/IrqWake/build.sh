#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
case "${1-}" in
    c6-header) chip=esp32c6; flash=4 ;;
    s3-b2b)    chip=esp32s3; flash=8 ;;
    *) echo "Usage: $0 c6-header|s3-b2b" >&2; exit 2 ;;
esac
build="$PWD/.build/$1/$chip"
python3 -B ../../../tools/sdk.py "$chip" "$build"
mkdir -p "$build"
driver=../Pair/.build/sx126x_driver
mkdir -p ../Pair/.build
if [[ ! -d "$driver" ]]; then
    git clone --depth 1 --branch v2.5.0 https://github.com/Lora-net/sx126x_driver.git "$driver"
fi
[[ $(git -C "$driver" rev-parse HEAD) == a10c5dfdf89788c6ac805e9fe98889de44175aa2 ]]
[[ -z $(git -C "$driver" status --porcelain) ]]
printf 'CONFIG_ESPTOOLPY_FLASHSIZE_%sMB=y\n' "$flash" > "$build/board.defaults"
idf.py -B "$build" -DIDF_TARGET="$chip" -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$PWD/../sdkconfig.defaults;$build/board.defaults" \
    -DWIO_CARRIER="${1#*-}" reconfigure
grep -qx "CONFIG_ESPTOOLPY_FLASHSIZE_${flash}MB=y" "$build/sdkconfig"
grep -qx CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y "$build/sdkconfig"
grep -qx CONFIG_COMPILER_OPTIMIZATION_SIZE=y "$build/sdkconfig"
cmake --build "$build" --parallel 4
python3 -B ../../../tools/sdk.py flags "$build"
