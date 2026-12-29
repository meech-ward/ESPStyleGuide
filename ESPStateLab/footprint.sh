#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${IDF_PATH:?Activate ESP-IDF before measuring}"
tmp=$(mktemp -d ./footprint.XXXXXXXX)
trap 'find "$tmp" -type f -delete; rmdir "$tmp"' EXIT
for chip in esp32c6 esp32s3; do
    case "$chip" in
        esp32c6) target=riscv32-esp-elf; option='^-march=' ;;
        esp32s3) target=xtensa-esp32s3-elf; option='^-mlongcalls$' ;;
    esac
    meter=".build/$chip"
    flags="$meter/toolchain/cxxflags"
    if [[ ! -s $flags ]] || ! grep -q "$option" "$flags" ||
       ! compiler=$(command -v "$target-g++") ||
       ! grep -Fq "\"$IDF_PATH\"" "$meter/project_description.json" ||
       ! grep -Fq "$compiler" "$meter/compile_commands.json"; then
        echo "Run ./build.sh $chip with the active ESP-IDF toolchain first." >&2
        exit 1
    fi
    echo "$chip GCC $("$compiler" -dumpfullversion) -std=gnu++26"
    "$compiler" "@$flags" -std=gnu++26 -Os -fno-exceptions -fno-rtti \
        -Icomponents/recording/include -c Tests/Footprint.cpp -o "$tmp/footprint.o"
    "$target-nm" -S -t d "$tmp/footprint.o" >"$tmp/sizes"
    awk '$4 ~ /_bytes$/ {print $4, 0 + $2; count++} END {exit count != 4}' "$tmp/sizes"
done
