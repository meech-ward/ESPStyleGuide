#!/usr/bin/env bash
# Rebuild the four measured images in a disposable tree. Never touches a board.
set -eo pipefail
cd "$(dirname "$0")/../.."
set -u
: "${IDF_PATH:?Activate the measured ESP-IDF toolchain first}"
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
source_dir=$PWD/Examples/Preview
inputs=(tools/sdk.py Examples/Bench/bench.py Examples/components/bench_wifi
        Examples/Control/Ble/main/role.hpp Examples/AirStation/snapshot.hpp
        Examples/AirBle/main/{bench.hpp,wire.hpp,central.cpp}
        Examples/Preview/{CMakeLists.txt,partitions.csv,sdkconfig.defaults,dependencies.lock,build.sh,main,slots.cpp,SubscriberTest})
if [[ -d Examples/Preview/managed_components ]]; then
    inputs+=(Examples/Preview/managed_components)
fi
tar -cf - "${inputs[@]}" | (cd "$scratch" && tar -xf -)
cd "$scratch"
build=Examples/Preview/.build/esp32s3
for profile in current fast shared separate; do
    case "$profile" in
        current) Examples/Preview/build.sh ;;
        fast) patch -p1 < "$source_dir/results/commands.patch" ;;
        shared) (cd Examples/Preview && patch -p1 < "$source_dir/results/budget.patch") ;;
        separate) (cd Examples/Preview && patch -p1 < "$source_dir/results/per-viewer.patch") ;;
    esac
    if [[ $profile != current ]]; then
        cmake --build "$build" --parallel "${JOBS:-3}"
    fi
    python3 -B - "$build" "$profile" "$source_dir/results/images.json" <<'PY'
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0, "Examples/Bench")
import bench

build, profile, manifest = sys.argv[1:]
meta, files = bench.image(Path(build), "sense")
actual = dict(elf=meta["elf"], app=hashlib.sha256(files["0x10000"]).hexdigest(),
              size=len(files["0x10000"]))
if actual != json.loads(Path(manifest).read_text())[profile]:
    raise SystemExit(f"Unexpected {profile} image {actual}")
print("Matched", profile, actual["size"], actual["elf"])
PY
done
