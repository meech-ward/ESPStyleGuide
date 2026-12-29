#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${IDF_PATH:?Activate ESP-IDF before measuring}"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/grant-sizes.XXXXXXXX")
trap 'rm -f "$tmp/size.o" "$tmp/sizes"; rmdir "$tmp"' EXIT
for chip in esp32c6 esp32s3; do
    case "$chip" in
        esp32c6) target=riscv32-esp-elf ;;
        esp32s3) target=xtensa-esp32s3-elf ;;
    esac
    build="../../../ESPStateLab/.build/$chip"
    if ! compiler=$(command -v "$target-g++") ||
       ! grep -Fq "\"$IDF_PATH\"" "$build/project_description.json" ||
       ! grep -Fq "$compiler" "$build/compile_commands.json"; then
        echo "Run ./ESPStateLab/build.sh $chip with the active toolchain first." >&2
        exit 1
    fi
    echo "$chip GCC $("$compiler" -dumpfullversion) -std=gnu++26"
    flags=("@$build/toolchain/cxxflags" -std=gnu++26 -Os -fno-exceptions -fno-rtti -DNDEBUG -Wall -Wextra -Werror)
    "$compiler" "${flags[@]}" -fsyntax-only test.cpp
    "$compiler" "${flags[@]}" -c footprint.cpp -o "$tmp/size.o"
    "$target-nm" -S -t d "$tmp/size.o" >"$tmp/sizes"
    awk '$4 ~ /_bytes$/ {print $4, 0 + $2; count++} END {exit count != 3}' "$tmp/sizes"
done
