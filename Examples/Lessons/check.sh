#!/bin/sh
set -eu

cd "$(dirname "$0")"
build=$(mktemp -d "${TMPDIR:-/tmp}/esp-style.XXXXXXXX")
trap 'rm -rf "$build"' EXIT

set -- -std=c++26 -O2 -DNDEBUG -fno-exceptions -fno-rtti -Wall -Wextra -Werror
if [ "${SANITIZE:-0}" = 1 ]; then
    set -- "$@" -fsanitize=address,undefined -fno-omit-frame-pointer -fno-sanitize-recover=all
fi
for example in LocalFailure Save Delivery; do
    "${CXX:-c++}" "$@" "$example.cpp" -o "$build/$example"
    "$build/$example"
done
