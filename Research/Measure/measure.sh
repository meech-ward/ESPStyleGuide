#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
target=${1:-linux}
case "$target" in
    linux|esp32c6|esp32s3) ;;
    *) echo "Usage: ./measure.sh [linux|esp32c6|esp32s3]" >&2; exit 2 ;;
esac
build="$PWD/.build/$target"
mkdir -p "$build"
echo '#define USE_EXPECTED 0' > "$build/choice.hpp"
idf.py --preview -B "$build" -DIDF_TARGET="$target" -DSDKCONFIG="$build/sdkconfig" build \
    >"$build/control.log" 2>&1 || { tail -40 "$build/control.log"; exit 1; }
if [ "$target" = linux ]; then
    "$build/storage_cost.elf"
    exit
fi
grep -q '^CONFIG_COMPILER_OPTIMIZATION_SIZE=y$' "$build/sdkconfig" || {
    echo "Expected a size-optimized firmware build" >&2; exit 1;
}
for version in control expected; do
    if [ "$version" = expected ]; then
        echo '#define USE_EXPECTED 1' > "$build/choice.hpp"
        cmake --build "$build" --target app >"$build/expected.log" 2>&1 || {
            tail -40 "$build/expected.log"; exit 1;
        }
    fi
    cp "$build/storage_cost.bin" "$build/$version.bin"
    cp "$build/storage_cost.elf" "$build/$version.elf"
    cp "$build/esp-idf/main/CMakeFiles/__idf_main.dir/client.cpp.su" "$build/$version.su"
done
python3 report.py "$target"
