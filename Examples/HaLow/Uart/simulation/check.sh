#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
scratch=$(mktemp -d)
trap 'rm -f "$scratch/test" "$scratch/trace"; rmdir "$scratch"' EXIT
flags=(-std=c++26 -O2 -Wall -Wextra -Werror -DNDEBUG -fno-exceptions -fno-rtti)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
fi
"${CXX:-c++}" "${flags[@]}" -I. -I../main ../main/exchange.cpp exchange_test.cpp -o "$scratch/test"
"$scratch/test" >"$scratch/trace" || { cat "$scratch/trace"; exit 1; }
echo 'UART simulation passed duplicate requests, stale replies, final grace period, ambiguous writes and peer timeouts.'
