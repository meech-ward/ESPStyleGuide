#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${IDF_PATH:?Activate ESP-IDF before measuring}"
tmp=$(mktemp -d ./check.XXXXXXXX)
trap 'find "$tmp" -type f -delete; rmdir "$tmp"' EXIT
lab=../../../ESPStateLab
flags=(-Os -fno-exceptions -fno-rtti -Wall -Wextra -Werror -I"$lab/components/recording/include")
"${CXX:-c++}" -std=c++26 "${flags[@]}" -DHOST_CHECK check.cpp -o "$tmp/check"
"$tmp/check"
for chip in esp32c6 esp32s3; do
    case "$chip" in
        esp32c6) target=riscv32-esp-elf; option='^-march=' ;;
        esp32s3) target=xtensa-esp32s3-elf; option='^-mlongcalls$' ;;
    esac
    meter="$lab/.build/$chip"
    arch="$meter/toolchain/cxxflags"
    if [[ ! -s $arch ]] || ! grep -q "$option" "$arch" ||
       ! compiler=$(command -v "$target-g++") ||
       ! grep -Fq "\"$IDF_PATH\"" "$meter/project_description.json" ||
       ! grep -Fq "$compiler" "$meter/compile_commands.json"; then
        echo "Build ESPStateLab for $chip with the active ESP-IDF toolchain first." >&2
        exit 1
    fi
    echo "$chip GCC $("$compiler" -dumpfullversion) -std=gnu++26 -Os -fno-exceptions -fno-rtti"
    cat "$arch"
    "$compiler" "@$arch" -std=gnu++26 "${flags[@]}" -ffunction-sections -fstack-usage \
        -c check.cpp -o "$tmp/check.o"
    "$target-size" -A "$tmp/check.o" | awk '$1 ~ /^\.text/ && $2 {print $1, $2}'
    cat "$tmp/check.su"
    "$target-nm" -S -t d "$tmp/check.o" | awk '
        $4 ~ /_bytes$/ {print $4, 0 + $2; sizes++}
        $3 ~ /^[TtWw]$/ {functions++}
        END {exit sizes != 4 || functions != 6}'
    imports=$("$target-nm" -u "$tmp/check.o")
    if [[ -n $imports ]]; then echo "$imports"; exit 1; fi
    echo "Six functions, no undefined symbols."
done
