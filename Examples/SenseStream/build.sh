#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
defaults=sdkconfig.defaults
case "${1:-wifi}" in
    wifi) build="$PWD/.build/esp32s3" ;;
    loopback) build="$PWD/.build/loopback"; defaults+=";sdkconfig.loopback" ;;
    *) echo "usage: $0 [wifi|loopback]" >&2; exit 1 ;;
esac
python3 ../../tools/sdk.py esp32s3 "$build"
idf.py -B "$build" -DIDF_TARGET=esp32s3 -DSDKCONFIG_DEFAULTS="$defaults" -DSDKCONFIG="$build/sdkconfig" reconfigure
cmake --build "$build" --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-4}"
python3 ../../tools/sdk.py flags "$build"
