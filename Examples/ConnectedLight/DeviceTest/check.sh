#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d "${TMPDIR:-/tmp}/light-device.XXXXXXXX")
trap 'rm -f "$out/device"; rmdir "$out"' EXIT
flags=(-std=c++26 -Wall -Wextra -Werror -fno-exceptions -fno-rtti -O2
       -IFakes -I../../SocketClient/components/outbound/include)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-omit-frame-pointer)
fi
for mode in light timing sign; do
    sign=0 timing=0
    if [[ $mode == sign ]]; then sign=1; fi
    if [[ $mode == timing ]]; then timing=1; fi
    "${CXX:-c++}" "${flags[@]}" -DCONFIG_LIGHT_DESK_SIGN="$sign" -DCONFIG_LIGHT_EXPERIMENT="$timing" \
        check.cpp ../main/device.cpp -o "$out/device"
    "$out/device"
done
