#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p .build
flags=(-std=c++26 -O2 -Wall -Wextra -Werror -DNDEBUG -fno-exceptions -fno-rtti -pthread)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-omit-frame-pointer)
fi
binary=$(mktemp .build/bridge.XXXXXX)
trap 'if [[ -f $binary ]]; then unlink "$binary"; fi' EXIT
"${CXX:-c++}" "${flags[@]}" bridge.cpp ../Link/{probe,stream}.cpp -o "$binary"
python3 -B check.py "$binary"
python3 -B -m unittest test_pair test_summary test_outage test_physical
for set_name in physical endurance; do
    (
        cd "results/$set_name"
        if command -v sha256sum >/dev/null; then
            sha256sum -c SHA256SUMS >/dev/null
        else
            shasum -a 256 -c SHA256SUMS >/dev/null
        fi
    )
done
./Audio/check.sh
./Media/check.sh
./Video/check.sh
./Alongside/check.sh
./Resume/check.sh
mv "$binary" .build/bridge
