#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 1 || ! -f "$1" ]]; then
    echo "Usage: ./build.sh /path/to/public/ca.pem" >&2
    exit 2
fi
ca=$(realpath "$1")
cd "$(dirname "$0")"
build="$PWD/.build/esp32c6"
python3 ../../../tools/sdk.py esp32c6 "$build"
mkdir -p "$build"
python3 - "$ca" "$build/receiver.pem" <<'PY'
from pathlib import Path
import re, ssl, sys

pem = Path(sys.argv[1]).read_text()
if not re.fullmatch(r"-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+-----END CERTIFICATE-----\n?", pem):
    raise SystemExit("Expected exactly one public CA certificate")
ssl.PEM_cert_to_DER_cert(pem)
dest = Path(sys.argv[2])
if not dest.exists() or dest.read_text() != pem:
    dest.write_text(pem)
PY
idf.py -B "$build" -DIDF_TARGET=esp32c6 -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$PWD/sdkconfig.defaults" reconfigure
cmake --build "$build" --parallel "${JOBS:-4}"
python3 ../../../tools/sdk.py flags "$build"
