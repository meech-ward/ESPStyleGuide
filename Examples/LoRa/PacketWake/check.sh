#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -B test_verify.py
(cd results && shasum -a 256 -c SHA256SUMS)
python3 -B test_results.py
