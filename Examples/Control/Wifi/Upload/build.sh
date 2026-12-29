#!/usr/bin/env bash
set -euo pipefail
if [[ $# -ne 1 || ! -f $1 ]]; then
    echo 'Usage: ./build.sh /path/to/public/ca.pem' >&2
    exit 2
fi
ca=$(realpath "$1")
cd "$(dirname "$0")"
build="$PWD/.build/esp32c6"
python3 ../../../../tools/sdk.py esp32c6 "$build"
mkdir -p "$build"
python3 - "$ca" "$build/ca.pem" <<'PY'
from pathlib import Path
import re, ssl, sys
pem = Path(sys.argv[1]).read_text()
if not re.fullmatch(r"-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+-----END CERTIFICATE-----\n?", pem):
    raise SystemExit("Expected exactly one PEM certificate")
ssl.PEM_cert_to_DER_cert(pem)
Path(sys.argv[2]).write_text(pem)
PY

# The standalone examples and their archived firmware stay untouched.
cp ../dependencies.lock.esp32c6 "$build/dependencies.lock"
cp ../main/main.cpp "$build/control.cpp"
patch -s -f -F 0 -d "$build" -p0 < compose.patch
defaults="$PWD/../sdkconfig.defaults;$PWD/../sensor.defaults;$PWD/../coexist.defaults;$PWD/upload.defaults"
idf.py -B "$build" -DIDF_TARGET=esp32c6 -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$defaults" reconfigure
cmake --build "$build" --parallel 3
python3 ../../../../tools/sdk.py flags "$build"
