#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "$here/../../../../.."
out="$PWD/work/bench/r24/floor"
build="$out/build"
export IDF_TARGET=linux IDF_COMPONENT_MANAGER=0 CMAKE_BUILD_PARALLEL_LEVEL=2 IDF_PY_BUILD_JOBS=2
python3 -B tools/sdk.py linux "$build"
mkdir -p "$out/main"
cp "$here"/../{CMakeLists.txt,sdkconfig.defaults} "$here/../../partitions.csv" "$out/"
cp "$here"/../main/{CMakeLists.txt,probe.cpp} "$here"/../../{store.cpp,store.hpp,delivery.hpp} "$out/main/"
cd "$out"
patch -f -F 0 -p0 -d main < "$here/store.patch"
patch -f -F 0 -p0 -d main < "$here/probe.patch"
idf.py --preview -B "$build" -DSDKCONFIG="$build/sdkconfig" reconfigure build
grep -qx 'CONFIG_ESP_PARTITION_ENABLE_STATS=y' "$build/sdkconfig"
grep -qx 'CONFIG_PARTITION_TABLE_CUSTOM=y' "$build/sdkconfig"
unset DELIVERY_CUT DELIVERY_PHASE
./build/delivery_nvs.elf | grep '^STORE ' > observed.txt
sweep() {
    local cut
    for ((cut = 0; cut <= $2; cut++)); do
        DELIVERY_PHASE=$1 DELIVERY_CUT=$cut ./build/delivery_nvs.elf | grep '^STORE ' >> observed.txt
    done
}
sweep seed 46
sweep second 47
sweep overwrite 49
sweep repair_first 10
sweep repair_update 11
DELIVERY_PHASE=rotate ./build/delivery_nvs.elf | grep '^STORE ' >> observed.txt
diff -u "$here/observations.txt" observed.txt
python3 -B "$here/replay.py"
