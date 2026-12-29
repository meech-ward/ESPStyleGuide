#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "$here/../../../.."
out="$PWD/work/bench/r24/nvs"
build="$out/build"
export IDF_TARGET=linux IDF_COMPONENT_MANAGER=0 CMAKE_BUILD_PARALLEL_LEVEL=2 IDF_PY_BUILD_JOBS=2
python3 -B tools/sdk.py linux "$build"
mkdir -p "$out/main"
cp "$here"/{CMakeLists.txt,sdkconfig.defaults} "$here/../partitions.csv" "$out/"
cp "$here"/main/{CMakeLists.txt,probe.cpp} "$here"/../{store.hpp,delivery.hpp} "$out/main/"
cp "$here/single.cpp" "$out/main/store.cpp"
cd "$out"
idf.py --preview -B "$build" -DSDKCONFIG="$build/sdkconfig" reconfigure build
grep -qx 'CONFIG_ESP_PARTITION_ENABLE_STATS=y' "$build/sdkconfig"
grep -qx 'CONFIG_PARTITION_TABLE_CUSTOM=y' "$build/sdkconfig"
unset DELIVERY_CUT DELIVERY_PHASE
: > observed.txt
sweep() {
    local cut
    for ((cut = 0; cut <= $2; cut++)); do
        DELIVERY_PHASE=$1 DELIVERY_CUT=$cut ./build/delivery_nvs.elf | grep '^STORE ' >> observed.txt
    done
}
sweep single 39
cp "$here/../store.cpp" main/
cmake --build "$build" --parallel 2
./build/delivery_nvs.elf | grep '^STORE ' >> observed.txt
sweep seed 37
sweep second 37
sweep overwrite 39
DELIVERY_PHASE=rotate ./build/delivery_nvs.elf | grep '^STORE ' >> observed.txt
diff -u "$here/observations.txt" observed.txt
python3 -B "$here/replay.py"
