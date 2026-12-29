#!/usr/bin/env bash
# Fixed transport clock. The video encoder can spend fewer bits on simple scenes.
set -euo pipefail
case "${2-}" in
    600|1600|3200|5200|7200) rate=$2 ;;
    *) echo "Usage: encode.sh INPUT.mp4 600|1600|3200|5200|7200 > program.ts" >&2; exit 2 ;;
esac
video=$((rate * 82 / 100 - 96))
ffmpeg -v error -nostdin -i "$1" -map 0:v:0 -map 0:a:0 -t 12 \
    -c:v libx264 -preset veryfast -pix_fmt yuv420p -bf 0 -g 15 -keyint_min 15 -sc_threshold 0 \
    -b:v "${video}k" -maxrate "${video}k" -bufsize "$((video / 2))k" \
    -c:a aac -b:a 96k -ar 48000 -ac 2 -f mpegts -muxrate "${rate}k" -muxdelay 0.5 pipe:1
