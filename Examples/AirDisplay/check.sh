#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
binary=$(mktemp "${TMPDIR:-/tmp}/esp-air-display.XXXXXXXX")
trap 'unlink "$binary"' EXIT
"${CXX:-c++}" -std=c++26 -O2 -fno-exceptions -fno-rtti \
    -Wall -Wextra -Werror check.cpp main/gauge.cpp -o "$binary"
"$binary"
fetch_binary=$(mktemp "${TMPDIR:-/tmp}/esp-fetch.XXXXXXXX")
trap 'unlink "$binary"; unlink "$fetch_binary"' EXIT
"${CXX:-c++}" -std=c++26 -O2 -fno-exceptions -fno-rtti \
    -Wall -Wextra -Werror -ITests/Fakes check_fetch.cpp -o "$fetch_binary"
"$fetch_binary"
touch_binary=$(mktemp "${TMPDIR:-/tmp}/esp-touch.XXXXXXXX")
trap 'unlink "$binary"; unlink "$touch_binary"; unlink "$fetch_binary"' EXIT
"${CXX:-c++}" -std=c++26 -O2 -fno-exceptions -fno-rtti \
    -Wall -Wextra -Werror check_touch.cpp main/touch_draw.cpp -o "$touch_binary"
"$touch_binary"
python3 -B check_touch.py
if [[ ${1:-} == --touch-preview ]]; then
    mkdir -p .build
    "$touch_binary" --preview > .build/touch.ppm
fi
python3 -B reject_stale.py
python3 -B test_delays.py
python3 -B Reuse/report.py Reuse/results/panel.txt --cycles 20 --check Reuse/results/expected.json >/dev/null
for run in pass1 pass2 pass3; do
    python3 -B Reuse/recovery.py "Reuse/results/$run.txt" --check "Reuse/results/$run.json" >/dev/null
done
python3 -B test_station_fixture.py
python3 -B validate_station.py results-panel-station.txt
python3 -B replay.py results-panel.txt --panel --cycles 4 --after 14 --polls 78 --archived-16
AIR_DISPLAY_RENDERER="$binary" python3 -B test_replay.py
python3 -B replay.py results-sample-error.txt --renderer "$binary" --cycles 4 --after 14 --polls 78 --archived-16
python3 -B replay.py results-cleared.txt --renderer "$binary" --cycles 4 --after 14 --polls 70 --legacy-fixture
python3 -B replay.py results-station.txt --renderer "$binary" --station --polls 52
python3 -B replay.py results-soak.txt --renderer "$binary" --failed-soak --polls 153
python3 -B replay.py results-burst.txt --renderer "$binary" --burst --polls 159
if [[ ${1:-} == --preview ]]; then
    mkdir -p .build
    "$binary" --preview > .build/preview.ppm
elif [[ ${1:-} == --fixture ]]; then
    python3 -B replay.py "${2:?supply a capture path}" --renderer "$binary" --cycles "${3:-4}"
fi
