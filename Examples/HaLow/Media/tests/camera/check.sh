#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
scratch=$(mktemp -d)
headers=(driver/i2s_pdm.h esp_camera.h esp_heap_caps.h esp_psram.h esp_timer.h freertos/FreeRTOS.h freertos/task.h)
cleanup() {
    for file in "${headers[@]}" check; do
        if [[ -e "$scratch/$file" ]]; then unlink "$scratch/$file"; fi
    done
    rmdir "$scratch"/{driver,freertos} "$scratch"
}
trap cleanup EXIT
mkdir "$scratch"/{driver,freertos}
for header in "${headers[@]}"; do
    ln -s "$PWD/fakes.hpp" "$scratch/$header"
done

flags=(-std=c++26 -O2 -Wall -Wextra -Werror -fno-exceptions -fno-rtti -pthread -I.. -I"$scratch")
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-omit-frame-pointer)
fi
"${CXX:-c++}" "${flags[@]}" check.cpp -o "$scratch/check"
# One boot per process, including failed starts.
for scenario in wrong-sensor write-failure no-bars mic-failure streaming; do
    "$scratch/check" "$scenario"
done
echo 'HaLow capture tests passed'
