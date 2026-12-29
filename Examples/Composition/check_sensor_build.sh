#!/usr/bin/env bash
# Rebuild the combined sensor from its inputs alone, using the cached driver.
set -euo pipefail
cd "$(dirname "$0")/../.."

source_dir=Examples/Control/Wifi
profile=.build/esp32c6-coexist
driver=jef-sure__scd4x
if [[ -z ${IDF_PATH:-} ]] || ! command -v idf.py >/dev/null; then
    echo 'Activate ESP-IDF from the workspace root first.' >&2
    exit 1
fi
if [[ ! -f $source_dir/$profile/wifi_control.bin || ! -d $source_dir/managed_components/$driver ]]; then
    echo 'Run ./check.sh wifi coexist first to build the reference and cache its driver.' >&2
    exit 1
fi

scratch=$(mktemp -d "${TMPDIR:-/tmp}/esp-sensor.XXXXXXXX")
trap 'rm -rf "$scratch"' EXIT
tar -cf - tools/sdk.py Examples/components/air_reading Examples/components/bench_wifi \
    Examples/Control/control.hpp Examples/Control/Ble/main/role.hpp \
    Examples/AirBle/main/{bench,wire}.hpp Examples/AirStation/snapshot.hpp \
    "$source_dir"/{CMakeLists.txt,build.sh,main,sdkconfig.defaults,sdkconfig.defaults.esp32c6,sensor.defaults,coexist.defaults} \
    | tar -C "$scratch" -xf -

copy="$scratch/$source_dir"
mkdir "$copy/components"
cp -R "$source_dir/managed_components/$driver" "$copy/components/"
IDF_COMPONENT_MANAGER=0 "$copy/build.sh" coexist

grep -qx 'CONFIG_ESPTOOLPY_FLASHSIZE_4MB=y' "$copy/$profile/sdkconfig"
for file in wifi_control.bin wifi_control.elf bootloader/bootloader.bin partition_table/partition-table.bin; do
    cmp "$source_dir/$profile/$file" "$copy/$profile/$file"
    echo "Matched $file"
done
