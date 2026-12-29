#!/usr/bin/env bash
# A playable rendering of a damaged stream. Keep timestamps, hold frames and pad audio gaps.
set -euo pipefail
ffmpeg -hide_banner -nostdin -v error -threads 1 -i "$1" -map 0:v:0 -map 0:a:0 \
  -vf 'fps=30,tpad=stop_mode=clone:stop_duration=1' -t 12 -pix_fmt yuv420p -c:v libx264 -crf 20 -preset fast \
  -af 'aresample=async=1:min_hard_comp=0.01:first_pts=0,apad,volume=0.5,alimiter=limit=0.7:level=0' \
  -ar 48000 -ac 2 -c:a aac -b:a 128k -movflags +faststart "$2"
