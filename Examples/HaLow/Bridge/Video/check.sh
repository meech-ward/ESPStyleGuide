#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
for archive in results longer; do
    (
        cd "$archive"
        if command -v sha256sum >/dev/null; then
            sha256sum -c SHA256SUMS >/dev/null
        else
            shasum -a 256 -c SHA256SUMS >/dev/null
        fi
    )
done
python3 -B test_video.py
python3 -B report.py
python3 -B longer.py
./viewer/check.sh
