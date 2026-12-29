#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
scratch=$(mktemp -d)
trap 'if [[ -f $scratch/test ]]; then unlink "$scratch/test"; fi; rmdir "$scratch"' EXIT
flags=(-std=c++26 -O2 -Wall -Wextra -Werror -DNDEBUG -fno-exceptions -fno-rtti -pthread)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-omit-frame-pointer)
fi
"${CXX:-c++}" "${flags[@]}" stream.cpp test_stream.cpp -o "$scratch/test"
python3 -B - "$scratch/test" <<'PY'
import subprocess
import sys

subprocess.run([sys.argv[1]], check=True, timeout=12)
print("HaLow TCP loopback passed pattern, count, deadline and acknowledgement checks.")
PY
