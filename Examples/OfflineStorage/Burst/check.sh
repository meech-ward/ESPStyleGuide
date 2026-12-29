#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
./Host/check.sh
python3 -B -m unittest discover -s . -p 'test_*.py'

elf=$(sed -n 's/^  ELF sha256=//p' results/images.txt)
python3 -B report.py results/normal --elf "$elf" --check results/normal/expected.json
python3 -B report.py results/lost --elf "$elf" --lose-at 15 --check results/lost/expected.json
