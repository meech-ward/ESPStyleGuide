#!/usr/bin/env bash
# Build one role at a time. No board access.
set -eu
cd "$(dirname "$0")"
defaults="$PWD/sdkconfig.defaults"
suffix=
bench=OFF
case "${1-}" in
    esp32c6|esp32s3) target="$1" ;;
    sense|bench)
        target=esp32s3
        suffix=-$1
        if [[ $1 == bench ]]; then bench=ON; fi
        defaults="$defaults;$PWD/sense.defaults"
        ;;
    *) echo "Usage: $0 esp32c6|esp32s3|sense|bench" >&2; exit 2 ;;
esac
build="$PWD/.build/$target$suffix"
python3 ../../../tools/sdk.py "$target" "$build"
idf.py -B "$build" -DCONTROL_BENCH=$bench -DIDF_TARGET="$target" -DSDKCONFIG="$build/sdkconfig" -DSDKCONFIG_DEFAULTS="$defaults" reconfigure
case "$1" in
    esp32c6) mb=4 ;;
    esp32s3) mb=16 ;;
    sense|bench) mb=8 ;;
esac
grep -qx "CONFIG_ESPTOOLPY_FLASHSIZE_${mb}MB=y" "$build/sdkconfig" || {
    echo "Mismatched flash size in $build/sdkconfig" >&2
    exit 1
}
cmake --build "$build" --parallel 3
python3 ../../../tools/sdk.py flags "$build"
