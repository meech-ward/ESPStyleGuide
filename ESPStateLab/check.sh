#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
build=$(mktemp -d "${TMPDIR:-/tmp}/meter.XXXXXXXX")
trap 'rm -rf "$build"' EXIT
flags=(-std=c++26 -Wall -Wextra -Werror -fno-exceptions -fno-rtti -Icomponents/recording/include)
for mode in debug release; do
    if [ "$mode" = debug ]; then
        options=(-O0 -g)
    else
        options=(-O2 -DNDEBUG)
    fi
    echo "Meter ($mode)"
    "${CXX:-c++}" "${flags[@]}" "${options[@]}" Tests/Recorder.cpp -o "$build/tests"
    "$build/tests"
    "${CXX:-c++}" "${flags[@]}" "${options[@]}" Examples/Meter/main/main.cpp Tests/Host.cpp -o "$build/demo"
    "$build/demo" >"$build/actual"
    diff -u Tests/Meter.txt "$build/actual"
    cat "$build/actual"
done
