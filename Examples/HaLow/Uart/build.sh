#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
build="$PWD/.build"
idf.py -B "$build" -DIDF_TARGET=esp32s3 -DSDKCONFIG="$build/sdkconfig" reconfigure
grep -qx CONFIG_ESPTOOLPY_FLASHSIZE_16MB=y "$build/sdkconfig"
cmake --build "$build" --parallel 4
