#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
(
    cd results
    if command -v sha256sum >/dev/null; then
        sha256sum -c SHA256SUMS
    else
        shasum -a 256 -c SHA256SUMS
    fi
)
python3 -B test_media.py
for trace in results/radio-*.json; do python3 -B replay.py "$trace"; done
if command -v ffmpeg >/dev/null; then
    for movie in results/*.mp4; do
        ffmpeg -nostdin -v error -xerror -i "$movie" -map 0:v:0 -map 0:a:0 -f null -
    done
fi
