#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
out=../../work/architecture
mkdir -p "$out/wide"
# The revised snapshot has padding on the C6. Try using an int for both caller and storage.
sed -e 's/std::uint8_t percent{50}/int percent{50}/' \
    -e 's/static_cast<std::uint8_t>(edit.percent)/edit.percent/' \
    after/brightness.hpp > "$out/wide/brightness.hpp"

flags=(-Os -Wall -Wextra -Werror -fno-rtti -fno-exceptions)
host=(-std=c++26)
if [[ ${SANITIZE:-0} == 1 ]]; then
    host+=(-fsanitize=address,undefined -fno-omit-frame-pointer -g)
fi
report="$out/c6.csv"
if [[ ${1:-} == --c6 ]]; then
    riscv32-esp-elf-g++ --version
    target=(-std=gnu++26 -march=rv32imac_zicsr_zifencei_zaamo_zalrsc -mabi=ilp32
            -ffunction-sections -fdata-sections -fno-jump-tables -fno-tree-switch-conversion)
    echo "policy,design,text,data,bss,undefined,object_sha256" > "$report"
elif [[ $# -gt 0 ]]; then
    echo "Usage: $0 [--c6]" >&2
    exit 2
fi

for policy in before after wide; do
    for style in plain-direct owner-direct plain owner service; do
        if [[ $policy == wide ]]; then args=("-I$out/wide"); else args=("-I$policy"); fi
        case "$style" in
            owner*) args+=(-DOWNER);;
            service) args+=(-DSERVICE);;
        esac
        if [[ $style == *-direct ]]; then args+=(-DDIRECT); fi
        if [[ $policy != before ]]; then args+=(-DREVISED); fi
        exe="$out/$policy-$style"
        "${CXX:-c++}" "${host[@]}" "${flags[@]}" "${args[@]}" entry.cpp check.cpp -o "$exe"
        printf '%-7s %-13s ' "$policy" "$style"
        "$exe"
        if [[ ${1:-} == --c6 ]]; then
            riscv32-esp-elf-g++ "${target[@]}" "${flags[@]}" "${args[@]}" -c entry.cpp -o "$exe.o"
            sizes=$(riscv32-esp-elf-size "$exe.o" | awk 'NR == 2 {print $1 "," $2 "," $3}')
            names=$(riscv32-esp-elf-nm -u "$exe.o" | awk '{print $NF}' | paste -sd+ -)
            digest=$(shasum -a 256 "$exe.o" | awk '{print $1}')
            echo "$policy,$style,$sizes,$names,$digest" >> "$report"
        fi
    done
done

if [[ ${1:-} == --c6 ]]; then
    cut -d, -f1-6 "$report"
    diff -u c6.csv "$report"
fi
