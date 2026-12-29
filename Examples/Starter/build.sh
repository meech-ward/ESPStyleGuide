#!/usr/bin/env bash
# Build only. Each board gets its own sdkconfig and output directory.
set -eu
cd "$(dirname "$0")"
case "${1-}" in
    c6)    chip=esp32c6; flash=4 ;;
    sense) chip=esp32s3; flash=8 ;;
    plus)  chip=esp32s3; flash=16 ;;
    *) echo "Usage: $0 c6|sense|plus" >&2; exit 2 ;;
esac
build="$PWD/.build/$1"
mkdir -p "$build"
printf 'CONFIG_ESPTOOLPY_FLASHSIZE_%sMB=y\n' "$flash" > "$build/board.defaults"
idf.py -B "$build" -DIDF_TARGET="$chip" -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$PWD/sdkconfig.defaults;$build/board.defaults" reconfigure
grep -qx "CONFIG_ESPTOOLPY_FLASHSIZE_${flash}MB=y" "$build/sdkconfig" || {
    echo "Wrong flash size in $build/sdkconfig. Move this build directory aside and retry." >&2
    exit 1
}
cmake --build "$build" --parallel 4
