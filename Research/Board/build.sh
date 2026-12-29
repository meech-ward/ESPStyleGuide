#!/usr/bin/env bash
# Build only. No serial port access.
set -eu
cd "$(dirname "$0")"
profile=${1:-size}
config=size
mode=SIZE
case "$profile" in
    size) build="$PWD/.build/esp32s3" ;;
    selective) build="$PWD/.build/selective/esp32s3" ;;
    speed) build="$PWD/.build/speed/esp32s3"; config=speed; mode=PERF ;;
    *) echo "Usage: ./build.sh [size|selective|speed]" >&2; exit 2 ;;
esac
defaults="$PWD/sdkconfig.defaults;$PWD/sdkconfig.$config"
python3 ../../tools/sdk.py esp32s3 "$build"
mkdir -p "$build"
idf.py -B "$build" -DIDF_TARGET=esp32s3 -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$defaults" -DLABS_PROFILE="$profile" build
grep -q "^CONFIG_COMPILER_OPTIMIZATION_${mode}=y$" "$build/sdkconfig" || {
    echo "Unexpected optimization in $build/sdkconfig" >&2
    exit 1
}
python3 ../../tools/sdk.py board-flags "$build" "$profile"
