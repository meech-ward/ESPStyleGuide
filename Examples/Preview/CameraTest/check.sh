#!/usr/bin/env bash
# One process per boot. The only worker runs synchronously to its first failure.
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
flags=(-std=c++26 -O2 -Wall -Wextra -Werror -fno-exceptions -fno-rtti -IFakes -I../main
       -I../../Control/Wifi/SamplerTest/Fakes -I../../AirStation/DriverTest/Fakes)
if [[ ${SANITIZE:-0} == 1 ]]; then flags+=(-fsanitize=address,undefined -fno-omit-frame-pointer); fi
"${CXX:-c++}" "${flags[@]}" check.cpp ../main/camera.cpp -o "$out/check"
for trial in memory init sensor enable readback warm-bars warm-timeout task bars jpeg timeout cleanup; do
    "$out/check" "$trial"
done
echo 'Camera startup, color bars, copy lifetime, age, failure and cleanup passed.'
