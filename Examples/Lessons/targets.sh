#!/usr/bin/env bash
# Compile only. Reuse the state lab's IDF-generated flags for each chip.
set -euo pipefail
cd "$(dirname "$0")/../.."
: "${IDF_PATH:?Activate ESP-IDF first}"
objects=$(mktemp -d "${TMPDIR:-/tmp}/esp-guide.XXXXXXXX")
trap 'rm -rf "$objects"' EXIT

for chip in esp32c6 esp32s3; do
    case "$chip" in
        esp32c6) target=riscv32-esp-elf ;;
        esp32s3) target=xtensa-esp32s3-elf ;;
    esac
    build="ESPStateLab/.build/$chip"
    if ! compiler=$(command -v "$target-g++") ||
       ! grep -Fq "\"$IDF_PATH\"" "$build/project_description.json" ||
       ! grep -Fq "$compiler" "$build/compile_commands.json"; then
        echo "Run ./ESPStateLab/build.sh $chip with the active toolchain first." >&2
        exit 1
    fi
    echo "$chip GCC $("$compiler" -dumpfullversion)"
    flags=("@$build/toolchain/cxxflags" -std=gnu++26 -Os -fno-exceptions -fno-rtti -DNDEBUG -Wall -Wextra -Werror)
    for file in Examples/Lessons/{LocalFailure,Save,Delivery}.cpp Research/Latest/latest.cpp; do
        "$compiler" "${flags[@]}" -c "$file" -o "$objects/$chip-${file##*/}.o"
        echo "Compiled $file"
    done
done
