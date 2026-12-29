#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p .build
python3 -B Tests/check.py
python3 -B Tests/test_acquire.py
python3 -B Tests/test_archive.py
