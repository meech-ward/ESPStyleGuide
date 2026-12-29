#!/usr/bin/env bash
# Only build. A board and serial port are unnecessary.
set -eu
cd "$(dirname "$0")"
chip=${1:-esp32c6}
case "$chip" in
    esp32c6|esp32s3) ;;
    *) echo "Usage: ./build.sh [esp32c6|esp32s3]" >&2; exit 2 ;;
esac

build="$PWD/.build/$chip"
python3 ../../tools/sdk.py "$chip" "$build"
idf.py -B "$build" -DIDF_TARGET="$chip" -DSDKCONFIG="$build/sdkconfig" build
python3 ../../tools/sdk.py flags "$build"
