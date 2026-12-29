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
"${CXX:-c++}" "${flags[@]}" test.cpp ../main/receiver.cpp -o "$scratch/test"
"$scratch/test"
python3 -B test_replay.py
(cd results && shasum -a 256 -c SHA256SUMS)
elf=$(awk '$2==".build/plus/esp32s3/gnss_backlog.elf" {print $1}' images.sha256)
for i in 1 2 3; do
    python3 -B replay.py "results/plus-$i.txt" --elf "$elf"
done
