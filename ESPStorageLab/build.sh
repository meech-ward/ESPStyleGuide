#!/usr/bin/env bash
# Use an activated ESP-IDF environment. Keep target-specific defaults independent.
set -eu
root=$(cd "$(dirname "$0")" && pwd)
target=${1:-esp32c6}
case "$target" in
    esp32c6|esp32s3) ;;
    *) echo "Usage: ./build.sh [esp32c6|esp32s3]" >&2; exit 2 ;;
esac
build="$root/.build/$target"
python3 "$root/../tools/sdk.py" "$target" "$build"
mkdir -p "$build"
idf.py -C "$root/Examples/Settings" -B "$build" \
    -DIDF_TARGET="$target" -DSDKCONFIG="$build/sdkconfig" build
python3 "$root/../tools/sdk.py" flags "$build"
