#!/usr/bin/env bash
# Test the startup boundary and observe the original AirBle worker.
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
flags=(-std=c++26 -Wall -Wextra -Werror -O2 -fno-rtti -fno-exceptions -I../main
       -I../../AirStation/DriverTest/Fakes)
if [[ ${SANITIZE:-0} == 1 ]]; then flags+=(-fsanitize=address,undefined -fno-omit-frame-pointer); fi
"${CXX:-c++}" -IFakes -I../../Control/Wifi/BleLatestTest/Fakes "${flags[@]}" \
    start.cpp ../main/subscriber.cpp -o "$out/start"
for mode in queue host timeout worker ready; do "$out/start" "$mode"; done
air=../../AirBle
"${CXX:-c++}" -DAIR_BLE_OBSERVE=1 -I"$air/CentralTest/Fakes" -I"$air/main" "${flags[@]}" \
    observe.cpp "$air/CentralTest/check.cpp" "$air/main/central.cpp" -o "$out/observe"
"$out/observe" > "$out/worker.log"
grep -Fxq 'CENTRAL simulation passed' "$out/worker.log"
grep -Fxq 'Observed full queue and retry' "$out/worker.log"
grep -Fxq 'Observed notification, resync and stop' "$out/worker.log"
echo 'Subscriber startup, sync lifetime, queue overflow, retry and AirBle counters passed.'
