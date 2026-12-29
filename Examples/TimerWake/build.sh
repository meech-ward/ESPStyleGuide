#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

[[ $# == 1 || ($# == 2 && $1 == sense && $2 == iram) ]] || { echo "Usage: ./build.sh c6|sense|plus [iram for sense]" >&2; exit 2; }
profile=$1
usage() { echo "Choose c6, sense or plus." >&2; exit 2; }
case "$profile" in
    c6)    chip=esp32c6; flash=4 ;;
    sense) chip=esp32s3; flash=8 ;;
    plus)  chip=esp32s3; flash=16 ;;
    *) usage ;;
esac
build="$PWD/.build/$profile/$chip"
if [[ ${2:-} == iram ]]; then build="$PWD/.build/iram/$profile/$chip"; fi
python3 -B ../../tools/sdk.py "$chip" "$build"
mkdir -p "$build"
printf 'CONFIG_ESPTOOLPY_FLASHSIZE_%sMB=y\n' "$flash" > "$build/board.defaults"
if [[ ${2:-} == iram ]]; then echo CONFIG_PM_SLP_IRAM_OPT=y >>"$build/board.defaults"; fi
idf.py -B "$build" -DIDF_TARGET="$chip" -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$PWD/sdkconfig.defaults;$build/board.defaults" reconfigure
grep -qx "CONFIG_ESPTOOLPY_FLASHSIZE_${flash}MB=y" "$build/sdkconfig"
grep -qx CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y "$build/sdkconfig"
grep -qx CONFIG_LIBC_TIME_SYSCALL_USE_RTC_HRT=y "$build/sdkconfig"
grep -qx CONFIG_COMPILER_OPTIMIZATION_SIZE=y "$build/sdkconfig"
if [[ ${2:-} == iram ]]; then grep -qx CONFIG_PM_SLP_IRAM_OPT=y "$build/sdkconfig"; fi
cmake --build "$build" --parallel 4
python3 -B ../../tools/sdk.py flags "$build"
