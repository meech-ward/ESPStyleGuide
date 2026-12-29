#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
scratch=$(mktemp -d)
trap 'if [[ -f $scratch/test ]]; then unlink "$scratch/test"; fi; rmdir "$scratch"' EXIT
flags=(-std=c++26 -O2 -Wall -Wextra -Werror -DNDEBUG -fno-exceptions -fno-rtti -pthread)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-omit-frame-pointer)
fi
"${CXX:-c++}" "${flags[@]}" probe.cpp test_probe.cpp -o "$scratch/test"
python3 -B - "$scratch/test" <<'PY'
import subprocess
import sys

output = subprocess.check_output([sys.argv[1]], text=True, timeout=15)
rows = []
for line in output.splitlines():
    _, event, *fields = line.split()
    item = dict(field.split("=", 1) for field in fields)
    if event == "START":
        budget = int(item["timeout_ms"]) * 1000
    if event == "REPLY":
        state = item["state"]
        elapsed = int(item["elapsed_us"])
        if not (state == "ok" and 0 <= elapsed < budget or state == "timeout" and elapsed >= budget):
            raise SystemExit(f"Unexpected timing {line}")
        rows.append((int(item["seq"]), state, int(item["ignored"])))
    if event == "END" and int(item["sent"]):
        print(line)

expected = [(1, "ok", 0), (2, "timeout", 6), (3, "ok", 1), (4, "ok", 0), (5, "timeout", 1)]
if len(rows) != 9 or rows[:5] != expected or rows[5][:2] != (1, "timeout") or rows[5][2] == 0:
    raise SystemExit(f"Unexpected fault sequence {rows}")
if rows[6:] != [(n, "ok", 0) for n in range(1, 4)] or "UDP ECHO run=4275878552 seq=3" not in output:
    raise SystemExit("Incomplete ordinary exchange")
print("HaLow UDP loopback passed deadline, peer, run, packet size and retry checks.")
PY
