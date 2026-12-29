#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
case ${1:-} in
    8|16) size=$1 ;;
    *) echo "Usage: $0 8|16" >&2; exit 2 ;;
esac
build="$PWD/.build/s3-$size"
mkdir -p "$build"
python3 ../../../../tools/sdk.py esp32s3 "$build"
echo "CONFIG_ESPTOOLPY_FLASHSIZE_${size}MB=y" > "$build/flash.defaults"
idf.py -B "$build" -DIDF_TARGET=esp32s3 -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$PWD/sdkconfig.defaults;$build/flash.defaults" reconfigure
grep -Fx "CONFIG_ESPTOOLPY_FLASHSIZE_${size}MB=y" "$build/sdkconfig"
grep -Fx 'CONFIG_LWIP_NETIF_LOOPBACK=y' "$build/sdkconfig"
cmake --build "$build" --parallel "${JOBS:-4}"
python3 ../../../../tools/sdk.py flags "$build"
