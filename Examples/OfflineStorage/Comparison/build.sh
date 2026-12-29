#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-}" in
  ram|flash) ;;
  littlefs) python3 -B ../LittleFs/prepare.py ;;
  *) echo "Usage: ./build.sh ram|flash|littlefs" >&2; exit 2 ;;
esac
build="$PWD/.build/$1"
python3 ../../../tools/sdk.py esp32c6 "$build"
idf.py -B "$build" -DIDF_TARGET=esp32c6 -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$PWD/sdkconfig.defaults" -DSTORE="$1" reconfigure
cmake --build "$build" --parallel "${JOBS:-5}"
python3 ../../../tools/sdk.py flags "$build"
