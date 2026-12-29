#!/usr/bin/env bash
# Build only. Select physical hardware separately.
set -eu
cd "$(dirname "$0")"
build="$PWD/.build/esp32c6"
python3 ../../tools/sdk.py esp32c6 "$build"
idf.py -B "$build" -DIDF_TARGET=esp32c6 -DSDKCONFIG="$build/sdkconfig" build
python3 ../../tools/sdk.py flags "$build"
