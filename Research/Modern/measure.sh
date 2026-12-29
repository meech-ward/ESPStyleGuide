#!/usr/bin/env bash
# Use an activated ESP-IDF environment. No device required.
set -eu
cd "$(dirname "$0")"
target=${1:-esp32c6}
case "$target" in
    esp32c6) prefix=riscv32-esp-elf ;;
    esp32s3) prefix=xtensa-esp32s3-elf ;;
    *) echo "Usage: ./measure.sh [esp32c6|esp32s3]" >&2; exit 2 ;;
esac
build="$PWD/.build/$target"
mkdir -p "$build"
case ${2:-all} in
    all) cases=(STATUS DIRECT GUARD CHAIN CHARS PRINT FORMAT) ;;
    parse) cases=(STATUS DIRECT GUARD CHAIN) ;;
    *) echo "Second argument must be all or parse" >&2; exit 2 ;;
esac
for option in "${cases[@]}"; do
    printf '#define USE_%s 1\n' "$option" > "$build/choice.hpp"
    if [ "$option" = STATUS ]; then
        idf.py -C "$PWD/firmware" -B "$build" -DIDF_TARGET="$target" \
            -DSDKCONFIG="$build/sdkconfig" build >"$build/$option.log" 2>&1 || {
                tail -40 "$build/$option.log"; exit 1;
            }
    else
        cmake --build "$build" --target app >"$build/$option.log" 2>&1 || {
            tail -40 "$build/$option.log"; exit 1;
        }
    fi
    if ! grep -q '^CONFIG_COMPILER_OPTIMIZATION_SIZE=y$' "$build/sdkconfig"; then
        echo "This comparison requires size optimization. Check $build/sdkconfig." >&2
        exit 1
    fi
    cp "$build/modern.bin" "$build/$option.bin"
    cp "$build/modern.elf" "$build/$option.elf"
    "$prefix-size" "$build/modern.elf" > "$build/$option.size"
    printf '%s %-7s %d bytes\n' "$target" "$option" "$(wc -c <"$build/modern.bin")"
done
