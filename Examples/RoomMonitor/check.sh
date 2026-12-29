#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-}" in
    ""|--cpp) mode=${1:-} ;;
    *) echo "Usage: ./check.sh [--cpp]" >&2; exit 2 ;;
esac
binary=$(mktemp "${TMPDIR:-/tmp}/room-service.XXXXXXXX")
trap 'unlink "$binary"' EXIT
set -- -std=c++26 -Wall -Wextra -Werror -O2 -DNDEBUG -pthread -fno-exceptions -fno-rtti
if [[ ${SANITIZE:-0} == 1 ]]; then
    set -- "$@" -fsanitize=address,undefined -fno-omit-frame-pointer
fi
"${CXX:-c++}" "$@" -I main -I Tests/Fakes Tests/check.cpp main/settings.cpp -o "$binary"
"$binary"
./BleTest/check.sh
./WebTest/check.sh
./Archive/check.sh "$mode"
./DurableTest/check.sh
if [[ -z "$mode" ]]; then
    python3 -B Host/test_observe.py
    python3 -B Host/test_capture.py
    python3 -B Trial/test_report.py
    python3 -B Trial/test_timing.py
    python3 -B Trial/test_views.py
    python3 -B Trial/test_ble.py
    python3 -B Trial/test_outage.py
    python3 -B Trial/test_workers.py
    python3 -B Trial/test_competing_edits.py
    python3 -B Trial/replay.py
fi
