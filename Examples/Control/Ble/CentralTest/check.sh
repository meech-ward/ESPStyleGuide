#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
binary=$(mktemp "${TMPDIR:-/tmp}/control-ble-central.XXXXXXXX")
trap 'unlink "$binary"' EXIT
set -- -std=c++26 -Wall -Wextra -Werror -O2 -fno-rtti -fno-exceptions
if [[ ${SANITIZE:-0} == 1 ]]; then
    set -- "$@" -fsanitize=address,undefined -fno-omit-frame-pointer
fi
"${CXX:-c++}" "$@" -IFakes -I../main -I../../../AirBle/CentralTest/Fakes -I../../../AirStation/DriverTest/Fakes \
    -DCONTROL_BENCH=1 -DCONFIG_ESPTOOLPY_FLASHSIZE_8MB=1 -DTEST_QUEUE_SLOTS=4 -DTEST_MBUF_BYTES=7 \
    check.cpp ../main/central.cpp -o "$binary"
"$binary" | awk '
    /^GONE reason=520$/ { early++ }
    /^GONE reason=531$/ { late++ }
    /^WRITE seq=1 percent=0 bytes=5 att=131 / { busy++ }
    /^WRITE seq=1 percent=75 bytes=5 att=128 / { duplicate++ }
    /^END PASS$/ { passed++ }
    /^END FAIL$/ { refused++ }
    END { exit !(early == 500 && late == 500 && busy == 1000 && duplicate == 1000 && passed == 19000 && refused == 4000) }
'
echo "Control BLE central passed 1000 cycles on 3000 simulated sessions."
