#!/usr/bin/env bash
# This lab replaces the application and resets the storage test area on the selected C6.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
if [[ $# != 5 || $1 != --erase-outbox || ! $4 =~ ^(ram|littlefs|flash)$ ]]; then
    echo "Usage: ./capture.sh --erase-outbox USB_HOST BOARD_ID ram|littlefs|flash NEW_DIRECTORY" >&2
    exit 2
fi
profile="$4"
results="$5"
mkdir "$results"
run_bench() {
    python3 -Bu ../../Bench/bench.py --host "$host" --profile c6 --id "$board" "$@"
}
# Use the built project's digest before each flash and the running profile on every reset.
host="$2"
board="$3"
python3 -B -c 'from images import inspect; import sys; print(inspect(sys.argv[1])["elf"])' "$profile" >"$results/elf"
run_bench flash ".build/$profile" >"$results/flash"
grep -Fxq "FLASH verified elf=$(cat "$results/elf")" "$results/flash"
phase() {
    run_bench console --reset --seconds 20 --until "^READY store=$profile$" >"$results/$1.reset"
    run_bench console --send "$2" --until '^END ' --seconds 900 >"$results/$1.out"
    grep -Eq "^BENCH store=$profile .* elf=$(cat "$results/elf")$" "$results/$1.out"
    grep -Fxq 'END PASS' "$results/$1.out"
}
if [[ $profile != ram ]]; then
    phase clear "CLEAR OUTBOX"
fi
phase start "START EMPTY"
phase resume "VERIFY"
cat "$results/start.out" "$results/resume.out"
