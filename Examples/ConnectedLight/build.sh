#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
defaults="$PWD/sdkconfig.defaults"
suffix=
case "${1:-light}" in
    light) ;;
    timing|sign) suffix="-$1"; defaults="$defaults;$PWD/$1.defaults" ;;
    *) echo 'Usage: ./build.sh [light|timing|sign]' >&2; exit 2 ;;
esac
build="$PWD/.build/esp32c6$suffix"
python3 ../../tools/sdk.py esp32c6 "$build"
idf.py -B "$build" -DIDF_TARGET=esp32c6 -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$defaults" reconfigure
cmake --build "$build" --parallel 5
python3 ../../tools/sdk.py flags "$build"
