#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -B vectors.py
mkdir -p .build
scratch=$(mktemp -d "$PWD/.build/test.XXXXXXXX")
trap 'rm -f "$scratch/test" "$scratch/seedfile"; rmdir "$scratch"' EXIT
flags=(-std=c++26 -O2 -Wall -Wextra -Werror -DNDEBUG -fno-exceptions -fno-rtti)
if [[ ${SANITIZE:-0} == 1 ]]; then
    flags+=(-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
fi

case "${1:-openssl}" in
    openssl)
        adapter=host.cpp
        crypto=(-lcrypto)
        if command -v pkg-config >/dev/null && pkg-config --atleast-version=3 libcrypto; then
            read -r -a crypto <<< "$(pkg-config --cflags --libs libcrypto)"
        elif command -v brew >/dev/null && prefix=$(brew --prefix openssl@3); then
            crypto=("-I$prefix/include" "-L$prefix/lib" -lcrypto)
        fi
        ;;
    psa)
        adapter=main/psa.cpp
        sdk=${IDF_PATH:?Activate ESP-IDF first}
        source_dir="$sdk/components/mbedtls/mbedtls/tf-psa-crypto"
        config="$source_dir/configs/crypto-config-symmetric-only.h"
        build="$PWD/.build/host-psa"
        python3 -c 'import jinja2, jsonschema'
        cmake -S "$source_dir" -B "$build" -G Ninja -DENABLE_TESTING=OFF -DENABLE_PROGRAMS=OFF \
            -DCMAKE_BUILD_TYPE=Release -DPython3_EXECUTABLE="$(command -v python3)" \
            -DTF_PSA_CRYPTO_CONFIG_FILE="$config"
        cmake --build "$build" --target tfpsacrypto --parallel 3
        flags+=(-DRECEIPT_PSA "-DTF_PSA_CRYPTO_CONFIG_FILE=\"$config\"" -I"$source_dir/include"
                -I"$source_dir/drivers/builtin/include" -I"$build/include")
        crypto=("$build/core/libtfpsacrypto.a")
        # The SDK's symmetric-only host profile expects an NV seed in the working directory.
        python3 -c 'import os, sys; open(sys.argv[1], "xb").write(os.urandom(64))' "$scratch/seedfile"
        ;;
    *) echo "Usage: $0 [openssl|psa]" >&2; exit 2 ;;
esac
"${CXX:-c++}" "${flags[@]}" -Imain -I../../HaLow/Delivery \
    "$adapter" test.cpp ../../HaLow/Delivery/delivery.cpp "${crypto[@]}" -o "$scratch/test"
(cd "$scratch" && ./test)
