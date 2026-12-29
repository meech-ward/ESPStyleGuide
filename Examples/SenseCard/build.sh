#!/usr/bin/env bash
# Build only. The Sense slot shares GPIO21 with the user LED.
set -euo pipefail
cd "$(dirname "$0")"
build="$PWD/.build/esp32s3"
python3 ../../tools/sdk.py esp32s3 "$build"
idf.py -B "$build" -DIDF_TARGET=esp32s3 -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$PWD/sdkconfig.defaults" reconfigure
cmake --build "$build" --parallel "${JOBS:-4}"
python3 ../../tools/sdk.py flags "$build"

# Catch accidental use of the normal file, sector or card-name APIs.
xtensa-esp32s3-elf-nm --defined-only "$build/sense_card.elf" > "$build/symbols"
if grep -E ' (sdmmc_((read|write|erase)_sectors|full_erase|card_print_info)|esp_vfs_fat_|f_(mount|mkfs))' "$build/symbols"; then
    echo "Unexpected storage or card reporting API in the diagnostic." >&2
    exit 1
fi
