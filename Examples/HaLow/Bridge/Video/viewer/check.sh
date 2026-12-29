#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -B generate.py --check
python3 -B test_viewer.py
