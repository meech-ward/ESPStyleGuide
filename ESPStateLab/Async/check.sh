#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p .build
case "${1:-host}" in
    host)
        flags=(-std=c++26 -Wall -Wextra -Werror -fno-rtti -fno-exceptions)
        for mode in sanitized optimized; do
            if [[ $mode == sanitized ]]; then
                opts=(-O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all)
            else
                opts=(-Os -DNDEBUG)
            fi
            "${CXX:-c++}" "${flags[@]}" "${opts[@]}" main/{direct,suspended,checks}.cpp -o ".build/$mode"
            ".build/$mode"
        done ;;
    esp32c6|esp32s3)
        build="$PWD/.build/$1"
        python3 ../../tools/sdk.py "$1" "$build"
        mkdir -p "$build"
        idf.py -B "$build" -DIDF_TARGET="$1" -DSDKCONFIG="$build/sdkconfig" build
        size=4
        if [[ $1 == esp32s3 ]]; then size=8; fi
        grep -qx "CONFIG_ESPTOOLPY_FLASHSIZE_${size}MB=y" "$build/sdkconfig" || {
            echo "Wrong flash size in $build/sdkconfig. Move the stale build aside." >&2
            exit 1
        }
        python3 ../../tools/sdk.py flags "$build"
        python3 measure.py "$build" ;;
    *) echo "Usage: ./check.sh [host|esp32c6|esp32s3]" >&2; exit 2 ;;
esac
