#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
"${CXX:-c++}" -std=c++26 -Wall -Wextra -Werror -fno-rtti -fno-exceptions -fsyntax-only test.cpp
python3 -B test_replay.py
shasum -a 256 -c traces.sha256
python3 -B test_results.py
./Deadline/check.sh
