#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p .build
binary=$(mktemp .build/loopback.XXXXXX)
trap 'unlink "$binary"' EXIT
"${CXX:-c++}" -std=c++26 -O2 -Wall -Wextra -Werror -fno-exceptions -fno-rtti loopback.cpp -o "$binary"
"$binary"
python3 -B test_replay.py
python3 -B test_bcf.py
python3 -B test_results.py
(cd results && shasum -a 256 -c SHA256SUMS)
(cd results/us && shasum -a 256 -c SHA256SUMS)
./Link/check.sh
./Link/check_stream.sh
(cd results/link && shasum -a 256 -c SHA256SUMS)
python3 -B Link/test_pair.py
python3 -B Link/test_replay_tcp.py
archive=results/link
udp_replay() {
    python3 -B Link/replay_pair.py "$archive/$1.txt" --case "$2" --rounds "$3" --images "$archive/${4:-images}.json"
}
udp_replay fixed short 1
udp_replay steady steady 8
udp_replay restart restart 4
udp_replay wrong wrong 2
tcp_replay() {
    local capture=$1
    shift
    python3 -B Link/replay_tcp.py "$archive/$capture.txt" --images "$archive/tcp-images.json" "$@"
}
tcp_replay tcp --rounds 5
tcp_replay tcp-restart --rounds 3 --restart
tcp_replay tcp-long --rounds 20
udp_replay restore steady 12 restore-images
udp_replay restore-restart restart 4 restore-images

./Delivery/check.sh
./Bridge/check.sh
./Uart/check.sh

./Media/check.sh
