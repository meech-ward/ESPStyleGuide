#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
scratch=$(mktemp -d)
trap 'if [[ -f $scratch/test ]]; then unlink "$scratch/test"; fi; rmdir "$scratch"' EXIT
flags=(-std=c++26 -O2 -Wall -Wextra -Werror -DNDEBUG -fno-exceptions -fno-rtti)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
fi
"${CXX:-c++}" "${flags[@]}" test_decoder.cpp -o "$scratch/test"
"$scratch/test"
"${CXX:-c++}" "${flags[@]}" test_packet.cpp -o "$scratch/test"
"$scratch/test"
