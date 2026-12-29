#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

usage() { echo "Usage: ./build.sh [live|gap] [c6|sense|plus]" >&2; exit 2; }
(( $# <= 2 )) || usage
mode=${1-live}
profile=${2-c6}
case "$mode" in
    live) gap=OFF ;;
    gap) gap=ON ;;
    *) usage ;;
esac
case "$profile" in
    c6)    chip=esp32c6; flash=4 ;;
    sense) chip=esp32s3; flash=8 ;;
    plus)  chip=esp32s3; flash=16 ;;
    *) usage ;;
esac
# Keep the original C6 paths. Give the two S3 flash capacities separate caches.
build="$PWD/.build/$mode/$chip"
if [[ $chip == esp32s3 ]]; then build="$PWD/.build/$mode/$profile/$chip"; fi
python3 -B ../../tools/sdk.py "$chip" "$build"
mkdir -p "$build"
printf 'CONFIG_ESPTOOLPY_FLASHSIZE_%sMB=y\n' "$flash" > "$build/board.defaults"
idf.py -B "$build" -DIDF_TARGET="$chip" -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$PWD/sdkconfig.defaults;$build/board.defaults" -DGNSS_GAP="$gap" reconfigure
grep -qx "CONFIG_ESPTOOLPY_FLASHSIZE_${flash}MB=y" "$build/sdkconfig"
grep -qx CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y "$build/sdkconfig"
grep -qx CONFIG_COMPILER_OPTIMIZATION_SIZE=y "$build/sdkconfig"
cmake --build "$build" --parallel 4
python3 -B ../../tools/sdk.py flags "$build"
