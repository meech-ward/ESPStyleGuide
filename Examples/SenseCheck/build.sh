#!/usr/bin/env bash
# Build only. Select physical hardware separately.
set -eu
cd "$(dirname "$0")"
build="$PWD/.build/esp32s3"
python3 ../../tools/sdk.py esp32s3 "$build"
idf.py -B "$build" -DIDF_TARGET=esp32s3 -DSDKCONFIG="$build/sdkconfig" build
python3 ../../tools/sdk.py flags "$build"
