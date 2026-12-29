#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
binary=$(mktemp "${TMPDIR:-/tmp}/room-ble.XXXXXXXX")
trap 'unlink "$binary"' EXIT
set -- -std=c++26 -Wall -Wextra -Werror -O2 -pthread -fno-rtti -fno-exceptions
if [[ ${SANITIZE:-0} == 1 ]]; then
    set -- "$@" -fsanitize=address,undefined -fno-omit-frame-pointer
fi
"${CXX:-c++}" "$@" -I. -I../main -I../Central/main -I../../Control/Ble/CentralTest/Fakes \
    -I../../AirBle/CentralTest/Fakes -I../../AirStation/DriverTest/Fakes \
    -DBLE_GATT_CHR_PROP_WRITE=8 -DTEST_QUEUE_SLOTS=6 check.cpp ../Central/main/central.cpp -o "$binary"
"$binary" | awk '
    /^SET ppm=0 att=0 / { saved++ }
    /^SET ppm=399 att=128 / { rejected++ }
    /^SET ppm=1100 att=129 / { stale++ }
    /^SET ppm=1250 att=131 / { failed++ }
    /^SET ppm=1300 att=132 / { ambiguous++ }
    /^READ .*limit=1200 .*storage_fault=1 uncertain=1 armed=1 / { retained++ }
    /^FAIL stage=write_unconfirmed / { lost++ }
    /^READ .*limit=1400 .*armed=0 / { recovered++ }
    /^FAIL stage=decode / { malformed++ }
    END { exit !(saved && rejected && stale && failed && ambiguous && retained && lost && recovered && malformed) }
'
"${CXX:-c++}" "$@" -I. -I../main -I../../Preview/SubscriberTest/Fakes \
    -I../../Control/Wifi/BleLatestTest/Fakes -I../../AirStation/DriverTest/Fakes \
    -include peripheral.hpp peripheral.cpp ../main/ble.cpp -o "$binary"
for trial in host timer ready; do
    "$binary" "$trial" >/dev/null  # The fake clock cannot measure service latency.
done
echo "RoomMonitor BLE console, peripheral and service passed on the host."
