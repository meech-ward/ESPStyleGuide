#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-}" in
    # IDF shares managed_components across the two targets. Configure the
    # receiver first so the sender's optional sensor driver is left in place.
    pair) ./build.sh sense; ./build.sh sensor; exit ;;
    sensor) target=esp32c6; mb=4 ;;
    sense) target=esp32s3; mb=8 ;;
    *) echo "Usage: ./build.sh pair|sensor|sense" >&2; exit 2 ;;
esac
build="$PWD/.build/$target"
python3 ../../tools/sdk.py "$target" "$build"
idf.py -B "$build" -DIDF_TARGET="$target" -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$PWD/sdkconfig.defaults" reconfigure
grep -qx "CONFIG_ESPTOOLPY_FLASHSIZE_${mb}MB=y" "$build/sdkconfig"
if [[ $target == esp32c6 ]]; then
    grep -qx "CONFIG_CONTROL_USE_SCD4X=y" "$build/sdkconfig"
fi
cmake --build "$build" --parallel 4
python3 ../../tools/sdk.py flags "$build"
