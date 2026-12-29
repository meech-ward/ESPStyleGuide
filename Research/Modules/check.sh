#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

scratch=$(mktemp -d "$PWD/.build.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
export TMPDIR="$scratch"

for driver in riscv32-esp-elf-g++ xtensa-esp32s3-elf-g++; do
    if ! command -v "$driver" >/dev/null; then
        echo "Missing $driver on PATH. Activate ESP-IDF for both targets." >&2
        exit 1
    fi
done

cmake --version | sed -n '1p'
printf 'Ninja '
ninja --version
check_importer() {
    local build=$1 target=$2 label=$3 log="$1/$2.log"
    if cmake --build "$build" --target "$target" >"$log" 2>&1; then
        echo "$label: PASS"
    else
        echo "$label: FAIL (diagnostic only)"
        if [[ ${VERBOSE:-0} == 1 ]] || ! grep -m 3 'error:' "$log"; then
            cat "$log"
        fi
    fi
}

check_chip() {
    local chip=$1 compiler=$2 flags=$3 build="$scratch/$1"
    echo "== $chip · GNU C++26 =="
    compiler=$(command -v "$compiler")
    echo "$compiler"
    "$compiler" --version | sed -n '1p'
    cmake -G Ninja -S . -B "$build" -DCMAKE_CXX_COMPILER="$compiler" \
        -DCMAKE_CXX_FLAGS="$flags" --log-level=WARNING
    cmake --build "$build" --target control -- --quiet
    echo "$chip control and importer: PASS"
    cmake --build "$build" --target probe_interface -- --quiet
    echo "$chip probe interface: PASS"
    check_importer "$build" probe "$chip probe importer"
    check_importer "$build" probe_with_header "$chip probe importer with <vector>"
}

check_chip ESP32-C6 riscv32-esp-elf-g++ -march=rv32imac_zicsr_zifencei_zaamo_zalrsc
check_chip ESP32-S3 xtensa-esp32s3-elf-g++ -mlongcalls
