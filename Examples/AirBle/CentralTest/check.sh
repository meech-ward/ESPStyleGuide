#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
binary=$(mktemp "${TMPDIR:-/tmp}/ble-central.XXXXXXXX")
trap 'unlink "$binary"' EXIT
set -- -std=c++26 -Wall -Wextra -Werror -O2 -fno-rtti -fno-exceptions
if [[ ${SANITIZE:-0} == 1 ]]; then
    set -- "$@" -fsanitize=address,undefined -fno-omit-frame-pointer
fi
"${CXX:-c++}" "$@" -IFakes -I../main -I../../AirStation/DriverTest/Fakes \
    check.cpp ../main/central.cpp -o "$binary"
output=$("$binary")
trap 'printf "%s\n" "$output" >&2' ERR
grep -Eq 'transport=timer state=STALE .* seq=11 .* age_ms=12000 error=0$' <<<"$output"
grep -Eq 'transport=read state=SENSOR .* seq=11 .* age_ms=42000 error=263$' <<<"$output"
grep -Eq 'transport=notify state=SENSOR .* seq=11 .* age_ms=72000 error=264$' <<<"$output"
grep -Eq 'transport=read state=LIVE .* seq=12 .* error=0$' <<<"$output"
grep -Fq 'RETRY attempt=6 stage=read code=7 delay_ms=1000' <<<"$output"
grep -Fq 'DISCONNECTED attempt=6 reason=520' <<<"$output"
grep -Fq 'STOPPED phase=idle attempts=7 links=2 subscriptions=2 reads=7 notifications=9 drops=4 ignored=4' <<<"$output"
grep -Fq 'RETRY attempt=8 stage=scan code=6 delay_ms=250' <<<"$output"
grep -Fq 'RETRY attempt=9 stage=scan code=18 delay_ms=500' <<<"$output"
grep -Fq 'STOPPED phase=idle attempts=10 links=2 subscriptions=2 reads=7 notifications=9 drops=6 ignored=4' <<<"$output"
grep -Fxq 'CENTRAL simulation passed' <<<"$output"
echo 'AirBle central passed cancellation, overload, resync and reset checks.'
