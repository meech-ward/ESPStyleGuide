#!/usr/bin/env bash
# Build only. Use the same chip, flash, PSRAM and USB settings as the read-only probe.
set -euo pipefail
cd "$(dirname "$0")"
build="$PWD/.build/esp32s3"
python3 ../../../tools/sdk.py esp32s3 "$build"
idf.py -B "$build" -DIDF_TARGET=esp32s3 -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$PWD/../sdkconfig.defaults" reconfigure
cmake --build "$build" --parallel "${JOBS:-4}"
python3 ../../../tools/sdk.py flags "$build"
