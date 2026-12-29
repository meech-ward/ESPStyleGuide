#!/usr/bin/env bash
# Run separately with the active ESP-IDF toolchain.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p .build
scratch=$(mktemp -d .build/test.XXXXXXXX)
trap 'rm -f "$scratch/probe.o" "$scratch/diagnostic"; rmdir "$scratch"' EXIT
for compiler in xtensa-esp32s3-elf-g++ riscv32-esp-elf-g++; do
    "$compiler" --version | head -n 1
    for optimization in -Os -O2; do
        flags=(-std=gnu++26 "$optimization" -fno-exceptions -fno-rtti -Wall -Wextra -Werror)
        "$compiler" "${flags[@]}" -c readback.cpp -o "$scratch/probe.o"
        echo "$optimization named expected passed"
        if "$compiler" "${flags[@]}" -DRETURN_BYTES -c readback.cpp -o "$scratch/probe.o" 2>"$scratch/diagnostic"; then
            echo "$optimization return bytes passed"
        elif grep -qF -- '[-Werror=maybe-uninitialized]' "$scratch/diagnostic" &&
             [[ $(grep -c 'error:' "$scratch/diagnostic") == 1 ]]; then
            echo "$optimization return bytes triggered -Wmaybe-uninitialized"
        else
            cat "$scratch/diagnostic" >&2
            exit 1
        fi
    done
done
