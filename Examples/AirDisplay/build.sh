#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
build="$PWD/.build/esp32c6"
panel=OFF
trace=OFF
timing=OFF
reuse=OFF
demo=OFF
fixture=OFF
touch=OFF
case "${1:-station}" in
    station) ;;
    touch) panel=ON; touch=ON; build="$build-touch" ;;
    demo) panel=ON; demo=ON; build="$build-demo" ;;
    fixture) fixture=ON; build="$build-fixture" ;;
    panel) panel=ON; build="$build-panel" ;;
    panel-trace) panel=ON; trace=ON; build="$build-panel-trace" ;;
    panel-timing) panel=ON; trace=ON; timing=ON; build="$build-panel-timing" ;;
    panel-reuse) panel=ON; trace=ON; reuse=ON; build="$build-panel-reuse" ;;
    panel-fixture) panel=ON; fixture=ON; build="$build-panel-fixture" ;;
    *) echo "Usage: $0 [station|fixture|panel|panel-trace|panel-timing|panel-reuse|panel-fixture|demo|touch]" >&2; exit 2 ;;
esac
python3 ../../tools/sdk.py esp32c6 "$build"
idf.py -B "$build" -DIDF_TARGET=esp32c6 -DSDKCONFIG="$build/sdkconfig" \
    -DAIR_FIXTURE="$fixture" -DAIR_PANEL="$panel" -DAIR_TRACE="$trace" -DAIR_TIMING="$timing" \
    -DAIR_REUSE="$reuse" -DAIR_DEMO="$demo" -DAIR_TOUCH="$touch" build
python3 ../../tools/sdk.py flags "$build"
