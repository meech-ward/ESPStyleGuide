#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -B test_audio.py
cd results
if command -v sha256sum >/dev/null; then
    sha256sum -c SHA256SUMS
else
    shasum -a 256 -c SHA256SUMS
fi
