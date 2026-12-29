#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 1 ]]; then
    echo "Usage: Snapshot/read.sh /path/to/partition.bin" >&2
    exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$here/.build"
binary=$(mktemp "$here/.build/read.XXXXXXXX")
trap 'unlink "$binary"' EXIT
"$here/compile.sh" read.cpp -o "$binary"
"$binary" "$1"
