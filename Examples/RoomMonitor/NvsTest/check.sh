#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "$here/../../.."
sdk="$PWD/Research/Nvs"
out="$PWD/work/room-build/nvs"
build="$out/build"
export IDF_TARGET=linux IDF_COMPONENT_MANAGER=0 CMAKE_BUILD_PARALLEL_LEVEL=2 IDF_PY_BUILD_JOBS=2
python3 -B tools/sdk.py linux "$build"
mkdir -p "$out/main"
cp "$sdk"/{CMakeLists.txt,sdkconfig.defaults} "$here/../partitions.csv" "$out/"
cp "$here/probe.cpp" "$here"/../main/{settings.cpp,settings.hpp,service.hpp,model.hpp} "$out/main/"
echo 'idf_component_register(SRCS "probe.cpp" "settings.cpp" PRIV_REQUIRES esp_partition nvs_flash spi_flash)' > "$out/main/CMakeLists.txt"
cd "$out"
idf.py --preview -B "$build" -DSDKCONFIG="$build/sdkconfig" reconfigure
grep -qx 'CONFIG_ESP_PARTITION_ENABLE_STATS=y' "$build/sdkconfig"
grep -qx 'CONFIG_PARTITION_TABLE_CUSTOM=y' "$build/sdkconfig"
cmake --build "$build" --parallel 2
for file in partitions.csv main/{settings.cpp,settings.hpp,model.hpp,service.hpp}; do
    cmp "$file" "$here/../$file"
done
python3 -B "$here/run.py" | tee results.txt
diff -u "$here/results.txt" results.txt
