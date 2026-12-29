#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -B test_energy.py
python3 -B test_powerbread.py
(cd results && shasum -a 256 -c SHA256SUMS)
python3 -B test_hardware.py
python3 -B test_interrupt.py
