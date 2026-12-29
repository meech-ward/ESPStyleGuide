#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
build="$PWD/.build/esp32s3"
python3 -B ../../tools/sdk.py esp32s3 "$build"
export CMAKE_BUILD_PARALLEL_LEVEL=1 IDF_PY_BUILD_JOBS=2
idf.py -B "$build" -DIDF_TARGET=esp32s3 -DSDKCONFIG="$build/sdkconfig" reconfigure
cmake --build "$build" --parallel "${JOBS:-3}"
python3 -B ../../tools/sdk.py flags "$build"
python3 -B - "$build" <<'PY'
from pathlib import Path
import sys
sys.path.insert(0,"../Bench")
import bench
meta,files = bench.image(Path(sys.argv[1]), "sense")
print("Verified Sense", len(files["0x10000"]), meta["elf"])
PY
