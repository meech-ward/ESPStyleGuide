#!/usr/bin/env bash
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 || ! -f "$1" ]]; then
    echo "Usage: ./build.sh /path/to/public/ca.pem [retry-always|retry-empty|outage|durable|durable-trace]" >&2
    exit 2
fi
ca=$(realpath "$1")
cd "$(dirname "$0")"
build="$PWD/.build/esp32c6"
case "${2:-}" in
    "") ;;
    retry-always|retry-empty|outage|durable|durable-trace) build="$build-$2" ;;
    *) echo "Unknown trial profile: $2" >&2; exit 2 ;;
esac
python3 ../../tools/sdk.py esp32c6 "$build"
mkdir -p "$build"
python3 - "$ca" "$build/ca.pem" <<'PY'
import re, ssl, sys
from pathlib import Path
pem = Path(sys.argv[1]).read_text()
if not re.fullmatch(r"-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+-----END CERTIFICATE-----\n?", pem):
    raise SystemExit("Expected exactly one public CA certificate")
ssl.PEM_cert_to_DER_cert(pem)
dest = Path(sys.argv[2])
if not dest.exists() or dest.read_text() != pem:
    dest.write_text(pem)
PY
defaults="$PWD/sdkconfig.defaults"
if [[ ${2:-} == durable || ${2:-} == durable-trace ]]; then
    defaults="$build/durable.defaults"
    sed 's|="partitions.csv"|="../OfflineStorage/Comparison/partitions.csv"|' sdkconfig.defaults > "$defaults"
fi
idf.py -B "$build" -DIDF_TARGET=esp32c6 -DSDKCONFIG="$build/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$defaults" -DROOM_PROFILE="${2:-}" reconfigure
cmake --build "$build" --parallel "${JOBS:-4}"
python3 ../../tools/sdk.py flags "$build"
grep -Fxq 'CONFIG_CONTROL_USE_SCD4X=y' "$build/sdkconfig"
