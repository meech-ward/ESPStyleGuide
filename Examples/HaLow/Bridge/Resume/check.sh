#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p .build
flags=(-std=c++26 -O2 -Wall -Wextra -Werror -DNDEBUG -fno-exceptions -fno-rtti -pthread)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-omit-frame-pointer)
fi
binary=$(mktemp .build/resume.XXXXXX)
trap 'if [[ -f $binary ]]; then unlink "$binary"; fi' EXIT
"${CXX:-c++}" "${flags[@]}" resume.cpp -o "$binary"
python3 -B test.py "$binary"
python3 -B recorded.py
mv "$binary" .build/resume
