#!/bin/sh
set -eu

cd "$(dirname "$0")"
build=$(mktemp -d "${TMPDIR:-/tmp}/esp-storage.XXXXXXXX")
trap 'rm -rf "$build"' EXIT

check_lookup() {
    "${CXX:-c++}" -std=c++26 "$@" -fno-exceptions -fno-rtti \
        -Wall -Wextra -Werror -ITests/Fakes -Icomponents/brightness/include \
        components/brightness/lookup.cpp Examples/Settings/main/main.cpp \
        Tests/Lookup.cpp -o "$build/lookup"
    "$build/lookup" >"$build/actual" || { cat "$build/actual"; return 1; }
    diff -u Tests/Settings.txt "$build/actual"
    echo "Twelve cases passed for storage, startup and diagnostics."
}

echo "Storage (debug)"
check_lookup -O0 -g
echo "Storage (release)"
check_lookup -O2 -DNDEBUG
