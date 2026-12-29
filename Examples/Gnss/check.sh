#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p .build
scratch=$(mktemp -d .build/host.XXXXXXXX)
trap 'if [[ -f $scratch/test ]]; then unlink "$scratch/test"; fi; rmdir "$scratch"' EXIT
flags=(-std=c++26 -O2 -Wall -Wextra -Werror -DNDEBUG -fno-exceptions -fno-rtti)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
fi
"${CXX:-c++}" "${flags[@]}" test_receiver.cpp main/receiver.cpp -o "$scratch/test"
"$scratch/test"
python3 -B test_replay.py
(cd results && shasum -a 256 -c SHA256SUMS)
python3 -B test_results.py
