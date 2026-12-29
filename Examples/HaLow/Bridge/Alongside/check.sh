#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
(
    cd results
    if command -v sha256sum >/dev/null; then
        sha256sum -c SHA256SUMS >/dev/null
    else
        shasum -a 256 -c SHA256SUMS >/dev/null
    fi
)
python3 -B test_alongside.py
python3 -B verify.py
