#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
build="$PWD/.build/esp32c6"
python3 ../../../tools/sdk.py esp32c6 "$build"
idf.py -B "$build" -DIDF_TARGET=esp32c6 -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$PWD/sdkconfig.defaults" reconfigure
cmake --build "$build" --parallel "${JOBS:-4}"
python3 ../../../tools/sdk.py flags "$build"
