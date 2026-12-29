#!/bin/sh
set -eu
cd "$(dirname "$0")"
scratch=$(mktemp -d /tmp/esp-composition.XXXXXXXX)
clean_composition_test() {
    for file in Composition/handoff.cpp Control/control.hpp Control/Wifi/main/commands.hpp \
                Control/Ble/main/wire.hpp handoff probe sanitized; do
        if [ -f "$scratch/$file" ]; then unlink "$scratch/$file"; fi
    done
    for dir in Composition Control/Wifi/main Control/Wifi Control/Ble/main Control/Ble Control; do
        if [ -d "$scratch/$dir" ]; then rmdir "$scratch/$dir"; fi
    done
    rmdir "$scratch"
}
trap clean_composition_test EXIT
trap 'exit 1' HUP INT TERM

mkdir -p "$scratch/Composition" "$scratch/Control/Wifi/main" "$scratch/Control/Ble/main"
cp handoff.cpp "$scratch/Composition/"
cp ../Control/control.hpp "$scratch/Control/"
cp ../Control/Wifi/main/commands.hpp "$scratch/Control/Wifi/main/"
cp ../Control/Ble/main/wire.hpp "$scratch/Control/Ble/main/"

cd "$scratch"
cxx=${CXX:-c++}
set -- -std=c++26 -O2 -DNDEBUG -fno-exceptions -fno-rtti -Wall -Wextra -Werror
"$cxx" "$@" Composition/handoff.cpp -o handoff
./handoff

set -- "$@" -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer
if printf 'int main() {}\n' | "$cxx" "$@" -x c++ - -o probe && ./probe; then
    echo "Running with AddressSanitizer and UndefinedBehaviorSanitizer."
    "$cxx" "$@" Composition/handoff.cpp -o sanitized
    ./sanitized
else
    echo "Skipping sanitizers because the host probe failed." >&2
fi
